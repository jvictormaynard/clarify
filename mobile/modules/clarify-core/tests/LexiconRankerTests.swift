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

  func testUnknownWordUsesAKeyErrorAndANameStays() {
    XCTAssertEqual(ranker().choose("hkje", before: "Até "), CorrectionChoice(candidates: ["hoje"], automatic: true))
    // An unlisted capitalised word inside a sentence is probably a name.
    XCTAssertEqual(ranker().choose("Hkje", before: "Falei com ")?.automatic, false)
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

  func testKeyboardLanguageSelectsTheListsAndAMissingListKeepsTheSystemPath() throws {
    XCTAssertEqual(FrequencyLists.languages(for: "pt"), ["pt_BR", "en"])
    XCTAssertEqual(FrequencyLists.languages(for: "en"), ["en", "pt_BR"])
    XCTAssertNil(FrequencyLists.languages(for: "es"))
    func bundle(_ files: [String: String]) throws -> Bundle {
      let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
      try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
      addTeardownBlock { try? FileManager.default.removeItem(at: directory) }
      for (name, text) in files { try text.write(to: directory.appendingPathComponent(name), atomically: true, encoding: .utf8) }
      return try XCTUnwrap(Bundle(url: directory))
    }
    let partial = try bundle(["FrequencyWords-pt_BR.txt": "não 100\n"])
    XCTAssertNil(FrequencyLists.load(for: "pt", bundle: partial))
    let complete = try bundle(["FrequencyWords-pt_BR.txt": "não 100\n", "FrequencyWords-en.txt": "the 100\n"])
    XCTAssertEqual(FrequencyLists.load(for: "en", bundle: complete)?.map(\.language), ["en", "pt_BR"])
    XCTAssertEqual(FrequencyLists.load(for: "pt", bundle: complete)?.first?.priors["não"], 2)
    XCTAssertNil(FrequencyLists.load(for: "es", bundle: complete))
  }
}
