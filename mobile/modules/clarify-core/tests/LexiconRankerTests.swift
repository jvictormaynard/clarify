import XCTest
@testable import ClarifyContracts

// Small invented lists. The counts only set the ratios that a test needs.
final class LexiconRankerTests: XCTestCase {
  // The bundled weights, which choose between "esta" and "está", or "its" and "it's".
  private static let weights = bundledWeights("pt"), englishWeights = bundledWeights("en")
  private static func bundledWeights(_ language: String) -> String {
    try! String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent()
      .appendingPathComponent("../../../third-party/FrequencyWords/AccentWeights-\(language).tsv"), encoding: .utf8)
  }
  private let portuguese = FrequencyLexicon(language: "pt_BR", text: """
    você 7800000
    não 12000000
    está 4000000
    esta 470000
    voo 13000
    ovo 9000
    hoje 1200000
    mês 44000
    me 3000000
    call 2000
    """, accents: weights)
  private let english = FrequencyLexicon(language: "en", text: """
    the 22000000
    can 3000000
    we 6000000
    move 300000
    call 570000
    """)

  private func ranker(validate: ((String, String) -> Bool)? = nil) -> LexiconRanker {
    LexiconRanker(lexicons: [portuguese, english], validate: validate)
  }

  func testMissingAccentIsReplacedAndKeepsCapitalisation() {
    XCTAssertEqual(ranker().choose("voce", before: "Você não "), CorrectionChoice(candidates: ["você"], automatic: true))
    XCTAssertEqual(ranker().choose("Voce", before: ""), CorrectionChoice(candidates: ["Você"], automatic: true, waits: true))
  }

  func testCommonWordStaysAndAmbiguousAccentIsOnlyOffered() {
    XCTAssertEqual(ranker().choose("voo", before: "Não é o "), CorrectionChoice(candidates: [], automatic: false))
    XCTAssertEqual(ranker().choose("esta", before: ""), CorrectionChoice(candidates: ["está"], automatic: false, waits: true))
  }

  func testTheNextWordCanShowThatAWordNeedsItsAccent() {
    for (before, word, following, expected) in [("a casa ", "e", "bonita", "é"), ("", "esta", "muito", "está"),
                                                ("o ", "publico", "chegou", "público")] {
      XCTAssertEqual(automatic(word, before, following), expected, before + word + following)
    }
    for (before, word, following) in [("a casa ", "e", "o"), ("", "esta", "casa")] {
      XCTAssertNil(automatic(word, before, following), before + word + following)
    }
    XCTAssertEqual(messages.choose("e", before: "a casa ")?.waits, true)
    // "Vou pagar ainda está" can still become "ainda esta semana".
    XCTAssertEqual(messages.choose("esta", before: "vou pagar o aluguel ainda "),
                   CorrectionChoice(candidates: ["está"], automatic: true, contextualAccent: true, waits: true))
    XCTAssertNil(automatic("esta", "vou pagar o aluguel ainda ", "semana"))
    // "So" is an English word too, so the first word of a text waits for the language.
    XCTAssertEqual(messages.choose("So", before: "")?.waits, true)
    XCTAssertNil(automatic("So", "", "we"))
    XCTAssertEqual(automatic("So", "", "você"), "Só")
  }

  // Counts like those of the bundled lists, which also hold many words without their accents.
  private let messages = LexiconRanker(lexicons: [
    FrequencyLexicon(language: "pt_BR", text: """
      é 9000000
      e 7600000
      em 3046025
      já 862736
      família 192013
      está 4000000
      esta 470000
      você 7800000
      só 1700000
      so 14000
      merda 171084
      difícil 141480
      porta 125738
      ideia 115356
      idéia 91898
      porra 79014
      público 34198
      mercado 22211
      avô 20000
      avó 19000
      fábrica 14396
      ai 58000
      eh 10428
      ja 5844
      familia 3905
      dificil 3171
      fabrica 790
      publico 712
      avo 500
      paulo 110000
      maria 95000
      vista 90000
      valeria 3000
      """, predictions: "que\tmerda porta\nsão\tpaulo\n", accents: weights),
    FrequencyLexicon(language: "en", text: """
      i 27000000
      to 17099834
      it 13631703
      of 9900000
      we 6755687
      know 4000000
      think 2100000
      were 1315964
      so 3400000
      now 2600000
      hi 517000
      eh 75178
      ai 3500
      its 180594
      don 330000
      didn 160000
      """, predictions: "t\tknow think\ni\tdon didn\nwe\tknow\nai\tknow\n", accents: englishWeights)
  ])
  private func automatic(_ word: String, _ before: String, _ following: String? = nil) -> String? {
    let choice = messages.choose(word, before: before, following: following)
    return choice?.automatic == true ? choice?.candidates.first : nil
  }

  func testMissingAccentNeedsLessEvidenceThanAnotherLetter() {
    for (before, word, expected) in [("", "familia", "família"), ("", "Familia", "Família"), ("", "ja", "já"),
                                     ("eh ", "dificil", "difícil"), ("a ", "fabrica", "fábrica"), ("a ", "Familia", "Família"),
                                     ("o mercado hi ", "familia", "família")] {
      XCTAssertEqual(automatic(word, before), expected, before + word)
    }
    // A verb after its subject, two likely forms, an old spelling and a short name.
    for (before, word) in [("A empresa ", "fabrica"), ("Eu ", "publico"), ("", "avo"), ("", "ideia"), ("o ", "Ja")] {
      XCTAssertNil(automatic(word, before), before + word)
    }
  }

  func testLoneEIsAVerbOnlyAfterASubjectOrAQuestionWord() {
    for before in ["ele ", "o que ", "Isso não "] { XCTAssertEqual(automatic("e", before), "é", before) }
    for before in ["", "eu ", "pai ", "ele. "] {
      XCTAssertNil(automatic("e", before), before)
      XCTAssertEqual(messages.choose("e", before: before)?.candidates, ["é"], "The row still offers it")
    }
    XCTAssertEqual(messages.choose("e", before: "we know ")?.candidates, [], "English has no such word")
  }

  func testEnglishContractionsReplaceOnlyWordsWithNoOtherMeaning() {
    for (before, word, expected) in [("", "dont", "don't"), ("", "Dont", "Don't"), ("", "i", "I"), ("now ", "im", "I'm"),
                                     ("i think ", "its", "it's")] {
      XCTAssertEqual(automatic(word, before), expected, before + word)
    }
    for (before, word, offered) in [("we know of ", "its", "it's"), ("we ", "were", "we're")] {
      XCTAssertNil(automatic(word, before), before + word)
      XCTAssertEqual(messages.choose(word, before: before)?.candidates, [offered])
    }
    // The next word can show it: "were" at the start is "we're" only until "you" comes.
    for (before, word, following, expected) in [("we ", "its", "own", nil), ("we know. ", "were", "you", nil), ("i think ", "were", "going", "we're"),
                                                ("we know. ", "well", "be", "we'll"), ("we know. ", "well", "it", nil)] as [(String, String, String, String?)] {
      XCTAssertEqual(automatic(word, before, following), expected, before + word + " " + following)
    }
    XCTAssertEqual(messages.choose("its", before: "now ")?.waits, true)
    XCTAssertEqual(automatic("im", ""), "em", "Portuguese has no such contraction")
    XCTAssertEqual(messages.predictions(before: "so now i ").prefix(2), ["don't", "didn't"], "The lists split these words")
    XCTAssertEqual(messages.predictions(before: "we don't ").first, "know")
  }

  func testEnglishNextWordsNeedAnEnglishWord() {
    XCTAssertEqual(messages.predictions(before: "we ").first, "know")
    XCTAssertFalse(messages.predictions(before: "e ai ").contains("know"), "Portuguese has this word too")
  }

  func testChatWordsStayAndNeverReplaceAWord() {
    for word in ["hj", "mto"] { XCTAssertNil(automatic(word, ""), word) }
    XCTAssertEqual(messages.choose("hk", before: "")?.candidates, ["hi"])
    XCTAssertFalse(messages.completions("tb", before: "").contains("tbm"))
  }

  func testRudeWordsAreNeverOfferedAndStayAsTyped() {
    XCTAssertEqual(messages.completions("mer", before: ""), ["mercado"])
    XCTAssertEqual(messages.predictions(before: "o que ").first, "porta")
    XCTAssertNil(automatic("porrs", ""), "The nearest word is rude, so another word is a guess")
    XCTAssertEqual(messages.choose("porrs", before: "")?.candidates.contains("porra"), false)
  }

  func testNamesGetTheirCapitalAndOrdinaryWordsDoNot() {
    for (before, word, expected) in [("", "maria", "Maria"), ("", "joao", "João"), ("", "Iphone", "iPhone"), ("na ", "alemanha", "Alemanha"),
                                     ("we know ", "monday", "Monday"), ("we know ", "mary", "Mary"), ("we know ", "andrea", "Andrea")] {
      XCTAssertEqual(automatic(word, before), expected, before + word)
    }
    for (before, word) in [("isso ", "valeria"), ("eu ", "mary"), ("", "MARIA"), ("", "Maria")] {
      let choice = messages.choose(word, before: before)
      XCTAssertFalse(choice?.automatic == true && TypingCorrection.canAutomaticallyReplace(
        word, with: choice?.candidates.first ?? word, contextualAccent: true), before + word)
    }
    XCTAssertEqual(messages.completions("mar", before: ""), ["Maria"])
  }

  func testTheLastWordCompletesANameOfSeveralWords() {
    for (before, word, expected) in [("em são ", "paulo", "Paulo"), ("em nova ", "york", "York"), ("de sao ", "pualo", "Paulo"),
                                     ("rio de ", "janeiro", "Janeiro"), ("em boa ", "vista", "Vista")] {
      XCTAssertEqual(automatic(word, before), expected, before + word)
    }
    for (before, word) in [("em ", "janeiro"), ("uma boa ", "vista"), ("na nova, ", "york")] {
      XCTAssertNil(automatic(word, before), before + word)
    }
    XCTAssertEqual(messages.predictions(before: "em são ").first, "Paulo")
  }

  func testNextLettersCountTheWordsWithTheSameStart() throws {
    let can = ranker().nextLetters(after: "Ca", before: "The ")
    let n = try XCTUnwrap(can["n"]), l = try XCTUnwrap(can["l"]), x = try XCTUnwrap(can["x"])
    XCTAssertGreaterThan(n, l)
    XCTAssertGreaterThan(l, x)
    XCTAssertEqual(x, -3, accuracy: 0.001, "A letter that no word has keeps a small chance")
    let mes = ranker().nextLetters(after: "me", before: "")
    XCTAssertGreaterThan(try XCTUnwrap(mes[" "]), try XCTUnwrap(mes["s"]), "The word is more often complete here")
    XCTAssertEqual(try XCTUnwrap(ranker().nextLetters(after: "voc", before: "")["e"]), 0, accuracy: 0.001, "Accents share their key")
    XCTAssertNil(ranker().nextLetters(after: "", before: "")[" "], "No word is empty")
    XCTAssertTrue(ranker().nextLetters(after: "xq", before: "").isEmpty)
    // The words before also count, and a dot stands for the start of a sentence.
    let pt = FrequencyLexicon(language: "pt_BR", text: "que 17000000\na 14000000\nquem 2000000", predictions: "começando\ta\n.\tquem\n")
    let model = LexiconRanker(lexicons: [pt])
    let difference = { (before: String) throws -> Float in
      let next = model.nextLetters(after: "", before: before)
      return try XCTUnwrap(next["a"]) - XCTUnwrap(next["q"])
    }
    XCTAssertLessThan(try difference("quem, "), 0)
    XCTAssertGreaterThan(try difference("começando "), 0)
    XCTAssertLessThan(try difference("Sim. "), try difference("quem, "))
  }

  func testMissedSpacesTwoSlipsAndMisspellingsThatTheListHolds() {
    let pt = FrequencyLexicon(language: "pt_BR", text: "não 12000000\nse 5000000\nquem 900000\nsabe 500000\ncemitério 9000\nortografia 100\nmaratona 3000\ndo 2800000\nvomitando 3000")
    let en = FrequencyLexicon(language: "en", text: """
      of 9900000
      the 22000000
      wait 900000
      in 7000000
      until 900000
      talking 300000
      commit 16000
      color 100000
      tomorrow 400000
      waiting 90000
      talkin 3000
      colour 900
      untill 800
      tommorow 90
      ofthe 90
      """, predictions: "of\tthe\n")
    let words = ["não", "se", "quem", "sabe", "cemitério", "of", "the", "wait", "in", "until", "talking", "color", "tomorrow", "ortográfico"]
    let model = LexiconRanker(lexicons: [pt, en]) { word, language in
      words.contains(word.lowercased()) || word == "colour" && language == "en_GB"
    }
    for (word, expected) in [("naose", "não se"), ("quemsabe", "quem sabe"), ("quembsabe", "quem sabe"), ("Naose", "Não se"),
                             ("cemittero", "cemitério"), ("ortografico", "ortográfico"), ("porisso", "por isso")] {
      let choice = model.choose(word, before: "")
      XCTAssertEqual(choice?.automatic, true, word)
      XCTAssertEqual(choice?.candidates.first, expected)
      XCTAssertTrue(TypingCorrection.canAutomaticallyReplace(word, with: expected, contextualAccent: choice?.contextualAccent == true), word)
    }
    // New verbs, not "maratona do" and "vomitando".
    for word in ["maratonando", "commitando"] { XCTAssertNotEqual(model.choose(word, before: "")?.automatic, true, word) }
    let english = LexiconRanker(lexicons: [en, pt], validate: model.validate)
    for (word, expected) in [("untill", "until"), ("ofthe", "of the"), ("tommorow", "tomorrow"), ("waitin", "waiting")] {
      XCTAssertEqual(english.choose(word, before: "")?.automatic, true, word)
      XCTAssertEqual(english.choose(word, before: "")?.candidates.first, expected)
    }
    for word in ["talkin", "colour"] { XCTAssertNotEqual(english.choose(word, before: "")?.automatic, true, word) }
  }

  func testASlipInAShortWordThatAlsoLacksItsAccent() {
    let pt = FrequencyLexicon(language: "pt_BR", text: "não 12000000\nvocê 7800000\ne 7600000\nestá 4000000\naté 620000\ntambém 900000\nlição 17000\nnai 1200")
    let en = FrequencyLexicon(language: "en", text: "i 27000000\nate 24000")
    let model = LexiconRanker(lexicons: [pt, en]) { word, _ in ["não", "você", "está", "até", "também", "lição", "ate"].contains(word) }
    for (word, expected) in [("naop", "não"), ("nai", "não"), ("voxe", "você"), ("vocee", "você"), ("rsta", "está"), ("tambme", "também"),
                             ("licap", "lição")] {
      let choice = model.choose(word, before: "")
      XCTAssertEqual(choice?.automatic, true, word)
      XCTAssertEqual(choice?.candidates.first, expected)
      XCTAssertTrue(TypingCorrection.canAutomaticallyReplace(word, with: expected), word)
    }
    XCTAssertEqual(model.choose("ate", before: "")?.automatic, true)
    XCTAssertEqual(model.choose("ate", before: "i ")?.automatic, false, "The text can go on in English")
  }

  func testATapNearABorderCanMeanTheOtherKey() {
    let pt = FrequencyLexicon(language: "pt_BR", text: "o 15000000\na 14000000\nnão 12000000\nmão 110000")
    let en = FrequencyLexicon(language: "en", text: "a 18000000\nand 14000000\ngo 3000000\nho 30000\ns 9000000\nhome 900000", predictions: "to\tgo\n")
    let english = LexiconRanker(lexicons: [en, pt]) { word, _ in ["ho", "warmness", "zoe"].contains(word.lowercased()) }
    let portuguese = LexiconRanker(lexicons: [pt, en], validate: { _, _ in false })
    // Without the taps, the first two words stay and "mao" is "mão".
    let middle = TapDoubts()
    for (model, before, word, expected, doubts) in [
      (english, "to ", "ho", "go", [["g": 0.3], middle]), (english, "", "ame", "and", [middle, ["n": 0.2], ["d": 0.5]]),
      (english, "to the ", "wsrmness", "warmness", [middle, ["a": 0.1]] + Array(repeating: middle, count: 6)),
      (portuguese, "", "p", "o", [["o": 0.2]]), (portuguese, "", "mao", "não", [["n": 0.1], middle, middle])
    ] {
      let choice = model.choose(word, before: before, doubts: doubts)
      XCTAssertEqual(choice?.automatic, true, word)
      XCTAssertEqual(choice?.candidates.first, expected)
      XCTAssertTrue(TypingCorrection.canAutomaticallyReplace(word, with: expected, fromTaps: choice?.fromTaps == true), word)
      let typed = model.choose(word, before: before, doubts: Array(repeating: middle, count: word.count))
      XCTAssertEqual(typed, model.choose(word, before: before), "A tap in the middle of a key says nothing new")
      XCTAssertFalse(typed?.automatic == true && typed?.candidates.first == expected, word)
    }
    XCTAssertNotEqual(portuguese.choose("a", before: "", doubts: [["o": 0.1]])?.automatic, true, "Both words are common")
  }

  func testALetterAloneIsTheWordNearTheFingerButAChatLetterStays() {
    let pt = FrequencyLexicon(language: "pt_BR", text: "que 17000000\no 15000000\na 14000000\nnão 12000000\npara 5000000\ncomo 3000000",
                              predictions: "como\to\nnão\tpara\n")
    let en = FrequencyLexicon(language: "en", text: "you 28000000\ni 27000000\na 18000000\ns 9000000\nlike 900000", predictions: "like\tyou\n")
    let portuguese = LexiconRanker(lexicons: [pt, en]), english = LexiconRanker(lexicons: [en, pt])
    for (model, before, word, expected, doubts) in [
      // "I" is no word here, and "o" often follows "como".
      (portuguese, "como ", "i", "o", TapDoubts(dictionaryLiteral: ("o", 2))), (portuguese, "como ", "s", "a", ["a": 2]),
      (english, "", "s", "a", ["a": 2.5])
    ] {
      let choice = model.choose(word, before: before, doubts: [doubts])
      XCTAssertEqual(choice?.automatic, true, before + word)
      XCTAssertEqual(choice?.candidates.first, expected)
    }
    // "Não p" is "não para", and "like u" is "like you".
    XCTAssertNotEqual(portuguese.choose("p", before: "não ", doubts: [["o": 0.5]])?.automatic, true)
    XCTAssertNotEqual(english.choose("u", before: "like ", doubts: [["i": 0.5]])?.automatic, true)
    XCTAssertNotEqual(portuguese.choose("p", before: "", doubts: [["o": 1.5]])?.automatic, true)
  }

  func testTapsNearSpaceSplitAndJoinWords() {
    let pt = FrequencyLexicon(language: "pt_BR", text: "a 14000000\nde 10000000\nque 9000000\nse 3800000\nme 3800000\nhora 900000\nte 930000\nsente 74000\nvontade 60000\nmensagem 50000",
                              predictions: "se\tte\n")
    let en = FrequencyLexicon(language: "en", text: "i 27000000\ntime 1000000\nit 13600000", accents: Self.englishWeights)
    let model = LexiconRanker(lexicons: [pt, en]) { word, _ in ["hora", "mensagem", "sente"].contains(word) }
    let middle = TapDoubts(), none = { (n: Int) in Array(repeating: middle, count: n) }
    let split = model.choose("joraxde", before: "", doubts: [["h": 0.7]] + none(3) + [[" ": 0.6]] + none(2))
    XCTAssertEqual(split?.candidates.first, "hora de")
    XCTAssertEqual([split?.automatic, split?.fromTaps], [true, true])
    XCTAssertNotEqual(model.choose("joraxde", before: "", doubts: none(7))?.automatic, true)
    let join = { (start: String, end: String, space: TapDoubts) in
      model.joined(start, end, doubts: (none(start.count), space, none(end.count)), before: "")?.candidates.first
    }
    XCTAssertEqual(join("Vo", "tade", ["n": 0.4, "b": 2]), "Vontade")
    XCTAssertEqual(join("me", "sagem", ["b": 0.1, "n": 0.4]), "mensagem", "The nearest letter gives no word")
    XCTAssertNil(join("se", "te", ["n": 0.5]), "The two words are usual")
  }

  func testASpaceInsideAWordGoesAwayButTwoWordsStay() {
    let pt = FrequencyLexicon(language: "pt_BR", text: """
      a 14000000
      de 10000000
      é 8000000
      em 6000000
      me 3800000
      mais 3000000
      bem 2500000
      gente 1500000
      né 800000
      por 4000000
      que 9000000
      demais 190000
      agente 100000
      theresa 8000
      mensagem 50000
      horário 28000
      """)
    let en = FrequencyLexicon(language: "en", text: """
      you 28000000
      a 18000000
      there 3100000
      because 2700000
      an 2300000
      other 900000
      another 400000
      re 26000
      porque 10000
      """)
    let words = ["mensagem", "horário", "porque", "theresa"], portuguese = LexiconRanker(lexicons: [pt, en]) { word, _ in words.contains(word) }
    let english = LexiconRanker(lexicons: [en, pt]) { word, _ in words.contains(word) }
    for (model, before, start, end, expected) in [
      (portuguese, "o ", "hor", "ario", "horário"), (portuguese, "", "B", "em", "Bem"), (portuguese, "uma ", "me", "sagem", "mensagem"),
      (english, "", "beca", "se", "because"), (english, "", "you", "re", "you're"),
      // "Não é", 14 metres, and a word that starts with a capital.
      (portuguese, "", "n", "e", nil), (portuguese, "tem 14 ", "m", "e", nil), (portuguese, "o ", "hor", "Ario", nil),
      (portuguese, "", "de", "mais", nil), (portuguese, "", "a", "gente", nil), (english, "", "an", "other", nil),
      // The first words of a text can be in the other language.
      (english, "", "por", "que", nil), (portuguese, "", "theres", "a", nil)
    ] as [(LexiconRanker, String, String, String, String?)] {
      let choice = model.joined(start, end, doubts: ([], [:], []), before: before)
      XCTAssertEqual(choice?.candidates.first, expected, start + " " + end)
    }
  }

  func testEnglishApostrophesSurviveASlip() {
    let en = FrequencyLexicon(language: "en", text: """
      you 28000000
      it 13600000
      is 9900000
      we 6700000
      don 3900000
      did 2300000
      should 790000
      shouldn 60000
      raining 20000
      life 400000
      wife 140000
      sue 17000
      mary 64000
      marys 500
      american 80000
      americans 20000
      its 180000
      """, accents: Self.englishWeights)
    let words = ["you", "it", "is", "we", "did", "life", "wife", "sue", "mary", "its"]
    let model = LexiconRanker(lexicons: [en, portuguese]) { word, _ in words.contains(word) }
    for (before, word, expected) in [("", "don'y", "don't"), ("so ", "we'r", "we're"), ("", "It'e", "It's"), ("you ", "shouldmt", "shouldn't"),
                                     ("we know ", "ots", "it's"), ("my ", "wifes", "wife's"), ("", "marys", "Mary's"), ("so ", "Ill", "I'll")] {
      let choice = model.choose(word, before: before, following: word == "ots" ? "raining" : nil)
      XCTAssertEqual(choice?.automatic, true, word)
      XCTAssertEqual(choice?.candidates.first, expected)
      XCTAssertTrue(TypingCorrection.canAutomaticallyReplace(word, with: expected, contextualAccent: choice?.contextualAccent == true,
                                                             fromTaps: choice?.fromTaps == true), word)
    }
    for word in ["Sue's", "that'", "o'neil"] { XCTAssertNotEqual(model.choose(word, before: "")?.automatic, true, word) }
    XCTAssertEqual(model.choose("americans", before: "the ")?.candidates.first, "Americans")
  }

  func testATapOnShiftCanMeanAOrZ() {
    let en = FrequencyLexicon(language: "en", text: "was 5600000\nand 14000000\nsize 29000\nalex 60000\nlex 3000\nmal 9000\nml 700\nagain 600000\ngain 12000")
    let pt = FrequencyLexicon(language: "pt_BR", text: "não 12000000\nagora 1900000\nfaz 700000")
    let model = LexiconRanker(lexicons: [en, pt])
    for (before, word, expected) in [("it ", "wS", "was"), ("you ", "Nd", "and"), ("a big ", "siE", "size"), ("vem ", "Gora", "agora"), ("", "nO", "não")] {
      XCTAssertEqual(model.choose(word, before: before), CorrectionChoice(candidates: [expected], automatic: true, fromTaps: true), word)
    }
    // A capital starts a sentence, a name or a unit, and "the Gain" can be a title.
    for (before, word) in [("", "Nd"), ("ask ", "Lex"), ("5 ", "mL"), ("the ", "Gain"), ("a ", "WAS")] {
      XCTAssertNotEqual(model.choose(word, before: before)?.fromTaps, true, before + word)
    }
  }

  func testACapitalBeforeAListedWordIsNotATapOnShift() {
    let pt = FrequencyLexicon(language: "pt_BR", text: "amor 199565\namigo 214659\nagora 1900000\nmor 257")
    let en = FrequencyLexicon(language: "en", text: "and 10572938\nnd 1184\nmor 688")
    let model = LexiconRanker(lexicons: [pt, en])
    // "Mor" is in the lists, and "migo" is a chat word.
    for word in ["Mor", "Migo"] { XCTAssertNotEqual(model.choose(word, before: "oi ")?.automatic, true, word) }
    for (word, expected) in [("Gora", "agora"), ("Nd", "and")] {
      XCTAssertEqual(model.choose(word, before: "vem ")?.candidates.first, expected)
    }
  }

  func testAnAbbreviationChangesOnlyForASlipOfTheFinger() {
    let pt = FrequencyLexicon(language: "pt_BR", text: "que 17000000\nme 3000000\nbem 2000000\ndos 900000\nok 500000\nmas 4000000")
    let en = FrequencyLexicon(language: "en", text: "the 22000000\nno 5000000\ngot 2000000\nup 3000000")
    let portuguese = LexiconRanker(lexicons: [pt, en], validate: { _, _ in false })
    let english = LexiconRanker(lexicons: [en, pt], validate: { _, _ in false })
    for (model, word, offered) in [(portuguese, "kk", "ok"), (portuguese, "mn", "me"), (portuguese, "dms", "dos"), (portuguese, "mts", "mas"),
                                   (portuguese, "ue", "que"), (portuguese, "oks", "ok"), (english, "np", "no"), (english, "ux", "up")] {
      let choice = model.choose(word, before: "tudo bem ")
      XCTAssertEqual(choice?.automatic, false, word)
      XCTAssertEqual(choice?.candidates.contains(offered), true, "The row still offers \(offered) for \(word)")
    }
    XCTAssertNotEqual(english.choose("gpt", before: "the ")?.automatic, true, "A chat word of the list")
    // The same letters, one letter from the key beside the right one, or a letter that is not there.
    for (word, expected) in [("teh", "the"), ("qeu", "que"), ("bme", "bem"), ("wue", "que"), ("bsm", "bem"), ("qu", nil), ("be", nil), ("bm", nil)]
      as [(String, String?)] {
      let choice = portuguese.choose(word, before: "tudo bem ")
      XCTAssertEqual(choice?.automatic == true ? choice?.candidates.first : nil, expected, word)
    }
    // The finger landed near the border of O.
    let choice = portuguese.choose("kk", before: "tudo bem ", doubts: [["o": 0.5], [:]])
    XCTAssertEqual(choice, CorrectionChoice(candidates: ["ok"], automatic: true, fromTaps: true))
  }

  func testANounWithTwoFormsAVerbAfterItsSubjectAndACryAreNotForced() {
    let pt = FrequencyLexicon(language: "pt_BR", text: """
      que 17000000
      a 14000000
      eu 5000000
      na 2000000
      aí 356470
      ai 58304
      médico 72650
      secretária 10211
      secretaria 1195
      medico 642
      medicar 203
      """, context: "a secretaria\tsecretária\n", accents: Self.weights)
    let model = LexiconRanker(lexicons: [pt, FrequencyLexicon(language: "en", text: "the 22000000")])
    let automatic = { (word: String, before: String, following: String?) -> String? in
      let choice = model.choose(word, before: before, following: following)
      return choice?.automatic == true ? choice?.candidates.first : nil
    }
    // "A secretaria da escola" and "a secretária" are both usual.
    for before in ["", "a ", "na ", "fui na "] {
      XCTAssertNil(automatic("secretaria", before, nil), before)
      XCTAssertNil(automatic("secretaria", before, "da"), before)
      XCTAssertEqual(model.choose("secretaria", before: before)?.candidates.first, "secretária", "The row still offers it")
    }
    XCTAssertNil(automatic("medico", "eu ", nil), "The list has the verb \"medicar\"")
    XCTAssertNil(automatic("medico", "eu não ", "isso"))
    XCTAssertEqual(automatic("medico", "o ", nil), "médico")
    XCTAssertEqual(automatic("medico", "", nil), "médico")
    for (before, following) in [("", "que"), ("", "ai"), ("nossa, ", "que")] {
      XCTAssertEqual(model.choose("ai", before: before)?.waits, true)
      XCTAssertNotEqual(model.choose("ai", before: before)?.automatic, true)
      XCTAssertNil(automatic("ai", before, following), before + "ai " + following)
    }
    XCTAssertEqual(automatic("ai", "", "sim"), "aí")
    XCTAssertEqual(automatic("ai", "e ", "sim"), "aí")
  }

  func testALoneIInsideAPortugueseTextStaysSmall() {
    for before in ["fui lá ", "eu ", "tudo bem. "] {
      XCTAssertNil(automatic("i", before), before)
      XCTAssertNil(automatic("i", before, "it"), "The next word does not show it inside a text")
    }
    XCTAssertEqual(automatic("i", ""), "I")
    XCTAssertEqual(automatic("i", "we know "), "I")
  }

  func testATextStartsInTheLanguageOfTheLastText() {
    let en = FrequencyLexicon(language: "en", text: "you 28000000\nthe 22000000\nwant 5000000")
    let pt = FrequencyLexicon(language: "pt_BR", text: "quem 900000\nsabe 500000\nvou 1000000\nchegar 90000")
    var model = LexiconRanker(lexicons: [en, pt], validate: { _, _ in false })
    XCTAssertNotEqual(model.choose("quemsabe", before: "")?.automatic, true)
    XCTAssertNil(model.language(of: "vou "), "one word is not enough")
    XCTAssertNil(model.language(of: "you want vou chegar "))
    XCTAssertEqual(model.language(of: "vou chegar "), "pt_BR")
    model.start(in: "pt_BR")
    XCTAssertEqual(model.choose("quemsabe", before: "")?.candidates.first, "quem sabe")
    XCTAssertNotEqual(model.choose("quemsabe", before: "you want the ")?.automatic, true)
  }

  func testTheSecondWordShowsTheLanguageOfTheFirstOne() {
    let en = FrequencyLexicon(language: "en", text: "i 27000000\nm 4000000\nso 5000000\nto 13000000\ngoing 1900000\nthink 2000000\nlate 200000")
    let pt = FrequencyLexicon(language: "pt_BR", text: "o 15000000\num 6000000\nsão 1100000\ncarro 200000\nduas 170000\nacho 600000")
    let u = TapDoubts(dictionaryLiteral: ("u", 0.5)), o = TapDoubts(dictionaryLiteral: ("o", 0.5)), i = TapDoubts(dictionaryLiteral: ("i", 0.5))
    for (home, other) in [(en, pt), (pt, en)] {
      let model = LexiconRanker(lexicons: [home, other], validate: { _, _ in false })
      for (word, doubts, next, expected) in [
        ("im", [u, [:]], "going", "I'm"), ("im", [u, [:]], "carro", "um"), ("sao", [], "duas", "são"),
        ("i", [o], "think", "I"), ("i", [o], "carro", "o"), ("o", [i], "think", "I"), ("o", [i], "carro", "o"), ("so", [], "late", "so")
      ] as [(String, [TapDoubts], String, String)] {
        XCTAssertEqual(model.choose(word, before: "", doubts: doubts)?.waits, true, word)
        let choice = model.choose(word, before: "", following: next, doubts: doubts)
        XCTAssertEqual(choice?.automatic == true ? choice?.candidates.first : word, expected, word + " " + next + " on a phone in " + home.language)
        XCTAssertEqual(choice?.waits, false, word)
      }
      // The other language needs a word that shows it.
      XCTAssertEqual(model.choose("i", before: "", following: "xyz", doubts: [o])?.candidates.first, home.language == "en" ? "I" : "o")
    }
  }

  func testAWordWithATypedAccentChangesOnlyForOneSlip() {
    let pt = FrequencyLexicon(language: "pt_BR", text: """
      não 24000000
      você 14000000
      está 9000000
      sim 5700000
      chato 15000
      reunião 60000
      """)
    let ranker = LexiconRanker(lexicons: [pt], validate: { _, _ in false })
    XCTAssertEqual(ranker.choose("chatão", before: "eu disse ")?.automatic, false)
    for (typed, expected) in [("reunão", "reunião"), ("vocē", "você"), ("nãoo", "não"), ("nãosim", "não sim"), ("estásim", "está sim")] {
      let choice = ranker.choose(typed, before: "eu disse ")
      XCTAssertEqual(choice?.candidates.first, expected)
      XCTAssertEqual(choice?.automatic, true, typed)
    }
    // A word of the second language keeps its accent too.
    let english = LexiconRanker(lexicons: [FrequencyLexicon(language: "en", text: "to 27000000"),
                                           FrequencyLexicon(language: "pt_BR", text: "tô 100000")], validate: { _, _ in false })
    XCTAssertEqual(english.choose("Tô", before: "")?.automatic, false)
    // The list has no "obrigadão", but people write it, also without the accent.
    XCTAssertEqual(ranker.choose("obrigadao", before: "eu disse ")?.candidates.first, "obrigadão")
  }

  func testWordsWithAHyphenOrASlashGetTheirAccents() {
    let pt = FrequencyLexicon(language: "pt_BR", text: "não 12000000\nsim 5000000\nterça 20000\nfeira 15000\nfazer 900000\nabrir 90000\ngraduação 900")
    let model = LexiconRanker(lexicons: [pt])
    for (word, expected) in [("Terca-feira", "Terça-feira"), ("nao/sim", "não/sim"), ("faze-lo", "fazê-lo"), ("pos-graduacao", "pós-graduação")] {
      XCTAssertEqual(model.choose(word, before: ""), CorrectionChoice(candidates: [expected], automatic: true, contextualAccent: true))
    }
    XCTAssertEqual(model.choose("abri-lo", before: "")?.automatic, false)
  }

  func testPortugueseSubjectDistinguishesVerbFromDemonstrative() {
    let ranker = ranker()
    for prefix in ["Ela ", "Você ainda ", "Meu telefone ", "Acho que ele "] {
      let choice = ranker.choose("esta", before: prefix)
      XCTAssertEqual(choice?.candidates.first, "está", prefix)
      XCTAssertEqual(choice?.automatic, true, prefix)
    }
    for prefix in ["", "Vou levar ", "Enviei para ela ", "Ele. ", "Ele\n", "Ela escolheu "] {
      XCTAssertEqual(ranker.choose("esta", before: prefix)?.automatic, false, prefix)
    }
  }

  func testPortugueseAccentsUseAgreementAndKeepAmbiguousWords() {
    let pt = FrequencyLexicon(language: "pt_BR", text: """
      avô 20000
      avó 19000
      mês 44000
      mes 600
      me 3000000
      sai 53000
      saí 17000
      difícil 140000
      dificil 3200
      """)
    let ranker = LexiconRanker(lexicons: [pt], validate: { _, _ in true })
    for (prefix, word, expected) in [("Nossa ", "avo", "avó"), ("do ", "avo", "avô"),
                                     ("neste ", "mes", "mês"), ("Eu já ", "sai", "saí"),
                                     ("Parece muito ", "dificil", "difícil")] {
      let choice = ranker.choose(word, before: prefix)
      XCTAssertEqual(choice?.candidates.first, expected, prefix)
      XCTAssertEqual(choice?.automatic, true, prefix)
    }
    XCTAssertEqual(ranker.choose("avo", before: "De ")?.automatic, false)
    XCTAssertEqual(ranker.choose("sai", before: "O trem ")?.automatic, false)
    XCTAssertEqual(ranker.choose("Avo", before: "Meu ")?.automatic, false)
  }

  func testEnglishDoubleTapOnlyChangesAnUnknownPairOfAdjacentKeys() {
    let en = FrequencyLexicon(language: "en", text: "wanna 240000\nletter 100000\nfeel 90000\nfeet 50000")
    let ranker = LexiconRanker(lexicons: [en])
    for (typed, expected) in [("wamma", "wanna"), ("lerrer", "letter"), ("fwwl", "feel")] {
      let choice = ranker.choose(typed, before: "I ")
      XCTAssertEqual(choice?.candidates.first, expected)
      XCTAssertEqual(choice?.automatic, true)
      XCTAssertTrue(TypingCorrection.canAutomaticallyReplace(typed, with: expected))
    }
    // Other pairs of slips are less probable.
    for typed in ["wassa", "wamsa"] { XCTAssertNotEqual(ranker.choose(typed, before: "I ")?.automatic, true, typed) }
    XCTAssertFalse(TypingCorrection.canAutomaticallyReplace("WAMMA", with: "wanna"))
    XCTAssertEqual(ranker.choose("Wamma", before: "Call ")?.automatic, false)
    let protected = LexiconRanker(lexicons: [en], validate: { word, _ in word == "wamma" })
    XCTAssertEqual(protected.choose("wamma", before: "I ")?.automatic, false)
  }

  func testOneMissedTapNeedsAnInformalContextAndAnAdjacentKey() {
    let en = FrequencyLexicon(language: "en", text: "wanna 240000\nama 30000")
    let ranker = LexiconRanker(lexicons: [en])
    let choice = ranker.choose("wama", before: "I ")
    XCTAssertEqual(choice?.candidates.first, "wanna")
    XCTAssertEqual(choice?.automatic, true)
    XCTAssertFalse(ranker.choose("wama", before: "About ")?.candidates.contains("wanna") == true)
    XCTAssertFalse(ranker.choose("wasa", before: "I ")?.candidates.contains("wanna") == true)
  }

  func testEnglishContextBreaksTiesWithoutChangingKnownWords() {
    let en = FrequencyLexicon(language: "en", text: "send 50000\nsand 60000\nwant 5000\nhand 5000\nyou 200000",
                              predictions: "please\tyou want hand send\n")
    let ranker = LexiconRanker(lexicons: [en])
    XCTAssertEqual(ranker.choose("snd", before: "Please ")?.candidates.first, "send")
    XCTAssertEqual(ranker.choose("snd", before: "Please. ")?.candidates.first, "sand")
    XCTAssertEqual(ranker.choose("sand", before: "Please ")?.automatic, false)
    XCTAssertEqual(ranker.predictions(before: "Please "), ["you", "want", "hand"])
  }

  func testInformalEnglishWorksWithPortugueseFirst() {
    let en = FrequencyLexicon(language: "en", text: "i 27000000\njust 3300000\nwanna 243109\namma 339\nmamma 3112\nlemme 1288\ngonna 900000")
    let ranker = LexiconRanker(lexicons: [portuguese, en])
    XCTAssertEqual(ranker.choose("wamma", before: "I ")?.candidates.first, "wanna")
    XCTAssertEqual(ranker.choose("wamma", before: "I ")?.automatic, true)
    XCTAssertEqual(ranker.choose("lemne", before: "Just ")?.automatic, true)
    XCTAssertEqual(ranker.choose("gonna", before: "We are ")?.automatic, false)
  }

  func testEnglishAteIsNotAPortuguesePreposition() {
    let pt = FrequencyLexicon(language: "pt_BR", text: "até 620000\nate 1900\nesperar 100000\nfunciona 25000\nshe 5000")
    let en = FrequencyLexicon(language: "en", text: "ate 24000\nwe 6000000\nboth 100000\nshe 5000000")
    let ranker = LexiconRanker(lexicons: [pt, en])
    XCTAssertEqual(ranker.choose("ate", before: "I ")?.automatic, false)
    XCTAssertEqual(ranker.choose("ate", before: "We both ")?.automatic, false)
    XCTAssertEqual(ranker.choose("ate", before: "She ")?.automatic, false)
    XCTAssertEqual(ranker.choose("ate", before: "Vamos esperar ")?.automatic, true)
    XCTAssertEqual(ranker.choose("ate", before: "A loja funciona ")?.automatic, true)
  }

  func testUnknownWordUsesAKeyErrorAndANameStays() {
    XCTAssertEqual(ranker().choose("hkje", before: "Está "), CorrectionChoice(candidates: ["hoje"], automatic: true))
    // An unlisted capitalised word inside a sentence is probably a name.
    XCTAssertEqual(ranker().choose("Hkje", before: "Falei com ")?.automatic, false)
  }

  func testAccentsAfterDeterminersAndOrdinals() throws {
    let pt = FrequencyLexicon(language: "pt_BR", text: """
      túnel 9200
      tunel 190
      táxi 19000
      taxi 3300
      ímã 820
      ima 790
      imã 720
      opção 15500
      estação 24000
      análise 8000
      analise 850
      décima 1300
      última 115000
      ultima 3100
      manhã 130000
      manha 1300
      """)
    let ranker = LexiconRanker(lexicons: [pt], validate: { _, _ in true })
    for (prefix, word, expected) in [("Perto do ", "tunel", "túnel"), ("Pegue um ", "taxi", "táxi"),
                                     ("Achei o ", "ima", "ímã"), ("Na terceira ", "opcao", "opção"),
                                     ("A próxima ", "estacao", "estação"), ("Uma ", "analise", "análise"),
                                     ("Na ", "decima", "décima"), ("Foi a ", "ultima", "última")] {
      let choice = try XCTUnwrap(ranker.choose(word, before: prefix))
      XCTAssertEqual(choice.candidates.first, expected, word)
      XCTAssertTrue(choice.automatic, word)
      var correction = TypingCorrection()
      var field = TypingContext(document: UUID(), before: prefix + word, after: "")
      let edit = correction.replacement(in: field, candidate: expected, separator: " ",
                                        automatic: true, contextualAccent: choice.contextualAccent)
      XCTAssertEqual(edit, TypingEdit(deleteCount: word.count, text: expected + " "))
      field.before = prefix + expected + " "
      XCTAssertEqual(correction.revert(in: field)?.text, word)
      field.before = prefix + word
      XCTAssertNil(correction.replacement(in: field, candidate: expected, separator: " ",
                                          automatic: true, contextualAccent: choice.contextualAccent))
    }
    XCTAssertFalse(TypingCorrection.canAutomaticallyReplace("ima", with: "irmãs", contextualAccent: true))
    XCTAssertEqual(ranker.choose("analise", before: "Peço que ")?.automatic, false)
    XCTAssertEqual(ranker.choose("manha", before: "Fez tanta ")?.automatic, false)
    XCTAssertEqual(ranker.choose("manha", before: "De ")?.automatic, true)
  }

  func testLongerSubjectsAndFirstPersonPastDoNotCrossClauses() {
    let pt = FrequencyLexicon(language: "pt_BR", text: "está 4100000\nesta 470000\nsai 53000\nsaí 17000", accents: Self.weights)
    let ranker = LexiconRanker(lexicons: [pt])
    for (prefix, next) in [("O portão da garagem ", "aberto"), ("A luz do banheiro ", "acesa"), ("Será que o trem ainda ", "parado")] {
      XCTAssertEqual(ranker.choose("esta", before: prefix, following: next)?.automatic, true, prefix)
    }
    for (prefix, next) in [("Comprei o bilhete do trem ", "semana"), ("A moça trouxe ", "bolsa"), ("Por favor escolha ", "cidade"),
                           ("O portão da garagem. ", "casa"), ("Vou pagar o aluguel ainda ", "semana"),
                           ("A partir de hoje ", "casa"), ("Minha irmã trouxe ", "bolsa")] {
      XCTAssertEqual(ranker.choose("esta", before: prefix, following: next)?.automatic, false, prefix)
    }
    for prefix in ["No domingo eu ", "Almocei e ", "Perdi a paciência e ", "Cheguei cedo e "] {
      XCTAssertEqual(ranker.choose("sai", before: prefix)?.automatic, true, prefix)
    }
    for prefix in ["Ele entra e ", "O trem já ", "Perdi o ônibus. Ele ", "O rei e "] {
      XCTAssertEqual(ranker.choose("sai", before: prefix)?.automatic, false, prefix)
    }
  }

  func testFrequentNounVariantsNeedANounContext() {
    let pt = FrequencyLexicon(language: "pt_BR", text: """
      depósito 12000
      deposito 900
      fábrica 15000
      fabrica 800
      crítica 5000
      critica 600
      médica 15000
      medica 170
      manhã 130000
      manha 1300
      próprio 90000
      proprio 700
      """)
    let ranker = LexiconRanker(lexicons: [pt], validate: { word, _ in word != "proprio" })
    for (prefix, word, expected) in [("Perto do ", "deposito", "depósito"), ("Uma ", "fabrica", "fábrica"),
                                     ("Recebi uma ", "critica", "crítica"), ("Eu ", "proprio", "próprio")] {
      let choice = ranker.choose(word, before: prefix)
      XCTAssertEqual(choice?.candidates.first, expected)
      XCTAssertEqual(choice?.automatic, true, prefix)
    }
    for (prefix, word) in [("Eu ", "deposito"), ("Ela a ", "critica"), ("Minha irmã ", "medica"),
                           ("A criança fez ", "manha"), ("A empresa ", "fabrica")] {
      XCTAssertEqual(ranker.choose(word, before: prefix)?.automatic, false, prefix)
    }
  }

  func testAgreementForPluralAndPastVerbs() {
    let pt = FrequencyLexicon(language: "pt_BR", text: """
      vem 170000
      vêm 21000
      tem 1600000
      têm 150000
      cai 18000
      caí 5600
      inclui 6000
      incluí 400
      """)
    let ranker = LexiconRanker(lexicons: [pt])
    for (prefix, word, expected) in [("Elas já ", "vem", "vêm"), ("Os meus amigos ", "tem", "têm"),
                                     ("Ontem eu ", "cai", "caí"), ("Eu ", "inclui", "incluí")] {
      let choice = ranker.choose(word, before: prefix)
      XCTAssertEqual(choice?.candidates.first, expected)
      XCTAssertEqual(choice?.automatic, true, prefix)
    }
    for (prefix, word) in [("O ônibus ", "vem"), ("A mãe dos meninos ", "tem"),
                           ("Ela ", "cai"), ("Eu. ", "inclui"), ("Os vizinhos. ", "tem")] {
      XCTAssertEqual(ranker.choose(word, before: prefix)?.automatic, false, prefix)
    }
  }

  func testPortuguesePluralCandidatesAndLocalAgreement() {
    let list = FrequencyLexicon(language: "pt_BR", text: """
      alguma 310457
      algumas 152471
      alguns 177552
      coisa 669387
      coisas 405017
      livro 55000
      livros 42000
      """)
    let model = LexiconRanker(lexicons: [list])
    XCTAssertEqual(model.choose("algums", before: "ainda ")?.candidates.first, "algumas")
    XCTAssertEqual(model.choose("coisa", before: "algumas ")?.automatic, true)
    XCTAssertEqual(model.choose("coisa", before: "algumas ")?.candidates.first, "coisas")
    XCTAssertEqual(model.choose("livro", before: "muitos ")?.candidates.first, "livros")
    for context in ["algumas. ", "algumas\n", "alguma ", "alguns ", "algumas de "] {
      XCTAssertNotEqual(model.choose("coisa", before: context)?.automatic, true, context)
    }
  }

  func testCompletionUsesLongAndRarePrefixesAndContext() throws {
    let filler = (1...3001).map { String(repeating: "a", count: $0 % 12 + 1) + String(UnicodeScalar(0x4E00 + $0)!) + " 100" }
    let text = (filler + ["amanhã 95", "reunião 90", "reunir 80", "responsabilidade 3"]).joined(separator: "\n")
    let files = try bundle(["FrequencyWords-pt_BR.txt": text, "FrequencyWords-en.txt": "time 100",
                            "AccentWeights-pt.tsv": "", "AccentWeights-en.tsv": "", "NextWords-pt.tsv": "vamos\treunir\n"])
    let model = LexiconRanker(lexicons: try XCTUnwrap(FrequencyLists.load(for: "pt", bundle: files)))
    XCTAssertEqual(model.completions("responsabil", before: "").first, "responsabilidade")
    XCTAssertEqual(model.completions("reunia", before: "").first, "reunião")
    XCTAssertEqual(model.completions("Reun", before: "vamos ").first, "Reunir")
    XCTAssertEqual(model.completions("aman", before: "").first, "amanhã")
  }

  func testValidatorKeepsAnUnlistedSystemWord() {
    // An extra non-adjacent letter costs 3.5, so "hoje" leads the floor of an
    // unknown word (0) but not the floor of a word the system accepts (3).
    XCTAssertEqual(ranker().choose("hojea", before: "")?.automatic, true)
    XCTAssertEqual(ranker(validate: { word, _ in word == "hojea" }).choose("hojea", before: "")?.automatic, false)
  }

  func testWordInBothListsKeepsItsBestScore() {
    // English context makes English primary. Its "call" must win over the
    // Portuguese entry, which carries the secondary-language penalty.
    XCTAssertEqual(ranker().choose("caall", before: "can we move the "), CorrectionChoice(candidates: ["call"], automatic: true))
  }

  private func bundle(_ files: [String: String]) throws -> Bundle {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    addTeardownBlock { try? FileManager.default.removeItem(at: directory) }
    for (name, text) in files { try text.write(to: directory.appendingPathComponent(name), atomically: true, encoding: .utf8) }
    return try XCTUnwrap(Bundle(url: directory))
  }

  func testBundledContextUsesOnlySafePortugueseVariants() throws {
    var resources = [
      "FrequencyWords-pt_BR.txt": "marco 1600\nmarço 6000\nesta 50000\nestá 400000\nas 50000\nàs 5000\npais 5000\npaís 4000\ncópia 9000\ncopia 2000",
      "FrequencyWords-en.txt": "the 100", "AccentWeights-pt.tsv": Self.weights, "AccentWeights-en.tsv": "",
      "PortugueseContext.tsv": "fiz copia\tcópia\nmês de marco\tmarço"
    ]
    let loaded = try XCTUnwrap(FrequencyLists.load(for: "pt", bundle: bundle(resources)))
    let model = LexiconRanker(lexicons: loaded)
    for (prefix, word, expected) in [("O mês de ", "marco", "março"), ("No ", "pais", "país"),
                                     ("O seu pedido ainda ", "esta", "está"), ("Eu fiz ", "copia", "cópia")] {
      let choice = try XCTUnwrap(model.choose(word, before: prefix))
      XCTAssertTrue(choice.automatic, prefix)
      XCTAssertEqual(choice.candidates.first, expected)
    }
    for (prefix, word) in [("Conheci Tom ", "esta"), ("Vou pagar ainda ", "esta"),
                           ("Essa manhã ", "as"), ("Os meu ", "pais"), ("O mês. De ", "marco"),
                           ("O mês de ", "Marco"), ("Eu fiz. ", "copia"), ("Eu fiz ", "Copia")] {
      XCTAssertEqual(model.choose(word, before: prefix)?.automatic, false, prefix)
    }
    resources.removeValue(forKey: "PortugueseContext.tsv")
    let fallback = try XCTUnwrap(FrequencyLists.load(for: "pt", bundle: bundle(resources)))
    XCTAssertEqual(LexiconRanker(lexicons: fallback).choose("copia", before: "Eu fiz ")?.automatic, false)
  }

  func testKeyboardLanguageSelectsTheListsAndAMissingListKeepsTheSystemPath() throws {
    XCTAssertEqual(FrequencyLists.languages(for: "pt"), ["pt_BR", "en"])
    XCTAssertEqual(FrequencyLists.languages(for: "en"), ["en", "pt_BR"])
    XCTAssertNil(FrequencyLists.languages(for: "es"))
    let partial = try bundle(["FrequencyWords-pt_BR.txt": "não 100\n"])
    XCTAssertNil(FrequencyLists.load(for: "pt", bundle: partial))
    var files = ["FrequencyWords-pt_BR.txt": "não 100\n", "FrequencyWords-en.txt": "the 100\n"]
    XCTAssertNil(FrequencyLists.load(for: "pt", bundle: try bundle(files)), "Without the weights, esta always becomes está")
    files["AccentWeights-pt.tsv"] = Self.weights; files["AccentWeights-en.tsv"] = Self.englishWeights
    let complete = try bundle(files)
    XCTAssertEqual(FrequencyLists.load(for: "en", bundle: complete)?.map(\.language), ["en", "pt_BR"])
    XCTAssertEqual(FrequencyLists.load(for: "pt", bundle: complete)?.first?.priors["não"], 2)
    XCTAssertNil(FrequencyLists.load(for: "es", bundle: complete))
  }
}
