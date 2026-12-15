import Foundation

// Local frequency lists rank spelling corrections. No typed text is stored or sent.
// Scores are log10 probabilities. A candidate scores its prior minus the cost of
// the typing error; the typed word scores its own prior, or a floor when no list
// holds it. See mobile/benchmarks/autocorrect for the measurements.

struct FrequencyLexicon {
  let language: String
  let priors: [String: Float]
  // Diacritic-free form -> words with that form, most frequent first.
  let byBase: [String: [String]]

  // `text` has one `word count` pair on each line, most frequent first.
  init(language: String, text: String) {
    var priors: [String: Float] = [:]
    var groups: [String: [(String, Float)]] = [:]
    for line in text.split(separator: "\n", omittingEmptySubsequences: true) {
      guard let space = line.lastIndex(of: " "), let frequency = Float(line[line.index(after: space)...]) else { continue }
      let word = line[..<space].lowercased()
      guard !word.isEmpty, word.allSatisfy(\.isLetter), priors[word] == nil else { continue }
      let prior = log10(max(frequency, 1))
      priors[word] = prior
      groups[Self.plain(word), default: []].append((word, prior))
    }
    self.language = language
    self.priors = priors
    byBase = groups.mapValues { $0.sorted { $0.1 > $1.1 }.map(\.0) }
  }

  static func plain(_ word: String) -> String {
    word.allSatisfy(\.isASCII) ? word : word.folding(options: [.diacriticInsensitive], locale: nil)
  }
}

enum FrequencyLists {
  // The lists for a keyboard language, primary first. Nil keeps the system path.
  static func languages(for keyboardLanguage: String) -> [String]? {
    switch keyboardLanguage {
    case "pt": ["pt_BR", "en"]
    case "en": ["en", "pt_BR"]
    default: nil
    }
  }

  static func resourceName(for language: String) -> String { "FrequencyWords-\(language)" }

  // Reads the bundled lists. Nil if the language has no lists or one is missing.
  static func load(for keyboardLanguage: String, bundle: Bundle) -> [FrequencyLexicon]? {
    guard let languages = languages(for: keyboardLanguage) else { return nil }
    var lexicons: [FrequencyLexicon] = []
    for language in languages {
      guard let url = bundle.url(forResource: resourceName(for: language), withExtension: "txt"),
            let text = try? String(contentsOf: url, encoding: .utf8) else { return nil }
      lexicons.append(FrequencyLexicon(language: language, text: text))
    }
    return lexicons
  }
}

// Defaults were chosen on the dev split of benchmark v2 (2026-12-15).
struct LexiconRankerSettings {
  var accentDrop: Float = 0.7       // typed a plain letter for an accented one
  var accentAdded: Float = 2.5      // typed an accented letter for a plain one
  var accentWrong: Float = 2.0      // typed a different accent
  var neighbour: Float = 2.0        // adjacent key
  var substitution: Float = 3.5     // any other key
  var doubled: Float = 2.0          // repeated or adjacent extra letter
  var insertion: Float = 3.5
  var deletion: Float = 2.5
  var transposition: Float = 2.3
  var firstLetter: Float = 0.5      // extra cost for a changed first letter
  var secondaryLanguage: Float = 1.5
  var unknownFloor: Float = 0.0     // prior of a word no list holds
  var validFloor: Float = 3.0       // prior of an unlisted word the validator accepts
  var margin: Float = 1.0           // automatic replacement needs this lead
  var shortMargin: Float = 1.0      // extra lead for words of 3 letters or fewer
  var offerRange: Float = 1.5       // offer candidates this far below the typed word
}

struct LexiconRanker: CorrectionRanker {
  let lexicons: [FrequencyLexicon]   // primary language first
  var settings = LexiconRankerSettings()
  var validate: ((String) -> Bool)?

  // The recent words choose the primary list. With no clear evidence the
  // first list stays primary.
  private func penalties(before: String) -> [Float] {
    var votes = Array(repeating: 0, count: lexicons.count)
    let words = before.split(whereSeparator: { !$0.isLetter }).suffix(6).map { $0.lowercased() }
    for word in words where word.count > 1 {
      let priors = lexicons.map { $0.priors[word] ?? 0 }
      if let best = priors.indices.max(by: { priors[$0] < priors[$1] }),
         priors.indices.allSatisfy({ $0 == best || priors[best] > priors[$0] + 0.5 }) { votes[best] += 1 }
    }
    let leader = votes.indices.max(by: { votes[$0] < votes[$1] }) ?? 0
    let primary = votes[leader] >= 2 && votes[leader] > votes[0] ? leader : 0
    return lexicons.indices.map { $0 == primary ? 0 : settings.secondaryLanguage }
  }

  func choose(_ word: String, before: String) -> CorrectionChoice? {
    guard !lexicons.isEmpty else { return nil }
    let typed = word.lowercased()
    let typedCharacters = Array(typed)
    let penalty = penalties(before: before)
    var stay: Float = -.infinity
    for (index, lexicon) in lexicons.enumerated() {
      if let prior = lexicon.priors[typed] { stay = max(stay, prior - penalty[index]) }
    }
    let listed = stay > -.infinity
    if !listed { stay = validate?(word) == true ? settings.validFloor : settings.unknownFloor }

    // Every edit of the plain form reaches accent variants through byBase.
    let plain = Array(FrequencyLexicon.plain(typed))
    var keys = Set<String>([String(plain)])
    for i in 0...plain.count {
      for letter in Self.letters { var edit = plain; edit.insert(letter, at: i); keys.insert(String(edit)) }
      guard i < plain.count else { continue }
      var deleted = plain; deleted.remove(at: i); keys.insert(String(deleted))
      for letter in Self.letters where letter != plain[i] { var edit = plain; edit[i] = letter; keys.insert(String(edit)) }
      if i + 1 < plain.count, plain[i] != plain[i + 1] { var edit = plain; edit.swapAt(i, i + 1); keys.insert(String(edit)) }
    }
    // A word in several lists keeps its best score. The channel cost is the same.
    var best: [String: Float] = [:]
    var costs: [String: Float] = [:]
    for (index, lexicon) in lexicons.enumerated() {
      for key in keys {
        guard let words = lexicon.byBase[key] else { continue }
        for candidate in words where candidate != typed {
          guard let prior = lexicon.priors[candidate] else { continue }
          let channel = costs[candidate] ?? cost(typed: typedCharacters, intended: Array(candidate))
          costs[candidate] = channel
          best[candidate] = max(best[candidate] ?? -.infinity, prior - penalty[index] - channel)
        }
      }
    }
    let offered = best.sorted { $0.value != $1.value ? $0.value > $1.value : $0.key < $1.key }
      .filter { $0.value >= stay - settings.offerRange }.prefix(2)
    guard let top = offered.first else { return CorrectionChoice(candidates: [], automatic: false) }
    let capitalised = word.first?.isUppercase == true
    let candidates = offered.map { capitalised ? $0.key.prefix(1).uppercased() + $0.key.dropFirst() : $0.key }
    let sentenceStart = before.trimmingCharacters(in: .whitespaces).last.map { ".!?\n".contains($0) } ?? true
    let required = settings.margin + (typedCharacters.count <= 3 ? settings.shortMargin : 0)
    // An unlisted capitalised word inside a sentence is probably a name.
    let automatic = top.value - stay >= required && !(capitalised && !sentenceStart && !listed)
    return CorrectionChoice(candidates: candidates, automatic: automatic)
  }

  // Weighted Damerau-Levenshtein distance from the intended word to the typed word.
  func cost(typed: [Character], intended: [Character]) -> Float {
    let n = typed.count, m = intended.count
    var d = Array(repeating: Array(repeating: Float(0), count: m + 1), count: n + 1)
    for i in stride(from: 1, through: n, by: 1) { d[i][0] = d[i - 1][0] + insertCost(typed, i - 1) }
    for j in stride(from: 1, through: m, by: 1) { d[0][j] = d[0][j - 1] + deleteCost(intended, j - 1) }
    guard n > 0, m > 0 else { return d[n][m] }
    for i in 1...n {
      for j in 1...m {
        let a = typed[i - 1], b = intended[j - 1]
        var value = min(d[i - 1][j] + insertCost(typed, i - 1), d[i][j - 1] + deleteCost(intended, j - 1),
          d[i - 1][j - 1] + substituteCost(a, b, first: i == 1 && j == 1))
        if i > 1, j > 1, a == intended[j - 2], typed[i - 2] == b { value = min(value, d[i - 2][j - 2] + settings.transposition) }
        d[i][j] = value
      }
    }
    return d[n][m]
  }

  private static let letters = Array("abcdefghijklmnopqrstuvwxyz")

  private func plain(_ character: Character) -> Character {
    character.isASCII ? character : (String(character).folding(options: [.diacriticInsensitive], locale: nil).first ?? character)
  }
  private func substituteCost(_ typed: Character, _ intended: Character, first: Bool) -> Float {
    if typed == intended { return 0 }
    let a = plain(typed), b = plain(intended)
    if a == b { return typed == a ? settings.accentDrop : (intended == b ? settings.accentAdded : settings.accentWrong) }
    return (Self.neighbours[a]?.contains(b) == true ? settings.neighbour : settings.substitution) + (first ? settings.firstLetter : 0)
  }
  private func insertCost(_ typed: [Character], _ i: Int) -> Float {
    let character = plain(typed[i])
    let around = [i > 0 ? plain(typed[i - 1]) : nil, i + 1 < typed.count ? plain(typed[i + 1]) : nil].compactMap { $0 }
    return around.contains(character) || around.contains(where: { Self.neighbours[$0]?.contains(character) == true })
      ? settings.doubled : settings.insertion
  }
  private func deleteCost(_ intended: [Character], _ j: Int) -> Float {
    let doubled = (j > 0 && intended[j - 1] == intended[j]) || (j + 1 < intended.count && intended[j + 1] == intended[j])
    return doubled ? min(settings.doubled, settings.deletion) : settings.deletion
  }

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
}
