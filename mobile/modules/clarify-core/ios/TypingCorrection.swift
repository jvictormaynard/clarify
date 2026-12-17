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

// A correction plan for the word before the caret. `automatic` permits the
// first candidate to replace the word when a separator is typed.
struct CorrectionChoice: Equatable {
  var candidates: [String]
  var automatic: Bool
  var contextualAccent = false
  var missedTap = false
}

// An optional replacement for the system dictionary ranking. Return nil to use
// the system path for this word.
protocol CorrectionRanker {
  func choose(_ word: String, before: String) -> CorrectionChoice?
}

struct TypingCorrection {
  private struct Undo {
    var context: TypingContext
    var original: String
    var replacement: String
    var separator: String
  }
  private var undo: Undo?
  private var rejectedWord: String?

  static func word(in context: TypingContext, allowSingleLetter: Bool = false) -> String? {
    guard !context.hasSelection, context.before.last?.isLetter == true,
          context.after.first.map({ !$0.isLetter && !$0.isNumber && $0 != "_" }) ?? true else { return nil }
    let raw = context.before.split(whereSeparator: { $0.isWhitespace }).last ?? ""
    let token = String(raw.drop(while: { "([{«“\"'¿¡".contains($0) }))
    guard ((allowSingleLetter ? 1 : 2)...40).contains(token.count), token.allSatisfy({ $0.isLetter }) else { return nil }
    return token
  }

  static func canAutomaticallyReplace(_ word: String, with candidate: String, contextualAccent: Bool = false,
                                      missedTap: Bool = false) -> Bool {
    guard !word.isEmpty, !candidate.isEmpty, candidate != word, candidate.allSatisfy({ $0.isLetter }),
          word != word.uppercased(),
          word.dropFirst().allSatisfy({ !$0.isUppercase }) else { return false }
    // A short word can need two marks (opcao → opção).
    let marksOnly = contextualAccent && word.allSatisfy(\.isASCII) &&
      candidate.folding(options: [.diacriticInsensitive], locale: nil) == word
    let distance = editDistance(word, candidate)
    if distance <= 1 { return true }
    guard distance == 2 else { return false }
    if word.count >= 6 || marksOnly { return true }
    // A repeated adjacent-key error is the only short two-letter exception.
    guard word.count >= 4 else { return false }
    let a = Array(word.lowercased()), b = Array(candidate.lowercased())
    if missedTap { return Qwerty.missedTap(a, b) }
    guard a.count == b.count, let i = a.indices.first(where: { a[$0] != b[$0] }),
          i + 1 < a.count, a[i] == a[i + 1], b[i] == b[i + 1],
          a.dropFirst(i + 2) == b.dropFirst(i + 2) else { return false }
    return Qwerty.neighbours[a[i]]?.contains(b[i]) == true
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

  mutating func replacement(in context: TypingContext, candidate: String,
                            separator: String, automatic: Bool, contextualAccent: Bool = false,
                            missedTap: Bool = false) -> TypingEdit? {
    undo = nil
    guard let word = Self.word(in: context, allowSingleLetter: !automatic), candidate != word,
          !candidate.isEmpty, candidate.allSatisfy({ $0.isLetter }),
          !automatic || (word != rejectedWord && Self.canAutomaticallyReplace(
            word, with: candidate, contextualAccent: contextualAccent, missedTap: missedTap)) else { return nil }
    var expected = context
    expected.before = String(context.before.dropLast(word.count)) + candidate + separator
    undo = Undo(context: expected, original: word, replacement: candidate, separator: separator)
    rejectedWord = nil
    return TypingEdit(deleteCount: word.count, text: candidate + separator)
  }

  func original(in context: TypingContext) -> String? {
    guard let undo, matchesUndo(undo, context: context) else { return nil }
    return undo.original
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
    guard let undo = undo, matchesUndo(undo, context: context) else { return nil }
    rejectedWord = undo.original
    return TypingEdit(deleteCount: undo.replacement.count + undo.separator.count,
      text: undo.original + (keepSeparator ? undo.separator : ""))
  }

  mutating func reset() { undo = nil; rejectedWord = nil }

  mutating func keepOriginal(in context: TypingContext) -> TypingEdit? {
    guard let word = Self.word(in: context, allowSingleLetter: true) else { return nil }
    undo = nil; rejectedWord = word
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
