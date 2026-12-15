import UIKit

// Drives the shipped TypingAssistant inside an iOS Simulator process.
//   Harness items <items.jsonl> <predictions.jsonl> [ranker options]
//   Harness typing <messages.txt> <timings.json> [ranker options]
// Ranker options: --ranker lexicon --list pt_BR=<file> --list en=<file>
//   [--settings key=value,...]. Lists are in priority order, as
// FrequencyLists.languages gives them, and load through useLexicons.
// `items` types each word into a fresh field and then its separator.
// `typing` types whole messages key by key, as the keyboard calls the
// assistant: insert, then suggestions for the bar.

private final class BenchmarkField: NSObject, UITextDocumentProxy {
  var documentIdentifier = UUID()
  var before = ""
  var documentContextBeforeInput: String? { before }
  var documentContextAfterInput: String? { "" }
  var documentInputMode: UITextInputMode? { nil }
  var selectedText: String?
  var hasText: Bool { !before.isEmpty }
  var autocorrectionType: UITextAutocorrectionType = .yes
  var spellCheckingType: UITextSpellCheckingType = .yes
  var keyboardType: UIKeyboardType = .default
  var keyboardAppearance: UIKeyboardAppearance = .default
  var returnKeyType: UIReturnKeyType = .default
  var enablesReturnKeyAutomatically = false
  var isSecureTextEntry = false
  var autocapitalizationType: UITextAutocapitalizationType = .sentences
  func insertText(_ text: String) { before += text }
  func deleteBackward() { if !before.isEmpty { before.removeLast() } }
  func adjustTextPosition(byCharacterOffset offset: Int) {}
  func setMarkedText(_ markedText: String, selectedRange: NSRange) {}
  func unmarkText() {}
}

private struct Item: Decodable {
  var id: String
  var context: String
  var typed: String
  var separator: String
}

private struct Prediction: Encodable {
  var id: String
  var output: String?
  var raw: String
  var suggestions: [String]
  var typedIsWord: Bool
  var validIn: [String]
  var milliseconds: Double
}

private func fail(_ message: String) -> Never {
  FileHandle.standardError.write(Data("\(message)\n".utf8)); exit(1)
}

private func milliseconds(since start: UInt64) -> Double {
  Double(DispatchTime.now().uptimeNanoseconds - start) / 1_000_000
}

// The memory the system counts against an extension, in MiB.
private func footprint() -> Double {
  var info = task_vm_info_data_t()
  var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
  let result = withUnsafeMutablePointer(to: &info) {
    $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count) }
  }
  return result == KERN_SUCCESS ? Double(info.phys_footprint) / 1_048_576 : -1
}

private func percentiles(_ values: [Double]) -> [String: Double] {
  guard !values.isEmpty else { return ["count": 0] }
  let sorted = values.sorted()
  let at = { (p: Double) in sorted[min(sorted.count - 1, Int(Double(sorted.count) * p))] }
  return ["count": Double(sorted.count), "median": at(0.5), "p95": at(0.95), "p99": at(0.99), "max": sorted.last!,
    "mean": sorted.reduce(0, +) / Double(sorted.count)]
}

// Parse arguments. -AppleLanguages and its value belong to NSArgumentDomain.
var positional: [String] = [], options: [String: [String]] = [:]
var argumentIndex = 1
let rawArguments = CommandLine.arguments
while argumentIndex < rawArguments.count {
  let argument = rawArguments[argumentIndex]
  if argument == "-AppleLanguages" { argumentIndex += 2; continue }
  if argument.hasPrefix("--"), argumentIndex + 1 < rawArguments.count {
    options[String(argument.dropFirst(2)), default: []].append(rawArguments[argumentIndex + 1]); argumentIndex += 2; continue
  }
  positional.append(argument); argumentIndex += 1
}
guard positional.count == 3, ["items", "typing"].contains(positional[0]) else {
  fail("Usage: Harness items|typing <input> <output> [--ranker lexicon --list pt_BR=<file> ...]")
}

let baseFootprint = footprint()
let spelling = SystemSpelling()
var lexicons: [FrequencyLexicon] = []
var settings = LexiconRankerSettings()
var loadMilliseconds = 0.0
if options["ranker"]?.first == "lexicon" {
  let start = DispatchTime.now().uptimeNanoseconds
  do {
    lexicons = try (options["list"] ?? []).map { entry -> FrequencyLexicon in
      let parts = entry.split(separator: "=", maxSplits: 1).map(String.init)
      guard parts.count == 2 else { fail("Invalid --list \(entry)") }
      return FrequencyLexicon(language: parts[0], text: try String(contentsOfFile: parts[1], encoding: .utf8))
    }
    guard !lexicons.isEmpty else { fail("The lexicon ranker needs at least one --list.") }
    for pair in (options["settings"]?.first ?? "").split(separator: ",") {
      let parts = pair.split(separator: "=").map(String.init)
      guard parts.count == 2, let value = Float(parts[1]) else { fail("Invalid setting \(pair)") }
      switch parts[0] {
      case "accentDrop": settings.accentDrop = value
      case "margin": settings.margin = value
      case "shortMargin": settings.shortMargin = value
      case "unknownFloor": settings.unknownFloor = value
      case "validFloor": settings.validFloor = value
      case "secondaryLanguage": settings.secondaryLanguage = value
      case "offerRange": settings.offerRange = value
      default: fail("Unknown setting \(parts[0])")
      }
    }
  } catch { fail("Cannot load a frequency list: \(error)") }
  loadMilliseconds = milliseconds(since: start)
}
let loadedFootprint = footprint()
func makeAssistant() -> TypingAssistant {
  let assistant = TypingAssistant(spelling: spelling)
  if !lexicons.isEmpty { assistant.useLexicons(lexicons, settings: settings) }
  return assistant
}

var meta: [String: Any] = ["languages": spelling.languages, "preferredLanguages": Locale.preferredLanguages,
  "clarifyLanguage": ClarifyLocale.language, "system": UIDevice.current.systemVersion,
  "ranker": lexicons.isEmpty ? "system" : "lexicon", "lists": lexicons.map(\.language),
  "loadMilliseconds": loadMilliseconds, "footprintBaseMiB": baseFootprint, "footprintLoadedMiB": loadedFootprint]

if positional[0] == "items" {
  guard let input = try? String(contentsOfFile: positional[1], encoding: .utf8) else { fail("Cannot read \(positional[1])") }
  let decoder = JSONDecoder(), encoder = JSONEncoder()
  encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
  var lines: [String] = []
  for line in input.split(separator: "\n") where !line.isEmpty {
    guard let item = try? decoder.decode(Item.self, from: Data(line.utf8)) else { fail("Invalid item: \(line)") }
    let field = BenchmarkField()
    field.before = item.context + item.typed
    // A fresh assistant has no undo, rejected word or double-space state.
    let assistant = makeAssistant()
    let start = DispatchTime.now().uptimeNanoseconds
    let suggestions = assistant.suggestions(field).filter { !$0.undo }.dropFirst().map(\.value)
    assistant.insert(item.separator, into: field)
    let elapsed = milliseconds(since: start)
    var output: String?
    if field.before.hasPrefix(item.context), field.before.hasSuffix(item.separator) {
      output = String(field.before.dropFirst(item.context.count).dropLast(item.separator.count))
    }
    let validIn = spelling.languages.filter { spelling.isWord(item.typed, language: $0) }
    let prediction = Prediction(id: item.id, output: output, raw: field.before, suggestions: Array(suggestions),
      typedIsWord: !validIn.isEmpty, validIn: validIn, milliseconds: elapsed)
    lines.append(String(decoding: try encoder.encode(prediction), as: UTF8.self))
  }
  do {
    try (lines.joined(separator: "\n") + "\n").write(toFile: positional[2], atomically: true, encoding: .utf8)
  } catch { fail("Cannot write \(positional[2]): \(error)") }
  meta["items"] = lines.count
} else {
  guard let input = try? String(contentsOfFile: positional[1], encoding: .utf8) else { fail("Cannot read \(positional[1])") }
  var insert: [String: [Double]] = [:], suggest: [String: [Double]] = [:], keystroke: [Double] = []
  var first: [Double] = []
  let assistant = makeAssistant()
  for message in input.split(separator: "\n") where !message.isEmpty {
    let field = BenchmarkField()
    assistant.reset()
    for character in message {
      let kind = character.isLetter ? "letter" : character == " " ? "space" : "punctuation"
      let start = DispatchTime.now().uptimeNanoseconds
      assistant.insert(String(character), into: field)
      let inserted = milliseconds(since: start)
      let middle = DispatchTime.now().uptimeNanoseconds
      _ = assistant.suggestions(field)
      let suggested = milliseconds(since: middle)
      insert[kind, default: []].append(inserted); suggest[kind, default: []].append(suggested)
      keystroke.append(inserted + suggested)
      if first.count < 5 { first.append(inserted + suggested) }
    }
  }
  let budget = { (limit: Double) in Double(keystroke.filter { $0 > limit }.count) / Double(max(keystroke.count, 1)) }
  let timings: [String: Any] = [
    "keystroke": percentiles(keystroke), "firstKeystrokes": first,
    "insert": insert.mapValues(percentiles), "suggestions": suggest.mapValues(percentiles),
    // Share of keystrokes over one frame at 120 Hz and at 60 Hz.
    "over8ms": budget(8.33), "over16ms": budget(16.67),
  ]
  do {
    let data = try JSONSerialization.data(withJSONObject: timings, options: [.sortedKeys, .prettyPrinted])
    try data.write(to: URL(fileURLWithPath: positional[2]), options: .atomic)
  } catch { fail("Cannot write \(positional[2]): \(error)") }
  meta["footprintAfterMiB"] = footprint()
}
print(String(decoding: try JSONSerialization.data(withJSONObject: meta, options: [.sortedKeys]), as: UTF8.self))
