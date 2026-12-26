import Foundation

extension OutputLanguage {
  var flag: String {
    switch self { case .auto: return "🌐"; case .pt: return "🇧🇷"; case .en: return "🇺🇸"; case .es: return "🇪🇸"; case .de: return "🇩🇪"; case .ru: return "🇷🇺" }
  }
  var title: String {
    switch self { case .auto: return L("Idioma original"); case .pt: return "Português"; case .en: return "English"; case .es: return "Español"; case .de: return "Deutsch"; case .ru: return "Русский" }
  }
  var menuTitle: String { flag + " " + title }
}
extension OutputStyle {
  var title: String {
    switch self {
    case .default: return L("Padrão")
    case .casual: return L("Casual")
    case .formal: return L("Formal")
    case .very_casual: return L("Muito casual")
    case .natural: return L("Manter meu tom")
    case .informal: return L("Informal")
    case .organized: return L("Organizado")
    }
  }
}

// The extension retains selected text only while its operation owns the same
// document and surrounding context. No document ID is sent to the computer.
struct TextSelectionOwner: Equatable {
  let document: UUID
  let text: String
  let before: String?
  let after: String?
}

private extension Substring {
  func dropLast(while matches: (Character) -> Bool) -> Substring {
    self[..<(lastIndex { !matches($0) }.map { index(after: $0) } ?? startIndex)]
  }
}

// Pure keyboard state. Typed text stays in the document proxy, never in storage.
struct KeyboardState {
  enum Page { case letters, numbers, symbols }
  enum Shift { case off, once, caps }
  var page: Page = .letters
  var shift: Shift = .once
  // A tap on Shift wins over the automatic casing until the text changes.
  private(set) var shiftIsManual = false
  var rows: [[String]] {
    switch page {
    case .letters:
      return [Array("qwertyuiop"), Array("asdfghjkl"), Array("zxcvbnm")].map {
        $0.map { shift == .off ? String($0) : String($0).uppercased() }
      }
    case .numbers:
      return [Array("1234567890"), Array("-/:;()$&@\""), Array(".,?!'")].map { $0.map(String.init) }
    case .symbols:
      return [Array("[]{}#%^*+="), Array("_\\|~<>€£¥•"), Array(".,?!'")].map { $0.map(String.init) }
    }
  }
  mutating func toggleShift(caps: Bool = false) {
    shiftIsManual = true
    shift = caps ? .caps : (shift == .off ? .once : .off)
  }
  // A slide or a chord from 123 gives the letters back as they were, although
  // the sign that it typed can change the automatic casing.
  mutating func keepShift(_ value: Shift) {
    guard shift != value else { return }
    shift = value; shiftIsManual = true
  }
  mutating func didChangeText() { if shift != .caps { shiftIsManual = false } }
  mutating func didInsert(_ text: String) {
    didChangeText()
    if shift == .once, text.contains(where: { $0.isLetter }) { shift = .off }
    // An apostrophe is part of a word, so the letters return after it too.
    if text == " " || text == "\n" || text == "'" { page = .letters }
  }
  // Short forms that the system keyboard does not read as the end of a sentence.
  // The titles of its Portuguese list are not here, because a name follows them.
  private static let shortForms: Set = ["etc.", "vs.", "jr.", "i.e.", "e.g.", "a.m.", "p.m.", "inc.", "u.s.", "pág.", "tel.", "seg."]
  // The rule of the iOS 27 system keyboard. A sentence starts at the beginning of
  // a line, or after a space that follows ".", "!" or "?". So "gmail.com" and
  // "2 pizzas" keep their small letters.
  static func startsSentence(after context: String) -> Bool {
    // Quotes or a bracket can open the new sentence.
    let opened = context[...].dropLast { "\"“‘'(¡¿".contains($0) }
    let text = opened.dropLast { $0.isWhitespace && !$0.isNewline }
    guard let last = text.last, !last.isNewline else { return true }
    guard text.endIndex < opened.endIndex else { return false }
    // Quotes can close the old one.
    let sentence = text.dropLast { "\"”’'".contains($0) }
    if sentence.last == "!" || sentence.last == "?" { return true }
    guard sentence.last == ".", let word = sentence.split(whereSeparator: \.isWhitespace).last else { return false }
    return !word.hasSuffix("..") && !shortForms.contains(word.lowercased())
  }
  // Dictated words that follow a word or a closed sentence need a space first.
  // An opening quote or bracket, a line start and a space already separate them.
  static func needsSpace(after context: String, before text: String) -> Bool {
    guard let last = context.last, let first = text.first, first.isLetter || first.isNumber else { return false }
    return !last.isWhitespace && !"([{“‘\"'¿¡/@#-–—".contains(last)
  }
  // The variants of the Brazilian Portuguese system keyboard. The key itself is
  // first. The others keep their order from left to right.
  static func accents(for key: String) -> [String] {
    let values: [String: String] = ["a": "aáãàâäåæª", "e": "eéêèęėēë", "i": "iīįïìîí",
      "o": "oºōøœöòõóô", "u": "uūûùüú", "c": "cç", "n": "nñ",
      "0": "0°", "-": "-–—•", "/": "/\\", "$": "$¢₽₩¥£€", "&": "&§", "\"": "\"«»„“”",
      ".": ".…", "?": "?¿", "!": "!¡", "'": "'`‘’", "%": "%‰", "=": "=≈≠"]
    if key.count == 1, "123456789".contains(key) { return [key, key + "º", key + "ª"] }
    guard let value = values[key.lowercased()] else { return [] }
    return value.map { key == key.uppercased() ? String($0).uppercased() : String($0) }
  }
}

// A tap starts one continuous clip. Release/movement do not issue commands.
// Pending actions stay separate from the app's acknowledged recording state.
struct RecordingRequest {
  private(set) var action: String?
  private(set) var operationID: String?
  private var requestedAt: TimeInterval = 0
  // Keep local publication intent for this keyboard's lifetime. A command can
  // expire or be acknowledged while its cancelled result remains in the store.
  private var cancelledOperations: Set<String> = []
  func isCancelled(_ id: String?) -> Bool { id.map { cancelledOperations.contains($0) } ?? false }
  mutating func submit(_ next: String, operationID id: String, now: TimeInterval) -> Bool {
    guard ["start", "retry", "finish", "cancel"].contains(next) else { return false }
    guard action == nil || (next == "cancel" && action != "cancel" && operationID == id) else { return false }
    action = next; operationID = id; requestedAt = now
    if next == "cancel" { cancelledOperations.insert(id) }
    return true
  }
  @discardableResult
  mutating func observe(_ state: DictationSnapshot, now: TimeInterval) -> Bool {
    guard let action else { return false }
    if !state.isLive { reset(); return false }
    let same = state.operationID == operationID
    let acknowledged = same && (["start", "retry"].contains(action) ? state.phase != .idle :
      action == "finish" ? ![.recording, .locked].contains(state.phase) :
      !state.phase.busy && state.heartbeat >= requestedAt)
    if acknowledged || (action != "retry" && state.phase == .error && state.heartbeat >= requestedAt) ||
      (action == "cancel" && !state.phase.busy && state.operationID == nil && state.heartbeat >= requestedAt) { reset(); return false }
    // Commands older than five seconds are rejected by the app. Do not permit
    // another start until that delivery window has closed.
    if now - requestedAt >= 6 { reset(); return true }
    return false
  }
  // Reset delivery state only; acknowledgement does not undo a Cancel tap.
  mutating func reset() { action = nil; operationID = nil; requestedAt = 0 }
}

// Cancel can arrive before start when atomic command files share a timestamp.
// A bounded, short-lived tombstone prevents that cancelled clip from starting.
struct RecordingCancellations {
  private var operations: [String: TimeInterval] = [:]
  mutating func cancel(_ id: String, now: TimeInterval) {
    prune(now: now)
    if operations.count >= 64, let oldest = operations.min(by: { $0.value < $1.value })?.key { operations.removeValue(forKey: oldest) }
    operations[id] = now
  }
  mutating func acceptsStart(_ id: String, now: TimeInterval) -> Bool {
    prune(now: now); return operations[id] == nil
  }
  private mutating func prune(now: TimeInterval) { operations = operations.filter { now - $0.value < 10 } }
}
