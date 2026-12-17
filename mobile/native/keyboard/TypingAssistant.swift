import UIKit
import NaturalLanguage

// Spelling data the assistant reads. The keyboard uses the system dictionaries.
protocol SpellingDictionary {
  var languages: [String] { get }
  func isWord(_ word: String, language: String) -> Bool
  func guesses(forWordRange range: NSRange, in text: String, language: String) -> [String]
}

// UITextChecker supplies the local dictionaries. This adapter never does I/O.
final class SystemSpelling: SpellingDictionary {
  private let checker = UITextChecker()
  let languages: [String] = {
    let available = UITextChecker.availableLanguages
    return [available.first { $0 == "pt_BR" } ?? available.first { $0.hasPrefix("pt") },
      available.first { $0 == "en_US" } ?? available.first { $0.hasPrefix("en") },
      available.first { $0 == "es_ES" } ?? available.first { $0.hasPrefix("es") }].compactMap { $0 }.sorted {
        $0.hasPrefix(ClarifyLocale.language) && !$1.hasPrefix(ClarifyLocale.language)
      }
  }()
  func isWord(_ word: String, language: String) -> Bool {
    let range = NSRange(word.startIndex..<word.endIndex, in: word)
    return checker.rangeOfMisspelledWord(in: word, range: range, startingAt: 0, wrap: false, language: language).location == NSNotFound
  }
  func guesses(forWordRange range: NSRange, in text: String, language: String) -> [String] {
    checker.guesses(forWordRange: range, in: text, language: language) ?? []
  }
}

final class TypingAssistant {
  struct Suggestion {
    var title: String
    var value: String
    var context: TypingContext
    var undo = false
    var prediction = false
    var original = false
  }
  var autocorrectionEnabled: Bool {
    didSet { if oldValue != autocorrectionEnabled { reset() } }
  }
  init(autocorrectionEnabled: Bool = true, spelling: SpellingDictionary = SystemSpelling(),
       ranker: CorrectionRanker? = nil,
       now: @escaping () -> TimeInterval = { ProcessInfo.processInfo.systemUptime }) {
    self.autocorrectionEnabled = autocorrectionEnabled; self.spelling = spelling; self.ranker = ranker; self.now = now
  }
  // Nil uses the system dictionaries. The keyboard sets frequency lists once they load.
  var ranker: CorrectionRanker?
  func useLexicons(_ lexicons: [FrequencyLexicon], settings: LexiconRankerSettings = .init()) {
    guard let primary = lexicons.first else { ranker = nil; return }
    // The primary list's system dictionary keeps an unlisted word that it accepts.
    let spelling = self.spelling
    let validate = languages.first { $0.hasPrefix(primary.language.prefix(2)) }
      .map { code in { (word: String) in spelling.isWord(word, language: code) } }
    ranker = LexiconRanker(lexicons: lexicons, settings: settings, validate: validate)
  }
  private let now: () -> TimeInterval
  private var pendingSpace: (context: TypingContext, time: TimeInterval)?
  private struct CursorSnapshot {
    var context: TypingContext
    var offset = 0
    var lastMovement = 0
  }
  private var cursorSnapshots: [CursorSnapshot] = []
  private var inputGeneration: UInt = 0
  private let spelling: SpellingDictionary
  private var correction = TypingCorrection()
  private var protectedWords = Set<String>()
  private var vocabularyWords = Set<String>()
  private var languages: [String] { spelling.languages }

  func protect(_ lexicon: UILexicon) {
    protectedWords = Set(lexicon.entries.flatMap { [$0.documentText.lowercased(), $0.userInput.lowercased()] })
  }
  func protectVocabulary(_ words: [String]) {
    vocabularyWords = Set(words.flatMap { $0.lowercased().split(whereSeparator: { $0.isWhitespace }).map(String.init) })
  }
  func reset() { invalidateSpace(); correction.reset(); learningRun = nil }
  private var learned: [String: Int] = [:]
  private var favorites: [String: [String]] = [:]
  private var saveLearning: (([String: Int]) -> Void)?
  private var learningRun: (document: UUID, previous: String?, fragment: String)?
  func configureLearning(counts: [String: Int] = [:], save: (([String: Int]) -> Void)? = nil) {
    saveLearning = save
    learned = save == nil ? [:] : counts
    learningRun = nil
    favorites = [:]
    for (key, count) in learned where count >= 2 { updateFavorite(key) }
  }
  private func updateFavorite(_ key: String) {
    let parts = key.split(separator: " ").map(String.init)
    guard let word = parts.last, word.allSatisfy(\.isLetter), parts.count <= 2 else { return }
    let prefix = parts.count == 2 ? parts[0] : ""
    let start = prefix.isEmpty ? "" : prefix + " "
    var words = favorites[prefix] ?? []
    words.removeAll { $0 == word }
    if let count = learned[key], count >= 2 {
      let index = words.firstIndex {
        let other = learned[start + $0] ?? 0
        return count == other ? word < $0 : count > other
      }
      words.insert(word, at: index ?? words.count)
    }
    favorites[prefix] = words.isEmpty ? nil : words
  }
  private func personal(after before: String) -> [String] {
    guard !favorites.isEmpty, let previous = LexiconRanker.recentWords(before).last else { return [] }
    return favorites[previous] ?? []
  }

  // Count only consecutive keystrokes that formed a known word. Never import
  // a phrase from the host, a paste, a selection or a field with a content type.
  private func learn(_ text: String, before: TypingContext?, proxy: UITextDocumentProxy) {
    guard let saveLearning, let before, !before.hasSelection, before.after.isEmpty,
          enabled(proxy), proxy.textContentType == nil, let model = ranker as? LexiconRanker,
          text.count == 1, let character = text.first else { learningRun = nil; return }
    var run = learningRun
    if let current = run {
      let suffix = (current.previous.map { $0 + " " } ?? "") + current.fragment
      if current.document != before.document || !before.before.hasSuffix(suffix) { run = nil }
    }
    let fragment = run?.fragment ?? ""
    let previous = run?.previous
    learningRun = nil
    guard before.before.dropLast(fragment.count).last?.isWhitespace ?? true else { return }
    if character.isLetter, fragment.count < 32 {
      learningRun = (before.document, previous, fragment + text)
      return
    }
    let word = fragment.lowercased()
    guard text == " ", fragment.count > 1, fragment.dropFirst().allSatisfy(\.isLowercase),
          !protectedWords.contains(word), !vocabularyWords.contains(word),
          model.lexicons.contains(where: { $0.priors[word] != nil }),
          let after = context(proxy), after.document == before.document,
          after.before.hasSuffix(fragment + " ") else { return }
    for key in [word, previous.map { $0.lowercased() + " " + word }].compactMap({ $0 }) {
      if learned[key] == nil, learned.count >= 384, let least = learned.min(by: { $0.value < $1.value }) {
        learned.removeValue(forKey: least.key)
        updateFavorite(least.key)
      }
      learned[key] = min(255, (learned[key] ?? 0) + 1)
      updateFavorite(key)
    }
    saveLearning(learned)
    learningRun = (before.document, fragment, "")
  }
  private func invalidateSpace() { inputGeneration &+= 1; pendingSpace = nil; cursorSnapshots = [] }
  func prepareCursor(in proxy: UITextDocumentProxy) {
    endCursor()
    let generation = inputGeneration
    let captured = proxy.isSecureTextEntry != true ? context(proxy) : nil
    if generation == inputGeneration, let captured, !captured.hasSelection {
      cursorSnapshots = [CursorSnapshot(context: captured)]
    }
  }
  func endCursor() { inputGeneration &+= 1; cursorSnapshots = [] }
  private func cursorMatches(_ actual: TypingContext, _ snapshot: CursorSnapshot) -> Bool {
    let expected = snapshot.context
    guard actual.document == expected.document, !actual.hasSelection else { return false }
    // Preparation is exact. Only an owned move permits a bounded window refresh.
    let before = actual.before == expected.before || (!actual.before.isEmpty && !expected.before.isEmpty &&
      ((snapshot.offset < 0 && actual.before.hasSuffix(expected.before)) ||
       (snapshot.offset > 0 && expected.before.hasSuffix(actual.before))))
    let after = actual.after == expected.after || (!actual.after.isEmpty && !expected.after.isEmpty &&
      ((snapshot.offset > 0 && actual.after.hasPrefix(expected.after)) ||
       (snapshot.offset < 0 && expected.after.hasPrefix(actual.after))))
    // UIKit can replace its optimistic following context between drag events.
    // Require the exact preceding anchor, including the character we moved over.
    // A newly exposed tail can be indistinguishable from an external tail edit.
    let refreshedAfter = !actual.before.isEmpty && actual.before == expected.before &&
      actual.after.utf16.count <= 64 &&
      ((snapshot.lastMovement > 0 && actual.after.hasPrefix(expected.after)) ||
       (snapshot.lastMovement < 0 && !actual.after.isEmpty && expected.after.hasPrefix(actual.after)))
    return before && (after || refreshedAfter)
  }
  func moveCursor(_ offset: Int, in proxy: UITextDocumentProxy) -> Bool {
    let preparedGeneration = inputGeneration
    guard offset != 0, (-32...32).contains(offset), proxy.isSecureTextEntry != true,
          var target = cursorSnapshots.last, let observed = context(proxy),
          let confirmed = cursorSnapshots.firstIndex(where: { cursorMatches(observed, $0) }),
          inputGeneration == preparedGeneration else {
      endCursor(); return false
    }
    var snapshots = Array(cursorSnapshots[confirmed...])
    if snapshots.count == 1 {
      target = CursorSnapshot(context: observed, lastMovement: target.lastMovement); snapshots = [target]
    }
    let moved = offset < 0 ? String(target.context.before.suffix(-offset)) : String(target.context.after.prefix(offset))
    if moved.isEmpty { return true }
    let adjustment = (offset < 0 ? -1 : 1) * moved.utf16.count
    target.offset += adjustment
    target.lastMovement = adjustment
    if offset < 0 {
      target.context.before = String(target.context.before.dropLast(moved.count)); target.context.after = moved + target.context.after
    } else {
      target.context.before += moved; target.context.after = String(target.context.after.dropFirst(moved.count))
    }
    // A repeated position does not confirm a round trip while context is delayed.
    // Keep the earliest matching position and every unconfirmed movement after it.
    // Retain only this bounded session's positions and anchored window refreshes.
    guard snapshots.count < 64 else { endCursor(); return false }
    snapshots.append(target)
    invalidateSpace(); correction.reset(); learningRun = nil
    let generation = inputGeneration
    // The proxy offset uses UTF-16 units; the drag steps over whole characters.
    proxy.adjustTextPosition(byCharacterOffset: adjustment)
    guard let current = context(proxy), proxy.isSecureTextEntry != true,
          let confirmed = snapshots.firstIndex(where: { cursorMatches(current, $0) }),
          inputGeneration == generation else { return false }
    cursorSnapshots = Array(snapshots[confirmed...])
    if cursorSnapshots.count == 1 {
      cursorSnapshots = [CursorSnapshot(context: current, lastMovement: target.lastMovement)]
    }
    return true
  }
  private func matches(_ actual: TypingContext?, _ expected: TypingContext) -> Bool {
    guard let actual, actual.document == expected.document, actual.after == expected.after,
          !actual.hasSelection, !actual.before.isEmpty, !expected.before.isEmpty else { return false }
    // A proxy can expose a different bounded suffix after inserting or deleting.
    return actual.before.hasSuffix(expected.before) || expected.before.hasSuffix(actual.before)
  }
  private func context(_ proxy: UITextDocumentProxy) -> TypingContext? {
    guard let before = proxy.documentContextBeforeInput else { return nil }
    return TypingContext(document: proxy.documentIdentifier, before: before,
      after: proxy.documentContextAfterInput ?? "", hasSelection: proxy.selectedText?.isEmpty == false)
  }
  private func enabled(_ proxy: UITextDocumentProxy) -> Bool {
    guard autocorrectionEnabled, proxy.autocorrectionType != .no, proxy.spellCheckingType != .no,
          proxy.isSecureTextEntry != true else { return false }
    return [.default, .alphabet, .twitter].contains(proxy.keyboardType ?? .default)
  }
  private func choice(_ word: String, context: TypingContext) -> CorrectionChoice {
    guard !protectedWords.contains(word.lowercased()), !vocabularyWords.contains(word.lowercased()) else {
      return CorrectionChoice(candidates: [], automatic: false)
    }
    if var ranked = ranker?.choose(word, before: String(context.before.dropLast(word.count).suffix(200))) {
      ranked.candidates = Array(ranked.candidates.filter { $0 != word }.prefix(2))
      return ranked
    }
    return CorrectionChoice(candidates: guesses(word, context: context), automatic: true)
  }
  private func guesses(_ word: String, context: TypingContext) -> [String] {
    guard !languages.isEmpty else { return [] }
    // Do not correct a valid word in any supported language.
    if languages.contains(where: { spelling.isWord(word, language: $0) }) { return [] }
    var results: [String] = []
    let preceding = String(context.before.dropLast(word.count).suffix(200))
    let language = preceding.count >= 8 ? NLLanguageRecognizer.dominantLanguage(for: preceding)?.rawValue : nil
    let ordered = language.map { preferred in languages.sorted { $0.hasPrefix(preferred) && !$1.hasPrefix(preferred) } } ?? languages
    let fullText = preceding + word
    let fullRange = NSRange(location: (preceding as NSString).length, length: (word as NSString).length)
    for language in ordered {
      for guess in spelling.guesses(forWordRange: fullRange, in: fullText, language: language).prefix(8) {
        let value = word.first?.isUppercase == true ? guess.prefix(1).uppercased() + guess.dropFirst() : guess
        if value != word, value.allSatisfy({ $0.isLetter }), !results.contains(value) { results.append(value) }
      }
    }
    return Array(TypingCorrection.rankedCandidates(for: word, guesses: results).prefix(2))
  }
  func suggestions(_ proxy: UITextDocumentProxy) -> [Suggestion] {
    guard enabled(proxy), let context = context(proxy) else { return [] }
    // UIKit exposes an optional getter returning an optional value. Both
    // a missing getter and a getter returning nil describe ordinary text.
    let contentType = proxy.textContentType ?? nil
    let plainText = contentType?.rawValue.isEmpty ?? true
    let model = plainText ? ranker as? LexiconRanker : nil
    var items: [Suggestion] = []
    if let original = correction.original(in: context) {
      items.append(Suggestion(title: original, value: original, context: context, undo: true))
    }
    if !items.isEmpty || context.before.last == " " {
      guard !context.hasSelection, context.after.first.map({ $0.isWhitespace || $0.isPunctuation }) ?? true,
            let model else { return items }
      let prefix = String(context.before.suffix(200))
      for word in model.predictions(before: prefix, learned: personal(after: prefix)) where items.count < 3 {
        items.append(Suggestion(title: word, value: word, context: context, prediction: true))
      }
      return items
    }
    guard let word = TypingCorrection.word(in: context, allowSingleLetter: true) else { return [] }
    let typed = word.lowercased()
    var original = Suggestion(title: "“\(word)”", value: word, context: context, original: true)
    let fallback = plainText ? [original] : []
    let single = word.count == 1
    guard !protectedWords.contains(typed), !vocabularyWords.contains(typed) else { return fallback }
    let plan = single ? CorrectionChoice(candidates: [], automatic: false) : choice(word, context: context)
    var values = plan.candidates
    if let model {
      let prefix = String(context.before.dropLast(word.count).suffix(200))
      let preferred = personal(after: prefix) + (favorites[""] ?? [])
      let completions = model.completions(word, before: prefix, learned: preferred)
      // A prefix can have a high-scoring correction in another language.
      // Keep that option visible without displacing a literal completion.
      if !completions.isEmpty {
        let correction = plan.automatic ? Array(values.prefix(1)) : []
        let literal = completions[0].hasPrefix(word)
        let accent = correction.first.map { FrequencyLexicon.plain($0) == word } ?? false
        let first = literal && !accent ? [completions[0]] : []
        values = []
        for value in first + correction + completions + plan.candidates where !values.contains(value) {
          values.append(value)
          if values.count == 2 { break }
        }
      }
    }
    guard !values.isEmpty else { return fallback }
    var options = values.map { Suggestion(title: $0, value: $0, context: context) }
    let recognized = model?.lexicons.contains { $0.priors[typed] != nil } == true
    let centerOriginal = single || (recognized && !plan.automatic)
    if centerOriginal { original.title = word }
    options.insert(original, at: centerOriginal ? 1 : 0)
    return options
  }
  func insert(_ text: String, into proxy: UITextDocumentProxy) {
    let previousSpace = pendingSpace; invalidateSpace()
    let generation = inputGeneration, time = now(), before = context(proxy)
    defer {
      if saveLearning != nil {
        if generation == inputGeneration { learn(text, before: before, proxy: proxy) }
        else { learningRun = nil }
      }
    }
    let permitsShortcut = proxy.isSecureTextEntry != true &&
      [.default, .alphabet, .twitter].contains(proxy.keyboardType ?? .default)
    // Only consume a space we inserted in this exact field and cursor position.
    if permitsShortcut, let before, !before.hasSelection, let previousSpace, previousSpace.context == before,
       (text == " " && (0...0.3).contains(time - previousSpace.time)) ||
       (enabled(proxy) && [".", ",", "!", "?", ":", ";"].contains(text)) {
      if text == " " { correction.reset() }
      else { correction.replaceSpace(in: before, with: text) }
      var expected = before; expected.before.removeLast()
      proxy.deleteBackward()
      guard inputGeneration == generation, matches(context(proxy), expected) else { return }
      proxy.insertText(text == " " ? ". " : text); return
    }
    var expected = before
    expected?.before += text
    if enabled(proxy), [" ", "\n", ".", ",", "!", "?", ";", ":"].contains(text),
       let context = context(proxy), let word = TypingCorrection.word(in: context),
       case let planned = choice(word, context: context), planned.automatic, let guess = planned.candidates.first,
       let edit = correction.replacement(in: context, candidate: guess, separator: text,
                                         automatic: true, contextualAccent: planned.contextualAccent,
                                         missedTap: planned.missedTap) {
      expected?.before = String(context.before.dropLast(edit.deleteCount)) + edit.text
      apply(edit, to: proxy)
    } else { proxy.insertText(text) }
    if text == " ", permitsShortcut, generation == inputGeneration,
       let before, !before.hasSelection, let expected, let after = context(proxy),
       matches(after, expected), after.before.last == " ",
       let character = after.before.dropLast().last, character.isLetter || character.isNumber {
      pendingSpace = (after, time)
    }
  }
  func delete(in proxy: UITextDocumentProxy) {
    invalidateSpace()
    learningRun = nil
    // Backspace removes one character. Only the explicit undo action restores spelling.
    proxy.deleteBackward()
  }
  func choose(_ suggestion: Suggestion, in proxy: UITextDocumentProxy) {
    invalidateSpace()
    guard enabled(proxy), context(proxy) == suggestion.context else { return }
    let generation = inputGeneration
    let edit: TypingEdit?
    learningRun = nil
    if suggestion.prediction {
      guard suggestion.context.before.last == " ", !suggestion.context.hasSelection else { return }
      correction.reset()
      edit = TypingEdit(deleteCount: 0, text: suggestion.value + " ")
    } else if suggestion.undo {
      edit = correction.revert(in: suggestion.context, keepSeparator: true)
    } else if suggestion.original {
      edit = correction.keepOriginal(in: suggestion.context)
    } else {
      edit = correction.replacement(in: suggestion.context, candidate: suggestion.value, separator: " ", automatic: false)
    }
    guard let edit else { return }
    apply(edit, to: proxy)
    var expected = suggestion.context
    expected.before = String(expected.before.dropLast(edit.deleteCount)) + edit.text
    if edit.text.last == " ", generation == inputGeneration,
       let after = context(proxy), matches(after, expected) {
      pendingSpace = (after, now())
    }
  }
  private func apply(_ edit: TypingEdit, to proxy: UITextDocumentProxy) {
    for _ in 0..<edit.deleteCount { proxy.deleteBackward() }
    proxy.insertText(edit.text)
  }
}

extension TypingAssistant {
  static func slots(_ suggestions: [Suggestion]) -> [Suggestion?] {
    return (0..<3).map { $0 < suggestions.count ? suggestions[$0] : nil }
  }
}

// While the user types, the top row shows only the corrections. The output
// pill and the microphone return after a pause, but the row never removes
// options for an open word. An undo chip alone holds the row only briefly.
struct TypingBarMode {
  static let idle: TimeInterval = 1.5
  static let undoHold: TimeInterval = 3
  private(set) var active = false
  private var lastKey: TimeInterval = 0
  mutating func key(_ text: String, at time: TimeInterval) {
    if text == " " || text.contains(where: \.isLetter) { active = true }
    lastKey = time
  }
  mutating func touch(at time: TimeInterval) { lastKey = time }
  mutating func end() { active = false }
  mutating func refresh(at time: TimeInterval, options: Bool, undo: Bool, emptyField: Bool, selection: Bool) {
    guard active else { return }
    let idle = time - lastKey
    let holds = options || (undo && idle < Self.undoHold)
    if emptyField || selection || (!holds && idle >= Self.idle) { active = false }
  }
}
