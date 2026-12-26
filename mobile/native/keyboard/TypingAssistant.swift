import UIKit
import NaturalLanguage

extension UITextDocumentProxy {
  // UIKit reports no identifier while a field closes, although the protocol
  // promises one. A direct read bridges that nil to a UUID and stops the process.
  var openDocument: UUID? {
    (self as? NSObject)?.value(forKey: #keyPath(UITextDocumentProxy.documentIdentifier)) as? UUID
  }
  // iOS reports nil at the start of a text, and also when it cannot read the text.
  // Only an empty field or something after the cursor proves that it is the start.
  var textBeforeCursor: String? {
    if let before = documentContextBeforeInput { return before }
    return !hasText || documentContextAfterInput != nil || selectedText != nil ? "" : nil
  }
}

// Spelling data the assistant reads. The keyboard uses the system dictionaries.
protocol SpellingDictionary {
  var languages: [String] { get }
  // Loads the next dictionary. The result is false after the last one.
  func prepare() -> Bool
  func isWord(_ word: String, language: String) -> Bool
  func guesses(forWordRange range: NSRange, in text: String, language: String) -> [String]
}
extension SpellingDictionary { func prepare() -> Bool { false } }

// UITextChecker supplies the local dictionaries. This adapter never does I/O.
final class SystemSpelling: SpellingDictionary {
  // The first wrong word loads a whole dictionary, which takes a few frames. The keyboard calls
  // prepare() when it is on the screen, so neither its opening nor the first word waits.
  private lazy var checker = UITextChecker()
  private var prepared = 0
  private static let wrong = "xkzpto"
  // A dictionary that the phone does not have accepts every word.
  private lazy var hasBritish = !accepts(Self.wrong, language: "en_GB")
  private(set) lazy var languages: [String] = {
    let available = UITextChecker.availableLanguages
    return [available.first { $0 == "pt_BR" } ?? available.first { $0.hasPrefix("pt") },
      available.first { $0 == "en_US" } ?? available.first { $0.hasPrefix("en") },
      available.first { $0 == "es_ES" } ?? available.first { $0.hasPrefix("es") }].compactMap { $0 }.sorted {
        $0.hasPrefix(ClarifyLocale.language) && !$1.hasPrefix(ClarifyLocale.language)
      }
  }()
  func prepare() -> Bool {
    let all = languages + ["en_GB"]
    if prepared < all.count { _ = accepts(Self.wrong, language: all[prepared]); prepared += 1 }
    return prepared < all.count
  }
  func isWord(_ word: String, language: String) -> Bool {
    (language != "en_GB" || hasBritish) && accepts(word, language: language)
  }
  private func accepts(_ word: String, language: String) -> Bool {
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
    // Space inserts this word instead of the typed one.
    var automatic = false
    var shortcut = false
    var joins: String?
  }
  var autocorrectionEnabled: Bool {
    didSet { revision &+= 1; if oldValue != autocorrectionEnabled { reset() } }
  }
  init(autocorrectionEnabled: Bool = true, spelling: SpellingDictionary = SystemSpelling(),
       ranker: CorrectionRanker? = nil,
       now: @escaping () -> TimeInterval = { ProcessInfo.processInfo.systemUptime }) {
    self.autocorrectionEnabled = autocorrectionEnabled; self.spelling = spelling; self.ranker = ranker; self.now = now
  }
  // Nil uses the system dictionaries. The keyboard sets frequency lists once they load.
  var ranker: CorrectionRanker? { didSet { revision &+= 1 } }
  // Until then a word stays as typed. The system guesses are slow and often worse.
  var awaitsLexicons = false { didSet { revision &+= 1 } }
  func prepare() -> Bool { revision &+= 1; return spelling.prepare() }
  // The host and the keyboard ask for the row two or three times after one key. The row is the same while the
  // field and its traits are the same and no call has changed what the assistant knows. Every such call
  // changes `revision`. The system dictionaries can change without a call, so the row is also kept only briefly.
  private struct RowKey: Equatable {
    var revision: UInt, context: TypingContext, traits: [Int], contentType: String?
  }
  private var revision: UInt = 0
  private var row: (key: RowKey, time: TimeInterval, items: [Suggestion])?
  func useLexicons(_ lexicons: [FrequencyLexicon], settings: LexiconRankerSettings = .init()) {
    awaitsLexicons = false
    revision &+= 1
    guard !lexicons.isEmpty else { ranker = nil; return }
    let spelling = self.spelling
    var model = LexiconRanker(lexicons: lexicons, settings: settings) { word, language in
      spelling.isWord(word, language: spelling.languages.first { $0.hasPrefix(language) } ?? language)
    }
    model.start(in: language)
    ranker = model
  }
  // The language of the last text. The next text starts in it, because the first words of a text
  // often do not show its language. Only the name of the language is kept.
  var language: String? { didSet { revision &+= 1 } }
  var onLanguageChange: ((String) -> Void)?
  private func rememberLanguage(of text: String) {
    guard var model = ranker as? LexiconRanker, let found = model.language(of: String(text.suffix(200))), found != language else { return }
    language = found; model.start(in: found); ranker = model
    onLanguageChange?(found)
  }
  private let now: () -> TimeInterval
  // The last space, if this keyboard inserted it. Only the space after a word that the
  // user chose in the row is automatic.
  private var pendingSpace: (context: TypingContext, time: TimeInterval, automatic: Bool)?
  private var inputGeneration: UInt = 0
  private let spelling: SpellingDictionary
  private var correction = TypingCorrection()
  // Names in the contacts, by their small letters, and the text shortcuts of the user.
  private var names: [String: String] = [:]
  private var sortedNames: [String] = []
  private var ordinaryNames: [String: Bool] = [:]
  private var shortcuts: [String: String] = [:]
  private var vocabularyWords = Set<String>()
  private var languages: [String] { spelling.languages }

  // iOS gives these entries to every keyboard. They stay in memory only.
  func useSystemEntries(_ entries: [(input: String, text: String)]) {
    revision &+= 1
    names = [:]; ordinaryNames = [:]; shortcuts = [:]
    for (input, text) in entries {
      let key = input.lowercased()
      if key != text.lowercased() { shortcuts[key] = text }
      else if key.count > 1, key.allSatisfy(\.isLetter) { names[key] = text }
    }
    sortedNames = names.keys.sorted()
  }
  private func isListed(_ word: String, above prior: Float = -1) -> Bool {
    (ranker as? LexiconRanker)?.lexicons.contains { ($0.priors[word] ?? -1) > prior } == true
  }
  // Contacts also hold job titles and streets. An ordinary word keeps its small letters.
  private func contactName(_ typed: String) -> String? {
    guard let name = names[typed], typed.count > 3 || !isListed(typed), !isListed(typed, above: 4) else { return nil }
    let ordinary = ordinaryNames[typed] ?? hasPlural(typed)
    ordinaryNames[typed] = ordinary
    return ordinary ? nil : name
  }
  // iOS adds the contacts to its dictionaries, so these accept "zakroff". But they
  // accept another form of the word, such as "bells", only for an ordinary word.
  private func hasPlural(_ word: String) -> Bool {
    let endings = [("", "s"), ("", "es"), ("s", ""), ("ão", "ões"), ("ões", "ão"), ("m", "ns"), ("ns", "m"),
                   ("l", "is"), ("is", "l"), ("y", "ies"), ("ies", "y")]
    return endings.contains { end, other in
      word.hasSuffix(end) && languages.contains { spelling.isWord(word.dropLast(end.count) + other, language: $0) }
    }
  }
  private func shortcut(in context: TypingContext) -> (token: String, text: String)? {
    guard !shortcuts.isEmpty, let token = TypingCorrection.token(in: context),
          let text = shortcuts[token.lowercased()], text != token else { return nil }
    return (token, token.first?.isUppercase == true ? text.prefix(1).uppercased() + text.dropFirst() : text)
  }
  func protectVocabulary(_ words: [String]) {
    revision &+= 1
    vocabularyWords = Set(words.flatMap { $0.lowercased().split(whereSeparator: { $0.isWhitespace }).map(String.init) })
  }
  func reset() { invalidateSpace(); correction.reset(); learningRun = nil }
  // Also when a call changes only the spaces, the learned words or the taps.
  private func invalidateSpace() { inputGeneration &+= 1; revision &+= 1; pendingSpace = nil }
  private var learned: [String: Int] = [:]
  private var favorites: [String: [String]] = [:]
  private var saveLearning: (([String: Int]) -> Void)?
  private var learningRun: (document: UUID, previous: String?, fragment: String)?
  func configureLearning(counts: [String: Int] = [:], save: (([String: Int]) -> Void)? = nil) {
    revision &+= 1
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
          enabled(proxy), let model = ranker as? LexiconRanker,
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
          names[word] == nil, shortcuts[word] == nil, !vocabularyWords.contains(word),
          model.lexicons.contains(where: { $0.priors[word] != nil }),
          let after = context(proxy), after.document == before.document,
          // Space can write "Maria" for "maria".
          case let written = after.before.suffix(fragment.count + 1), written.lowercased() == word + " ",
          after.before.dropLast(written.count).last?.isWhitespace ?? true else { return }
    // Space can also add an accent to the word before this one.
    // Only two words of letters make a pair. A line break or a tab before them is not a part of it.
    let last = after.before.split(whereSeparator: \.isWhitespace).suffix(2)
    let pair = previous != nil && last.count == 2 && last.allSatisfy({ $0.count <= 32 && $0.allSatisfy(\.isLetter) })
      ? last.joined(separator: " ").lowercased() : nil
    for key in [word, pair].compactMap({ $0 }) {
      if learned[key] == nil, learned.count >= 384, let least = learned.min(by: { $0.value < $1.value }) {
        learned.removeValue(forKey: least.key)
        updateFavorite(least.key)
      }
      learned[key] = min(255, (learned[key] ?? 0) + 1)
      updateFavorite(key)
    }
    saveLearning(learned)
    learningRun = (before.document, String(written.dropLast()), "")
  }
  // A drag on Space only moves the cursor. It cannot damage text, so it needs no
  // proof that the text around the cursor is the expected one.
  private var cursor: (document: UUID, edge: TimeInterval?)?
  func prepareCursor(in proxy: UITextDocumentProxy) {
    sendLineBreak()
    cursor = proxy.isSecureTextEntry == true ? nil : proxy.openDocument.map { ($0, nil) }
    // The system drops a selection and continues from its start. The proxy counts from its end.
    if cursor != nil, let selected = proxy.selectedText, !selected.isEmpty {
      reset(); proxy.adjustTextPosition(byCharacterOffset: -selected.utf16.count)
    }
  }
  func endCursor() { cursor = nil }
  func moveCursor(_ offset: Int, in proxy: UITextDocumentProxy) -> Bool {
    guard cursor != nil, cursor?.document == proxy.openDocument, proxy.isSecureTextEntry != true else { cursor = nil; return false }
    reset()
    let steps = abs(offset)
    let next = offset < 0 ? Array((proxy.documentContextBeforeInput ?? "").suffix(steps).reversed())
      : Array((proxy.documentContextAfterInput ?? "").prefix(steps))
    let line = next.prefix { !$0.isNewline }
    // The proxy counts UTF-16 units, but the finger moves over whole characters.
    var units = line.reduce(0) { $0 + $1.utf16.count }
    if line.count == steps { cursor?.edge = nil }
    // Like the system cursor, this one stops at the edge of a line. The proxy has
    // no way to move up or down, so a drag that continues goes on to the next line.
    else if let edge = cursor?.edge, now() - edge >= 0.25 {
      cursor?.edge = nil
      units += next.dropFirst(line.count).first?.utf16.count ?? 1
    } else if cursor?.edge == nil { cursor?.edge = now() }
    if units > 0 { proxy.adjustTextPosition(byCharacterOffset: offset < 0 ? -units : units) }
    return cursor != nil
  }
  private func matches(_ actual: TypingContext?, _ expected: TypingContext) -> Bool {
    guard let actual, actual.document == expected.document, actual.after == expected.after,
          !actual.hasSelection, !actual.before.isEmpty, !expected.before.isEmpty else { return false }
    // A proxy can expose a different bounded suffix after inserting or deleting.
    return actual.before.hasSuffix(expected.before) || expected.before.hasSuffix(actual.before)
  }
  private func context(_ proxy: UITextDocumentProxy) -> TypingContext? {
    guard let document = proxy.openDocument, let before = proxy.textBeforeCursor else { return nil }
    return TypingContext(document: document, before: before,
      after: proxy.documentContextAfterInput ?? "", hasSelection: proxy.selectedText?.isEmpty == false)
  }
  private func enabled(_ proxy: UITextDocumentProxy) -> Bool {
    // Like the system keyboard, change nothing in a field for a name, an address or an email.
    // UIKit exposes an optional getter of an optional value, and either can be nil.
    guard autocorrectionEnabled, proxy.autocorrectionType != .no, proxy.spellCheckingType != .no,
          proxy.isSecureTextEntry != true, (proxy.textContentType ?? nil)?.rawValue.isEmpty ?? true else { return false }
    return [.default, .alphabet, .twitter].contains(proxy.keyboardType ?? .default)
  }
  // A finger can land between two keys. This helps the grid to choose one, and it
  // never changes a letter that is already in the text. So it does not depend on
  // the autocorrection setting. The middle of a word gives no useful answer.
  func nextLetters(_ proxy: UITextDocumentProxy) -> [Character: Float] {
    guard let model = ranker as? LexiconRanker, proxy.isSecureTextEntry != true,
          [.default, .alphabet, .twitter].contains(proxy.keyboardType ?? .default),
          let before = proxy.textBeforeCursor?.suffix(200), proxy.documentContextAfterInput?.first?.isLetter != true else { return [:] }
    let start = before.reversed().prefix(while: \.isLetter).count
    return model.nextLetters(after: String(before.suffix(start)), before: String(before.dropLast(start)))
  }
  // The characters since the last space, and for each tap the other letters that it can mean.
  private struct Taps {
    typealias Word = (typed: String, written: String, doubts: [TapDoubts], space: TapDoubts)
    private var text = ""
    private var doubts: [TapDoubts] = []
    // The word before the last space, as typed and as written, and what this space can mean.
    private var earlier: Word?
    mutating func add(_ character: String, _ others: TapDoubts, after before: String) {
      let start = String(before.reversed().prefix { !$0.isWhitespace }.reversed())
      if start != text, !isCut(before) { text = start; doubts = start.map { _ in [:] }; earlier = nil }
      text += character; doubts.append(others)
    }
    // A host can show only the end of the text. This part starts inside the word that the user types, so
    // its first letters are not there and nobody can replace the word.
    func isCut(_ before: String) -> Bool {
      !before.isEmpty && !before.contains(where: \.isWhitespace) && text.count > before.count && text.hasSuffix(before)
    }
    // `after` is the text with the corrections of the space.
    mutating func space(_ others: TapDoubts, before: String, after: String) {
      defer { text = ""; doubts = [] }
      earlier = nil
      guard !text.isEmpty, before.hasSuffix(text), after.last == " " else { return }
      // The space can also change marks in the text before this word, but not its letters.
      let letters = { (text: Substring) in FrequencyLexicon.plain(String(text.suffix(40))).lowercased().filter(\.isLetter).suffix(16) }
      let start = letters(before.dropLast(text.count)), words = after.suffix(80).split(whereSeparator: \.isWhitespace)
      // It can write two words for this one.
      for count in 1...2 where words.count >= count && earlier == nil {
        let written = words.suffix(count).joined(separator: " ")
        if letters(after.dropLast(written.count + 1)) == start { earlier = (text, written, doubts, others) }
      }
    }
    func wordBeforeSpace(_ word: String, in before: String) -> Word? {
      earlier.flatMap { text == word && before.hasSuffix($0.written + " " + word) ? $0 : nil }
    }
    mutating func delete(from before: String) {
      if !text.isEmpty, before.hasSuffix(text) || isCut(before) { text.removeLast(); doubts.removeLast() }
    }
    func earlierDoubts(of word: String) -> [TapDoubts] { earlier.flatMap { $0.typed == word ? $0.doubts : nil } ?? [] }
    func doubts(of word: String) -> [TapDoubts] { text.hasSuffix(word) ? Array(doubts.suffix(word.count)) : [] }
  }
  private var taps = Taps()
  private func choice(_ word: String, context: TypingContext, following: String? = nil) -> CorrectionChoice {
    let typed = word.lowercased(), before = String(context.before.dropLast(word.count).suffix(200))
    let none = CorrectionChoice(candidates: [], automatic: false)
    guard !awaitsLexicons, !vocabularyWords.contains(typed) else { return none }
    if let saved = names[typed] {
      // The list has no better word for a name that it does not know.
      if !isListed(typed) { return contactName(typed).map { CorrectionChoice(candidates: $0 == word ? [] : [$0], automatic: true) } ?? none }
      if saved == word, !LexiconRanker.startsSentence(after: before) { return none }
    }
    if var ranked = ranker?.choose(word, before: before, following: following, doubts: taps.doubts(of: word)) {
      if !ranked.automatic, let name = contactName(typed), name != word {
        ranked = CorrectionChoice(candidates: [name] + ranked.candidates, automatic: true)
      }
      ranked.candidates = Array(ranked.candidates.filter { $0 != word }.prefix(2))
      return ranked
    }
    // The system dictionaries have no useful answer for one letter.
    return CorrectionChoice(candidates: word.count > 1 ? guesses(word, context: context) : [], automatic: true)
  }
  // The space before this word was a mistake: "me sagem" is "mensagem".
  private func joined(_ word: String, context: TypingContext) -> CorrectionChoice? {
    guard let model = ranker as? LexiconRanker, !correction.isRefused(word),
          let earlier = taps.wordBeforeSpace(word, in: context.before),
          ![word, earlier.typed].contains(where: { vocabularyWords.contains($0.lowercased()) || names[$0.lowercased()] != nil }) else {
      return nil
    }
    let before = context.before.dropLast(earlier.written.count + 1 + word.count).suffix(200)
    var choice = model.joined(earlier.typed, word, doubts: (earlier.doubts, earlier.space, taps.doubts(of: word)), before: String(before))
    choice?.joins = earlier.written
    return choice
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
    let traits = [proxy.autocorrectionType?.rawValue, proxy.spellCheckingType?.rawValue, proxy.keyboardType?.rawValue].map { $0 ?? -1 }
    let key = RowKey(revision: revision, context: context, traits: traits, contentType: (proxy.textContentType ?? nil)?.rawValue)
    if let row, row.key == key, (0..<0.5).contains(now() - row.time) { return row.items }
    let items = options(for: context)
    row = (key, now(), items)
    return items
  }
  private func options(for context: TypingContext) -> [Suggestion] {
    guard !taps.isCut(context.before) else { return [] }
    let model = ranker as? LexiconRanker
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
    if let (token, text) = shortcut(in: context) {
      var trial = correction
      let automatic = trial.expansion(in: context, text: text, separator: " ", automatic: true) != nil
      let line = text.split(whereSeparator: \.isNewline).first.map(String.init) ?? text
      return [Suggestion(title: "“\(token)”", value: token, context: context, original: true),
              Suggestion(title: line.count > 24 ? line.prefix(23) + "…" : line, value: text, context: context,
                         automatic: automatic, shortcut: true)]
    }
    guard let word = TypingCorrection.word(in: context) ?? TypingCorrection.compound(in: context) else { return [] }
    let typed = word.lowercased()
    var original = Suggestion(title: "“\(word)”", value: word, context: context, original: true)
    let single = word.count == 1
    guard !vocabularyWords.contains(typed) else { return [original] }
    let plan = joined(word, context: context) ?? choice(word, context: context)
    // Only a copy asks, because the real answer replaces the word that undo restores.
    var trial = correction
    let automatic = automaticEdit(plan, for: word, separator: " ", in: context, with: &trial) == nil ? nil : plan.candidates.first
    var values = plan.candidates
    if let model {
      let prefix = String(context.before.dropLast(word.count).suffix(200))
      let preferred = personal(after: prefix) + (favorites[""] ?? [])
      var completions = model.completions(word, before: prefix, learned: preferred)
      if typed.count > 2, completions.count < 2,
         let name = sortedNames.lazy.filter({ $0.hasPrefix(typed) && $0 != typed }).compactMap(contactName).first {
        completions.append(name)
      }
      if !completions.isEmpty {
        // The word that Space inserts takes the middle slot, like on the system
        // keyboard. "Já", "I" and "don't" only add marks to the typed letters. No
        // key gives them, so they also come before a longer word.
        let marks = values.filter { FrequencyLexicon.plain($0).lowercased().filter(\.isLetter) == typed }
        values = []
        for value in (automatic.map { [$0] } ?? marks) + completions + plan.candidates where !values.contains(value) {
          values.append(value)
          if values.count == 2 { break }
        }
      }
    }
    guard !values.isEmpty else { return [original] }
    var options = values.map {
      Suggestion(title: $0, value: $0, context: context, automatic: $0 == automatic, joins: $0 == automatic ? plan.joins : nil)
    }
    let recognized = isListed(typed)
    let centerOriginal = !plan.automatic && (single || recognized)
    if centerOriginal { original.title = word }
    options.insert(original, at: centerOriginal ? 1 : 0)
    return options
  }
  private func automaticEdit(_ plan: CorrectionChoice, for word: String, separator: String, in context: TypingContext,
                             with correction: inout TypingCorrection,
                             earlier: (written: String, word: String)? = nil) -> TypingEdit? {
    correction.replacement(in: context, candidate: plan.automatic ? plan.candidates.first ?? word : word,
                           separator: separator, automatic: true, contextualAccent: plan.contextualAccent,
                           fromTaps: plan.fromTaps, joins: plan.joins, earlier: earlier)
  }
  // This word can change the marks of the word before it: "a casa é bonita", "ainda esta semana", "its own". The
  // second word of a text also shows the language of the first one: "um carro", "I'm going".
  private func earlierWord(following next: String, in context: TypingContext) -> (written: String, word: String)? {
    guard let (typed, written, before) = correction.waitingWord(in: context),
          let choice = ranker?.choose(typed, before: String(before.suffix(200)), following: next, doubts: taps.earlierDoubts(of: typed)),
          !choice.waits else { return nil }
    let word = choice.automatic ? choice.candidates.first ?? typed : typed
    guard word != written, word == typed || TypingCorrection.canAutomaticallyReplace(
      typed, with: word, contextualAccent: choice.contextualAccent, fromTaps: choice.fromTaps) else { return nil }
    return (written, word)
  }
  private func automaticEdit(separator: String, in proxy: UITextDocumentProxy) -> TypingEdit? {
    guard proxy.isSecureTextEntry != true, let context = context(proxy), !taps.isCut(context.before) else { return nil }
    // The system keyboard also expands a shortcut in an email or web address, and
    // in a field without corrections.
    if [.default, .alphabet, .twitter, .emailAddress, .URL, .webSearch].contains(proxy.keyboardType ?? .default),
       let (_, text) = shortcut(in: context) {
      return correction.expansion(in: context, text: text, separator: separator, automatic: true)
    }
    guard enabled(proxy), let token = TypingCorrection.token(in: context) else { return nil }
    let word = TypingCorrection.word(in: context) ?? TypingCorrection.compound(in: context)
    if let word, let plan = joined(word, context: context) {
      correction.wait(in: nil)
      return automaticEdit(plan, for: word, separator: separator, in: context, with: &correction)
    }
    let choose = { [self] (context: TypingContext) in
      word.map { choice($0, context: context, following: separator == " " ? nil : separator) }
        ?? CorrectionChoice(candidates: [], automatic: false)
    }
    var plan = choose(context)
    let earlier = earlierWord(following: plan.automatic ? plan.candidates.first ?? token : token, in: context)
    if let earlier {
      var corrected = context
      corrected.before = context.before.dropLast(earlier.written.count + 1 + token.count) + earlier.word + " " + token
      plan = choose(corrected)
    }
    let edit = automaticEdit(plan, for: token, separator: separator, in: context, with: &correction, earlier: earlier)
    var after = context
    after.before = String(context.before.dropLast(edit?.deleteCount ?? 0)) + (edit?.text ?? separator)
    correction.wait(in: plan.waits && separator == " " ? after : nil)
    return edit
  }
  // iOS joins changes that come together, and a one-line field takes a line break as Return only when it comes
  // alone. A web form even takes Return before the corrected word, and sends an incomplete text. So Return
  // follows a correction 30 ms later.
  private var lineBreak: (() -> Void)?
  private func sendLineBreak() { let send = lineBreak; lineBreak = nil; send?() }
  // `done` runs when the whole text is in the field.
  func insert(_ text: String, doubts: TapDoubts = [:], into proxy: UITextDocumentProxy, done: @escaping () -> Void = {}) {
    sendLineBreak()
    type(text, doubts: doubts, into: proxy)
    guard let send = lineBreak else { return done() }
    lineBreak = { send(); done() }
    DispatchQueue.main.asyncAfter(deadline: .now() + 0.03) { self.sendLineBreak() }
  }
  private func type(_ text: String, doubts: TapDoubts, into proxy: UITextDocumentProxy) {
    let previousSpace = pendingSpace; invalidateSpace()
    let generation = inputGeneration, time = now(), before = context(proxy)
    defer {
      // A mark first corrects the word before it, which needs the taps of that word.
      if let before, text.count == 1, text.first?.isWhitespace == false { taps.add(text, doubts, after: before.before) }
      else if let before, text == " ", let after = context(proxy) { taps.space(doubts, before: before.before, after: after.before) }
      if saveLearning != nil {
        if generation == inputGeneration { learn(text, before: before, proxy: proxy) }
        else { learningRun = nil }
      }
    }
    let permitsShortcut = proxy.isSecureTextEntry != true &&
      [.default, .alphabet, .twitter].contains(proxy.keyboardType ?? .default)
    // Only consume a space we inserted in this exact field and cursor position.
    if permitsShortcut, let before, !before.hasSelection, let previousSpace, previousSpace.context == before {
      // A typed space takes the place of the automatic one, and these marks remove
      // it. A space that the user typed before a mark stays.
      if previousSpace.automatic, text == " " { pendingSpace = (before, time, false); return }
      if previousSpace.automatic ? [".", ",", "!", "?", ":", ";", ")", "-", "/"].contains(text)
        : text == " " && (0...1.2).contains(time - previousSpace.time) {
        if text != " " { correction.replaceSpace(in: before, with: text) }
        var expected = before; expected.before.removeLast()
        proxy.deleteBackward()
        // A host can report the old text for a moment. The key of the user always goes into the text.
        guard inputGeneration == generation, matches(context(proxy), expected) else { proxy.insertText(text); return }
        proxy.insertText(text == " " ? ". " : text); return
      }
    }
    // "Google.com" and "João.silva@" are addresses, so the word before the dot returns to its typed form.
    if text.count == 1, text.first?.isLetter == true, let before, enabled(proxy), let edit = correction.revertLabel(in: before) {
      apply(TypingEdit(deleteCount: edit.deleteCount, text: edit.text + text), after: before.before, to: proxy)
      return
    }
    var expected = before
    expected?.before += text
    if [" ", "\n", ".", ",", "!", "?", ";", ":", ")", "\""].contains(text), var edit = automaticEdit(separator: text, in: proxy),
       let context = context(proxy) {
      expected?.before = String(context.before.dropLast(edit.deleteCount)) + edit.text
      if text == "\n" {
        let document = proxy.openDocument
        lineBreak = { if proxy.openDocument == document { proxy.insertText(text) } }
        edit.text.removeLast()
      }
      apply(edit, after: context.before, to: proxy)
    } else { proxy.insertText(text) }
    if text == " ", permitsShortcut, generation == inputGeneration,
       let before, !before.hasSelection, let expected, let after = context(proxy),
       matches(after, expected), after.before.last == " ",
       let character = after.before.dropLast().last, character.isLetter || character.isNumber {
      pendingSpace = (after, time, false)
      rememberLanguage(of: after.before)
    }
  }
  func delete(in proxy: UITextDocumentProxy) {
    sendLineBreak(); invalidateSpace()
    learningRun = nil
    if let context = context(proxy) { correction.delete(in: context); taps.delete(from: context.before) }
    // Backspace removes one character. Only the explicit undo action restores spelling.
    proxy.deleteBackward()
  }
  // A long press on Delete continues with whole words.
  func deleteWord(in proxy: UITextDocumentProxy) {
    sendLineBreak()
    let before = proxy.selectedText?.isEmpty == false ? "" : proxy.documentContextBeforeInput ?? ""
    let gap = before.reversed().prefix { !$0.isLetter && !$0.isNumber }.count
    let word = before.dropLast(gap).reversed().prefix { $0.isLetter || $0.isNumber }.count
    for _ in 0..<max(1, gap + word) { delete(in: proxy) }
  }
  func choose(_ suggestion: Suggestion, in proxy: UITextDocumentProxy) {
    sendLineBreak(); invalidateSpace()
    guard enabled(proxy), context(proxy) == suggestion.context else { return }
    let generation = inputGeneration
    let edit: TypingEdit?, earlier = earlierWord(following: suggestion.value, in: suggestion.context)
    learningRun = nil
    if suggestion.prediction {
      guard suggestion.context.before.last == " ", !suggestion.context.hasSelection else { return }
      let start = earlier.map { $0.word + " " } ?? TypingCorrection.nameStart(suggestion.context.before[...], end: suggestion.value)
      edit = TypingEdit(deleteCount: earlier.map { $0.written.count + 1 } ?? start.count, text: start + suggestion.value + " ")
    } else if suggestion.undo {
      edit = correction.revert(in: suggestion.context, keepSeparator: true)
    } else if suggestion.original {
      edit = correction.keepOriginal(in: suggestion.context)
    } else if suggestion.shortcut {
      edit = correction.expansion(in: suggestion.context, text: suggestion.value, separator: " ", automatic: false)
    } else {
      edit = correction.replacement(in: suggestion.context, candidate: suggestion.value, separator: " ", automatic: false,
                                    joins: suggestion.joins, earlier: earlier)
    }
    guard let edit else { return }
    apply(edit, after: suggestion.context.before, to: proxy)
    var expected = suggestion.context
    expected.before = String(expected.before.dropLast(edit.deleteCount)) + edit.text
    if edit.text.last == " ", generation == inputGeneration,
       let after = context(proxy), matches(after, expected) {
      pendingSpace = (after, now(), true)
    }
  }
  // A web page shows every change, so the letters that stay are not written again.
  private func apply(_ edit: TypingEdit, after before: String, to proxy: UITextDocumentProxy) {
    let same = zip(before.suffix(edit.deleteCount), edit.text).prefix { $0 == $1 }.count
    for _ in same..<edit.deleteCount { proxy.deleteBackward() }
    if edit.text.count > same { proxy.insertText(String(edit.text.dropFirst(same))) }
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
