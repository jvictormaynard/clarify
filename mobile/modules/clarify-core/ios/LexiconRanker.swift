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

  private let prefixes: [String: [String]]
  let commonWords: [String]
  private let nextWords: [String: String]
  private let accentContext: [String: String]

  // `text` has one `word count` pair on each line, most frequent first.
  init(language: String, text: String, context: String? = nil, predictions: String? = nil) {
    var prefixes: [String: [String]] = [:]
    var common: [String] = []
    var priors: [String: Float] = [:]
    var groups: [String: [(String, Float)]] = [:]
    for line in text.split(separator: "\n", omittingEmptySubsequences: true) {
      guard let space = line.lastIndex(of: " "), let frequency = Float(line[line.index(after: space)...]) else { continue }
      let word = line[..<space].lowercased()
      guard !word.isEmpty, word.allSatisfy(\.isLetter), priors[word] == nil else { continue }
      let prior = log10(max(frequency, 1))
      priors[word] = prior
      let base = Self.plain(word)
      // Keep every longer word in one frequency-ordered bucket. Only the
      // shortest prefixes need a separate list to avoid scanning thousands.
      if base.count > 1 {
        if common.count < 4 { common.append(word) }
        let first = String(base.prefix(1))
        if (prefixes[first]?.count ?? 0) < 3 { prefixes[first, default: []].append(word) }
      }
      if base.count > 2 {
        let short = String(base.prefix(2))
        if (prefixes[short]?.count ?? 0) < 3 { prefixes[short, default: []].append(word) }
      }
      if base.count > 3 { prefixes[String(base.prefix(3)), default: []].append(word) }
      groups[base, default: []].append((word, prior))
    }
    commonWords = common
    self.prefixes = prefixes
    var next: [String: String] = [:]
    for line in (predictions ?? "").split(separator: "\n") {
      let fields = line.split(separator: "\t")
      if fields.count == 2 { next[String(fields[0])] = String(fields[1]) }
    }
    nextWords = next
    // Build the index alongside the lists, off the keyboard's main thread.
    var index: [String: String] = [:]
    if language == "pt_BR", let context {
      for row in context.split(separator: "\n") {
        let fields = row.split(separator: "\t")
        guard fields.count == 2 else { continue }
        index[String(fields[0])] = String(fields[1])
      }
    }
    accentContext = index
    self.language = language
    self.priors = priors
    byBase = groups.mapValues { $0.sorted { $0.1 > $1.1 }.map(\.0) }
  }

  func predictions(after words: [String]) -> [String] {
    guard let last = words.last else { return [] }
    var result: [String] = []
    for key in [words.joined(separator: " "), last] {
      guard let options = nextWords[key] else { continue }
      for token in options.split(separator: " ", maxSplits: 3).prefix(3) {
        let word = String(token)
        if priors[word] != nil, !result.contains(word) { result.append(word) }
        if result.count == 3 { return result }
      }
    }
    return result
  }

  // Spelling can use the longer tail of the same conditional frequency
  // table. Prediction still exposes at most the first three continuations.
  func spellingHints(after words: [String]) -> [Substring: Float] {
    guard let last = words.last else { return [:] }
    var hints: [Substring: Float] = [:]
    if let row = nextWords[last] {
      for token in row.split(separator: " ") { hints[token] = 2 }
    }
    if words.count == 2, let row = nextWords[words.joined(separator: " ")] {
      for token in row.split(separator: " ") { hints[token] = 2.5 }
    }
    return hints
  }

  func matching(_ prefix: String, preferred: [String]) -> [String] {
    let base = Self.plain(prefix)
    var result: [String] = []
    let candidates = prefixes[String(base.prefix(3))] ?? []
    // Exact spelling has priority. A partially typed "prec" should offer
    // "preciso" before folded matches such as "preço".
    for options in [preferred, candidates] {
      for word in options where word.hasPrefix(prefix) && word != prefix && !result.contains(word) {
        result.append(word)
        if result.count == 2 { return result }
      }
    }
    if prefix == base {
      for word in candidates where !word.allSatisfy(\.isASCII) && word.count > prefix.count &&
        !result.contains(word) && Self.plain(word).hasPrefix(base) {
        result.append(word)
        if result.count == 2 { return result }
      }
    }
    return result
  }

  func contextualVariant(_ word: String, after words: [String]) -> String? {
    guard !accentContext.isEmpty, let last = words.last else { return nil }
    let short = last + " " + word
    if let previous = words.dropLast().last, let match = accentContext[previous + " " + short] {
      return match
    }
    return accentContext[short]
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
      let context = language == "pt_BR" ? bundle.url(forResource: "PortugueseContext", withExtension: "tsv")
        .flatMap { try? String(contentsOf: $0, encoding: .utf8) } : nil
      let name = language == "pt_BR" ? "NextWords-pt" : "NextWords-en"
      let predictions = bundle.url(forResource: name, withExtension: "tsv")
        .flatMap { try? String(contentsOf: $0, encoding: .utf8) }
      lexicons.append(FrequencyLexicon(language: language, text: text, context: context, predictions: predictions))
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

  private func languageIndex(for word: String) -> Int? {
    let priors = lexicons.map { $0.priors[word] ?? 0 }
    guard let best = priors.indices.max(by: { priors[$0] < priors[$1] }),
          priors[best] > 0,
          priors.indices.allSatisfy({ $0 == best || priors[best] > priors[$0] + 0.5 }) else { return nil }
    return best
  }

  // The recent words choose the primary list. With no clear evidence the
  // first list stays primary.
  private func penalties(before: String) -> [Float] {
    var votes = Array(repeating: 0, count: lexicons.count)
    let words = before.split(whereSeparator: { !$0.isLetter }).suffix(6).map { $0.lowercased() }
    for word in words where word.count > 1 {
      if let best = languageIndex(for: word) { votes[best] += 1 }
    }
    let leader = votes.indices.max(by: { votes[$0] < votes[$1] }) ?? 0
    let primary = votes[leader] >= 2 && votes[leader] > votes[0] ? leader : 0
    return lexicons.indices.map { $0 == primary ? 0 : settings.secondaryLanguage }
  }

  static func recentWords(_ before: String) -> [String] {
    guard before.last == " " else { return [] }
    let tokens = before.suffix(120).split(separator: " ").suffix(2)
    return tokens.reversed().prefix { $0.allSatisfy(\.isLetter) }.reversed().map { $0.lowercased() }
  }

  func predictions(before: String, learned: [String] = []) -> [String] {
    let words = Self.recentWords(before)
    guard !words.isEmpty, let primary = penalties(before: before).firstIndex(of: 0) else { return [] }
    var results = learned
    for value in lexicons[primary].predictions(after: words) where !results.contains(value) { results.append(value) }
    for list in lexicons where results.isEmpty && list.language != lexicons[primary].language {
      results = list.predictions(after: words)
    }
    // Fill sparse rows only inside a word sequence. Never carry hints
    // across punctuation, a URL, a number or a line break.
    for word in lexicons[primary].commonWords where results.count < 3 && word != words.last && !results.contains(word) {
      results.append(word)
    }
    return Array(results.prefix(3))
  }

  func completions(_ word: String, before: String, learned: [String] = []) -> [String] {
    guard (1...40).contains(word.count), word.dropFirst().allSatisfy(\.isLowercase),
          let primary = penalties(before: before).firstIndex(of: 0) else { return [] }
    let list = lexicons[primary]
    let preferred = learned + list.predictions(after: Self.recentWords(before))
    let prefix = word.lowercased()
    var matches = list.matching(prefix, preferred: preferred)
    for alternate in lexicons where matches.isEmpty && alternate.language != list.language {
      matches = alternate.matching(prefix, preferred: [])
    }
    return word.first?.isUppercase == true ? matches.map { $0.prefix(1).uppercased() + $0.dropFirst() } : matches
  }

  // Restrict automatic agreement to adjacent, unambiguous count nouns.
  private static let feminine: Set<String> = [
    "coisa", "pessoa", "palavra", "pergunta", "ideia", "foto", "semana", "hora", "dúvida", "página"
  ]
  private static let masculine: Set<String> = [
    "livro", "documento", "arquivo", "minuto", "pedido", "produto", "projeto", "amigo", "dia", "ano"
  ]
  private static func plural(_ word: String, after before: String) -> Bool {
    guard before.last == " ", let previous = before.dropLast().split(whereSeparator: { $0.isWhitespace }).last else {
      return false
    }
    switch previous.lowercased() {
    case "algumas", "muitas", "poucas", "várias", "duas": return feminine.contains(word)
    case "alguns", "muitos", "poucos", "vários", "dois": return masculine.contains(word)
    default: return false
    }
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
    let accepted = !listed && validate?(word) == true
    if !listed { stay = accepted ? settings.validFloor : settings.unknownFloor }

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
    var missedTap: String?
    if !listed, !accepted, typedCharacters.count >= 3, typedCharacters == plain,
       let index = lexicons.firstIndex(where: { $0.language == "en" }) {
      missedTap = rankEnglish(typedCharacters, before: before, list: lexicons[index],
                              primary: penalty[index] == 0, scores: &best, costs: &costs)
    }
    if word == typed, let primary = penalty.firstIndex(of: 0), lexicons[primary].language == "pt_BR" {
      let pt = lexicons[primary].priors
      if listed, pt[typed + "s"] != nil, Self.plural(typed, after: before) {
        return CorrectionChoice(candidates: [typed + "s"], automatic: true)
      }
      // A missing vowel before a final s can make a singular substitution
      // outrank the plural. Preserve the suffix when both forms compete.
      if !listed, typed.count >= 5, typed.hasSuffix("s") {
        let stem = String(typed.dropLast())
        for vowel in ["a", "o"] {
          let singular = stem + vowel, plural = singular + "s"
          if let score = best[singular], let pluralScore = best[plural],
             pt[plural] != nil, pt[singular] != nil, score - pluralScore < 1 {
            best[plural] = max(pluralScore, score + 0.1)
          }
        }
      }
    }
    let offered = best.sorted { $0.value != $1.value ? $0.value > $1.value : $0.key < $1.key }
      .filter { $0.value >= stay - settings.offerRange }.prefix(2)
    // Context can promote an accent variant, never a different spelling.
    // Leave capitals (including names), mixed case and explicit accents alone.
    if word == typed, typedCharacters == plain,
       let primary = lexicons.indices.first(where: { penalty[$0] == 0 }),
       lexicons[primary].language == "pt_BR",
       let variants = lexicons[primary].byBase[typed],
       variants.contains(where: { $0 != typed }),
       let accent = PortugueseAccent.preferred(for: typed, before: before, lexicons: lexicons) {
      if accent == typed {
        return CorrectionChoice(candidates: offered.map(\.key), automatic: false)
      }
      if variants.contains(accent) {
        let alternative = offered.first { $0.key != accent }
        return CorrectionChoice(candidates: [accent] + (alternative.map { [$0.key] } ?? []),
                                automatic: true, contextualAccent: true)
      }
    }
    guard let top = offered.first else { return CorrectionChoice(candidates: [], automatic: false) }
    let capitalised = word.first?.isUppercase == true
    let candidates = offered.map { capitalised ? $0.key.prefix(1).uppercased() + $0.key.dropFirst() : $0.key }
    let sentenceStart = before.trimmingCharacters(in: .whitespaces).last.map { ".!?\n".contains($0) } ?? true
    let required = settings.margin + (typedCharacters.count <= 3 ? settings.shortMargin : 0)
    // An unlisted capitalised word inside a sentence is probably a name.
    let automatic = top.value - stay >= required && !(capitalised && !sentenceStart && !listed)
    return CorrectionChoice(candidates: candidates, automatic: automatic, missedTap: top.key == missedTap)
  }

  // Spoken contractions are rare in the sentence corpus. Use grammatical
  // cues only to rank nearby spellings, never to rewrite a known word.
  private static let informalCues: [String: Set<String>] = [
    "wanna": ["i", "you", "we", "they", "really", "just", "still"],
    "gotta": ["i", "you", "we", "they", "really", "just", "still"],
    "gonna": ["am", "is", "are", "was", "were", "never", "not"],
    "kinda": ["is", "was", "feel", "feels", "look", "looks", "sounds"],
    "sorta": ["is", "was", "feel", "feels", "look", "looks", "sounds"],
    "lemme": ["hey", "just", "please", "now", "okay", "well"],
    "dunno": ["i", "we", "they", "really", "just", "honestly"],
    "outta": ["get", "got", "ran", "stay", "keep"]
  ]

  private func rankEnglish(_ typed: [Character], before: String, list: FrequencyLexicon,
                           primary: Bool, scores: inout [String: Float], costs: inout [String: Float]) -> String? {
    let words = Self.recentWords(before)
    let last = words.last ?? ""
    // A single strong cue, including “I”, can start an English message
    // before the keyboard has enough evidence to switch its primary list.
    guard primary || languageIndex(for: last).map({ lexicons[$0].language == "en" }) == true else { return nil }
    // Two taps on the same adjacent key often represent one misplaced
    // finger. Check only neighbours of that pair.
    if typed.count >= 4 {
      for i in 1..<typed.count where typed[i] == typed[i - 1] {
        for key in Qwerty.neighbours[typed[i]] ?? [] {
          var edit = typed
          edit[i - 1] = key
          edit[i] = key
          let candidate = String(edit)
          guard let prior = list.priors[candidate] else { continue }
          let error = settings.neighbour + (i == 1 ? settings.firstLetter : 0)
          costs[candidate] = error
          scores[candidate] = prior - error
        }
      }
    }
    // If only one of the two misplaced taps reached the keyboard, require
    // both a conversational cue and an exact match outside the pair.
    var missedTap: String?
    if typed.count == 4 {
      for (candidate, cues) in Self.informalCues where cues.contains(last) {
        guard let prior = list.priors[candidate], Qwerty.missedTap(typed, Array(candidate)) else { continue }
        let error = settings.neighbour + settings.doubled
        scores[candidate] = prior - error
        costs[candidate] = error
        missedTap = candidate
      }
    }
    guard let top = scores.values.max() else { return nil }
    // A likely continuation should not displace a much closer spelling.
    let reference = scores.compactMap { $0.value == top ? costs[$0.key] : nil }.min() ?? 0
    let hints = list.spellingHints(after: words)
    for (candidate, score) in scores {
      guard let prior = list.priors[candidate], let error = costs[candidate] else { continue }
      if Self.informalCues[candidate]?.contains(last) == true {
        scores[candidate] = max(score, prior - error) + 1.5
      } else if let bonus = hints[candidate[...]] {
        scores[candidate] = score + max(0, bonus - 2 * max(0, error - reference))
      }
    }
    return missedTap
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
    return (Qwerty.neighbours[a]?.contains(b) == true ? settings.neighbour : settings.substitution) + (first ? settings.firstLetter : 0)
  }
  private func insertCost(_ typed: [Character], _ i: Int) -> Float {
    let character = plain(typed[i])
    let around = [i > 0 ? plain(typed[i - 1]) : nil, i + 1 < typed.count ? plain(typed[i + 1]) : nil].compactMap { $0 }
    return around.contains(character) || around.contains(where: { Qwerty.neighbours[$0]?.contains(character) == true })
      ? settings.doubled : settings.insertion
  }
  private func deleteCost(_ intended: [Character], _ j: Int) -> Float {
    let doubled = (j > 0 && intended[j - 1] == intended[j]) || (j + 1 < intended.count && intended[j + 1] == intended[j])
    return doubled ? min(settings.doubled, settings.deletion) : settings.deletion
  }
}

// Only use cues to the left of the caret, within the current clause. A missing
// cue leaves the normal frequency ranking and replacement thresholds in place.
private enum PortugueseAccent {
  private static let masculine: Set<String> = [
    "o", "um", "do", "no", "ao", "pelo", "meu", "teu", "seu", "nosso", "este", "esse", "aquele",
    "deste", "desse", "naquele", "neste", "nesse"
  ]
  private static let feminine: Set<String> = [
    "a", "uma", "da", "na", "à", "pela", "minha", "tua", "sua", "nossa", "esta", "essa", "aquela",
    "desta", "dessa", "naquela", "nesta", "nessa"
  ]
  private static let masculineNouns: [String: String] = [
    "mes": "mês", "numero": "número", "ceu": "céu", "transito": "trânsito", "bebe": "bebê",
    "sindico": "síndico", "irmao": "irmão", "pao": "pão", "onibus": "ônibus", "cafe": "café",
    "ima": "ímã", "taxi": "táxi", "tunel": "túnel", "acai": "açaí"
  ]
  private static let feminineNouns: [String: String] = [
    "mae": "mãe", "irma": "irmã", "musica": "música", "matricula": "matrícula",
    "cerimonia": "cerimônia", "serie": "série", "saude": "saúde", "agua": "água", "analise": "análise"
  ]

  private static let ordinals = [
    "decimo": "décimo", "decima": "décima", "setimo": "sétimo", "setima": "sétima",
    "ultimo": "último", "ultima": "última", "proximo": "próximo", "proxima": "próxima"
  ]

  // Recognize a first-person subject or a coordinated past tense such as
  // "almocei e saí". Do not infer the speaker from a bare "e".
  private static func firstPerson(_ words: ArraySlice<String>) -> Bool {
    if words.last == "eu" { return true }
    guard words.last == "e" else { return false }
    let tail = words.dropLast().suffix(3)
    guard let last = tail.last else { return false }
    let verb: String?
    if tail.count == 3, ["a", "o", "uma", "um"].contains(tail.dropLast().last ?? "") {
      verb = tail.first
    } else if ["cedo", "tarde", "atrasado", "atrasada", "logo", "rápido"].contains(last) {
      verb = tail.dropLast().last
    } else {
      verb = last
    }
    guard let verb else { return false }
    return (verb.count >= 5 && verb.hasSuffix("ei")) ||
      ["fui", "vi", "fiz", "vim", "pus", "dei", "perdi", "pedi", "comi", "abri"].contains(verb)
  }

  private static func singularSubject(_ subject: ArraySlice<String>, hasAdverb: Bool) -> Bool {
    guard let head = subject.last else { return false }
    let previous = subject.dropLast().last
    let startsSubject = previous.map { ["que", "se", "mas", "e", "quando", "porque"].contains($0) } ?? true
    if startsSubject && ["ele", "ela", "você", "vc", "isso", "isto", "tudo", "quem"].contains(head) {
      return true
    }
    if subject.count == 2, let previous,
       ["meu", "minha", "teu", "tua", "seu", "sua", "nosso", "nossa"].contains(previous) {
      return true
    }
    // A definite subject with an adverb or a complement. A bare article
    // and noun still leave "esta" ambiguous. Do not match an object at
    // the end of a longer clause ("comprei o bilhete do trem esta ...").
    if hasAdverb, subject.count == 3, let previous,
       (subject.first == "o" && ["meu", "teu", "seu", "nosso"].contains(previous)) ||
       (subject.first == "a" && ["minha", "tua", "sua", "nossa"].contains(previous)) {
      return true
    }
    if hasAdverb && (previous == "a" || previous == "o") {
      let lead = subject.dropLast(2)
      return lead.isEmpty || lead.last == "que" || lead.last == "se" || lead.elementsEqual(["por", "acaso"])
    }
    guard subject.count == 4, subject.first == "a" || subject.first == "o",
          previous == "da" || previous == "do" || previous == "de" else { return false }
    // Exclude introductory phrases such as "a partir de hoje".
    return !["partir", "pedido", "fim", "respeito", "caminho", "favor"].contains(subject[1])
  }

  // Require agreement across the whole short subject. A plural noun in
  // a complement ("a mãe dos alunos") does not make the subject plural.
  private static func pluralSubject(_ words: ArraySlice<String>) -> Bool {
    guard let first = words.first else { return false }
    if words.count == 1 { return ["eles", "elas", "vocês"].contains(first) }
    return (2...3).contains(words.count) &&
      ["os", "as", "meus", "minhas", "seus", "suas", "nossos", "nossas"].contains(first) &&
      words.dropFirst().allSatisfy { $0.hasSuffix("s") }
  }

  // A noun phrase can resolve a verb/noun pair such as deposito/depósito.
  // Only promote a strong internal accent, never a future ending or a cedilla alone.
  private static func nounVariant(_ word: String, after words: [String], in pt: FrequencyLexicon) -> String? {
    guard let last = words.last, word.count >= 4,
          masculine.contains(last) || feminine.contains(last) || last == "de",
          let variant = pt.byBase[word]?.first, variant != word,
          let prior = pt.priors[variant], prior >= 3, prior >= (pt.priors[word] ?? 0) + 0.7,
          variant.dropLast().contains(where: { "áéíóúâêôãõ".contains($0) }) else { return nil }
    if (last == "a" || last == "o"), let previous = words.dropLast().last,
       ["eu", "ele", "ela", "você", "quem", "que", "não"].contains(previous) { return nil }
    return variant
  }

  static func preferred(for word: String, before: String, lexicons: [FrequencyLexicon]) -> String? {
    let start = before.lastIndex { !$0.isLetter && $0 != " " }.map { before.index(after: $0) } ?? before.startIndex
    let clause = before[start...]
    let words = clause.lowercased().split(separator: " ").map(String.init)
    guard let last = words.last else { return nil }
    if let choice = grammaticalChoice(word, words: words, last: last, lexicons: lexicons) { return choice }
    // A name can precede a demonstrative ("vi Tom esta manhã"). Do not
    // infer a verb or a time expression from a frequent word pair alone.
    if word == "esta" || word == "as" { return nil }
    if word == "pais" {
      guard masculine.contains(last),
            !["os", "meus", "seus", "nossos"].contains(words.dropLast().last ?? "") else { return nil }
    }
    return lexicons.first { $0.language == "pt_BR" }?.contextualVariant(word, after: words)
  }

  private static func grammaticalChoice(_ word: String, words: [String], last: String,
                                        lexicons: [FrequencyLexicon]) -> String? {
    let subject = ["já", "ainda", "não", "sempre", "também"].contains(last)
      ? words.dropLast() : words[...]
    if (word.hasSuffix("ai") || word.hasSuffix("ui")), firstPerson(subject) {
      return String(word.dropLast()) + "í"
    }
    switch word {
    case "tem", "vem":
      if pluralSubject(subject) { return word == "tem" ? "têm" : "vêm" }
    case "poe":
      if singularSubject(subject, hasAdverb: subject.count < words.count) { return "põe" }
    case "pode":
      if words.first == "ontem", singularSubject(subject.dropFirst(), hasAdverb: false) { return "pôde" }
    case "esta":
      return singularSubject(subject, hasAdverb: subject.count < words.count) ? "está" : nil
    case "manha":
      if ["muita", "tanta", "pura", "pouca", "faz", "fez", "fazendo"].contains(last) { return word }
    case "avo", "vo":
      if feminine.contains(last) { return word == "avo" ? "avó" : "vó" }
      if masculine.contains(last) { return word == "avo" ? "avô" : "vô" }
    case "ate", "la", "so":
      // Short forms occur in other languages too. Require the previous word to be frequent
      // in Portuguese and at least 100 times as frequent as in English.
      guard last.count >= 3,
            let pt = lexicons.first(where: { $0.language == "pt_BR" })?.priors[last],
            pt >= 3 else { return nil }
      let en = lexicons.first(where: { $0.language == "en" })?.priors[last] ?? 0
      guard pt >= en + 2 else { return nil }
      if word == "la" { return last.hasSuffix("r") ? "lá" : nil }
      if word == "so" { return words.count >= 2 ? "só" : nil }
      return "até"
    case "facil", "dificil":
      if ["é", "foi", "está", "ficou", "parece", "mais", "menos", "muito", "tão", "bem"].contains(last) {
        return word == "facil" ? "fácil" : "difícil"
      }
    default:
      if let ordinal = ordinals[word] {
        let determiners = word.hasSuffix("a") ? feminine : masculine
        return determiners.contains(last) ? ordinal : nil
      }
      // The caller verifies the accented variant against the Portuguese list.
      if word.count > 3, word.hasSuffix("cao"), feminine.contains(last) ||
          ["primeira", "segunda", "terceira", "última", "próxima", "outra"].contains(last) {
        return String(word.dropLast(3)) + "ção"
      }
      if masculine.contains(last), let noun = masculineNouns[word] { return noun }
      if feminine.contains(last), let noun = feminineNouns[word] { return noun }
      if let pt = lexicons.first(where: { $0.language == "pt_BR" }) {
        if let noun = nounVariant(word, after: words, in: pt) { return noun }
        // A verb after a possessive subject may be rarer than its noun.
        if word.hasSuffix("a"), pt.priors[word] != nil,
           pt.byBase[word]?.first?.last == "a",
           singularSubject(subject, hasAdverb: false) { return word }
      }
    }
    return nil
  }
}
