import XCTest
@testable import ClarifyContracts

// Small invented lists. The counts only set the ratios that a test needs.
final class LexiconRankerTests: XCTestCase {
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
    """)
  private let english = FrequencyLexicon(language: "en", text: """
    the 22000000
    can 3000000
    we 6000000
    move 300000
    call 570000
    """)

  private func ranker(validate: ((String) -> Bool)? = nil) -> LexiconRanker {
    LexiconRanker(lexicons: [portuguese, english], validate: validate)
  }

  func testMissingAccentIsReplacedAndKeepsCapitalisation() {
    XCTAssertEqual(ranker().choose("voce", before: "Oi, "), CorrectionChoice(candidates: ["você"], automatic: true))
    XCTAssertEqual(ranker().choose("Voce", before: ""), CorrectionChoice(candidates: ["Você"], automatic: true))
  }

  func testCommonWordStaysAndAmbiguousAccentIsOnlyOffered() {
    XCTAssertEqual(ranker().choose("voo", before: "O "), CorrectionChoice(candidates: [], automatic: false))
    let choice = ranker().choose("esta", before: "A casa ")
    XCTAssertEqual(choice?.candidates.first, "está")
    XCTAssertEqual(choice?.automatic, false)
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
    let ranker = LexiconRanker(lexicons: [pt], validate: { _ in true })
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
    XCTAssertFalse(TypingCorrection.canAutomaticallyReplace("wassa", with: "wanna"))
    XCTAssertFalse(TypingCorrection.canAutomaticallyReplace("wamsa", with: "wanna"))
    XCTAssertFalse(TypingCorrection.canAutomaticallyReplace("WAMMA", with: "wanna"))
    XCTAssertEqual(ranker.choose("Wamma", before: "Call ")?.automatic, false)
    let protected = LexiconRanker(lexicons: [en], validate: { $0 == "wamma" })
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
    XCTAssertFalse(TypingCorrection.canAutomaticallyReplace("wama", with: "wanna"))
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
    XCTAssertEqual(ranker().choose("hkje", before: "Até "), CorrectionChoice(candidates: ["hoje"], automatic: true))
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
    let ranker = LexiconRanker(lexicons: [pt], validate: { _ in true })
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
    XCTAssertFalse(TypingCorrection.canAutomaticallyReplace("ima", with: "ímã"))
    XCTAssertFalse(TypingCorrection.canAutomaticallyReplace("ima", with: "irmã", contextualAccent: true))
    XCTAssertEqual(ranker.choose("analise", before: "Peço que ")?.automatic, false)
    XCTAssertEqual(ranker.choose("manha", before: "Fez tanta ")?.automatic, false)
    XCTAssertEqual(ranker.choose("manha", before: "De ")?.automatic, true)
  }

  func testLongerSubjectsAndFirstPersonPastDoNotCrossClauses() {
    let pt = FrequencyLexicon(language: "pt_BR", text: "está 4100000\nesta 470000\nsai 53000\nsaí 17000")
    let ranker = LexiconRanker(lexicons: [pt])
    for prefix in ["O portão da garagem ", "A luz do banheiro ", "Será que o trem ainda "] {
      XCTAssertEqual(ranker.choose("esta", before: prefix)?.automatic, true, prefix)
    }
    for prefix in ["Comprei o bilhete do trem ", "A moça trouxe ", "Por favor escolha ", "O portão da garagem. ",
                   "Vou pagar o aluguel ainda ", "A partir de hoje ", "Minha irmã trouxe "] {
      XCTAssertEqual(ranker.choose("esta", before: prefix)?.automatic, false, prefix)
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
      voltará 90000
      voltara 3000
      """)
    let ranker = LexiconRanker(lexicons: [pt])
    for (prefix, word, expected) in [("Perto do ", "deposito", "depósito"), ("Uma ", "fabrica", "fábrica"),
                                     ("Recebi uma ", "critica", "crítica")] {
      let choice = ranker.choose(word, before: prefix)
      XCTAssertEqual(choice?.candidates.first, expected)
      XCTAssertEqual(choice?.automatic, true, prefix)
    }
    for (prefix, word) in [("Eu ", "deposito"), ("Ela a ", "critica"), ("Minha irmã ", "medica"),
                           ("A criança fez ", "manha"), ("A empresa ", "fabrica"), ("Antes de ", "voltara")] {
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
                            "NextWords-pt.tsv": "vamos\treunir\n"])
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
    XCTAssertEqual(ranker(validate: { $0 == "hojea" }).choose("hojea", before: "")?.automatic, false)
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
      "FrequencyWords-pt_BR.txt": "marco 1600\nmarço 6000\nesta 50000\nestá 400000\nas 50000\nàs 5000\npais 5000\npaís 4000",
      "FrequencyWords-en.txt": "the 100",
      "PortugueseContext.tsv": "mês de marco\tmarço\ntom esta\testá\nainda esta\testá\nmanhã as\tàs\nmeu pais\tpaís\nno pais\tpaís"
    ]
    let loaded = try XCTUnwrap(FrequencyLists.load(for: "pt", bundle: bundle(resources)))
    let model = LexiconRanker(lexicons: loaded)
    for (prefix, word, expected) in [("O mês de ", "marco", "março"), ("No ", "pais", "país"),
                                     ("O seu pedido ainda ", "esta", "está")] {
      let choice = try XCTUnwrap(model.choose(word, before: prefix))
      XCTAssertTrue(choice.automatic, prefix)
      XCTAssertEqual(choice.candidates.first, expected)
    }
    for (prefix, word) in [("Conheci Tom ", "esta"), ("Vou pagar ainda ", "esta"),
                           ("Essa manhã ", "as"), ("Os meu ", "pais"), ("O mês. De ", "marco"),
                           ("O mês de ", "Marco")] {
      XCTAssertEqual(model.choose(word, before: prefix)?.automatic, false, prefix)
    }
    resources.removeValue(forKey: "PortugueseContext.tsv")
    let fallback = try XCTUnwrap(FrequencyLists.load(for: "pt", bundle: bundle(resources)))
    XCTAssertEqual(LexiconRanker(lexicons: fallback).choose("marco", before: "O mês de ")?.automatic, false)
  }

  func testKeyboardLanguageSelectsTheListsAndAMissingListKeepsTheSystemPath() throws {
    XCTAssertEqual(FrequencyLists.languages(for: "pt"), ["pt_BR", "en"])
    XCTAssertEqual(FrequencyLists.languages(for: "en"), ["en", "pt_BR"])
    XCTAssertNil(FrequencyLists.languages(for: "es"))
    let partial = try bundle(["FrequencyWords-pt_BR.txt": "não 100\n"])
    XCTAssertNil(FrequencyLists.load(for: "pt", bundle: partial))
    let complete = try bundle(["FrequencyWords-pt_BR.txt": "não 100\n", "FrequencyWords-en.txt": "the 100\n"])
    XCTAssertEqual(FrequencyLists.load(for: "en", bundle: complete)?.map(\.language), ["en", "pt_BR"])
    XCTAssertEqual(FrequencyLists.load(for: "pt", bundle: complete)?.first?.priors["não"], 2)
    XCTAssertNil(FrequencyLists.load(for: "es", bundle: complete))
  }
}
