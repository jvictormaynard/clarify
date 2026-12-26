import Foundation

// Local frequency lists rank spelling corrections. No typed text is stored or sent.
// Scores are log10 probabilities. A candidate scores its prior minus the cost of
// the typing error; the typed word scores its own prior, or a floor when no list
// holds it. See mobile/benchmarks/autocorrect for the measurements.

// The tables have up to 1.6 MB. A split by bytes is five times as fast as a split by characters.
private extension Substring {
  func fields(_ separator: Character) -> [Substring] { utf8.split(separator: separator.asciiValue!).map { Substring($0) } }
}

struct FrequencyLexicon {
  let language: String
  let priors: [String: Float]
  // Form without accents -> words with that form, most frequent first. Most words have no accent and are the
  // only one with their form. They are not here, because 100,000 small arrays need 10 MB.
  private let accented: [String: [String]]
  // Chat words that the list does not have.
  private let unlisted: Set<String>

  private let prefixes: [String: [String]]
  let commonWords: [String]
  private let nextWords: [String: String]
  private let accentContext: [String: String]
  let accents: AccentModel
  // The English contractions without their apostrophes. The other lists do not count them.
  let contractions: [String: Float]
  // The most frequent words without accents, in alphabetical order, and the
  // running sum of their counts. Words with the same start are neighbours, so
  // the difference of two sums counts them.
  private let ordered: [String]
  private let sums: [Double]
  // The letters of each of these words as 26 bits, then its length.
  private let shapes: [UInt32]

  // `text` has one `word count` pair on each line, most frequent first.
  init(language: String, text: String, context: String? = nil, predictions: String? = nil, accents: String = "") {
    var prefixes: [String: [String]] = [:]
    var common: [String] = []
    var priors: [String: Float] = [:]
    var groups: [String: [(String, Float)]] = [:], unlisted = Set<String>()
    var frequent: [(word: String, count: Double)] = []
    for line in text[...].fields("\n") {
      guard let space = line.utf8.lastIndex(of: UInt8(ascii: " ")), let frequency = Float(line[line.index(after: space)...]) else { continue }
      var word = line[..<space].lowercased()
      let isPlain = word.utf8.allSatisfy { (UInt8(ascii: "a")...UInt8(ascii: "z")).contains($0) }
      if language == "pt_BR", !isPlain { word = Self.modern(word) }
      guard !word.isEmpty, isPlain || word.allSatisfy(\.isLetter), priors[word] == nil else { continue }
      let prior = log10(max(frequency, 1))
      priors[word] = prior
      let base = Self.plain(word), shown = language == "en" ? EnglishContraction.whole(word) : word
      if frequent.count < 20_000 { frequent.append((base, Double(frequency))) }
      // Keep every longer word in one frequency-ordered bucket. Only the
      // shortest prefixes need a separate list to avoid scanning thousands.
      // One or two letters say little. Rare words there are names of subtitle authors.
      if base.count > 1, common.count < 4 { common.append(word) }
      for length in 1...2 where base.count > length && prior >= 3 {
        let short = String(base.prefix(length))
        if (prefixes[short]?.count ?? 0) < 3 { prefixes[short, default: []].append(shown) }
      }
      if base.count > 3 { prefixes[String(base.prefix(3)), default: []].append(shown) }
      if word != base { groups[base, default: priors[base].map { [(base, $0)] } ?? []].append((word, prior)) } else { groups[base]?.append((word, prior)) }
    }
    contractions = language == "en" ? EnglishContraction.priors(in: priors) : [:]
    commonWords = common
    self.prefixes = prefixes
    var next: [String: String] = [:]
    for line in (predictions ?? "")[...].fields("\n") {
      let fields = line.fields("\t")
      if fields.count == 2 { next[String(fields[0])] = String(fields[1]) }
    }
    nextWords = next
    // Build the index alongside the lists, off the keyboard's main thread.
    var index: [String: String] = [:]
    if language == "pt_BR", let context {
      for row in context[...].fields("\n") {
        let fields = row.fields("\t")
        guard fields.count == 2 else { continue }
        index[String(fields[0])] = String(fields[1])
      }
    }
    accentContext = index
    self.accents = AccentModel(accents)
    for word in Self.chatWords[language]?.split(separator: " ").map(String.init) ?? [] {
      // Without its accent, "obrigadão" must be found too.
      if priors[word] == nil {
        let base = Self.plain(word)
        if word != base { groups[base, default: priors[base].map { [(base, $0)] } ?? []].append((word, 4.5)) }
        unlisted.insert(word)
      }
      priors[word] = max(priors[word] ?? 0, 4.5)
    }
    frequent.sort { $0.word < $1.word }
    ordered = frequent.map(\.word)
    sums = frequent.reduce(into: [0]) { $0.append($0[$0.count - 1] + $1.count) }
    shapes = ordered.map(Self.shape)
    self.language = language
    self.priors = priors
    self.unlisted = unlisted
    accented = groups.mapValues { $0.sorted { $0.1 > $1.1 }.map(\.0) }
  }

  // The words with this form without accents, most frequent first.
  func forms(of base: String) -> [String]? {
    if let words = accented[base] { return words }
    return priors[base] != nil && !unlisted.contains(base) && Self.plain(base) == base ? [base] : nil
  }

  // Counts the words that go on with each letter after this start. The space
  // counts the words that end there.
  func continuations(of start: String) -> [Character: Double] {
    func position(_ word: String) -> Int {
      var low = 0, high = ordered.count
      while low < high {
        let middle = (low + high) / 2
        if ordered[middle] < word { low = middle + 1 } else { high = middle }
      }
      return low
    }
    var counts: [Character: Double] = [:], from = position(start), letter: Character = " "
    // The brace is the character after Z.
    for next in "abcdefghijklmnopqrstuvwxyz{" {
      let to = position(start + String(next))
      if sums[to] > sums[from] { counts[letter] = sums[to] - sums[from] }
      from = to; letter = next
    }
    return counts
  }

  // The frequent words without accents that two slips, or one, turn into these letters.
  func similar(to typed: String) -> Set<String> {
    let shape = Self.shape(typed), length = Int(shape >> 26), letters = Array(typed.utf8)
    var words = Set<String>()
    for (index, other) in shapes.enumerated() where ((shape ^ other) & 0x3FF_FFFF).nonzeroBitCount <= 4 &&
      abs(Int(other >> 26) - length) <= 2 && Self.isSimilar(letters[...], Array(ordered[index].utf8)[...], slips: 2) {
      words.insert(ordered[index])
    }
    return words
  }
  private static func shape(_ word: String) -> UInt32 {
    word.utf8.reduce(UInt32(min(63, word.utf8.count)) << 26) { (97...122).contains($1) ? $0 | 1 << UInt32($1 - 97) : $0 }
  }
  // A slip changes, adds, omits or swaps letters.
  private static func isSimilar(_ a: ArraySlice<UInt8>, _ b: ArraySlice<UInt8>, slips: Int) -> Bool {
    var a = a, b = b
    while let letter = a.first, letter == b.first { a.removeFirst(); b.removeFirst() }
    if a.isEmpty || b.isEmpty { return a.count + b.count <= slips }
    guard slips > 0 else { return false }
    let c = a.dropFirst(), d = b.dropFirst()
    return isSimilar(c, d, slips: slips - 1) || isSimilar(c, b, slips: slips - 1) || isSimilar(a, d, slips: slips - 1)
      || a.first == d.first && c.first == b.first && isSimilar(c.dropFirst(), d.dropFirst(), slips: slips - 1)
  }

  var total: Double { max(1, sums.last ?? 1) }

  // Two words, if the finger missed Space or hit a letter above it: "quemsabe", "quembsabe". The
  // list has some of them as one word, such as "ofthe". These need a pair that is frequent.
  // `isTap` tells that a letter was the space.
  func separated(_ typed: [Character], isListed: Bool, doubts: [TapDoubts] = [],
                 settings: LexiconRankerSettings) -> (words: String, score: Float, isTap: Bool)? {
    var best: (words: String, score: Float, isTap: Bool)?
    let doubts = doubts.count == typed.count ? doubts : typed.map { _ in [:] }
    for i in typed.indices.dropFirst() {
      let above = min("cvbn".contains(typed[i]) ? settings.spaceNeighbour : .infinity, doubts[i][" "] ?? .infinity)
      for (start, error) in [(i, settings.missedSpace), (i + 1, above)] where error < .infinity && start < typed.count {
        let rights = parts(typed[start...], doubts: start > i ? doubts[start...] : [])
        for left in rights.isEmpty ? [] : parts(typed[..<i], doubts: start > i ? doubts[..<i] : []) {
          let next = nextWords[left.word]?.split(separator: " ")
          for right in rights {
            if isListed, next?.contains(right.word[...]) != true || start != i || right.word.count == 1 ||
              min(left.score, right.score) < 4.5 { continue }
            // "Waitin" is "waiting", not "wait in". "Vocee" is "você" with a double tap, not "você e".
            if right.word == "in" && priors[String(typed) + "g"] != nil ||
              start == typed.count - 1 && typed[start] == typed[i - 1] { continue }
            // "Maratonando" is a verb, not "maratona do".
            if language == "pt_BR", start > i, typed[i] == "n", right.word == "do", "aei".contains(typed[i - 1]) { continue }
            let score = left.score + odds(of: right, after: left.word, next: next) - error
            if score > best?.score ?? -.infinity { best = (left.word + " " + right.word, score, start > i) }
          }
        }
      }
    }
    return best
  }
  // How probable a word is after another one. `next` has the most frequent words after
  // that one. Without them the table says nothing about the pair.
  private func odds(of right: (word: String, score: Float), after left: String, next: [Substring]?) -> Float {
    // Almost any word can follow an article.
    let odds = right.score - Float(log10(total)) + (left.count == 1 ? 0.7 : 0)
    return next.map { $0.contains(right.word[...]) ? max(odds, -2) : min(odds, -2.5) } ?? odds
  }
  // The best words for these letters and for the other letters near the fingers.
  private func parts(_ typed: ArraySlice<Character>, doubts: ArraySlice<TapDoubts>) -> [(word: String, score: Float)] {
    var words = LexiconRanker.meant(Array(typed), doubts: Array(doubts))
    words[String(typed)] = 0
    return Array(words.compactMap { letters, cost in part(letters).map { ($0.word, $0.prior - cost) } }
      .sorted { $0.score > $1.score }.prefix(3))
  }
  private func part(_ typed: String) -> (word: String, prior: Float)? {
    // "Dontvknow" is "don't know".
    if let prior = contractions[typed], priors[typed] ?? 0 < prior { return (typed, prior) }
    guard typed.count > 1 || (language == "en" ? "ai" : "aeo").contains(typed),
          let word = typed.allSatisfy(\.isASCII) ? forms(of: typed)?.first : typed, let prior = priors[word],
          prior >= (typed.count == 2 ? 5 : 3), !EnglishContraction.isPiece(word) else { return nil }
    return (word, prior)
  }

  // One word in place of two, if a finger hit Space by mistake: "hor ario" is "horário", and "me sagem"
  // is "mensagem". `doubts.space` has the letters near the tap on Space.
  func joined(_ start: String, _ end: String, doubts: (start: [TapDoubts], space: TapDoubts, end: [TapDoubts]),
              settings: LexiconRankerSettings) -> (word: String, score: Float)? {
    var words = [best(start + end, doubts: doubts.start + doubts.end, cost: settings.extraSpace)]
    for letter in LexiconRanker.letters {
      words.append(best(start + String(letter) + end, cost: "cvbn".contains(letter) ? settings.substitution : settings.farSpace))
    }
    if let (letter, cost) = doubts.space.min(by: { $0.value < $1.value }) {
      let letters = doubts.space.filter { $0.key != letter }.mapValues { $0 - cost }
      words.append(best(start + String(letter) + end, doubts: doubts.start + [letters] + doubts.end, cost: cost))
    }
    return words.compactMap { $0 }.max { $0.score < $1.score }
  }
  // How probable two words are. `other` is the score of a word that this list does not have.
  typealias Part = (typed: String, doubts: [TapDoubts], other: Float)
  func pair(_ start: Part, _ end: Part) -> Float {
    let words = [start, end].map { part in
      best(part.typed, doubts: part.doubts).flatMap { $0.score > part.other ? $0 : nil } ?? (part.typed, part.other)
    }
    return words[0].score + odds(of: words[1], after: words[0].word, next: nextWords[words[0].word]?.split(separator: " ") ?? [])
  }
  // The most probable word for these letters, or for the other letters near the fingers.
  private func best(_ typed: String, doubts: [TapDoubts] = [], cost: Float = 0) -> (word: String, score: Float)? {
    var words = doubts.isEmpty ? [:] : LexiconRanker.meant(Array(typed), doubts: doubts)
    words[typed] = 0
    return words.compactMap { letters, slips -> (word: String, score: Float)? in
      if let prior = contractions[letters] { return (letters, prior - slips - cost) }
      guard letters.count > 1 || (language == "en" ? "ai" : "aeo").contains(letters), language != "en" || !EnglishContraction.isPiece(letters),
            let word = forms(of: letters)?.first, let prior = priors[word] else { return nil }
      return (word, prior - slips - cost)
    }.max { $0.score < $1.score }
  }

  func predictions(after words: [String]) -> [String] {
    guard let last = words.last else { return [] }
    var result: [String] = []
    for key in [words.joined(separator: " "), last] {
      guard let options = nextWords[key] else { continue }
      for token in options.split(separator: " ", maxSplits: 3).prefix(3) {
        guard priors[String(token)] != nil else { continue }
        let word = language == "en" ? EnglishContraction.whole(String(token)) : String(token)
        if !result.contains(word), !RudeWords.contains(word) { result.append(word) }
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

  // The usual next words with their probabilities. In other texts of the same kind, the
  // word at place n of a row comes next in 16 % / n of all cases.
  func usual(after words: [String]) -> [(word: Substring, odds: Double)] {
    guard let last = words.last, let row = nextWords[words.joined(separator: " ")] ?? nextWords[last] else { return [] }
    return row.split(separator: " ").enumerated().map { ($1, 0.16 / Double($0 + 1)) }
  }

  func matching(_ prefix: String, preferred: [String]) -> [String] {
    let base = Self.plain(prefix)
    var result: [String] = []
    let candidates = prefixes[String(base.prefix(3))] ?? []
    let isNew = { (word: String) in !result.contains(word) && !RudeWords.contains(word) }
    // Exact spelling has priority. A partially typed "prec" should offer
    // "preciso" before folded matches such as "preço".
    for options in [preferred, candidates] {
      for word in options where word.hasPrefix(prefix) && word != prefix && isNew(word) {
        result.append(word)
        if result.count == 2 { return result }
      }
    }
    if prefix == base {
      for word in candidates where !word.allSatisfy(\.isASCII) && word.count > prefix.count &&
        Self.plain(word).hasPrefix(base) && isNew(word) {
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

  // Film subtitles have few chat abbreviations. Without them the ranker reads
  // "hj" as "hi" and "mto" as "to". They stay as typed, and never replace a word.
  private static let chatWords = [
    "pt_BR": """
      adm afe affs afs agr amg amnh apps aq blz bjs cmg ctg ctt ctz devs dm dps eae eai fds flw fzr gnt hj kkkk kra mds mengão migo \
      mlk msm mta mto naum neh ngm nn obg obrigadão oq pdc pfv pfvr pprt pras pse qdo qlqr qm qnd qndo qq qr qro rsrs sdds sla slk \
      smp soh sqn tbm td tda tdas tdo tds tlgd tmj vdd vlw vsf wpp zueira
      """,
    "en": "af apps brb btw devs dm fyi gpt gtg hbu idc idk ikr imo irl lmao lmk ngl nvm obv ofc omg pls ppl smh tbh thx tldr tmrw ttyl wtf"
  ]

  static func plain(_ word: String) -> String {
    word.utf8.allSatisfy { $0 < 128 } ? word : word.folding(options: [.diacriticInsensitive], locale: nil)
  }

  // The list also has the spelling from before 2009: "freqüência", "vôo", "vêem", "idéia", "heróico".
  static func modern(_ word: String) -> String {
    var letters = Array(word)
    for i in letters.indices.dropLast() where !letters[i].isASCII {
      let rest = String(letters[(i + 1)...].prefix(3))
      switch letters[i] {
      case "ü" where i > 0 && "gq".contains(letters[i - 1]): letters[i] = "u"
      case "ô" where rest.first == "o": letters[i] = "o"
      case "ê" where rest == "em": letters[i] = "e"
      case "é", "ó":
        guard rest.first == "i", let next = rest.dropFirst().first,
              "aou".contains(next) || ("cdnv".contains(next) && rest.last.map("aeo".contains) == true) else { continue }
        letters[i] = letters[i] == "é" ? "e" : "o"
      default: break
      }
    }
    return String(letters)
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
  static func isBundled(for keyboardLanguage: String, bundle: Bundle) -> Bool {
    languages(for: keyboardLanguage)?.first.flatMap { bundle.url(forResource: resourceName(for: $0), withExtension: "txt") } != nil
  }

  // Reads the bundled lists. Nil if the language has no lists or one is missing.
  static func load(for keyboardLanguage: String, bundle: Bundle) -> [FrequencyLexicon]? {
    guard let languages = languages(for: keyboardLanguage) else { return nil }
    var lexicons: [FrequencyLexicon] = []
    for language in languages {
      guard let url = bundle.url(forResource: resourceName(for: language), withExtension: "txt"),
            let text = try? String(contentsOf: url, encoding: .utf8) else { return nil }
      let table = { (name: String) in
        bundle.url(forResource: name, withExtension: "tsv").flatMap { try? String(contentsOf: $0, encoding: .utf8) }
      }
      let isPortuguese = language == "pt_BR", code = isPortuguese ? "pt" : "en"
      // Without the weights, "esta" always becomes "está", which is more frequent.
      guard let accents = table("AccentWeights-" + code) else { return nil }
      lexicons.append(FrequencyLexicon(language: language, text: text, context: isPortuguese ? table("PortugueseContext") : nil,
                                       predictions: table("NextWords-" + code), accents: accents))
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
  var newLanguage: Float = 0.7      // the same for the first two words of a text together
  var unknownFloor: Float = 0.0     // prior of a word no list holds
  var longer: Float = 0.8           // the same word is less probable by this for each letter after the fifth
  var errorRatio: Float = 2.0
  var missedSpace: Float = 1.0     // two words without the space between them
  var spaceNeighbour: Float = 2.0   // a letter from the row above Space
  var extraSpace: Float = 3.0       // a space inside a word
  var farSpace: Float = 5.0         // a space in place of a letter that is not above it
  var validFloor: Float = 3.0       // prior of an unlisted word the validator accepts
  var margin: Float = 1.0           // automatic replacement needs this lead
  var tapMargin: Float = 0.5        // the lead over an unknown word if the taps explain the candidate
  var listedMargin: Float = 0.7     // the same over a word of the lists
  var accentMargin: Float = -0.5    // the lead for a missing accent alone
  var shortMargin: Float = 0.5      // extra lead for words of 3 letters or fewer
  var offerRange: Float = 1.5       // offer candidates this far below the typed word
}

struct LexiconRanker: CorrectionRanker {
  let lexicons: [FrequencyLexicon]   // primary language first
  var settings = LexiconRankerSettings()
  // Whether the system dictionary for the language of a list has the word.
  var validate: ((_ word: String, _ language: String) -> Bool)?
  // The list for a text that does not show its language yet.
  private(set) var home = 0
  mutating func start(in language: String?) { home = lexicons.firstIndex { $0.language == language } ?? 0 }
  // The language of a text with two clear words, such as "vou chegar".
  func language(of text: String) -> String? {
    let votes = votes(before: text), all = votes.reduce(0, +)
    return votes.firstIndex { $0 >= 4 && $0 > 2 * (all - $0) }.map { lexicons[$0].language }
  }

  private func languageIndex(for word: String) -> Int? {
    let priors = lexicons.map { $0.priors[word] ?? 0 }
    guard let best = priors.indices.max(by: { priors[$0] < priors[$1] }),
          priors[best] > 0,
          priors.indices.allSatisfy({ $0 == best || priors[best] > priors[$0] + 0.5 }) else { return nil }
    return best
  }

  // The recent words choose the primary list. With no clear evidence it is the
  // list of the last text.
  private func votes(before: String) -> [Int] {
    var votes = Array(repeating: 0, count: lexicons.count)
    for token in before.lowercased().split(whereSeparator: { !$0.isLetter && !"'’".contains($0) }).suffix(6) {
      let words = token.split { !$0.isLetter }.map(String.init)
      if words.count == 2, EnglishContraction.all[words.joined()] != nil,
         let english = lexicons.firstIndex(where: { $0.language == "en" }) { votes[english] += 2; continue }
      for word in words where word.count > 1 && !Self.shared.contains(word) {
        guard let best = languageIndex(for: word) else { continue }
        // "Deve" is clear, but people write "hey" in Portuguese too.
        votes[best] += lexicons.indices.allSatisfy { $0 == best || (lexicons[$0].priors[word] ?? 0) < 3 } ? 2 : 1
      }
    }
    return votes
  }
  private func penalties(before: String) -> [Float] {
    let votes = votes(before: before)
    let leader = votes.indices.max(by: { votes[$0] < votes[$1] }) ?? 0
    let primary = votes[leader] >= 2 && votes[leader] > votes[home] ? leader : home
    return penalties(primary: primary)
  }
  private func penalties(primary: Int) -> [Float] { lexicons.indices.map { $0 == primary ? 0 : settings.secondaryLanguage } }
  // The first words of a text do not always show its language. Then the next word decides, together
  // with this one: "im carro" is "um carro", and "im going" is "I'm going".
  private func isOpen(_ before: String) -> Bool { votes(before: before).allSatisfy { $0 < 2 } }
  private func penalties(of word: String, doubts: [TapDoubts], next: String) -> [Float] {
    let scores = lexicons.indices.map { index in
      lexicons[index].pair((word.lowercased(), doubts, 0), (next, [], 0)) - Float(log10(lexicons[index].total)) -
        (index == home ? 0 : settings.newLanguage)
    }
    return penalties(primary: scores.indices.max { scores[$0] < scores[$1] } ?? home)
  }

  // Log10 probabilities of the letter that comes next, for a finger that lands
  // between two keys. The space stands for the end of the word. The result is
  // empty when no list has a word with this start.
  func nextLetters(after start: String, before: String) -> [Character: Float] {
    let start = FrequencyLexicon.plain(start.lowercased()), penalty = penalties(before: before)
    var counts: [Character: Double] = [:]
    for (index, list) in lexicons.enumerated() {
      for (letter, count) in list.continuations(of: start) { counts[letter, default: 0] += penalty[index] == 0 ? count : 0.3 * count }
    }
    // The words before also count: after "começando" a tap between Q and A is "a".
    let list = lexicons[penalty.firstIndex(of: 0) ?? 0], usual = list.usual(after: Self.hintWords(before))
    let rest = 1 - usual.reduce(0) { $0 + $1.odds }
    for (word, odds) in usual {
      let word = FrequencyLexicon.plain(String(word))
      guard word.hasPrefix(start) else { continue }
      counts[word.dropFirst(start.count).first ?? " ", default: 0] += odds / rest * list.total
    }
    let total = counts.values.reduce(0, +)
    guard total > 0 else { return [:] }
    var odds: [Character: Float] = [:]
    for letter in start.isEmpty ? "abcdefghijklmnopqrstuvwxyz" : "abcdefghijklmnopqrstuvwxyz " {
      odds[letter] = Float(log10((counts[letter] ?? 0) / total + 0.001))
    }
    return odds
  }

  static func startsSentence(after before: String) -> Bool {
    before.trimmingCharacters(in: .whitespaces).last.map { ".!?\n".contains($0) } ?? true
  }

  static func recentWords(_ before: String) -> [String] {
    guard before.last == " " else { return [] }
    // The tables start again after an apostrophe: "t" comes before "know".
    let recent = before.suffix(120)
    let start = recent.lastIndex { "'’".contains($0) }.map(recent.index(after:)) ?? recent.startIndex
    let tokens = recent[start...].split(separator: " ").suffix(2)
    return tokens.reversed().prefix { $0.allSatisfy(\.isLetter) }.reversed().map { $0.lowercased() }
  }

  // The same words for the correction. In the table a dot stands for the start of a sentence.
  private static func hintWords(_ before: String) -> [String] {
    let words = recentWords(before)
    return words.isEmpty && startsSentence(after: before) ? ["."] : words
  }

  func predictions(before: String, learned: [String] = []) -> [String] {
    let words = Self.recentWords(before)
    guard !words.isEmpty, let primary = penalties(before: before).firstIndex(of: 0) else { return [] }
    var results = learned
    for value in lexicons[primary].predictions(after: words) where !results.contains(value) { results.append(value) }
    // "Ai" is a Portuguese word too, so it must not start "AI will".
    if results.isEmpty, let other = words.last.flatMap(languageIndex) { results = lexicons[other].predictions(after: words) }
    // Fill sparse rows only inside a word sequence. Never carry hints
    // across punctuation, a URL, a number or a line break.
    for word in lexicons[primary].commonWords where results.count < 3 && word != words.last && !results.contains(word) {
      results.append(word)
    }
    return named(Array(results.prefix(3)), before: before, primary: primary)
  }

  private func named(_ words: [String], before: String, primary: Int) -> [String] {
    words.map { ProperNames.form(of: $0, after: before, english: lexicons[primary].language == "en") ?? $0 }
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
    matches = named(matches, before: before, primary: primary)
    return word.first?.isUppercase == true ? matches.map { $0.prefix(1).uppercased() + $0.dropFirst() } : matches
  }

  // Portuguese chat has these words too: "eh", "só", "tô", "até", "também".
  private static let shared: Set<String> = [
    "eh", "so", "to", "ate", "tb", "oh", "ok", "show", "top", "app", "email", "link", "ha", "for", "real", "use", "time", "face",
    "imagine", "decide", "prepare"
  ]

  // Common errors that the lists hold as words, or that are far from the right words.
  private static let joined = [
    "apartir": "a partir", "cabelereiro": "cabeleireiro", "comesso": "começo", "concerteza": "com certeza", "denovo": "de novo",
    "derepente": "de repente", "derrepente": "de repente", "devolta": "de volta", "dpois": "depois", "fassa": "faça",
    "incase": "in case", "infact": "in fact", "mecher": "mexer", "mortandela": "mortadela", "oque": "o que",
    "porisso": "por isso", "publically": "publicly", "vei": "véi"
  ]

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

  func choose(_ word: String, before: String, following: String? = nil, doubts: [TapDoubts] = []) -> CorrectionChoice? {
    guard !lexicons.isEmpty else { return nil }
    if word.contains(where: TypingCorrection.isJoint) { return contraction(word, doubts: doubts) ?? compound(word, before: before) }
    let isOpen = isOpen(before), next = Self.firstWord(following) ?? "", previous = Self.recentWords(before).last
    let penalty = isOpen && !next.isEmpty ? penalties(of: word, doubts: doubts, next: next) : penalties(before: before)
    if let form = hiddenByShift(word, before: before, penalty: penalty) {
      return CorrectionChoice(candidates: [form], automatic: true, fromTaps: true)
    }
    let hasInnerCapital = word.dropFirst().contains(where: \.isUppercase)
    let primary = penalty.firstIndex(of: 0) ?? 0, typed = word.lowercased(), isEnglishText = lexicons[primary].language == "en"
    let english = isEnglishText || previous == "i" || isEnglish(previous) || Self.endsWithContraction(before)
    // One English word does not make "linda" a name in a Portuguese text.
    let name = ProperNames.form(of: typed, after: before, english: english && (isEnglishText || languageIndex(for: typed) != primary))
      ?? (english ? possessiveName(typed) : nil)
    guard var choice = rank(word, before: before, following: following, doubts: hasInnerCapital ? [] : doubts, penalty: penalty,
                            previous: previous, english: english, isName: name != nil) else { return nil }
    if let (accent, isSure, isOpen) = accent(of: word, before: before, following: following, previous: previous, penalty: penalty,
                                             english: english) {
      let all = [accent] + choice.candidates.filter { $0 != accent }.prefix(1)
      choice = isSure ? CorrectionChoice(candidates: all, automatic: true, contextualAccent: true, waits: isOpen)
        // The row also offers "we're" for "were".
        : CorrectionChoice(candidates: accent.contains("'") ? all : choice.candidates, automatic: false, waits: isOpen)
    } else if !choice.automatic, let name, name != word {
      choice = CorrectionChoice(candidates: [name] + choice.candidates, automatic: true, contextualAccent: true)
    }
    choice.candidates = choice.candidates.map { candidate in
      let words = candidate.split(separator: " ").map(String.init)
      guard words.count == 2, typed.allSatisfy(\.isASCII) else {
        return ProperNames.form(of: candidate.lowercased(), after: before, english: english) ?? candidate
      }
      // Each of the two words helps to choose the accent of the other: "ecomprar" is "e comprar".
      let first = whole(words[0], before: before, following: words[1], penalty: penalty, english: english)
      return first + " " + whole(words[1], before: before + first + " ", following: nil, penalty: penalty, english: english)
    }
    // "Tomesta" is "Tom esta" until the next word shows that it is "Tom está".
    if choice.automatic, following == nil, let words = choice.candidates.first?.split(separator: " "), words.count == 2,
       lexicons[primary].accents.accent(of: String(words[1])) != nil { choice.waits = true }
    // What was written before the next word showed the other language does not count.
    if isOpen { choice.waits = following == nil || primary == home && choice.waits }
    // "Toquio" is "Tóquio", because the system dictionary has it only with a capital.
    if choice.automatic, let first = choice.candidates.first, !first.allSatisfy(\.isASCII), first == first.lowercased(),
       FrequencyLexicon.plain(first) == typed, let validate, !validate(first, "pt_BR") {
      let name = first.prefix(1).uppercased() + first.dropFirst()
      if validate(name, "pt_BR") { choice.candidates[0] = name }
    }
    return choice
  }

  // "Marys car" is "Mary's car", but "americans" is a plural.
  private func possessiveName(_ typed: String) -> String? {
    guard typed.last == "s", let list = lexicons.first(where: { $0.language == "en" }) else { return nil }
    let start = String(typed.dropLast())
    guard (list.priors[typed] ?? 0) < (list.priors[start] ?? 0) - 1.7 else { return nil }
    return ProperNames.form(of: start, after: "", english: true).map { $0 + "'s" }
  }

  private func whole(_ word: String, before: String, following: String?, penalty: [Float], english: Bool) -> String {
    let plain = FrequencyLexicon.plain(word)
    if lexicons.contains(where: { $0.accents.accent(of: plain.lowercased()) != nil }) {
      let accent = accent(of: plain, before: before, following: following, previous: nil, penalty: penalty, english: english)
      return accent.flatMap { $0.isSure ? $0.form : nil } ?? plain
    }
    let word = EnglishContraction.whole(word)
    return ProperNames.form(of: word.lowercased(), after: "", english: english) ?? word
  }
  private func isEnglish(_ word: String?) -> Bool {
    word.map { !Self.shared.contains($0) && languageIndex(for: $0).map { lexicons[$0].language } == "en" } ?? false
  }
  // "I'm so": Portuguese has no such endings.
  private static func endsWithContraction(_ before: String) -> Bool {
    let end = before.suffix(4).drop { $0 != "'" && $0 != "’" }.dropFirst()
    return ["m ", "s ", "d ", "t ", "re ", "ve ", "ll "].contains(end.lowercased())
  }
  private static func firstWord(_ following: String?) -> String? { following.map { $0.prefix(while: \.isLetter).lowercased() } }

  // "E" or "é", "its" or "it's"? The words around it decide. Without the next word the odds must be
  // higher, and that word can still change the answer: "ainda está", "ainda esta semana".
  private func accent(of word: String, before: String, following: String?, previous: String?,
                      penalty: [Float], english: Bool) -> (form: String, isSure: Bool, isOpen: Bool)? {
    let typed = word.lowercased(), primary = penalty.firstIndex(of: 0) ?? 0
    guard let index = lexicons.indices.first(where: {
            ($0 == primary || english && lexicons[$0].language == "en") && lexicons[$0].accents.accent(of: typed) != nil
          }), let accent = lexicons[index].accents.accent(of: typed), word.dropFirst() == typed.dropFirst(),
          word == typed || word.first == accent.first || Self.startsSentence(after: before) else { return nil }
    let list = lexicons[index], isEnglishWord = list.language == "en"
    let form = word == typed ? accent : accent.prefix(1).uppercased() + accent.dropFirst()
    // "Ai que dor" and "ai ai" are cries. The next word shows them, so the word waits for it.
    if typed == "ai", !isEnglishWord, before.last(where: { $0 != " " }).map({ !$0.isLetter && !$0.isNumber }) ?? true {
      guard let next = Self.firstWord(following) else { return (form, false, true) }
      if ["que", "ai"].contains(next) { return nil }
    }
    // English has "a", "as" and "to" too.
    if !isEnglishWord, languageIndex(for: typed) != index, isEnglish(previous) || isEnglish(Self.firstWord(following)) { return nil }
    let odds = list.accents.odds(of: typed, before: before, following: following)
    let isSure = odds >= (following == nil ? 100 : isEnglishWord ? 60 : 40) ||
      odds >= 0 && PortugueseAccent.contextual(typed, before: before, in: list) == accent
    return (form, isSure, following == nil || !isSure && odds >= 0)
  }

  // A finger that misses A or Z can hit Shift: "it wS" is "it was", and "you Nd me" is "you and me".
  private func hiddenByShift(_ word: String, before: String, penalty: [Float]) -> String? {
    let parts = word.split(omittingEmptySubsequences: false, whereSeparator: \.isUppercase)
    guard parts.count == 2, word.count > 1 else { return nil }
    let start = parts[0].lowercased(), typed = word.lowercased()
    // "5 mL" has a unit.
    if start.isEmpty ? Self.startsSentence(after: before) : before.last(where: { $0 != " " })?.isNumber == true { return nil }
    let best = { (letters: String) in
      zip(lexicons, penalty).compactMap { list, penalty in
        list.forms(of: letters)?.first.map { (form: $0, score: (list.priors[$0] ?? 0) - penalty) }
      }.max { $0.score < $1.score }
    }
    // A list has the typed word too, also as a chat word: "Mor", "Migo". Then the other word must be 1,000 times as frequent.
    let stay = zip(lexicons, penalty).compactMap { list, penalty in list.priors[typed].map { $0 - penalty } }.max().map { $0 + 3 } ?? 0
    guard let hidden = ["a", "z"].compactMap({ best(start + $0 + typed.dropFirst(start.count)) }).max(by: { $0.score < $1.score }),
          // Most words with a capital are names, so "Lex" is not "Alex".
          hidden.score >= (start.isEmpty ? max(4.7, stay) : 4) else { return nil }
    return hidden.form
  }

  // A finger can hit Space by mistake: "me sagem" is "mensagem". `before` is the text before the two words.
  func joined(_ start: String, _ end: String, doubts: (start: [TapDoubts], space: TapDoubts, end: [TapDoubts]),
              before: String) -> CorrectionChoice? {
    let penalty = penalties(before: before), typed = start.lowercased()
    // Shift shows that a new word starts, and "14 m e" has a unit.
    guard (start + end).allSatisfy({ $0.isASCII && $0.isLetter }), end == end.lowercased(),
          before.last(where: { $0 != " " })?.isNumber != true, let primary = penalty.firstIndex(of: 0),
          let (word, score) = lexicons[primary].joined(typed, end, doubts: doubts, settings: settings),
          score >= settings.unknownFloor - settings.longer * Float(max(0, word.count - 5)),
          isTrusted(word), !RudeWords.contains(word) else { return nil }
    let english = lexicons[primary].language == "en"
    // A part that no list has can be a name, a word of a dictionary or one letter of a chat.
    let other = { (part: String, before: String) -> Float in
      if part.count == 1 { return english && "tsmd".contains(part) ? 0 : (english ? "urnk" : "qpdnct").contains(part) ? 5.5 : 4 }
      return ProperNames.form(of: part, after: before, english: english) != nil ? 4.5 : isWord(part) ? 2 : 0
    }
    let first = (typed, doubts.start, other(typed, before)), second = (end, doubts.end, other(end, before + start + " "))
    let pair = zip(lexicons, penalty).map { list, penalty in list.pair(first, second) - penalty }.max() ?? 0
    guard score - pair >= settings.tapMargin else { return nil }
    let form = whole(word, before: before, following: nil, penalty: penalty, english: english)
    return CorrectionChoice(candidates: [start.first?.isUppercase == true ? form.prefix(1).uppercased() + form.dropFirst() : form],
                            automatic: true, fromTaps: true)
  }

  // The letters around a typed apostrophe can have a slip: "don'y", "we'r".
  private func contraction(_ word: String, doubts: [TapDoubts]) -> CorrectionChoice? {
    let typed = Array(word.lowercased().replacingOccurrences(of: "’", with: "'"))
    guard let place = typed.firstIndex(of: "'"), let list = lexicons.first(where: { $0.language == "en" }) else { return nil }
    let end = String(typed[(place + 1)...])
    // "Sue's" is not "she's".
    if end.isEmpty || ["s", "d", "ll"].contains(end) && isKnown(String(typed[..<place])) { return nil }
    let near = EnglishContraction.all.compactMap { key, form -> (form: String, cost: Float, score: Float)? in
      let intended = Array(form.lowercased())
      guard 0...1 ~= intended.count - typed.count, intended[place] == "'" else { return nil }
      let cost = cost(typed: typed, intended: intended, doubts: doubts)
      return cost > 3 ? nil : (form, cost, (list.contractions[key] ?? 0) - cost)
    }
    guard let best = near.max(by: { $0.score < $1.score }), !near.contains(where: { $0.cost == 0 }) else { return nil }
    let form = word.first?.isUppercase == true ? best.form.prefix(1).uppercased() + best.form.dropFirst() : best.form
    return CorrectionChoice(candidates: [form], automatic: true, fromTaps: true)
  }

  // Restores only the accents, part by part: "terca-feira", "faze-lo", "nao/sim".
  private func compound(_ word: String, before: String) -> CorrectionChoice {
    var choice = CorrectionChoice(candidates: [], automatic: false)
    guard word.allSatisfy(\.isASCII), let list = penalties(before: before).firstIndex(of: 0).map({ lexicons[$0] }),
          list.language == "pt_BR" else { return choice }
    var result = ""
    for part in word.split(whereSeparator: TypingCorrection.isJoint) {
      let rest = word[part.endIndex...], typed = part.lowercased()
      let clitic = rest.first == "-" ? rest.dropFirst().lowercased() : ""
      var accent = PortugueseAccent.verb(typed, before: clitic, in: list)
      if accent == nil, typed.count > 2, list.accents.accent(of: typed) == nil {
        accent = ProperNames.form(of: typed, after: "", english: false)
          ?? missingAccent(typed, in: list, stay: list.priors[typed] ?? 0, before: "", following: "").map(\.form)
      }
      result += accent.map { part.first?.isUppercase == true ? $0.prefix(1).uppercased() + $0.dropFirst() : $0 } ?? String(part)
      result += rest.prefix(1)
    }
    if result != word { choice = CorrectionChoice(candidates: [result], automatic: true, contextualAccent: true) }
    return choice
  }

  private func rank(_ word: String, before: String, following: String?, doubts: [TapDoubts], penalty: [Float],
                    previous: String?, english: Bool, isName: Bool) -> CorrectionChoice? {
    let typed = word.lowercased()
    let typedCharacters = Array(typed)
    let capitalised = word.first?.isUppercase == true
    let match = { (value: String) in capitalised ? value.prefix(1).uppercased() + value.dropFirst() : value }
    let list = lexicons[penalty.firstIndex(of: 0) ?? 0]
    // The start of a text can have a word of the other language: "i think", "o carro". The next word decides.
    if typed.count == 1, !"aeio".contains(typed) || following != nil || !isOpen(before),
       let letter = doubts.first.flatMap({ letter(typed, doubts: $0, before: before, in: list) }) {
      return CorrectionChoice(candidates: [match(letter)], automatic: true, fromTaps: true)
    }
    // "I" can start a text in any language of the keyboard, and the next word shows if it is "i" in
    // Portuguese. Inside a text, only the words before it show that it is English: "fui lá i voltei".
    var isEnglishForm = english
    if typed == "i" {
      let startsText = !before.contains(where: \.isLetter)
      isEnglishForm = startsText ? english || following == nil : english && (isEnglish(previous) || Self.endsWithContraction(before) ||
        penalties(before: before).firstIndex(of: 0).map { lexicons[$0].language == "en" } == true)
    }
    if let form = EnglishContraction.form(of: typed, english: isEnglishForm) {
      return CorrectionChoice(candidates: [match(form)], automatic: true)
    }
    guard typed.count > 1 else {
      return CorrectionChoice(candidates: typed == "e" && !english ? [match("é")] : [], automatic: false)
    }
    if let words = Self.joined[typed] { return CorrectionChoice(candidates: [match(words)], automatic: true) }
    var stay: Float = -.infinity
    for (index, lexicon) in lexicons.enumerated() {
      if let prior = lexicon.priors[typed] { stay = max(stay, prior - penalty[index]) }
    }
    // The lists hold few names, and a name must not become a similar word.
    if isName { stay = max(stay, 4.5) }
    var listed = stay > -.infinity
    let accepted = !listed && (validate?(word, list.language) == true || list.language == "pt_BR" && isNewVerb(typed))
    let floor = settings.unknownFloor - settings.longer * Float(max(0, typed.count - 5))
    // The dictionary of the other language counts less, like its list.
    if !listed { stay = accepted ? settings.validFloor : isWord(word) ? settings.validFloor - settings.secondaryLanguage : floor }

    // Every edit of the plain form reaches the words with accents too.
    let plain = Array(FrequencyLexicon.plain(typed))
    var meant = doubts.count == plain.count ? Self.meant(plain, doubts: doubts) : [:]
    let isMeant = { (word: String) in meant[FrequencyLexicon.plain(word)] != nil }
    var keys = Set(meant.keys).union([String(plain)])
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
        guard let words = lexicon.forms(of: key) else { continue }
        // The list has "don" for "don't".
        for candidate in words where candidate != typed && !(english && EnglishContraction.isPiece(candidate)) {
          guard let prior = lexicon.priors[candidate] else { continue }
          let channel = costs[candidate] ?? cost(typed: typedCharacters, intended: Array(candidate), doubts: doubts)
          costs[candidate] = channel
          best[candidate] = max(best[candidate] ?? -.infinity, prior - penalty[index] - channel)
        }
      }
    }
    // "Shouldmt" is "shouldn't", and "ots raining" is "it's raining".
    let contraction = { (word: String) -> String? in
      if let form = EnglishContraction.form(of: word, english: english) { return form }
      guard english, let form = accent(of: word, before: before, following: following, previous: previous, penalty: penalty,
                                       english: true) else { return nil }
      return form.isSure && form.form.contains("'") ? form.form : nil
    }
    for (word, prior) in english ? list.contractions : [:] where word != typed && keys.contains(word) && contraction(word) != nil {
      let channel = cost(typed: typedCharacters, intended: Array(word), doubts: doubts)
      costs[word] = channel; best[word] = prior - channel
    }
    if !listed, !accepted, typedCharacters.count >= 3, typedCharacters == plain,
       let index = lexicons.firstIndex(where: { $0.language == "en" }) {
      rankEnglish(typedCharacters, before: before, list: lexicons[index],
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
    if !meant.isEmpty {
      // The usual next words need less evidence.
      let hints = list.spellingHints(after: Self.hintWords(before))
      if hints[typed[...]] == nil { for word in best.keys where isMeant(word) && hints[word[...]] != nil { best[word]! += 2 } }
      // The lists end at 50,000 words. The system dictionary has more.
      if !listed, !accepted, typed.count > 3, best.values.max() ?? 0 < settings.margin {
        let near = meant.sorted { $0.value < $1.value }
        if let (word, cost) = near.prefix(4).first(where: { validate?($0.key, list.language) == true })
          ?? near.prefix(2).lazy.compactMap({ letters, cost in rareAccent(letters).map { ($0, cost) } }).first {
          best[word] = settings.validFloor - 0.5 - cost; costs[word] = cost
        }
      }
    }
    let isLong = typed.count > 6
    // The lists also hold typing errors, such as "untill" and "quizer". The right word is much more frequent.
    if listed, !isName, stay < 3.7, typed.count > 2, validate != nil {
      let words = list.separated(typedCharacters, isListed: true, settings: settings)
      let isError = best.max { $0.value < $1.value }.map { word, score in
        let error = costs[word] ?? 0
        // Many people write "talkin".
        return score + error - stay >= settings.errorRatio - (isLong ? 0.5 : 0) && error <= (isLong ? 4.3 : 3.3) &&
          word != typed + "g" && isWord(word)
      } ?? false
      if words != nil || isError || isLong && hasOtherDoubleLetters(typed, in: list, stay: stay), !isKnown(word) {
        listed = false; stay = floor
      }
    }
    if !listed, !accepted, !isName, typed.count > 3 {
      let isClose = (best.values.max() ?? -.infinity) - floor >= settings.margin
      var far: [String: Float] = [:]
      if let (words, score, isTap) = list.separated(typedCharacters, isListed: false, doubts: doubts, settings: settings) {
        far[words] = score
        if isTap, !doubts.isEmpty { meant[words] = 0 }
      }
      for base in typed.count > 3 && !isClose ? list.similar(to: String(plain)) : [] {
        guard let candidate = list.forms(of: base)?.first, best[candidate] == nil, let prior = list.priors[candidate] else { continue }
        far[candidate] = prior - cost(typed: typedCharacters, intended: Array(candidate), doubts: doubts)
      }
      far = far.filter { $0.value - floor >= settings.margin }
      if !far.isEmpty, !isKnown(word) { best.merge(far) { max($0, $1) } }
    }
    let ranked = best.sorted { $0.value != $1.value ? $0.value > $1.value : $0.key < $1.key }
    let isVerb = word == typed && isFirstPersonVerb(typed, after: before)
    let near = Array(ranked.lazy.filter { $0.value >= stay - settings.offerRange && isTrusted($0.key) }.prefix(3))
    let offered = Array(near.filter { !RudeWords.contains($0.key) }.prefix(2))
    // Context can promote an accent variant, never a different spelling.
    // Leave capitals (including names), mixed case and explicit accents alone.
    if word == typed, typedCharacters == plain,
       let primary = lexicons.indices.first(where: { penalty[$0] == 0 }),
       lexicons[primary].language == "pt_BR",
       let variants = lexicons[primary].forms(of: typed),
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
    // "Don" and "dont" are both "don't".
    let candidates = offered.map { match(contraction($0.key) ?? (english ? EnglishContraction.whole($0.key) : $0.key)) }
      .reduce(into: [String]()) { if !$0.contains($1) { $0.append($1) } }
    let sentenceStart = Self.startsSentence(after: before)
    // Where the fingers landed says as much as the lists. A name needs the full lead.
    let fromTaps = offered.first.map { isMeant($0.key) } ?? false
    let margin = fromTaps && !capitalised ? listed ? settings.listedMargin : settings.tapMargin : settings.margin
    // After one English word the text can go on in English: "I ate".
    let required = margin + (typedCharacters.count <= 3 && !fromTaps ? settings.shortMargin : 0) +
      (english && list.language != "en" ? 1 : 0)
    // A tap near a border also says more than the dictionary, which has many rare words.
    let least = (accepted && fromTaps ? min(stay, 2) : stay) + required
    // An unlisted capitalised word inside a sentence is probably a name. A slip
    // in a word that is never offered must not become a different word.
    // A short word, or one without a vowel, that no list has is often an abbreviation: "kk", "mn", "dms".
    // Only a usual slip of the finger changes it.
    let isAbbreviation = !listed && (plain.count <= 3 || !plain.contains(where: "aeiou".contains)) && !fromTaps &&
      offered.first.map { Self.isSlip(plain, to: $0.key) } != true
    let automatic = offered.first.map { $0.value >= least && $0.key == near.first?.key } ?? false && !isAbbreviation &&
      !(isVerb && offered.first.map { FrequencyLexicon.plain($0.key) == typed } == true) &&
      !(capitalised && !sentenceStart && !listed && !fromTaps) &&
      // An accent needs a long press, so a word with one is typed with care: "obrigadão" is not "obrigado", and "tô" is not "to".
      (typedCharacters == plain || !lexicons.contains { ($0.priors[typed] ?? 0) >= 3.5 } &&
        offered.first.map { (costs[$0.key] ?? ($0.key.filter { $0 != " " } == typed ? 0 : 9)) <= 2.5 } == true)
    // Many people leave the accents out, and the lists count their words too.
    // So a missing accent needs less evidence than a different letter does.
    // "O notebook nao" goes on in Portuguese, but "I ate" does not.
    let isEnglishWord = english && (previous == "i" || lexicons.contains { $0.language == "en" && ($0.priors[typed] ?? 0) >= 3.9 })
    if typedCharacters == plain, !isEnglishWord, list.language == "pt_BR",
       // "La Paz" and "De Niro" are names.
       !capitalised || sentenceStart || typed.count > 3,
       // The system dictionary also accepts "negocio", which is a rare form of a verb.
       let (accent, isSure) = missingAccent(typed, in: list, stay: accepted ? 2.1 : stay, before: before, following: following),
       // "Mao" is "mão", but "não" if the finger landed near N.
       !(automatic && fromTaps && offered.first.map { $0.value >= (best[accent] ?? 2.1) + margin } == true),
       !automatic || accent != offered.first?.key || !TypingCorrection.canAutomaticallyReplace(word, with: match(accent)) {
      // The first words of a text do not always show its language: "So what" or "Só isso".
      let isOpen = languageIndex(for: typed).map { lexicons[$0].language } == "en" &&
        votes(before: before)[penalty.firstIndex(of: 0) ?? 0] == 0
      let isEnglishStart = isEnglish(Self.firstWord(following)) || typed == "so" && following == ","
      guard isSure, !isOpen || following != nil && !isEnglishStart else {
        return CorrectionChoice(candidates: candidates, automatic: false, waits: following == nil)
      }
      let others = candidates.filter { $0 != match(accent) }.prefix(1)
      return CorrectionChoice(candidates: [match(accent)] + others, automatic: true, contextualAccent: true)
    }
    return CorrectionChoice(candidates: candidates, automatic: automatic, fromTaps: fromTaps)
  }

  // The same letters in another order, one letter from the key beside the right one, one vowel for another, or a
  // letter that is not there: "teh", "bsm", "im", "voc". Two taps on the key beside the right one count
  // too: "fwwl". The marks do not count. Two letters without a vowel show too little: "kk", "np".
  private static func isSlip(_ typed: [Character], to candidate: String) -> Bool {
    let intended = Array(FrequencyLexicon.plain(candidate).filter(\.isLetter)), isVowel = { (letter: Character) in "aeiou".contains(letter) }
    if intended.count == typed.count + 1, typed.count > 2, typed.contains(where: isVowel) {
      return intended.indices.contains { index in var letters = intended; letters.remove(at: index); return letters == typed }
    }
    guard intended.count == typed.count else { return false }
    let wrong = typed.indices.filter { typed[$0] != intended[$0] }
    if wrong.isEmpty || typed.sorted() == intended.sorted() { return true }
    guard let first = wrong.first, wrong.allSatisfy({ Qwerty.neighbours[typed[$0]]?.contains(intended[$0]) == true })
            || wrong.count == 1 && isVowel(typed[first]) && isVowel(intended[first]) else { return false }
    if wrong.count == 1 { return typed.count > 2 || typed.contains(where: isVowel) }
    return typed.count > 3 && wrong == [first, first + 1] && typed[first] == typed[first + 1] && intended[first] == intended[first + 1]
  }

  // "Eu medico" and "eu publico": after its subject the plain form is a verb, if a list has "medicar".
  private func isFirstPersonVerb(_ typed: String, after before: String) -> Bool {
    typed.count > 4 && PortugueseAccent.isFirstPerson(typed, after: before) &&
      lexicons.contains { $0.language == "pt_BR" && $0.priors[typed.dropLast() + "ar"] != nil }
  }

  // A letter alone is rare, but for the words "a", "e", "o" and "I".
  private func letter(_ typed: String, doubts: TapDoubts, before: String, in list: FrequencyLexicon) -> String? {
    let isEnglish = list.language == "en", words = isEnglish ? "ai" : "aeo"
    guard !words.contains(typed) else { return nil }
    let hints = list.spellingHints(after: Self.hintWords(before))
    let bonus = { (word: String) -> Float in hints[word[...]] == nil ? 0 : 2 }
    let scores = doubts.filter { words.contains($0.key) }.map { letter, cost in
      (letter: String(letter), score: (list.priors[String(letter)] ?? 0) + bonus(String(letter)) - cost)
    }
    let chat = (isEnglish ? Self.englishChat : Self.portugueseChat)[typed]
    let stay = chat.map { prior, words in prior + (words.map(bonus).max() ?? 0) } ?? 3
    guard let best = scores.max(by: { $0.score < $1.score }), best.score - stay >= settings.tapMargin else { return nil }
    return EnglishContraction.whole(best.letter)
  }
  // The words that people write as one letter in a chat.
  private static let englishChat: [String: (prior: Float, words: [String])] = ["u": (5.5, ["you"]), "k": (4.5, [])]
  private static let portugueseChat: [String: (prior: Float, words: [String])] = [
    "q": (5.5, ["que"]), "p": (5.5, ["para", "pra"]), "d": (5.5, ["de"]), "s": (4, []), "k": (4, [])
  ]

  // What the fingers can have meant, if they missed one key or more: "ame" can be "and". The values are the costs.
  static func meant(_ typed: [Character], doubts: [TapDoubts]) -> [String: Float] {
    var words = [(letters: typed, cost: Float(0))]
    for (i, doubts) in doubts.enumerated() where !doubts.isEmpty {
      words += doubts.filter { $0.key != " " }.flatMap { letter, cost in
        words.filter { $0.cost + cost < 6 }.map { word in
          var letters = word.letters; letters[i] = letter; return (letters, word.cost + cost)
        }
      }
      if words.count > 48 { words = Array(words.sorted { $0.cost < $1.cost }.prefix(48)) }
    }
    var costs = Dictionary(words.map { (String($0.letters), $0.cost) }, uniquingKeysWith: { min($0, $1) })
    costs[String(typed)] = nil
    return costs
  }

  // People make verbs from nouns and from English words: "maratonar", "printei", "commitando", "stalkear".
  private func isNewVerb(_ typed: String) -> Bool {
    Self.verbEndings.contains { ending in
      guard typed.hasSuffix(ending) else { return false }
      let stem = String(typed.dropLast(ending.count))
      return Self.newStems.contains(stem) || lexicons.contains { list in
        let words = list.language == "en" ? [stem, stem.last == "e" ? String(stem.dropLast()) : ""] : [stem + "a"]
        return words.contains { $0.count > (list.language == "en" ? 4 : 5) && (list.priors[$0] ?? 0) >= 3 }
      }
    }
  }
  private static let verbEndings = ["ar", "ando", "ado", "ada", "ados", "adas", "ei", "ou", "amos", "aram", "ava", "avam"]
  private static let newStems: Set<String> = ["bug", "cod", "farm", "flop", "hack", "hacke", "lag", "log", "sext", "tret"]

  // A dictionary has the word, also as a name or in the other language: "frontend".
  private func isKnown(_ word: String) -> Bool {
    guard let validate else { return false }
    let name = word.prefix(1).uppercased() + word.dropFirst()
    return isWord(word) || lexicons.contains { validate(name, $0.language) } || validate(word, "en_GB")
  }
  private func isWord(_ word: String) -> Bool { lexicons.contains { validate?(word, $0.language) == true } }
  // The rare words of the lists can be typing errors: "opnião".
  private func isTrusted(_ word: String) -> Bool {
    validate == nil || word.contains(" ") ||
      lexicons.contains { ($0.priors[word] ?? 0) >= 3.5 || $0.contractions[word] != nil } || isKnown(word)
  }
  // "Tommorow" and "tomorrow" have the same letters, but for the double ones.
  private func hasOtherDoubleLetters(_ typed: String, in list: FrequencyLexicon, stay: Float) -> Bool {
    let single = { (word: String) in word.reduce(into: "") { if $0.last != $1 { $0.append($1) } } }, letters = single(typed)
    return list.similar(to: typed).contains { $0 != typed && single($0) == letters && (list.priors[$0] ?? 0) > stay + 1 }
  }

  // The form with an accent, and if it is sure without the next word.
  private func missingAccent(_ typed: String, in list: FrequencyLexicon, stay: Float, before: String,
                             following: String?) -> (form: String, isSure: Bool)? {
    if list.accents.accent(of: typed) != nil || ProperNames.isOrdinary(typed, after: before) ||
        isFirstPersonVerb(typed, after: before) { return nil }
    guard let forms = list.forms(of: typed) else {
      return lexicons.contains { $0.priors[typed] != nil } ? nil : rareAccent(typed).map { ($0, true) }
    }
    guard let accent = forms.first, accent != typed, let prior = list.priors[accent], isTrusted(accent),
          prior - settings.accentDrop - stay >= settings.accentMargin,
          // "Avó" and "avô" are equally likely.
          forms.dropFirst().allSatisfy({ $0 == typed || list.priors[$0]! < prior - 0.5 }),
          // "Eu deposito", but "o depósito".
          !(PortugueseAccent.isFirstPerson(typed, after: before) && validate?(typed, "pt_BR") == true) else { return nil }
    // No word before or after it shows which noun it is.
    if PortugueseAccent.isNoun(typed) { return (accent, false) }
    switch PortugueseAccent.isMissing(from: typed, before: before, following: Self.firstWord(following)) {
    case true?: return (accent, true)
    case false?: return nil
    case nil: return (accent, false)
    }
  }

  // The lists end at 50,000 words. The system dictionary knows the accent of a rarer
  // word, such as "ortográfico". One question takes 0.1 ms, but its guesses take 15 ms.
  private func rareAccent(_ typed: String) -> String? {
    guard let validate, typed.count > 4 else { return nil }
    let isWord = { (word: String) in validate(word.prefix(1).uppercased() + word.dropFirst(), "pt_BR") }
    var letters = Array(typed)
    // These can have two marks: "organização", "abençoarão".
    for (end, accented) in [("cao", "ção"), ("coes", "ções"), ("ao", "ão"), ("oes", "ões")] where typed.hasSuffix(end) {
      let word = String(typed.dropLast(end.count)) + accented
      if isWord(word) { return word }
      letters = Array(word)
    }
    let found = letters.indices.compactMap { index -> (word: String, end: ArraySlice<Character>)? in
      // The first mark is the Brazilian one: "anêmico", not "anémico".
      (Self.marks[letters[index]] ?? []).lazy.map { mark in
        var word = letters; word[index] = mark; return (String(word), letters[index...])
      }.first { isWord($0.word) }
    }
    guard found.count == 1, let (word, end) = found.first, FrequencyLexicon.modern(word) != typed else { return nil }
    guard isWord(typed) else { return word }
    // The plain form is a word too. It stays before a European or old form such as "exportámos" and
    // "fôro", but "recíproca", "passíveis" and "admitirá" are more probable than the verbs without an accent.
    guard validate(typed, "pt_BR"), end.first != "c" else { return nil }
    return end.dropFirst().filter("aeiou".contains).count > 1 || typed.hasSuffix("ra") && end.count == 1 ? word : nil
  }
  private static let marks: [Character: [Character]] = [
    "a": ["â", "á", "ã"], "c": ["ç"], "e": ["ê", "é"], "i": ["í"], "o": ["ô", "ó", "õ"], "u": ["ú"]
  ]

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
                           primary: Bool, scores: inout [String: Float], costs: inout [String: Float]) {
    let words = Self.recentWords(before)
    let last = words.last ?? ""
    // A single strong cue, including “I”, can start an English message
    // before the keyboard has enough evidence to switch its primary list.
    guard primary || languageIndex(for: last).map({ lexicons[$0].language == "en" }) == true else { return }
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
    if typed.count == 4 {
      for (candidate, cues) in Self.informalCues where cues.contains(last) {
        guard let prior = list.priors[candidate], Qwerty.missedTap(typed, Array(candidate)) else { continue }
        let error = settings.neighbour + settings.doubled
        scores[candidate] = prior - error
        costs[candidate] = error
      }
    }
    guard let top = scores.values.max() else { return }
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
  }

  // Weighted Damerau-Levenshtein distance from the intended word to the typed word.
  func cost(typed: [Character], intended: [Character], doubts: [TapDoubts] = []) -> Float {
    let n = typed.count, m = intended.count, typedPlain = typed.map(plain), intendedPlain = intended.map(plain)
    var d = Array(repeating: Array(repeating: Float(0), count: m + 1), count: n + 1)
    let insert = typed.indices.map { insertCost(typedPlain, $0) }, delete = intended.indices.map { deleteCost(intended, $0) }
    func substitute(_ i: Int, _ j: Int) -> Float {
      if typed[i] == intended[j] { return 0 }
      let a = typedPlain[i], b = intendedPlain[j]
      if a == b { return typed[i] == a ? settings.accentDrop : intended[j] == b ? settings.accentAdded : settings.accentWrong }
      let slip = (Qwerty.neighbours[a]?.contains(b) == true ? settings.neighbour : settings.substitution) +
        (i + j == 0 ? settings.firstLetter : 0)
      return min(slip, i < doubts.count ? doubts[i][b] ?? slip : slip)
    }
    for i in stride(from: 1, through: n, by: 1) { d[i][0] = d[i - 1][0] + insert[i - 1] }
    for j in stride(from: 1, through: m, by: 1) { d[0][j] = d[0][j - 1] + delete[j - 1] }
    guard n > 0, m > 0 else { return d[n][m] }
    for i in 1...n {
      for j in 1...m {
        d[i][j] = min(d[i - 1][j] + insert[i - 1], d[i][j - 1] + delete[j - 1], d[i - 1][j - 1] + substitute(i - 1, j - 1))
        // The two letters can lack their marks too: "tambme".
        if i > 1, j > 1, typedPlain[i - 1] == intendedPlain[j - 2], typedPlain[i - 2] == intendedPlain[j - 1] {
          d[i][j] = min(d[i][j], d[i - 2][j - 2] + settings.transposition + substitute(i - 1, j - 2) + substitute(i - 2, j - 1))
        }
      }
    }
    // Who leaves out one mark leaves out all of them: "licap" is "lição".
    let marks = typed == typedPlain ? intended.indices.filter { intended[$0] != intendedPlain[$0] }.count : 0
    return d[n][m] - settings.accentDrop * Float(max(0, marks - 1))
  }

  static let letters = Array("abcdefghijklmnopqrstuvwxyz")

  // One lookup is much faster than folding each letter of each candidate.
  private static let plainLetters = Dictionary(uniqueKeysWithValues: [
    ("a" as Character, "áàâãäå"), ("e", "éèêëęėē"), ("i", "íìîïįī"), ("o", "óòôõöøō"), ("u", "úùûüū"), ("c", "ç"), ("n", "ñ")
  ].flatMap { plain, marked in marked.map { ($0, plain) } })
  private func plain(_ letter: Character) -> Character { Self.plainLetters[letter] ?? letter }
  private func insertCost(_ typed: [Character], _ i: Int) -> Float {
    let around = [i > 0 ? typed[i - 1] : nil, i + 1 < typed.count ? typed[i + 1] : nil].compactMap { $0 }
    return around.contains(typed[i]) || around.contains(where: { Qwerty.neighbours[$0]?.contains(typed[i]) == true })
      ? settings.doubled : settings.insertion
  }
  private func deleteCost(_ intended: [Character], _ j: Int) -> Float {
    let doubled = (j > 0 && intended[j - 1] == intended[j]) || (j + 1 < intended.count && intended[j + 1] == intended[j])
    return doubled ? min(settings.doubled, settings.deletion) : settings.deletion
  }
}

// People type these English words without the apostrophe. The lists have no
// apostrophes, so the ranker would choose another word: "wasnt" gave "want".
enum EnglishContraction {
  private static func table(_ words: String) -> [String: String] {
    Dictionary(uniqueKeysWithValues: words.split(separator: " ").map {
      ($0.filter { $0 != "'" }.lowercased(), String($0))
    })
  }
  // The letters have no other meaning in the two languages.
  private static let certain = table("""
    don't doesn't didn't isn't aren't wasn't weren't hasn't haven't hadn't couldn't wouldn't shouldn't mustn't \
    needn't could've should've would've might've must've you're you'll you've you'd they're they'll they've they'd \
    we've he'd it'll it'd that's that'll that'd there's there'll there'd this'll here's where's where'd who'll who'd \
    who've what're what'll what'd how'd how've why'd o'clock y'all y'know ma'am
    """)
  private static let english = table("I I'm I've can't won't ain't he's she's what's who's how's when's")
  // The plural has other letters: "my wifes car", "todays news".
  private static let possessive = table("""
    anybody's anyone's army's baby's body's century's children's city's company's country's county's daddy's enemy's \
    everybody's everyone's everything's family's lady's life's men's mommy's nobody's nothing's party's somebody's \
    someone's something's story's today's tonight's wife's woman's women's
    """)
  // Also common words: "its", "were". The words around them decide, see AccentWeights-en.tsv.
  private static let ambiguous = table("I'd I'll it's we'd let's we're we'll she'll he'll she'd")
  // The lists split "didn't" into "didn" and "t".
  private static let pieces: Set<String> = [
    "ain", "aren", "couldn", "didn", "doesn", "don", "hadn", "hasn", "haven", "isn", "mustn", "needn", "shouldn", "wasn",
    "weren", "wouldn"
  ]

  static func form(of word: String, english isEnglish: Bool) -> String? {
    certain[word] ?? (isEnglish ? english[word] ?? possessive[word] : nil)
  }

  static let all = [certain, english, possessive, ambiguous].reduce([:]) { $0.merging($1) { first, _ in first } }
    .filter { $0.value.contains("'") }

  // The lists split "you're" into "you" and "re". The second part tells how often it follows the first one.
  static func priors(in list: [String: Float]) -> [String: Float] {
    Dictionary(uniqueKeysWithValues: all.compactMap { word, form in
      let parts = form.lowercased().split(separator: "'").map(String.init)
      guard parts.count == 2, let prior = list[parts[0]] else { return nil }
      return (word, prior - (possessive[word] != nil ? 1.5 : ["t": 0, "ll": 1.4, "ve": 1.4, "d": 1.8][parts[1]] ?? 0.8))
    })
  }

  static func isPiece(_ word: String) -> Bool { pieces.contains(word) || ["ll", "re", "ve"].contains(word) }
  static func whole(_ word: String) -> String {
    form(of: word, english: true) ?? (pieces.contains(word) ? word + "'t" : word)
  }
}

// Names, places, days and brands with no other common meaning. People type them
// in small letters, and the lists hold them in small letters too.
enum ProperNames {
  private static func table(_ names: String) -> [String: String] {
    Dictionary(names.split(separator: " ").map { ($0.lowercased(), String($0)) }, uniquingKeysWith: { first, _ in first })
  }
  // "Joao" finds "João", but not when the plain form is a name too.
  private static func withoutAccents(_ names: [String: String]) -> [String: String] {
    Dictionary(names.compactMap { key, name in
      let base = FrequencyLexicon.plain(key)
      return names[base] == nil ? (base, name) : nil
    }, uniquingKeysWith: { min($0, $1) })
  }
  private static let shared = table("""
    Adriana Alan Alessandra Alex Alexandre Alice Aline Amanda Ana Anderson André Antônio Araújo Arthur Beatriz \
    Bernardo Bianca Bruna Bruno Caio Camila Carla Carlos Carolina Cecília Célia César Charles Cláudia Cláudio \
    Cristiano Cristina Daniel Daniela Davi David Débora Diego Diogo Douglas Edson Eduarda Eduardo Eliane Elisa \
    Emerson Érica Eva Everton Fabiana Fábio Fabrício Felipe Fernanda Fernando Flávia Flávio Francisco Gabriel \
    Gabriela Geraldo Giovanna Guilherme Gustavo Heitor Helena Heloísa Henrique Hugo Igor Isabel Isabela Isabella \
    Israel Ivan Jean Jéssica Jessica Joana João Joaquim Jonas Jonathan Jorge José Juliana Júlia Júlio Kevin Lara \
    Larissa Laura Leandro Leonardo Letícia Lívia Luana Lucas Lúcia Luciana Luís Luísa Luiz Luiza Manoel Manuel \
    Manuela Marcela Marcelo Márcia Márcio Marcos Maria Mariana Mário Mateus Matheus Maurício Melissa Michael \
    Michelle Miguel Milton Moisés Mônica Murilo Natália Natasha Nelson Nicole Osvaldo Otávio Patrícia Patrick Paula \
    Paulo Pedro Priscila Rafael Rafaela Raquel Raul Rebeca Regina Renan Renata Renato Ricardo Richard Rita Robert \
    Roberta Roberto Robson Rodrigo Ronaldo Samuel Sandra Sérgio Simone Sofia Sônia Tatiana Tatiane Teresa Thaís \
    Thiago Tiago Tomás Valentina Vanessa Vera Verônica Vicente Victor Vinicius Vinícius Vitor Viviane Wagner Washington \
    Wellington Wesley William Wilson Yasmin Almeida Andrade Azevedo Barbosa Cardoso Fernandes Ferreira Freitas Gomes \
    Gonçalves Guimarães Lopes Marques Martins Medeiros Melo Mendes Monteiro Moreira Moura Nunes Oliveira Pereira \
    Ribeiro Rodrigues Silva Soares Sousa Souza Teixeira Vieira Bolsonaro Neymar Cristo Deus Jesus Páscoa África \
    Alagoas Alemanha Amazonas América Angola Aracaju Argentina Ásia Austrália Bahia Barcelona Belém Bélgica Berlim \
    Bolívia Boston Brasil Brasília Brazil Califórnia Campinas Canadá Ceará Chicago China Colômbia Copacabana Coreia \
    Cuba Cuiabá Curitiba Egito Equador Espanha Europa Florianópolis França Goiânia Goiás Grécia Guarulhos Holanda \
    Índia Inglaterra Ipanema Irlanda Itália Japão Lisboa Londres Maceió Madri Madrid Manaus Maranhão México Miami \
    Niterói Orlando Paraguai Paraíba Paraná Paris Pernambuco Portugal Roma Rússia Sergipe Sorocaba Suíça \
    Teresina Turquia Ucrânia Uruguai Venezuela Botafogo Corinthians Flamengo Fluminense Grêmio Vasco Berlin Egypt \
    England Europe France Germany Ireland Italy Japan Korea London Rome Scotland Spain Tokyo African American \
    Americans Arabic Asian Brazilian Brazilians British Canadian Chinese Dutch English European French German Greek \
    Indian Italian Japanese Korean Mexican Portuguese Russian Spanish Swedish Monday Tuesday Wednesday Thursday \
    Friday Saturday Sunday January February April June July August September October November December Christmas \
    Easter Halloween AirPods Amazon ChatGPT Facebook GitHub Gmail iCloud iOS iPad iPhone LinkedIn MacBook Microsoft \
    Netflix Samsung Spotify TikTok WhatsApp YouTube AirDrop Bluetooth Canva Dropbox FaceTime Linux Minecraft OpenAI \
    PlayStation Trello WiFi Xbox
    """)
  // Some of these are Portuguese words, or need an accent there.
  private static let english = table("""
    Aaron Abigail Adam Albert Alexander Amy Andre Andrea Andrew Andy Angela Anna Annie Anthony Antonio Ashley Austin \
    Barbara Becky Ben Benjamin Betty Billy Bobby Brandon Brenda Brian Bruce Bryan Caleb Carl Catherine Cecilia Cesar \
    Charlie Charlotte Cheryl Chloe Chris Christina Christine Cindy Clark Claudia Connor Craig Cynthia Dan Danielle \
    Danny Deborah Denise Dennis Derek Diana Diane Donna Dorothy Dylan Eddie Edward Elijah Elizabeth Ella Emily Emma \
    Eric Erica Ethan Eugene Evelyn Fabio Felix Frances Gary George Gerald Greg Gregory Hannah Harold Helen Henry Ian \
    Jacob Jacqueline Jake James Jane Janet Janice Jason Jeff Jeffrey Jennifer Jenny Jeremy Jerry Jesse Jim Joe John \
    Johnny Jordan Joseph Josh Joshua Judy Julia Julie Julio Justin Karen Kate Katherine Kathleen Kathryn Katie Keith \
    Kelly Ken Kenneth Kimberly Kyle Larry Lauren Lawrence Leo Liam Linda Lisa Logan Louis Lucia Lucy Luke Madison \
    Maggie Marcus Margaret Marilyn Mario Martha Martin Mary Matt Matthew Megan Mia Mike Molly Monica Morgan Nancy \
    Natalia Natalie Nathan Neil Nicholas Nina Noah Oliver Olivia Oscar Pamela Patricia Paul Peter Philip Rachel \
    Rebecca Riley Ron Ronald Roy Russell Ryan Sam Samantha Sara Sarah Scott Sean Sergio Sharon Simon Sonia Sophia \
    Stephanie Stephen Steve Steven Susan Taylor Ted Terry Theresa Thomas Tim Timothy Tony Tyler Veronica Victoria \
    Vincent Walter Zoe Davis Einstein Harris Jackson Johnson Kennedy Lewis Obama Shakespeare Williams Africa America \
    Asia Atlanta Australia Brooklyn California Canada Dallas Denver Detroit Florida Hollywood Houston India Mexico \
    Russia Seattle Texas USA Vegas
    """)
  private static let portuguese = table("""
    Android Apple Bia Carol Chico Chile Duda Edu Enem Flórida Gabi Google iFood Instagram Léo Natal Nubank Rafa Twitter \
    Uber USP Zé
    """)

  private static let sharedPlain = withoutAccents(shared)
  private static let portuguesePlain = withoutAccents(portuguese)

  // Names of two or more words, by the last word without accents.
  private static let phrases: [String: [Phrase]] = {
    let names = """
      África do Sul, América Central, América do Norte, América do Sul, América Latina, Angra dos Reis, Arábia \
      Saudita, Atlético Mineiro, Balneário Camboriú, Banco do Brasil, Belo Horizonte, Buenos Aires, Cabo Verde, \
      Caxias do Sul, Coreia do Norte, Coreia do Sul, Costa Rica, Distrito Federal, Duque de Caxias, El Salvador, \
      Espírito Santo, Estados Unidos, Feira de Santana, Foz do Iguaçu, João Pessoa, Mato Grosso, Mato Grosso do Sul, \
      Minas Gerais, Nova Friburgo, Nova Iguaçu, Nova Iorque, Nova York, Nova Zelândia, Novo Hamburgo, País de Gales, \
      Porto Alegre, Porto Rico, Porto Velho, Real Madrid, Reino Unido, Ribeirão Preto, Rio Branco, Rio de Janeiro, \
      Rio Grande do Norte, Rio Grande do Sul, Santa Catarina, Santa Cruz, Santa Maria, Santa Rita, Santo André, \
      Santo Antônio, São Bernardo, São Bernardo do Campo, São Caetano, São Carlos, São Francisco, São Gonçalo, São \
      João, São José, São José dos Campos, São Luís, São Paulo, São Vicente, Vasco da Gama, Vitória da Conquista, \
      Abu Dhabi, Apple Music, Apple Pay, Apple Watch, Beverly Hills, Black Friday, Cape Town, Central America, \
      Central Park, El Paso, European Union, Google Maps, Great Britain, Harry Potter, Hong Kong, Kansas City, Labor \
      Day, Las Vegas, Latin America, Long Island, Los Angeles, Mexico City, Middle East, New Delhi, New England, New \
      Hampshire, New Jersey, New Mexico, New Orleans, New York, New York City, New Zealand, North America, North \
      Carolina, North Dakota, North Korea, Northern Ireland, Palo Alto, Puerto Rico, Rhode Island, Salt Lake City, \
      San Antonio, San Diego, San Francisco, San Jose, Santa Barbara, Santa Monica, Saudi Arabia, Silicon Valley, \
      South Africa, South America, South Carolina, South Dakota, South Korea, Sri Lanka, Star Wars, Super Bowl, Tel \
      Aviv, Times Square, United Kingdom, United Nations, United States, Wall Street, West Virginia, White House, \
      World Cup
      """
    // Also ordinary words: "uma boa vista", "meu porto seguro".
    let ordinary = "Boa Vista, Cabo Frio, Campo Grande, Casa Branca, Juiz de Fora, Ouro Preto, Porto Seguro, Praia Grande, Vila Velha"
    return Dictionary(grouping: names.components(separatedBy: ", ").map { Phrase($0, isOrdinary: false) } +
      ordinary.components(separatedBy: ", ").map { Phrase($0, isOrdinary: true) }) { FrequencyLexicon.plain($0.end).lowercased() }
  }()
  private struct Phrase {
    let start: String, end: String, plainStart: String, isOrdinary: Bool
    init(_ name: String, isOrdinary: Bool) {
      let end = name.split(separator: " ").last ?? ""
      start = String(name.dropLast(end.count)); self.end = String(end); self.isOrdinary = isOrdinary
      plainStart = FrequencyLexicon.plain(start).lowercased()
    }
  }
  private static let indefinite: Set<String> = ["um", "uma", "meu", "minha", "nosso", "nossa", "seu", "sua"]

  // The last word completes the name: "paulo" after "sao " gives ("São ", "Paulo").
  static func phrase(endingWith word: String, after before: String) -> (start: String, end: String)? {
    guard let names = phrases[FrequencyLexicon.plain(word).lowercased()] else { return nil }
    let text = FrequencyLexicon.plain(before.suffix(60).lowercased())
    return names.first { name in
      guard text.hasSuffix(name.plainStart) else { return false }
      let rest = text.dropLast(name.plainStart.count)
      guard rest.last.map({ !$0.isLetter && !$0.isNumber }) ?? true else { return false }
      return !name.isOrdinary || !indefinite.contains(rest.split(separator: " ").last.map(String.init) ?? "")
    }.map { ($0.start, $0.end) }
  }

  // Ordinary words after these: "um deus", "cidade natal", "eu caio".
  private static let ordinary: [String: Set<String>] = [
    "caio": ["eu", "não", "quase", "sempre", "nunca", "já", "se"],
    "deus": ["um", "outro", "algum", "nenhum", "cada"],
    "franca": ["zona", "pessoa", "conversa", "muito", "mais", "bem", "ser", "seja", "sou", "é", "foi", "fui"],
    "marcos": ["os", "dos", "nos", "aos", "dois", "três"],
    "natal": ["cidade", "terra", "país", "casa"]
  ]
  static func isOrdinary(_ word: String, after before: String) -> Bool {
    guard let words = ordinary[word], let last = before.split(whereSeparator: \.isWhitespace).last else { return false }
    return words.contains(last.lowercased())
  }

  static func form(of word: String, after before: String, english isEnglish: Bool) -> String? {
    if let phrase = phrase(endingWith: word, after: before) { return phrase.end }
    if isOrdinary(word, after: before) { return nil }
    if let name = shared[word] ?? (isEnglish ? english : portuguese)[word] { return name }
    guard word.allSatisfy(\.isASCII) else { return nil }
    return sharedPlain[word] ?? (isEnglish ? nil : portuguesePlain[word])
  }
}

// Like the system keyboard, the row and the corrections never offer these
// words. They stay as typed.
enum RudeWords {
  private static let starts = """
    arrombad arsehole asshole babaca bastard bitch blowjob bocet boquet bosta bucet bullshit bund cagad cagand caralh \
    cocksuck cunt cuzã cuzõ dickhead dildo dipshit douche escrot estupr faggot fod fuck horseshit idiot merd motherfuck \
    nigg piroc porn porra punhet puss putar putei rapist retard shit slut titt twat vadia vagabund viada viadi viado wank \
    whore xoxot
    """.split(separator: " ").map(String.init)
  private static let whole = Set("""
    ass badass bicha bichas bichinha bichona boob boobies boobs cabrão cabrões caga cagam cagar cago cagou cague caguei \
    chink chinks cock cocks cu cú cum dick dicks dumbass dyke dykes fag fags homo homos hooker hookers jackass kickass kike \
    piss pissed pissing prick pricks puta putas putinha puto putos rape raped rapes raping smartass spic spics tesão tits \
    tranny xana
    """.split(separator: " ").map(String.init))

  static func contains(_ word: String) -> Bool { whole.contains(word) || starts.contains(where: word.hasPrefix) }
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
    let startsSubject = previous.map(conjunctions.contains) ?? true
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
          let variant = pt.forms(of: word)?.first, variant != word,
          let prior = pt.priors[variant], prior >= 3, prior >= (pt.priors[word] ?? 0) + 0.7,
          variant.dropLast().contains(where: { "áéíóúâêôãõ".contains($0) }) else { return nil }
    if (last == "a" || last == "o"), let previous = words.dropLast().last,
       ["eu", "ele", "ela", "você", "quem", "que", "não"].contains(previous) { return nil }
    return variant
  }

  private static func clause(_ before: String) -> [String] {
    let start = before.lastIndex { !$0.isLetter && $0 != " " }.map { before.index(after: $0) } ?? before.startIndex
    return before[start...].lowercased().split(separator: " ").map(String.init)
  }

  private static let conjunctions: Set<String> = [
    "que", "se", "mas", "e", "quando", "porque", "pq", "como", "onde", "aonde"
  ]
  private static let adverbs: Set<String> = ["já", "ainda", "não", "nunca", "sempre", "só", "também"]
  private static let pronouns: Set<String> = [
    "eu", "ele", "ela", "você", "vc", "gente", "quem", "que", "isso", "isto", "alguém", "ninguém", "me", "te", "se", "lhe"
  ]

  // "Fazer" and "o" give "fazê-lo". The full verb shows the other marks: "comecar" gives "começá-lo".
  static func verb(_ word: String, before pronoun: String, in pt: FrequencyLexicon) -> String? {
    switch pronoun {
    case "lo", "la", "los", "las":
      let stem = pt.forms(of: word + "r")?.first?.dropLast() ?? word[...]
      if stem.hasSuffix("a") { return stem.dropLast() + "á" }
      if stem.hasSuffix("e") { return stem.dropLast() + "ê" }
      if stem.hasSuffix("po") { return stem.dropLast() + "ô" }
      // "Construí-lo", but "abri-lo" and "segui-lo".
      let isHiatus = stem.hasSuffix("i") && stem.dropLast().last.map("aou".contains) == true
      return isHiatus && !stem.hasSuffix("gui") && !stem.hasSuffix("qui") ? stem.dropLast() + "í" : nil
    case "me", "te", "se", "lhe", "lhes", "nos", "vos", "o", "a", "os", "as":
      return ["da": "dá", "de": "dê", "esta": "está", "faca": "faça", "le": "lê", "va": "vá", "ve": "vê"][word]
    // "Pós-graduação": without a hyphen "pos" is "pôs".
    case let next where !next.isEmpty && word == "pos": return "pós"
    default: return nil
    }
  }

  // The plain form of these words is also a verb: "ela copia tudo", "eu publico".
  private static let verbs: Set<String> = [
    "analise", "anuncio", "calculo", "copia", "critica", "critico", "denuncia", "divida", "duvida", "fabrica", "formula",
    "fotografa", "gerencia", "incomodo", "influencia", "liquida", "opera", "pratica", "pratico", "previa", "pronuncia",
    "publica", "publico", "renuncia", "replica", "valida", "vomito"
  ]
  private static let adjectives: Set<String> = ["critica", "liquida", "pratica", "previa", "publica", "valida"]
  // The plain form of these words is a noun too, so the words before it do not show the accent: "a secretaria da escola".
  private static let nouns: Set<String> = ["secretaria", "secretarias"]
  static func isNoun(_ word: String) -> Bool { nouns.contains(word) }
  private static let objects: Set<String> = [
    "o", "a", "os", "as", "um", "uma", "isso", "isto", "aquilo", "tudo", "nada", "esse", "essa", "este", "esta", "esses", "essas",
    "ele", "ela", "eles", "elas", "meu", "minha", "meus", "minhas", "seu", "sua", "seus", "suas", "teu", "tua", "que", "e", "no", "na"
  ]
  static func isFirstPerson(_ word: String, after before: String) -> Bool {
    word.hasSuffix("o") && clause(before).last { !adverbs.contains($0) } == "eu"
  }
  // Nil if only the next word can show it: "copia isso", but "cópia da chave".
  static func isMissing(from word: String, before: String, following: String?) -> Bool? {
    guard verbs.contains(word) else { return true }
    let words = clause(before), subject = words.reversed().drop(while: adverbs.contains)
    guard let head = subject.first else { return words.isEmpty && !word.hasSuffix("o") ? following.map { !objects.contains($0) } : false }
    if word.hasSuffix("o") { return head != "eu" }
    if pronouns.contains(head) || subject.count < words.count { return false }
    if masculine.contains(head) || feminine.contains(head) {
      // "Ela a critica", but "ela fez a crítica".
      return !(head == "a" || head == "o") || !(words.dropLast().last.map(pronouns.contains) ?? false)
    }
    // "A empresa fabrica", but "a vida pública".
    if words.count > 1, !adjectives.contains(word), let first = words.first, masculine.contains(first) || feminine.contains(first) {
      return false
    }
    return following.map { !objects.contains($0) }
  }

  static func preferred(for word: String, before: String, lexicons: [FrequencyLexicon]) -> String? {
    let words = clause(before)
    guard let last = words.last, !nouns.contains(word) else { return nil }
    if let choice = grammaticalChoice(word, words: words, last: last, lexicons: lexicons) { return choice }
    return lexicons.first { $0.language == "pt_BR" }?.contextualVariant(word, after: words)
  }
  static func contextual(_ word: String, before: String, in list: FrequencyLexicon) -> String? {
    list.contextualVariant(word, after: clause(before))
  }

  private static func grammaticalChoice(_ word: String, words: [String], last: String,
                                        lexicons: [FrequencyLexicon]) -> String? {
    let subject = adverbs.contains(last) ? words.dropLast() : words[...]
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
    case "vera":
      return pronouns.contains(last) || adverbs.contains(last) ? "verá" : nil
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
           pt.forms(of: word)?.first?.last == "a",
           singularSubject(subject, hasAdverb: false) { return word }
      }
    }
    return nil
  }
}

// Chooses between two words such as "e" and "é" from the words around them. The
// weights come from film subtitles: mobile/benchmarks/autocorrect/train_accents.py.
struct AccentModel {
  private struct Word { var accent: String, base: Int, evidence: [String: Int] = [:] }
  private var words: [String: Word] = [:]

  // Each row has a plain word, the evidence and 100 * log10 of the odds. The
  // first row of a word has its accented form in place of the evidence.
  init(_ table: String) {
    for row in table[...].fields("\n") {
      let fields = row.fields("\t").map(String.init)
      guard fields.count == 3, let weight = Int(fields[2]) else { continue }
      if fields[1].hasPrefix("=") { words[fields[0]] = Word(accent: String(fields[1].dropFirst()), base: weight) }
      else { words[fields[0]]?.evidence[fields[1]] = weight }
    }
  }

  func accent(of word: String) -> String? { words[word]?.accent }

  // 100 * log10 of the odds that the word needs its accent. `following` is the
  // text after the word, or nil while nobody knows it.
  func odds(of word: String, before: String, following: String?) -> Int {
    guard let word = words[word] else { return 0 }
    return Self.evidence(before: before, following: following).reduce(word.base) { $0 + (word.evidence[$1] ?? 0) }
  }

  private static func evidence(before: String, following: String?) -> [String] {
    let mark = before.lastIndex { !isClausePart($0) }
    let earlier = words(before[(mark.map(before.index(after:)) ?? before.startIndex)...]).suffix(8)
    let keys = earlier.map(key), last = keys.last ?? name(ofMark: mark.map { before[$0] })
    var names = ["<" + last, "<" + (keys.dropLast().last ?? ".") + " " + last]
    if let word = earlier.last {
      names += [2, 3].filter { last.count > $0 }.map { "<*" + last.suffix($0) } + Set(keys.dropLast()).map { "~" + $0 }
      if word.first?.isUppercase == true { names.append("<^") }
    }
    guard let following else { return names + [">"] }
    guard let word = words(following.prefix(while: isClausePart)).first else {
      return names + [">" + name(ofMark: following.first { !isClausePart($0) })]
    }
    let next = key(word)
    names += [">" + next] + [2, 3].filter { next.count > $0 }.map { ">*" + next.suffix($0) }
    return word.first?.isUppercase == true ? names + [">^"] : names
  }
  private static func isClausePart(_ character: Character) -> Bool {
    character.isLetter || character.isNumber || "_-' ’".contains(character)
  }
  private static func words(_ clause: Substring) -> [Substring] {
    clause.split(separator: " ").filter { $0.contains { $0.isLetter || $0.isNumber } }
  }
  private static func key(_ word: Substring) -> String {
    word.first?.isNumber == true ? "0" : FrequencyLexicon.plain(word.lowercased().replacingOccurrences(of: "’", with: "'"))
  }
  private static func name(ofMark mark: Character?) -> String {
    switch mark {
    case ",", ";", ":": ","
    case "?": "?"
    default: "."
    }
  }
}
