require 'xcodeproj'
require 'tmpdir'
require 'json'
require 'digest'
require 'fileutils'

language, size = ARGV
english = language == 'en-US' && size == 'typing'
abort 'Usage: ruby prepare.rb en-US|pt-BR smoke|sample|all or en-US typing < cases.jsonl' unless
  english || (%w[en-US pt-BR].include?(language) && %w[smoke sample all].include?(size))
root = File.expand_path('../../..', __dir__)
dir = Dir.mktmpdir("KeyboardComparison-#{language}-")
if english
  rows = STDIN.each_line.map { |line| JSON.parse(line) }
  abort 'Expected 500 English typing cases' unless rows.size == 500 &&
    rows.map { |row| row['id'] }.uniq.size == rows.size &&
    rows.all? { |row| row['id'].match?(/\Aeng\d{3}\z/) && row['typed'].match?(/\A[a-z]+\z/) && row['separator'] == ' ' }
else
  items = File.readlines(File.join(__dir__, '../items.pt-BR.v3.jsonl')).map { |line| JSON.parse(line) }
  prefix = language == 'en-US' ? 'e' : 's'
  eligible = items.select do |item|
    item['split'] == 'test' && item['id'].start_with?(prefix) &&
      item['separator'] == ' ' && item['typed'].match?(/\A[a-z]+\z/)
  end
  limit = { 'smoke' => 2, 'sample' => 20, 'all' => eligible.size }.fetch(size)
  rows = eligible.group_by { |item| item['set'] }.values.flat_map do |group|
    group.sort_by { |item| Digest::SHA256.hexdigest(item['id']) }.take(limit)
  end.sort_by { |item| Digest::SHA256.hexdigest("order/#{item['id']}") }
end
File.write(File.join(dir, 'items.json'), JSON.generate(rows))
puts "#{language} #{rows.group_by { |r| r['set'] }.transform_values(&:size)}"
project = Xcodeproj::Project.new(File.join(dir, 'Comparison.xcodeproj'))
app = project.new_target(:application, 'Comparison', :ios, '17.0')
tests = project.new_target(:ui_test_bundle, 'ComparisonTests', :ios, '17.0')
tests.add_dependency(app)
[app, tests].each do |target|
  target.build_configurations.each do |config|
    config.build_settings.merge!({
      'PRODUCT_BUNDLE_IDENTIFIER' => "org.clarify.bench.#{target.name}.#{language}",
      'SWIFT_VERSION' => '5.0', 'GENERATE_INFOPLIST_FILE' => 'YES',
      'TARGETED_DEVICE_FAMILY' => '1', 'CODE_SIGN_STYLE' => 'Automatic',
      'CURRENT_PROJECT_VERSION' => '1', 'MARKETING_VERSION' => '1.0'
    })
    if target == tests
      config.build_settings['TEST_TARGET_NAME'] = app.name
    else
      config.build_settings['INFOPLIST_KEY_UIApplicationSceneManifest_Generation'] = 'YES'
      config.build_settings['INFOPLIST_KEY_UILaunchScreen_Generation'] = 'YES'
    end
  end
end
def copy(project, dir, path)
  name = File.basename(path)
  FileUtils.cp(path, File.join(dir, name))
  project.main_group.new_file(name)
end
sources = %w[native/keyboard/TypingAssistant.swift modules/clarify-core/ios/TypingCorrection.swift
  modules/clarify-core/ios/Localization.swift modules/clarify-core/ios/LexiconRanker.swift
  benchmarks/autocorrect/BenchmarkField.swift benchmarks/autocorrect/iphone/Host.swift]
sources.each { |path| app.source_build_phase.add_file_reference(copy(project, dir, File.join(root, path))) }
%w[pt_br_50k.txt en_50k.txt PortugueseContext.tsv AccentWeights-pt.tsv AccentWeights-en.tsv NextWords-pt.tsv NextWords-en.tsv
   NOTICE.md LICENSE].each do |name|
  app.resources_build_phase.add_file_reference(copy(project, dir, File.join(root, 'third-party/FrequencyWords', name)))
end
tests.source_build_phase.add_file_reference(copy(project, dir, File.join(__dir__, 'ComparisonTests.swift')))
tests.resources_build_phase.add_file_reference(project.main_group.new_file('items.json'))
File.write(File.join(dir, 'Language.swift'), "let language = #{language.inspect}\n")
tests.source_build_phase.add_file_reference(project.main_group.new_file('Language.swift'))
project.save
scheme = Xcodeproj::XCScheme.new
scheme.add_build_target(app)
scheme.add_test_target(tests)
scheme.set_launch_target(app)
scheme.test_action.build_configuration = 'Release'
scheme.save_as(project.path, 'Comparison', true)
puts project.path
