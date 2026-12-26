import XCTest
@testable import ClarifyContracts

final class TypingCorrectionTests: XCTestCase {
  func testSentenceStartsAfterTerminalPunctuationQuotesAndWhitespace() {
    for text in ["", "Olá. ", "Olá! ", "Olá?  ", "Olá!\u{00a0}", "“Olá.” ", "Olá\n", "Olá\n  ", "1. ", "a. ", "(", "Olá\n¿", "Olá. “"] {
      XCTAssertTrue(KeyboardState.startsSentence(after: text), text)
    }
    for text in ["Olá", "Olá.", "Olá.”", "Olá, ", "Olá… ", "Olá... ", "Olá.) ", "Olá “", "( ", "pão etc. ", "Pág. ", "1", "2 ", "Olá\n42",
                 "word 1", "12.3", "Olá\n12.3 ", "gmail.", "https://example.com"] {
      XCTAssertFalse(KeyboardState.startsSentence(after: text), text)
    }
    var state = KeyboardState(); state.didInsert(" "); XCTAssertEqual(state.shift, .once)
    state.didInsert("Q"); XCTAssertEqual(state.shift, .off)
    state.shift = .caps; state.didInsert("Q"); XCTAssertEqual(state.shift, .caps)
  }
  private func context(_ before: String, after: String = "") -> TypingContext {
    TypingContext(document: UUID(), before: before, after: after)
  }
  func testPortugueseCorrectionCanBeUndoneAndRejected() {
    var engine = TypingCorrection()
    var field = context("Olá, voce")
    XCTAssertEqual(engine.replacement(in: field, candidate: "você", separator: " ", automatic: true),
      TypingEdit(deleteCount: 4, text: "você "))
    field.before = "Olá, você "
    XCTAssertEqual(engine.original(in: field), "voce")
    XCTAssertEqual(engine.revert(in: field), TypingEdit(deleteCount: 5, text: "voce"))
    field.before = "Olá, voce"
    XCTAssertNil(engine.replacement(in: field, candidate: "você", separator: " ", automatic: true))
  }
  func testUndoCannotDeleteTextInAnotherFieldOrAfterCursorMovement() {
    var engine = TypingCorrection()
    var field = context("teh")
    XCTAssertNotNil(engine.replacement(in: field, candidate: "the", separator: " ", automatic: true))
    field.before = "the "
    var other = field; other.document = UUID()
    XCTAssertNil(engine.original(in: other))
    other = field; other.after = "another word"
    XCTAssertNil(engine.original(in: other))
    field.before += "x"
    XCTAssertNil(engine.revert(in: field))
  }
  func testIdentifiersURLsEmailAndPartialWordsAreExcluded() {
    for token in ["https://clarfy", "victor@clarfy", "build123", "foo_bar", "gsk-test"] {
      XCTAssertNil(TypingCorrection.word(in: context(token)))
    }
    XCTAssertNil(TypingCorrection.word(in: context("te", after: "xt")))
    var selected = context("teh"); selected.hasSelection = true
    XCTAssertNil(TypingCorrection.word(in: selected))
    XCTAssertFalse(TypingCorrection.canAutomaticallyReplace("GROQ", with: "grow"))
    XCTAssertFalse(TypingCorrection.canAutomaticallyReplace("iPhone", with: "phone"))
    XCTAssertFalse(TypingCorrection.canAutomaticallyReplace("clarify", with: "claridade"))
    XCTAssertNil(TypingCorrection.word(in: context("word ")))
  }
  func testManualSuggestionAndUnicodeUseCharacterCounts() {
    var engine = TypingCorrection()
    let field = context("🙂 cafe")
    XCTAssertEqual(engine.replacement(in: field, candidate: "café", separator: " ", automatic: false),
      TypingEdit(deleteCount: 4, text: "café "))
    XCTAssertTrue(TypingCorrection.canAutomaticallyReplace("teh", with: "the"))
    XCTAssertTrue(TypingCorrection.canAutomaticallyReplace("ola", with: "olá"))
  }
  func testAccidentalRepeatedLetterIsRemovedBeforeChangingAnotherLetter() {
    XCTAssertEqual(TypingCorrection.rankedCandidates(for: "obrigaddo", guesses: ["obrigando", "obrigado"]).first, "obrigado")
    XCTAssertEqual(TypingCorrection.rankedCandidates(for: "teh", guesses: ["the", "ter"]).first, "the")
  }
  func testOneLetterAndAMissingApostropheCanBeCorrected() {
    var engine = TypingCorrection()
    XCTAssertEqual(engine.replacement(in: context("ele e"), candidate: "é", separator: " ", automatic: true),
      TypingEdit(deleteCount: 1, text: "é "))
    XCTAssertEqual(engine.replacement(in: context("I dont"), candidate: "don't", separator: " ", automatic: true),
      TypingEdit(deleteCount: 4, text: "don't "))
  }
  func testTheLastWordOfANameCorrectsTheWordsBeforeIt() {
    var engine = TypingCorrection()
    var field = context("em são paulo")
    XCTAssertEqual(engine.replacement(in: field, candidate: "Paulo", separator: " ", automatic: true),
      TypingEdit(deleteCount: 9, text: "São Paulo "))
    field.before = "em São Paulo "
    XCTAssertEqual(engine.revert(in: field), TypingEdit(deleteCount: 10, text: "são paulo"))
    field.before = "em são paulo"
    XCTAssertNil(engine.replacement(in: field, candidate: "Paulo", separator: " ", automatic: true))
    engine.reset()
    XCTAssertEqual(engine.replacement(in: context("em São paulo"), candidate: "Paulo", separator: " ", automatic: true),
      TypingEdit(deleteCount: 5, text: "Paulo "))
  }
  func testATextShortcutCanStandForAnyTextAndCanBeRejected() {
    var engine = TypingCorrection()
    var field = context("Oi (omw")
    XCTAssertEqual(engine.expansion(in: field, text: "On my way!", separator: " ", automatic: true),
      TypingEdit(deleteCount: 3, text: "On my way! "))
    field.before = "Oi (On my way! "
    XCTAssertEqual(engine.original(in: field), "omw")
    XCTAssertEqual(engine.revert(in: field), TypingEdit(deleteCount: 11, text: "omw"))
    field.before = "Oi (omw"
    XCTAssertNil(engine.expansion(in: field, text: "On my way!", separator: " ", automatic: true))
    XCTAssertNotNil(engine.expansion(in: field, text: "On my way!", separator: " ", automatic: false), "A tap still expands it")
    for text in ["", "omw ", "("] {
      XCTAssertNil(engine.expansion(in: context(text), text: "On my way!", separator: " ", automatic: true), text)
    }
  }
  func testChoosingTheOriginalKeepsItAfterDeletingAndRetypingTheSpace() {
    var engine = TypingCorrection()
    let field = context("voce")
    XCTAssertEqual(engine.keepOriginal(in: field), TypingEdit(deleteCount: 0, text: " "))
    XCTAssertNil(engine.replacement(in: field, candidate: "você", separator: " ", automatic: true))
  }
  func testDeletingACorrectionAndTypingTheWordAgainKeepsItAsTyped() {
    for (typed, candidate) in [("teh", "the"), ("naose", "não se")] {
      var engine = TypingCorrection()
      var field = context("a " + typed)
      XCTAssertNotNil(engine.replacement(in: field, candidate: candidate, separator: " ", automatic: true))
      field.before = "a " + candidate + " "
      while field.before != "a " { engine.delete(in: field); field.before.removeLast() }
      field.before = "a " + typed
      XCTAssertNil(engine.replacement(in: field, candidate: candidate, separator: " ", automatic: true))
      // The next word ends this.
      field.before += " b"
      XCTAssertNil(engine.replacement(in: field, candidate: "b", separator: " ", automatic: true))
      field.before = "a " + typed
      XCTAssertNotNil(engine.replacement(in: field, candidate: candidate, separator: " ", automatic: true))
    }
  }
  func testTheNextWordChangesOnlyAWordThatWaitsAtThatPlace() {
    var engine = TypingCorrection()
    var field = context("a casa e")
    XCTAssertNil(engine.replacement(in: field, candidate: "e", separator: " ", automatic: true))
    field.before += " "; engine.wait(in: field)
    field.before += "bonita"
    XCTAssertEqual(engine.waitingWord(in: field)?.typed, "e")
    XCTAssertEqual(engine.waitingWord(in: field)?.before, "a casa ")
    XCTAssertEqual(engine.replacement(in: field, candidate: "bonita", separator: " ", automatic: true, earlier: ("e", "é")),
      TypingEdit(deleteCount: 8, text: "é bonita "))
    field.before = "a casa é bonita "
    XCTAssertEqual(engine.revert(in: field), TypingEdit(deleteCount: 9, text: "e bonita"))
    // An accent that came too early shows what the user typed.
    field.before = "ainda esta"
    XCTAssertNotNil(engine.replacement(in: field, candidate: "está", separator: " ", automatic: true))
    field.before = "ainda está "; engine.wait(in: field)
    field.before += "semana"
    XCTAssertEqual(engine.waitingWord(in: field)?.typed, "esta")
    XCTAssertEqual(engine.waitingWord(in: field)?.written, "está")
    // An apostrophe changes the length.
    field.before = "its"
    XCTAssertNotNil(engine.replacement(in: field, candidate: "it's", separator: " ", automatic: true))
    field.before = "it's "; engine.wait(in: field)
    field.before += "own"
    XCTAssertEqual(engine.waitingWord(in: field)?.typed, "its")
    XCTAssertEqual(engine.replacement(in: field, candidate: "own", separator: " ", automatic: true, earlier: ("it's", "its")),
      TypingEdit(deleteCount: 8, text: "its own "))
    field.before = "ainda esta"
    XCTAssertNotNil(engine.replacement(in: field, candidate: "está", separator: " ", automatic: true))
    field.before = "ainda está "; engine.wait(in: field)
    field.before += "semana"
    var other = field; other.after = " fim"
    XCTAssertNil(engine.waitingWord(in: other))
    other = field; other.before = "ainda está, semana"
    XCTAssertNil(engine.waitingWord(in: other))
  }
  func testAWordThatTheUserChoseStaysAsTypedUntilAReset() {
    // By the undo chip.
    var engine = TypingCorrection()
    var field = context("na secretaria")
    XCTAssertNotNil(engine.replacement(in: field, candidate: "secretária", separator: " ", automatic: true))
    field.before = "na secretária "
    XCTAssertNotNil(engine.revert(in: field, keepSeparator: true))
    // By the typed word in the row.
    field.before = "na secretaria teh"
    XCTAssertNotNil(engine.keepOriginal(in: field))
    for _ in 0..<2 {
      field.before = "na secretaria teh da"
      XCTAssertNil(engine.replacement(in: field, candidate: "da", separator: " ", automatic: true))
      field.before = "na secretaria teh da secretaria"
      XCTAssertNil(engine.replacement(in: field, candidate: "secretária", separator: " ", automatic: true), "Another word does not end it")
      field.before = "na secretaria teh da secretaria e teh"
      XCTAssertNil(engine.replacement(in: field, candidate: "the", separator: " ", automatic: true))
    }
    XCTAssertNotNil(engine.replacement(in: field, candidate: "the", separator: " ", automatic: false), "A tap still replaces it")
    engine.reset()
    XCTAssertNotNil(engine.replacement(in: field, candidate: "the", separator: " ", automatic: true))
  }
  func testBackspaceAfterACorrectionStillOffersTheTypedWord() {
    for separator in [" ", "."] {
      var engine = TypingCorrection()
      var field = context("a teh")
      XCTAssertNotNil(engine.replacement(in: field, candidate: "the", separator: separator, automatic: true))
      field.before = "a the" + separator
      engine.delete(in: field); field.before.removeLast()
      XCTAssertEqual(engine.original(in: field), "teh", "The separator is gone, and the correction is still there")
      var later = field; later.before = "a th"
      XCTAssertNil(engine.original(in: later))
      later.before = "a thex"
      XCTAssertNil(engine.original(in: later))
      XCTAssertEqual(engine.revert(in: field, keepSeparator: true), TypingEdit(deleteCount: 3, text: "teh"))
      XCTAssertNil(engine.replacement(in: context("a teh"), candidate: "the", separator: " ", automatic: true))
    }
  }
  func testAWindowThatStartsInsideTheEarlierWordDoesNotRewriteIt() {
    // The host shows only the last 5 characters of "eu não sei".
    var engine = TypingCorrection()
    var field = context("u nao")
    XCTAssertNotNil(engine.replacement(in: field, candidate: "não", separator: " ", automatic: true))
    field.before = "u não "; engine.wait(in: field)
    field.before = "o sei"
    XCTAssertNil(engine.waitingWord(in: field), "Only the last letter of the word is there")
    // A window that starts at the word, or before it, has the whole word.
    field.before = "não sei"
    XCTAssertEqual(engine.waitingWord(in: field)?.typed, "nao")
    field.before = " não sei"
    XCTAssertEqual(engine.waitingWord(in: field)?.written, "não")
  }
  func testALetterDirectlyAfterADotReturnsTheWordToItsTypedForm() {
    var engine = TypingCorrection()
    var field = context("o google")
    XCTAssertNotNil(engine.replacement(in: field, candidate: "Google", separator: ".", automatic: true))
    field.before = "o Google."
    XCTAssertEqual(engine.revertLabel(in: field), TypingEdit(deleteCount: 7, text: "google."))
    XCTAssertNil(engine.revertLabel(in: field), "Only one time")
    XCTAssertNotNil(engine.replacement(in: context("o google"), candidate: "Google", separator: " ", automatic: true), "The word is not refused")
    // A space, or a text that changed, is no address.
    field.before = "o Google "
    XCTAssertNil(engine.revertLabel(in: field))
    field.before = "o google"
    XCTAssertNotNil(engine.replacement(in: field, candidate: "Google", separator: ".", automatic: true))
    field.before = "o Google. "
    XCTAssertNil(engine.revertLabel(in: field))
  }
  func testCorrectionUndoSurvivesTheDocumentProxyContextLimit() {
    var engine = TypingCorrection()
    var field = context(String(repeating: "a ", count: 23) + "teh")
    XCTAssertNotNil(engine.replacement(in: field, candidate: "the", separator: " ", automatic: true))
    field.before = String((String(field.before.dropLast(3)) + "the ").suffix(49))
    XCTAssertEqual(engine.original(in: field), "teh")
    XCTAssertEqual(engine.revert(in: field), TypingEdit(deleteCount: 4, text: "teh"))
  }
}
