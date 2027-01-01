gem 'xcodeproj', '= 1.27.0'
require 'xcodeproj'

# The package still builds the exact keyboard sources. Only its XCTest bundle
# needs a host app so the system can present and dismiss the keyboard.
project = Xcodeproj::Project.new('Host/KeyboardUI.xcodeproj')
host = project.new_target(:application, 'KeyboardTestHost', :ios, '16.4')
tests = project.new_target(:unit_test_bundle, 'KeyboardUITests', :ios, '16.4')
tests.add_dependency(host)
host.source_build_phase.add_file_reference(project.main_group.new_file('KeyboardTestHost.swift'))
Dir.glob('Tests/KeyboardUITests/*.swift').sort.each do |source|
  tests.source_build_phase.add_file_reference(project.main_group.new_file("../#{source}"))
end

package = project.new(Xcodeproj::Project::Object::XCLocalSwiftPackageReference)
package.relative_path = '..'
project.root_object.package_references << package
product = project.new(Xcodeproj::Project::Object::XCSwiftPackageProductDependency)
product.package = package
product.product_name = 'KeyboardUI'
tests.package_product_dependencies << product
link = project.new(Xcodeproj::Project::Object::PBXBuildFile)
link.product_ref = product
tests.frameworks_build_phase.files << link

project.targets.each do |target|
  target.build_configurations.each do |config|
    config.build_settings.merge!('SWIFT_VERSION' => '5.0', 'GENERATE_INFOPLIST_FILE' => 'YES',
      'TARGETED_DEVICE_FAMILY' => '1', 'PRODUCT_BUNDLE_IDENTIFIER' => "com.clarify.fixture.#{target.name}")
  end
end
host.build_configurations.each do |config|
  config.build_settings.merge!('INFOPLIST_KEY_UIApplicationSceneManifest_Generation' => 'YES',
    'INFOPLIST_KEY_UILaunchScreen_Generation' => 'YES')
end
tests.build_configurations.each do |config|
  config.build_settings.merge!('TEST_HOST' => '$(BUILT_PRODUCTS_DIR)/KeyboardTestHost.app/KeyboardTestHost',
    'BUNDLE_LOADER' => '$(TEST_HOST)')
end
project.predictabilize_uuids
project.save
scheme = Xcodeproj::XCScheme.new
scheme.add_build_target(host)
scheme.add_test_target(tests)
scheme.set_launch_target(host)
scheme.save_as(project.path, 'KeyboardUI', true)
