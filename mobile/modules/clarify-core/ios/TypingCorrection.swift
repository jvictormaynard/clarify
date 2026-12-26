import Foundation

// Local, ephemeral edit plans. No document text is stored or sent to a provider.
struct TypingContext: Equatable {
  var document: UUID
  var before: String
  var after: String
  var hasSelection = false
}

struct TypingEdit: Equatable {
  var deleteCount: Int
  var text: String
}

// The other letters that one tap can mean, with their cost in powers of ten. On the
// border of two keys the cost is 0, so both letters are equally probable.
typealias TapDoubts = [Character: Float]

// A correction plan for the word before the caret. `automatic` permits the
// first candidate to replace the word when a separator is typed.
struct CorrectionChoice: Equatable {
  var candidates: [String]
  var automatic: Bool
  var contextualAccent = false
  // The next word can still add or remove an accent: "a casa e bonita", "ainda esta semana".
  var waits = false
  // The fingers landed near the keys of the first candidate.
  var fromTaps = false
  // The first candidate also replaces this written word and the space after it: "me sagem" is "mensagem".
  var joins: String?
}

// An optional replacement for the system dictionary ranking. Return nil to use
// the system path for this word.
protocol CorrectionRanker {
  // `following` is the text after the word, or nil while nobody knows it. `doubts`
  // has one entry for each letter, or none.
  func choose(_ word: String, before: String, following: String?, doubts: [TapDoubts]) -> CorrectionChoice?
}

struct TypingCorrection {
  private struct Undo {
    var context: TypingContext
    var original: String
    var replacement: String
    var separator: String
    var isShortcut = false
  }
  private var undo: Undo?
  // The text up to a word that waits for the next one.
  private var waiting: TypingContext?
  // Words that the user chose to keep as typed. They stay until the next reset.
  private var refused: Set<String> = []
  // Words that the user deleted and typed again. They stay as typed, until the user has used them and goes on to
  // another word.
  private var retyped: Set<String> = []
  private var usedRefusal = false

  // The characters since the last space, without an opening quote or bracket.
  static func token(in context: TypingContext) -> String? {
    guard !context.hasSelection, context.before.last?.isWhitespace == false,
          context.after.first.map({ !$0.isLetter && !$0.isNumber && $0 != "_" }) ?? true else { return nil }
    let raw = context.before.split(whereSeparator: { $0.isWhitespace }).last ?? ""
    let token = String(raw.drop(while: { "([{«“\"'¿¡".contains($0) }))
    return token.isEmpty ? nil : token
  }
  static func word(in context: TypingContext) -> String? {
    guard let token = token(in: context), token.count <= 40, token.allSatisfy(\.isLetter) else { return nil }
    return token
  }
  // Words with a hyphen, a slash or an apostrophe between them: "terça-feira", "não/sim", "don't".
  static func compound(in context: TypingContext) -> String? {
    guard let token = token(in: context), token.count <= 40, token.contains(where: isJoint),
          token.split(omittingEmptySubsequences: false, whereSeparator: isJoint).allSatisfy({
            !$0.isEmpty && $0.allSatisfy(\.isLetter)
          }) else { return nil }
    return token
  }
  static func isJoint(_ character: Character) -> Bool { "-/'’".contains(character) }

  // A correction can add an apostrophe or a space: "dont" becomes "don't", and "quemsabe" becomes "quem sabe".
  private static func isWordCharacter(_ character: Character) -> Bool { character.isLetter || character == "'" || character == " " }

  static func canAutomaticallyReplace(_ word: String, with candidate: String, contextualAccent: Bool = false,
                                      fromTaps: Bool = false) -> Bool {
    guard !word.isEmpty, !candidate.isEmpty, candidate != word, candidate.allSatisfy(isWordCharacter) else { return false }
    if fromTaps { return true }
    guard word.count == 1 || word != word.uppercased(), word.dropFirst().allSatisfy({ !$0.isUppercase }) else { return false }
    // A short word can need two marks (opcao → opção, suica → Suíça).
    let marksOnly = contextualAccent && word.allSatisfy(\.isASCII) &&
      candidate.folding(options: [.diacriticInsensitive, .caseInsensitive], locale: nil) == word.lowercased()
    let distance = editDistance(word, candidate)
    if distance <= 1 || marksOnly { return true }
    // The marks of a word are not slips: "cemittero" becomes "cemitério", "naose" becomes "não se", and "ots" becomes "it's".
    let slips = word.allSatisfy(\.isASCII) ? editDistance(word, FrequencyLexicon.plain(candidate).filter { $0 != "'" }) : distance
    return slips <= (word.count > 3 ? 2 : 1) && (word.count > 2 || candidate.contains(" "))
  }

  static func rankedCandidates(for word: String, guesses: [String]) -> [String] {
    let letters = Array(word.lowercased())
    var repeatedLetterFixes = Set<String>()
    if letters.count > 1 {
      for index in 1..<letters.count where letters[index] == letters[index - 1] {
        var fixed = letters; fixed.remove(at: index); repeatedLetterFixes.insert(String(fixed))
      }
    }
    return guesses.enumerated().sorted {
      let left = editDistance(word, $0.element), right = editDistance(word, $1.element)
      if left != right { return left < right }
      let leftRepeat = repeatedLetterFixes.contains($0.element.lowercased())
      let rightRepeat = repeatedLetterFixes.contains($1.element.lowercased())
      return leftRepeat == rightRepeat ? $0.offset < $1.offset : leftRepeat
    }.map { $0.element }
  }

  // Include swapped neighbours, as well as insertion, deletion and substitution.
  private static func editDistance(_ word: String, _ candidate: String) -> Int {
    let a = Array(word.lowercased()), b = Array(candidate.lowercased())
    var distance = Array(repeating: Array(repeating: 0, count: b.count + 1), count: a.count + 1)
    for i in 0...a.count { distance[i][0] = i }
    for j in 0...b.count { distance[0][j] = j }
    guard !a.isEmpty, !b.isEmpty else { return max(a.count, b.count) }
    for i in 1...a.count {
      for j in 1...b.count {
        distance[i][j] = min(distance[i - 1][j] + 1, distance[i][j - 1] + 1,
          distance[i - 1][j - 1] + (a[i - 1] == b[j - 1] ? 0 : 1))
        if i > 1, j > 1, a[i - 1] == b[j - 2], a[i - 2] == b[j - 1] {
          distance[i][j] = min(distance[i][j], distance[i - 2][j - 2] + 1)
        }
      }
    }
    return distance[a.count][b.count]
  }

  // `earlier` is the word before this one, as written and with the marks that this one asks for.
  mutating func replacement(in context: TypingContext, candidate: String,
                            separator: String, automatic: Bool, contextualAccent: Bool = false,
                            fromTaps: Bool = false, joins: String? = nil,
                            earlier: (written: String, word: String)? = nil) -> TypingEdit? {
    guard let token = Self.token(in: context) else { return nil }
    if usedRefusal, !retyped.contains(token.lowercased()) { retyped = []; usedRefusal = false }
    if retyped.contains(token.lowercased()) { usedRefusal = true }
    if let joins { return replace(joins + " " + token, with: candidate, separator: separator, in: context) }
    var text = token
    if !automatic || !isRefused(token), !candidate.isEmpty {
      if let word = Self.word(in: context) {
        if candidate.allSatisfy(Self.isWordCharacter), !automatic || Self.canAutomaticallyReplace(
          word, with: candidate, contextualAccent: contextualAccent, fromTaps: fromTaps) { text = candidate }
      } else if fromTaps || FrequencyLexicon.plain(candidate) == token { text = candidate }
    }
    let before = context.before.dropLast(token.count)
    var start = earlier.map { $0.word + " " } ?? ""
    // The last word can complete a name: "sao paulo" becomes "São Paulo".
    if start.isEmpty, text != token { start = Self.nameStart(before, end: text) }
    if before.hasSuffix(start) { start = "" }
    guard !start.isEmpty || text != token else { return nil }
    // "It's own" becomes "its own".
    let length = start.isEmpty ? 0 : earlier.map { $0.written.count + 1 } ?? start.count
    return replace(String(context.before.suffix(length + token.count)), with: start + text, separator: separator, in: context)
  }

  func isRefused(_ word: String) -> Bool { refused.contains(word.lowercased()) || retyped.contains(word.lowercased()) }

  // Keeps the place of a word that the next one can change.
  mutating func wait(in context: TypingContext?) { waiting = context }

  // The word before this one, if it still waits, as typed and as written, and the text before it.
  func waitingWord(in context: TypingContext) -> (typed: String, written: String, before: String)? {
    guard let waiting, waiting.document == context.document, waiting.after == context.after else { return nil }
    var earlier = context
    earlier.before.removeLast(Self.token(in: context)?.count ?? 0)
    guard earlier.before.last == " ", Self.haveSameEnd(earlier.before[...], waiting.before[...]) else { return nil }
    earlier.before.removeLast()
    guard let word = Self.word(in: earlier) ?? Self.compound(in: earlier) else { return nil }
    // A host can show only the end of the text. If that part starts inside this word, its letters are not all here.
    let known = waiting.before.dropLast()
    if !earlier.before.contains(where: \.isWhitespace), known.count > earlier.before.count, known.hasSuffix(earlier.before),
       known.dropLast(earlier.before.count).last?.isWhitespace == false { return nil }
    var typed = word
    // "Tomesta" has become two words.
    if let undo, undo.context == waiting, undo.original.filter({ $0 == " " }).count == undo.replacement.filter({ $0 == " " }).count {
      typed = undo.original.split(separator: " ").last.map(String.init) ?? word
    }
    return isRefused(typed) ? nil : (typed, word, String(earlier.before.dropLast(word.count)))
  }

  // Document proxies expose a bounded part of the text, which can change its length.
  private static func haveSameEnd(_ a: Substring, _ b: Substring) -> Bool {
    !a.isEmpty && !b.isEmpty && (a.hasSuffix(b) || b.hasSuffix(a))
  }

  static func nameStart(_ before: Substring, end: String) -> String {
    ProperNames.phrase(endingWith: end, after: String(before)).flatMap { $0.end == end ? $0.start : nil } ?? ""
  }

  // A text shortcut of the user can stand for any text, so no spelling rule applies.
  mutating func expansion(in context: TypingContext, text: String, separator: String, automatic: Bool) -> TypingEdit? {
    guard let token = Self.token(in: context), !automatic || !isRefused(token) else { return nil }
    let edit = replace(token, with: text, separator: separator, in: context)
    undo?.isShortcut = true
    return edit
  }

  private mutating func replace(_ word: String, with text: String, separator: String, in context: TypingContext) -> TypingEdit {
    var expected = context
    expected.before = String(context.before.dropLast(word.count)) + text + separator
    undo = Undo(context: expected, original: word, replacement: text, separator: separator)
    return TypingEdit(deleteCount: word.count, text: text + separator)
  }

  // Who deletes the letters of a correction and types the word again wants it as typed.
  mutating func delete(in context: TypingContext) {
    guard let undo, !undo.isShortcut, undo.context.document == context.document, undo.context.after == context.after,
          !context.hasSelection else { return }
    let text = undo.context.before.dropLast(undo.separator.count), written = text.suffix(undo.replacement.count)
    var pairs = Array(zip(undo.original.split(separator: " "), written.split(separator: " ")))
    // "Naose" has become two words.
    if undo.original.filter({ $0 == " " }).count != written.filter({ $0 == " " }).count { pairs = [(undo.original[...], written)] }
    for (typed, word) in pairs where typed != word && Self.haveSameEnd(context.before[...], text[..<word.endIndex]) {
      retyped.formUnion(typed.lowercased().split(separator: " ").map(String.init)); usedRefusal = false
    }
  }
  private mutating func refuse(_ words: Substring) {
    refused.formUnion(words.lowercased().split(separator: " ").map(String.init))
  }

  func original(in context: TypingContext) -> String? {
    guard let undo, matchesUndo(undo, context: context) || matchesUndo(withoutSeparator(undo), context: context) else { return nil }
    return undo.original
  }

  // Backspace removed the separator, and the correction is still there.
  private func withoutSeparator(_ undo: Undo) -> Undo {
    var undo = undo
    undo.context.before.removeLast(min(undo.separator.count, undo.context.before.count)); undo.separator = ""
    return undo
  }

  // A letter directly after a dot shows an address or a file name: "google.com", "nao.txt". The word
  // before the dot returns to its typed form, and it can still be corrected in another place.
  mutating func revertLabel(in context: TypingContext) -> TypingEdit? {
    guard let undo, undo.separator == ".", !undo.isShortcut, matchesUndo(undo, context: context) else { return nil }
    self.undo = nil
    return TypingEdit(deleteCount: undo.replacement.count + 1, text: undo.original + ".")
  }

  private func matchesUndo(_ undo: Undo, context: TypingContext) -> Bool {
    guard undo.context.document == context.document, undo.context.after == context.after,
          !context.hasSelection, context.before.count >= undo.replacement.count + undo.separator.count else { return false }
    // Document proxies expose a bounded suffix. An insertion can push one
    // character out of that window without changing the correction at its end.
    return undo.context.before == context.before ||
      (context.before.count < undo.context.before.count && undo.context.before.hasSuffix(context.before))
  }

  mutating func replaceSpace(in context: TypingContext, with mark: String) {
    guard var undo, undo.separator == " ", matchesUndo(undo, context: context) else { return }
    undo.context.before.removeLast()
    undo.context.before += mark
    undo.separator = mark
    self.undo = undo
  }

  mutating func revert(in context: TypingContext, keepSeparator: Bool = false) -> TypingEdit? {
    defer { undo = nil }
    guard var undo = undo else { return nil }
    if !matchesUndo(undo, context: context) {
      undo = withoutSeparator(undo)
      guard matchesUndo(undo, context: context) else { return nil }
    }
    refuse(undo.original[...])
    return TypingEdit(deleteCount: undo.replacement.count + undo.separator.count,
      text: undo.original + (keepSeparator ? undo.separator : ""))
  }

  mutating func reset() { self = TypingCorrection() }

  mutating func keepOriginal(in context: TypingContext) -> TypingEdit? {
    guard let word = Self.token(in: context) else { return nil }
    undo = nil; refuse(word[...])
    return TypingEdit(deleteCount: 0, text: " ")
  }
}

enum Qwerty {
  // iOS QWERTY rows with their offsets, the same geometry as the benchmark generator.
  static let neighbours: [Character: Set<Character>] = {
    let rows: [(String, Double)] = [("qwertyuiop", 0), ("asdfghjkl", 0.5), ("zxcvbnm", 1.5)]
    var centres: [Character: (Double, Double)] = [:]
    for (row, (keys, offset)) in rows.enumerated() {
      for (column, key) in keys.enumerated() { centres[key] = (Double(column) + offset, Double(row)) }
    }
    return centres.mapValues { centre in
      Set(centres.filter { hypot($0.value.0 - centre.0, $0.value.1 - centre.1) < 1.25 && $0.value != centre }.keys)
    }
  }()

  static func missedTap(_ typed: [Character], _ candidate: [Character]) -> Bool {
    guard typed.count == 4, candidate.count == 5,
          let i = typed.indices.first(where: { typed[$0] != candidate[$0] }),
          candidate[i] == candidate[i + 1], neighbours[typed[i]]?.contains(candidate[i]) == true else { return false }
    return typed.dropFirst(i + 1) == candidate.dropFirst(i + 2)
  }
}
