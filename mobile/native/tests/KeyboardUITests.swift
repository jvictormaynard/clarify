import UIKit
import XCTest
@testable import KeyboardUI
import KeyboardHostSupport

private final class SourceProcessState: NSObject {
  var pid: Int32 = 5127
  var source: Any? = "com.clarify.fixture.host"
  var replacementPID: Int32?
  @objc var processIdentifier: Int32 { pid }
  @objc var sourceBundleIdentifier: Any? {
    if let replacementPID { pid = replacementPID }
    return source
  }
}

private final class UnexpectedSourceProcessState: NSObject {
  @objc var processIdentifier: String { "5127" }
  @objc var sourceBundleIdentifier: String { "com.clarify.fixture.host" }
}

@MainActor
private class Field: NSObject, UITextDocumentProxy {
  // UIKit has no identifier for a field that closes. The protocol promises one,
  // so a direct read stops the process.
  var closed = false
  private var identifier = UUID()
  var documentIdentifier: UUID {
    get { XCTAssertFalse(closed, "A closing field has no identifier"); return identifier }
    set { identifier = newValue }
  }
  override func value(forKey key: String) -> Any? {
    closed && key == #keyPath(UITextDocumentProxy.documentIdentifier) ? nil : super.value(forKey: key)
  }
  var before = ""
  var after = ""
  var contextAvailable = true
  var contextLimit = 50
  var afterContextLimit: Int?
  var deferCaretContext = false
  var retainedCaretContext: (before: String, after: String)?
  func flushCaretContext() { retainedCaretContext = nil }
  // Like iOS, this reports nil when there is no text on that side of the cursor.
  private func context(_ text: Substring) -> String? { contextAvailable && !text.isEmpty ? String(text) : nil }
  var documentContextBeforeInput: String? { context((retainedCaretContext?.before ?? before).suffix(contextLimit)) }
  var documentContextAfterInput: String? { context((retainedCaretContext?.after ?? after).prefix(afterContextLimit ?? contextLimit)) }
  var documentInputMode: UITextInputMode? { nil }
  var selectedText: String?
  var hasText: Bool { !before.isEmpty || !after.isEmpty }
  var autocorrectionType: UITextAutocorrectionType = .yes
  var spellCheckingType: UITextSpellCheckingType = .yes
  var keyboardType: UIKeyboardType = .default
  var keyboardAppearance: UIKeyboardAppearance = .default
  var returnKeyType: UIReturnKeyType = .default
  var enablesReturnKeyAutomatically = false
  var isSecureTextEntry = false
  var autocapitalizationType: UITextAutocapitalizationType = .sentences
  var didInsert: ((String) -> Void)?
  var didAdjust: (() -> Void)?
  func insertText(_ text: String) {
    before += text; selectedText = nil; didInsert?(before)
  }
  func deleteBackward() { if !before.isEmpty { before.removeLast() } }
  func adjustTextPosition(byCharacterOffset offset: Int) {
    if deferCaretContext, retainedCaretContext == nil { retainedCaretContext = (before, after) }
    if let selected = selectedText { before += selected; selectedText = nil }
    let text = before + after
    let position = min(text.utf16.count, max(0, before.utf16.count + offset))
    let index16 = text.utf16.index(text.utf16.startIndex, offsetBy: position)
    guard let index = String.Index(index16, within: text) else { return }
    before = String(text[..<index]); after = String(text[index...])
    didAdjust?()
  }
  func setMarkedText(_ markedText: String, selectedRange: NSRange) {}
  func unmarkText() {}
}

// A host can implement the optional UIKit getter and still return nil.
private final class ChatField: Field {
  @objc var textContentType: UITextContentType!
}

@MainActor
private final class SelectionKeyboard: KeyboardViewController {
  let field = Field()
  var fullAccess = true
  override var textDocumentProxy: UITextDocumentProxy { field }
  override var hasFullAccess: Bool { fullAccess }
  // This ordinary child-controller fixture has no system input-mode host.
  // The real InputField and opening diagnostic retain UIKit's host query.
  override var needsInputModeSwitchKey: Bool { false }
  var spelling: SpellingDictionary?
  override func makeSpelling() -> SpellingDictionary { spelling ?? super.makeSpelling() }
}

// Fixed spelling data for layout tests. A fresh simulator can still be loading
// the system dictionaries and then return no suggestions.
private struct FixedSpelling: SpellingDictionary {
  var guesses: [String: [String]]
  var languages: [String] { ["en_US"] }
  func isWord(_ word: String, language: String) -> Bool { guesses[word.lowercased()] == nil }
  func guesses(forWordRange range: NSRange, in text: String, language: String) -> [String] {
    guesses[(text as NSString).substring(with: range).lowercased()] ?? []
  }
}

@MainActor
private final class InputField: UITextField {
  let keyboard = KeyboardViewController()
  override var inputViewController: UIInputViewController? { keyboard }
}

// A key grid on a clock that moves only when the test moves it.
@MainActor
private final class GridTyping {
  let grid = KeyGridView(frame: CGRect(x: 0, y: 0, width: 393, height: KeyboardKeySizing.standard.gridHeight))
  var clock: TimeInterval = 100
  var text = ""
  init() {
    grid.uptime = { [weak self] in self?.clock ?? 0 }
    grid.onInsert = { [weak self] in self?.text += $0 }
    grid.model.shift = .off; grid.rebuild(); grid.layoutIfNeeded()
  }
  private func keys(_ view: UIView) -> [KeyButton] { view.subviews.flatMap { ($0 as? KeyButton).map { [$0] } ?? keys($0) } }
  func key(_ label: String) throws -> KeyButton { try XCTUnwrap(keys(grid).first { $0.accessibilityLabel == label }, label) }
  func center(_ label: String) throws -> CGPoint {
    let key = try key(label)
    return key.convert(CGPoint(x: key.bounds.midX, y: key.bounds.midY), to: grid)
  }
  func tap(_ label: String) throws { let point = try center(label); grid.beginPress(label, at: point); grid.endPress(label, at: point) }
  func hold(_ label: String) throws { grid.beginPress("hold", at: try center(label)); clock += 0.6; grid.updateHold() }
  func release(_ label: String) throws { grid.endPress("hold", at: try center(label)) }
  var picker: AccentPicker? { grid.subviews.compactMap { $0 as? AccentPicker }.first }
  func point(of choice: String) throws -> CGPoint {
    let picker = try XCTUnwrap(picker), label = try XCTUnwrap(picker.subviews.compactMap { $0 as? UILabel }.first { $0.text == choice })
    return picker.convert(label.center, to: grid)
  }
}

@MainActor
private final class ImpactFeedbackSpy: UIImpactFeedbackGenerator {
  var pulses = 0
  var preparations = 0
  override func impactOccurred() { pulses += 1 }
  override func prepare() { preparations += 1 }
}

final class KeyboardUITests: XCTestCase {
  func testTypingGivesTheTopRowToCorrectionsAndTheToolsReturnAfterAPause() async throws {
    try await MainActor.run {
      let spelling = FixedSpelling(guesses: ["helllo": ["hello", "hell"]])
      let (keyboard, store, window) = try self.makeDictationFixture(spelling: spelling)
      defer { window.isHidden = true; try? FileManager.default.removeItem(at: store.root) }
      var time: TimeInterval = 100
      keyboard.barClock = { time }
      XCTAssertFalse(store.keyboardAutocorrectEnabled())
      let assistant = TypingAssistant(autocorrectionEnabled: store.keyboardAutocorrectEnabled(), spelling: spelling)
      let field = Field(); field.before = "I would say helllo"
      XCTAssertTrue(assistant.suggestions(field).isEmpty)
      assistant.insert(" ", into: field)
      XCTAssertEqual(field.before, "I would say helllo ")
      let row = try XCTUnwrap(self.descendants(keyboard.view).first { $0.accessibilityIdentifier == "clarify.keyboard.suggestions" } as? UIStackView)
      let slots = row.arrangedSubviews.compactMap { $0 as? SuggestionButton }
      let lines = row.subviews.filter { !($0 is UIButton) }
      let titles = { slots.map { $0.title(for: .normal) } }
      let capsule = try self.outputCapsule(keyboard)
      let mic = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? RecordControl }.first)
      let grid = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? KeyGridView }.first)
      XCTAssertEqual(slots.count, 3)

      // With autocorrect off, typing keeps the output pill and the microphone.
      keyboard.field.before = "I would say hell"; grid.onInsert?("l")
      XCTAssertTrue(row.isHidden); XCTAssertFalse(capsule.isHidden); XCTAssertFalse(mic.isHidden)

      // Corrections are local: an expired app session must not hide them.
      time += 2
      try store.setKeyboardAutocorrectEnabled(true)
      var expired = store.snapshot(); expired.heartbeat -= 60; try store.write(expired, to: "state.json")
      keyboard.refreshFromStore()
      XCTAssertTrue(row.isHidden, "A refresh without a keystroke must not show the corrections")
      grid.onInsert?("o")
      XCTAssertEqual(keyboard.field.before, "I would say helllo")
      XCTAssertFalse(row.isHidden); XCTAssertTrue(capsule.isHidden); XCTAssertTrue(mic.isHidden)
      XCTAssertEqual(titles(), ["“helllo”", "hello", "hell"])
      XCTAssertEqual(slots.map(\.isMarked), [false, true, false], "A box marks the word that Space inserts")
      XCTAssertEqual(lines.map(\.isHidden), [true, true], "No line touches the box")
      for width in [CGFloat(320), 393, 430] {
        keyboard.view.frame.size.width = width; keyboard.view.layoutIfNeeded()
        XCTAssertEqual(row.frame.minX, 0, accuracy: 1); XCTAssertEqual(row.frame.maxX, width, accuracy: 1)
        XCTAssertEqual(slots[0].frame.width, slots[2].frame.width, accuracy: 1)
      }
      keyboard.view.frame.size.width = 393; keyboard.view.layoutIfNeeded()
      time += 5; keyboard.refreshFromStore()
      XCTAssertFalse(row.isHidden, "Options for an open word must stay until the user acts")

      // The automatic fix leaves an undo chip with a symbol, not a text arrow.
      grid.onInsert?(" ")
      XCTAssertEqual(keyboard.field.before, "I would say hello ")
      XCTAssertEqual(titles(), ["helllo", nil, nil])
      XCTAssertFalse(slots.contains(where: \.isMarked))
      XCTAssertNotNil(slots[0].image(for: .normal)); XCTAssertNil(slots[1].image(for: .normal))
      time += TypingBarMode.idle + 0.1; keyboard.refreshFromStore()
      XCTAssertFalse(row.isHidden, "The undo chip holds the row briefly")
      time += TypingBarMode.undoHold; keyboard.refreshFromStore()
      XCTAssertTrue(row.isHidden); XCTAssertFalse(capsule.isHidden); XCTAssertFalse(mic.isHidden)

      // A word without options holds the row only until the pause.
      grid.onInsert?("x"); XCTAssertFalse(row.isHidden)
      time += TypingBarMode.idle - 0.1; keyboard.refreshFromStore(); XCTAssertFalse(row.isHidden)
      time += 0.2; keyboard.refreshFromStore(); XCTAssertTrue(row.isHidden)

      // A selection returns the pill with its text actions at once.
      grid.onInsert?("y"); XCTAssertFalse(row.isHidden)
      keyboard.field.selectedText = "Clarify"; keyboard.selectionDidChange(nil)
      XCTAssertTrue(row.isHidden); XCTAssertFalse(capsule.isHidden); XCTAssertNotNil(capsule.configuration?.image)
      keyboard.field.selectedText = nil; keyboard.selectionDidChange(nil)
      XCTAssertTrue(row.isHidden, "A selection ends typing mode")

      // An empty field returns the tools at once.
      grid.onInsert?("z"); XCTAssertFalse(row.isHidden)
      keyboard.field.before = ""; keyboard.field.after = ""; keyboard.refreshFromStore()
      XCTAssertTrue(row.isHidden); XCTAssertFalse(capsule.isHidden)

      assistant.autocorrectionEnabled = true
      field.before = "I would say helllo"; assistant.insert(" ", into: field)
      XCTAssertEqual(field.before, "I would say hello ")
      assistant.autocorrectionEnabled = false
      assistant.delete(in: field)
      XCTAssertEqual(field.before, "I would say hello", "Disabling must discard correction undo state")
      grid.onInsert?("w"); XCTAssertFalse(row.isHidden)
      try store.setKeyboardAutocorrectEnabled(false)
      keyboard.refreshFromStore(); XCTAssertTrue(row.isHidden); XCTAssertFalse(capsule.isHidden)
      XCTAssertFalse(SharedState(root: store.root).keyboardAutocorrectEnabled())
    }
  }
  func testInactiveMicrophoneErrorLeavesTypingAvailableAcrossKeyboardOpenings() async throws {
    try await MainActor.run {
      let (original, store, window) = try self.makeDictationFixture()
      var keyboard = original
      defer {
        keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
        window.isHidden = true; try? FileManager.default.removeItem(at: store.root)
      }
      for expiredHeartbeat in [false, true] {
        var state = store.snapshot(); state.phase = .error
        state.message = L("O áudio foi interrompido. Abra o Clarify para reativar o microfone.")
        state.sessionActive = expiredHeartbeat
        state.heartbeat = Date().timeIntervalSince1970 - (expiredHeartbeat ? 4 : 0)
        try store.write(state, to: "state.json"); keyboard.refreshFromStore()
        for _ in 0..<2 {
          keyboard = try self.replaceKeyboard(keyboard, store: store, window: window)
          keyboard.refreshFromStore(); keyboard.view.layoutIfNeeded()
          let panel = try XCTUnwrap(self.descendants(keyboard.view).first { $0.accessibilityIdentifier == "clarify.keyboard.recording-panel" })
          let grid = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? KeyGridView }.first)
          XCTAssertTrue(panel.isHidden, "An inactive microphone must not require dismissing an error")
          XCTAssertFalse(grid.isHidden)
          let key = try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.currentTitle?.lowercased() == "a" })
          let before = keyboard.field.before
          key.sendActions(for: .touchUpInside)
          XCTAssertEqual(keyboard.field.before.lowercased(), before.lowercased() + "a")
          XCTAssertTrue(store.commands().isEmpty, "Typing must not start dictation")
        }
      }
    }
  }
  func testErrorCauseRemainsVisibleBesidePermanentCapsuleAndRecoverableText() async throws {
    try await MainActor.run {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer { window.isHidden = true; try? FileManager.default.removeItem(at: store.root) }
      let caption = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UILabel }.first { $0.accessibilityIdentifier == "clarify.keyboard.recording-status" })
      let panel = try XCTUnwrap(self.descendants(keyboard.view).first { $0.accessibilityIdentifier == "clarify.keyboard.recording-panel" })
      let capsule = try self.outputCapsule(keyboard)
      for language in ["pt", "en", "es"] {
        for width in [CGFloat(320), 375, 430] {
          var state = store.snapshot(); state.phase = .error; state.operationID = UUID().uuidString
          state.message = L("A reescrita falhou. Você pode inserir a transcrição original.", language: language)
          state.text = "Preserved original"; state.heartbeat = Date().timeIntervalSince1970
          try store.write(state, to: "state.json"); keyboard.refreshFromStore()
          keyboard.view.frame.size.width = width; keyboard.view.layoutIfNeeded()
          XCTAssertFalse(caption.isHidden); XCTAssertEqual(caption.text, state.message)
          XCTAssertFalse(capsule.isHidden); XCTAssertEqual(capsule.accessibilityHint, state.message)
          let genericHeight = (caption.text! as NSString).boundingRect(with: CGSize(width: caption.bounds.width, height: .greatestFiniteMagnitude),
            options: [.usesLineFragmentOrigin, .usesFontLeading], attributes: [.font: caption.font!], context: nil).height
          // Use UILabel's drawing metrics for clipping; NSString's optional
          // font leading is retained only as diagnostic data.
          let required = caption.textRect(forBounds: CGRect(x: 0, y: 0, width: caption.bounds.width,
            height: .greatestFiniteMagnitude), limitedToNumberOfLines: 0).height
          XCTAssertEqual(caption.numberOfLines, 0)
          XCTAssertLessThanOrEqual(ceil(required), caption.bounds.height + 1)
          XCTAssertTrue(panel.bounds.contains(caption.convert(caption.bounds, to: panel)))
          XCTAssertEqual(keyboard.view.bounds.height, KeyboardInputView.contentHeight)
          XCTAssertTrue(keyboard.view.bounds.contains(capsule.frame))
          let captureName = "error-caption-\(language)-\(Int(width))"
          let capture = XCTAttachment(image: UIGraphicsImageRenderer(bounds: keyboard.view.bounds).image { keyboard.view.layer.render(in: $0.cgContext) })
          capture.name = captureName; capture.lifetime = .keepAlways; self.add(capture)
          let metrics = XCTAttachment(string: "UILabel=\(required), NSStringWithLeading=\(genericHeight), available=\(caption.bounds.height)")
          metrics.name = captureName + "-metrics"; metrics.lifetime = .keepAlways; self.add(metrics)
        }
      }
    }
  }
  @MainActor
  func testReopeningAppliesHostInputTraitsWithoutATextChange() throws {
    let window = UIWindow(frame: CGRect(x: 0, y: 0, width: 402, height: 874))
    let host = UIViewController(); window.rootViewController = host; window.makeKeyAndVisible()
    defer { window.isHidden = true }
    let keyboard = SelectionKeyboard()
    host.addChild(keyboard); host.view.addSubview(keyboard.view); keyboard.didMove(toParent: host)
    let grid = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? KeyGridView }.first)
    keyboard.field.before = "Q"
    keyboard.view.frame = CGRect(x: 0, y: 0, width: 402, height: KeyboardInputView.contentHeight)
    keyboard.field.keyboardType = .numbersAndPunctuation
    keyboard.beginAppearanceTransition(true, animated: false); keyboard.endAppearanceTransition()
    keyboard.view.layoutIfNeeded()
    XCTAssertEqual(grid.model.page, .numbers)
    XCTAssertEqual(keyboard.field.before, "Q", "Selecting the host's input page must not modify the draft")
    let digit = try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.title(for: .normal) == "1" })
    XCTAssertTrue(digit.isEnabled)
    XCTAssertTrue(keyboard.view.bounds.contains(digit.convert(digit.bounds, to: keyboard.view)))
    digit.sendActions(for: .touchUpInside)
    XCTAssertEqual(keyboard.field.before, "Q1")
    XCTAssertEqual(grid.model.page, .numbers, "Typing must retain the requested page")
    let symbols = try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.title(for: .normal) == "#+=" })
    symbols.sendActions(for: .touchUpInside)
    keyboard.textDidChange(nil); keyboard.selectionDidChange(nil)
    XCTAssertEqual(grid.model.page, .symbols, "An unchanged input trait must preserve a manual page choice")
    keyboard.field.keyboardType = .default; keyboard.textDidChange(nil)
    XCTAssertEqual(grid.model.page, .letters)
    XCTAssertEqual(keyboard.field.before, "Q1", "Returning to text input must preserve the draft")
    keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
    keyboard.field.before = "Q"
    let cases: [(UIKeyboardAppearance, UIReturnKeyType, UIUserInterfaceStyle)] = [
      (.light, .google, .dark), (.dark, .yahoo, .light),
      (.light, .continue, .dark),
      (.light, .search, .dark), (.dark, .done, .light), (.default, .default, .dark)
    ]
    for (appearance, returnType, expectedStyle) in cases {
      // The remote proxy can lag behind the host's current appearance.
      keyboard.field.keyboardAppearance = appearance; keyboard.field.returnKeyType = returnType
      host.setOverrideTraitCollection(UITraitCollection(userInterfaceStyle: expectedStyle), forChild: keyboard)
      keyboard.beginAppearanceTransition(true, animated: false); keyboard.endAppearanceTransition()
      keyboard.view.layoutIfNeeded()
      XCTAssertEqual(keyboard.traitCollection.userInterfaceStyle, expectedStyle)
      XCTAssertEqual(keyboard.view.overrideUserInterfaceStyle, .unspecified)
      XCTAssertEqual(keyboard.view.traitCollection.userInterfaceStyle, expectedStyle)
      XCTAssertEqual(grid.traitCollection.userInterfaceStyle, expectedStyle)
      XCTAssertEqual(grid.returnType, returnType)
      XCTAssertEqual(keyboard.field.before, "Q", "Applying input traits must not modify the draft")
      if let title = [UIReturnKeyType.google: "Google", .yahoo: "Yahoo"][returnType] {
        let enter = try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.accessibilityLabel == title })
        XCTAssertTrue(enter.isEnabled)
        XCTAssertTrue(keyboard.view.bounds.contains(enter.convert(enter.bounds, to: keyboard.view)))
        let capture = XCTAttachment(image: UIGraphicsImageRenderer(bounds: keyboard.view.bounds).image { keyboard.view.layer.render(in: $0.cgContext) })
        capture.name = returnType == .google ? "keyboard-google-return" : "keyboard-yahoo-return"
        capture.lifetime = .keepAlways; add(capture)
      }
      if returnType == .continue {
        let title = L("Continuar").lowercased()
        let enter = try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.accessibilityLabel == title })
        XCTAssertTrue(enter.isEnabled)
        XCTAssertTrue(keyboard.view.bounds.contains(enter.convert(enter.bounds, to: keyboard.view)))
        let capture = XCTAttachment(image: UIGraphicsImageRenderer(bounds: keyboard.view.bounds).image { keyboard.view.layer.render(in: $0.cgContext) })
        capture.name = "keyboard-continue-return"; capture.lifetime = .keepAlways; add(capture)
      }
      keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
    }
    keyboard.view.frame = CGRect(x: 0, y: 0, width: 402, height: KeyboardInputView.contentHeight)
    keyboard.field.autocapitalizationType = .none; keyboard.field.autocorrectionType = .no
    keyboard.field.returnKeyType = .search; keyboard.field.enablesReturnKeyAutomatically = true
    keyboard.field.before = ""; keyboard.textDidChange(nil); keyboard.view.layoutIfNeeded()
    @MainActor func returnButton() throws -> UIButton {
      try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.accessibilityLabel == L("buscar") })
    }
    @MainActor func center(_ button: UIButton) -> CGPoint { button.convert(CGPoint(x: button.bounds.midX, y: button.bounds.midY), to: grid) }
    let disabledReturn = try returnButton(), returnPoint = center(disabledReturn)
    XCTAssertFalse(disabledReturn.isEnabled); XCTAssertFalse(disabledReturn.accessibilityActivate())
    disabledReturn.sendActions(for: .touchUpInside)
    var presses = 0; grid.onKeyPress = { presses += 1 }
    grid.beginPress("disabled-return", at: returnPoint); grid.endPress("disabled-return", at: returnPoint)
    XCTAssertEqual(keyboard.field.before, ""); XCTAssertEqual(presses, 0)
    let space = try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.accessibilityLabel == L("espaço") })
    grid.beginPress("space-to-disabled-return", at: center(space))
    grid.endPress("space-to-disabled-return", at: returnPoint)
    XCTAssertEqual(keyboard.field.before, " ", "A slide never reaches Return, so the finger still types its space")
    keyboard.field.before = ""; keyboard.textDidChange(nil)
    let disabledCapture = XCTAttachment(image: UIGraphicsImageRenderer(bounds: keyboard.view.bounds).image { keyboard.view.layer.render(in: $0.cgContext) })
    disabledCapture.name = "keyboard-auto-return-disabled"; disabledCapture.lifetime = .keepAlways; add(disabledCapture)
    let letter = try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.title(for: .normal) == "q" })
    letter.sendActions(for: .touchUpInside)
    XCTAssertEqual(keyboard.field.before, "q"); XCTAssertTrue(try returnButton().isEnabled)
    let enabledCapture = XCTAttachment(image: UIGraphicsImageRenderer(bounds: keyboard.view.bounds).image { keyboard.view.layer.render(in: $0.cgContext) })
    enabledCapture.name = "keyboard-auto-return-enabled"; enabledCapture.lifetime = .keepAlways; add(enabledCapture)
    try returnButton().sendActions(for: .touchUpInside); XCTAssertEqual(keyboard.field.before, "q\n")
    let delete = try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.accessibilityLabel == L("Apagar") })
    let deletePoint = center(delete)
    for expected in ["q", ""] {
      grid.beginPress("delete", at: deletePoint); grid.endPress("delete", at: deletePoint)
      XCTAssertEqual(keyboard.field.before, expected)
    }
    XCTAssertEqual(keyboard.field.before, ""); XCTAssertFalse(try returnButton().isEnabled)
    keyboard.field.contextAvailable = false; keyboard.field.after = "tail"; keyboard.textDidChange(nil)
    XCTAssertTrue(try returnButton().isEnabled, "Public hasText must include text after the caret when context is unavailable")
    keyboard.field.after = ""; keyboard.selectionDidChange(nil); XCTAssertFalse(try returnButton().isEnabled)
    keyboard.field.enablesReturnKeyAutomatically = false
    keyboard.beginAppearanceTransition(true, animated: false); keyboard.endAppearanceTransition()
    XCTAssertTrue(try returnButton().isEnabled)
    try returnButton().sendActions(for: .touchUpInside); XCTAssertEqual(keyboard.field.before, "\n")
    keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
  }
  func testOwnTypingCapitalizesTheNextSentenceWithoutAHostNotification() async throws {
    try await MainActor.run {
      let keyboard = SelectionKeyboard(); keyboard.loadViewIfNeeded()
      let grid = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? KeyGridView }.first)
      for punctuation in [".", "?", "!"] {
        keyboard.field.before = "Olá" + punctuation; keyboard.textDidChange(nil)
        let space = try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.accessibilityLabel == L("espaço") })
        space.sendActions(for: .touchUpInside)
        XCTAssertEqual(grid.model.shift, .once)
        let letter = try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.title(for: .normal)?.lowercased() == "q" })
        letter.sendActions(for: .touchUpInside)
        XCTAssertEqual(keyboard.field.before, "Olá" + punctuation + " Q")
      }
      let cases: [(UITextAutocapitalizationType, String, KeyboardState.Shift)] = [
        (.sentences, "", .off), (.sentences, "word ", .off), (.words, "", .off),
        (.none, "", .off), (.allCharacters, "", .caps)
      ]
      for (type, prefix, expected) in cases {
        keyboard.field.autocapitalizationType = type
        keyboard.field.before = prefix; keyboard.textDidChange(nil)
        let mode = try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.title(for: .normal) == "123" })
        mode.sendActions(for: .touchUpInside)
        let digit = try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.title(for: .normal) == "1" })
        digit.sendActions(for: .touchUpInside)
        XCTAssertEqual(keyboard.field.before, prefix + "1")
        XCTAssertEqual(grid.model.shift, expected, "Apply host capitalization to local digit insertion without a notification")
        let letters = try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.title(for: .normal) == "ABC" })
        letters.sendActions(for: .touchUpInside)
        XCTAssertNotNil(self.descendants(grid).compactMap { $0 as? UIButton }.first {
          $0.title(for: .normal) == (expected == .off ? "q" : "Q")
        })
      }
    }
  }
  @MainActor
  func testShiftChoiceEndsWithTheNextTextChange() throws {
    let keyboard = SelectionKeyboard(); keyboard.loadViewIfNeeded()
    keyboard.view.frame = CGRect(x: 0, y: 0, width: 393, height: keyboard.keySizing.contentHeight); keyboard.view.layoutIfNeeded()
    let grid = try XCTUnwrap(descendants(keyboard.view).compactMap { $0 as? KeyGridView }.first)
    func center(_ label: String) throws -> CGPoint {
      let key = try XCTUnwrap(descendants(grid).first { $0.accessibilityLabel == label }, label)
      return key.convert(CGPoint(x: key.bounds.midX, y: key.bounds.midY), to: grid)
    }
    func tap(_ label: String) throws { let point = try center(label); grid.beginPress(label, at: point); grid.endPress(label, at: point) }
    keyboard.textDidChange(nil); XCTAssertEqual(grid.model.shift, .once)
    grid.beginPress("slide", at: try center("123")); grid.endPress("slide", at: try center("1"))
    XCTAssertEqual(keyboard.field.before, "1")
    XCTAssertEqual(grid.model.shift, .once, "A number that is typed with a slide must give the letters back as they were")
    try tap(L("espaço")); XCTAssertEqual(grid.model.shift, .off, "The space must end the capitals that the slide kept")
    try tap(L("Maiúsculas")); keyboard.textDidChange(nil)
    XCTAssertEqual(grid.model.shift, .once, "A late host message must not undo a tap on Shift")
    try tap(L("Apagar")); XCTAssertEqual(grid.model.shift, .off)
    keyboard.field.before = ""; keyboard.field.after = "tail"; keyboard.textDidChange(nil)
    XCTAssertEqual(grid.model.shift, .once, "The start of a text that is not empty also starts a sentence")
  }
  func testUnchangedLayoutKeepsTheKeysThatMayStillBeTrackingAnotherFinger() async throws {
    try await MainActor.run {
      let grid = KeyGridView(); let before = self.descendants(grid).compactMap { $0 as? UIButton }
      grid.rebuild()
      XCTAssertTrue(before.allSatisfy { $0.isDescendant(of: grid) }, "A refresh must not discard live key controls")
    }
  }
  func testEmptyFieldWithoutContextCapitalizesButUnknownNonemptyContextDoesNot() async throws {
    try await MainActor.run {
      let keyboard = SelectionKeyboard(); keyboard.loadViewIfNeeded()
      let grid = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? KeyGridView }.first)
      keyboard.field.contextAvailable = false; grid.model.shift = .off
      keyboard.textDidChange(nil); XCTAssertEqual(grid.model.shift, .once)
      keyboard.field.before = "word"; grid.model.shift = .off
      keyboard.textDidChange(nil); XCTAssertEqual(grid.model.shift, .off)
      keyboard.field.before = ""; keyboard.field.autocapitalizationType = .none
      keyboard.textDidChange(nil); XCTAssertEqual(grid.model.shift, .off)
      keyboard.field.autocorrectionType = .no
      let modes: [(UITextAutocapitalizationType, KeyboardState.Shift, KeyboardState.Shift, String)] = [
        (.none, .once, .off, "q"), (.allCharacters, .off, .caps, "Q")
      ]
      for (type, initial, expected, letter) in modes {
        keyboard.field.before = "word"; keyboard.field.autocapitalizationType = type; grid.model.shift = initial
        keyboard.textDidChange(nil); XCTAssertEqual(grid.model.shift, expected)
        let key = try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.title(for: .normal) == letter })
        key.sendActions(for: .touchUpInside)
        XCTAssertEqual(keyboard.field.before, "word" + letter)
        XCTAssertEqual(grid.model.shift, expected, "Local insertion must retain the host's context-independent capitalization")
      }
      for type in [UITextAutocapitalizationType.sentences, .words] {
        keyboard.field.autocapitalizationType = type; grid.model.shift = .once
        keyboard.selectionDidChange(nil)
        XCTAssertEqual(grid.model.shift, .once, "Unavailable nonempty context must not guess a new sentence or word boundary")
      }
      for (type, expected) in [(UITextAutocapitalizationType.none, KeyboardState.Shift.caps), (.allCharacters, .off)] {
        grid.model = KeyboardState(); grid.model.toggleShift(caps: type == .none)
        keyboard.field.autocapitalizationType = type; keyboard.textDidChange(nil)
        XCTAssertTrue(grid.model.shiftIsManual); XCTAssertEqual(grid.model.shift, expected)
      }
    }
  }
  func testLocalAutocorrectionUsesPortugueseEnglishAndSpanishContext() async {
    await MainActor.run {
      let examples = [("pt", "Muito obrigaddo", "Muito obrigado "),
        ("en", "I would say helllo", "I would say hello "),
        ("es", "Nos vemos mañanna", "Nos vemos mañana ")]
      for (language, original, expected) in examples where UITextChecker.availableLanguages.contains(where: { $0.hasPrefix(language) }) {
        let field = Field(), assistant = TypingAssistant(); field.before = original
        assistant.insert(" ", into: field); XCTAssertEqual(field.before, expected, language)
      }
    }
  }
  @MainActor
  func testFastTypingRetainsPressOrderPreviewsAndFeedback() throws {
    let grid = KeyGridView(frame: CGRect(x: 0, y: 0, width: 393, height: KeyboardKeySizing.standard.gridHeight))
    grid.previewContainer = grid
    grid.layoutIfNeeded()
    func point(_ title: String) throws -> CGPoint {
      let button = try XCTUnwrap(descendants(grid).compactMap { $0 as? UIButton }.first { $0.currentTitle == title })
      return button.convert(CGPoint(x: button.bounds.midX, y: button.bounds.midY), to: grid)
    }
    var text = "", feedback = 0
    grid.onInsert = { text += $0 }
    grid.onKeyPress = { feedback += 1 }
    let h = try point("H"), i = try point("I")
    grid.beginPress(1, at: h); grid.beginPress(2, at: i)
    XCTAssertEqual(text, "H", "The next finger proves that the first tap was complete")
    grid.endPress(2, at: i); grid.endPress(1, at: h)
    XCTAssertEqual(text, "Hi")
    grid.beginPress(3, at: h); grid.beginPress(4, at: i)
    grid.endPress(3, at: h)
    let preview = grid.subviews.compactMap { $0 as? KeyPreview }.first
    XCTAssertEqual(preview?.subviews.compactMap { $0 as? UILabel }.first?.text, "i")
    grid.endPress(4, at: i)
    grid.beginPress(5, at: i); grid.beginPress(6, at: i)
    grid.endPress(5, at: i); grid.endPress(6, at: i)
    XCTAssertEqual(text, "Hihiii")
    XCTAssertEqual(feedback, 6)
    grid.beginPress(7, at: h); grid.beginPress(8, at: i)
    grid.endPress(8, at: i); grid.cancelPress(7)
    XCTAssertEqual(text, "Hihiiihi", "A late cancellation must not lose a letter that the next tap completed")

    text = ""
    let space = CGPoint(x: grid.bounds.midX, y: grid.bounds.maxY - 20)
    grid.beginPress(1, at: space); grid.beginPress(2, at: h)
    grid.endPress(2, at: h); grid.endPress(1, at: space)
    XCTAssertEqual(text, " h", "A quick space must precede the next word")
    grid.beginPress(3, at: i); grid.cancelAllPresses(); grid.endPress(3, at: i)
    XCTAssertEqual(text, " h", "A dismissed keyboard must discard pending input")
  }

  @MainActor
  func testHeldLetterDoesNotBlockTypingOrCarryInputToAnotherField() throws {
    let keyboard = SelectionKeyboard()
    keyboard.loadViewIfNeeded()
    keyboard.view.frame = CGRect(x: 0, y: 0, width: 393, height: keyboard.keySizing.contentHeight)
    keyboard.field.autocapitalizationType = .none
    keyboard.textDidChange(nil); keyboard.view.layoutIfNeeded()
    let grid = try XCTUnwrap(descendants(keyboard.view).compactMap { $0 as? KeyGridView }.first)
    var clock: TimeInterval = 100
    grid.uptime = { clock }
    func moveFocus() {
      keyboard.field.documentIdentifier = UUID(); keyboard.field.before = ""; keyboard.textDidChange(nil)
    }
    let q = CGPoint(x: 20, y: 20), w = CGPoint(x: 60, y: 20)
    grid.beginPress(1, at: q); grid.beginPress(2, at: w); grid.endPress(2, at: w)
    XCTAssertEqual(keyboard.field.before, "qw", "A resting thumb must not block a completed tap")
    grid.endPress(1, at: q); clock += 1
    grid.beginPress(3, at: q); moveFocus(); grid.endPress(3, at: q)
    XCTAssertEqual(keyboard.field.before, "", "A key that is down when the user changes fields must type nothing")
    grid.beginPress(4, at: q); grid.beginPress(5, at: w); moveFocus(); grid.endPress(5, at: w)
    XCTAssertEqual(keyboard.field.before, "w", "Code fields move on after each character, often below the next finger")
  }

  @MainActor
  func testQuickShiftTapsLockAndThenUnlockCapitals() throws {
    let typing = GridTyping(), shift = try typing.center(L("Maiúsculas"))
    for expected in [KeyboardState.Shift.once, .caps, .off, .caps] {
      typing.clock += 0.2
      typing.grid.beginPress("shift", at: shift); typing.grid.endPress("shift", at: shift)
      XCTAssertEqual(typing.grid.model.shift, expected)
    }
  }

  @MainActor
  func testFingerDriftAndSlidesDoNotTriggerExtraActions() throws {
    let grid = KeyGridView(frame: CGRect(x: 0, y: 0, width: 393, height: KeyboardKeySizing.standard.gridHeight))
    grid.layoutIfNeeded()
    let buttons = descendants(grid).compactMap { $0 as? UIButton }
    let m = try XCTUnwrap(buttons.first { $0.currentTitle == "M" })
    let rect = m.convert(m.bounds, to: grid)
    let delete = try XCTUnwrap(buttons.first { $0.accessibilityLabel == L("Apagar") })
    let erase = delete.convert(CGPoint(x: delete.bounds.midX, y: delete.bounds.midY), to: grid)
    var text = "", feedback = 0, deletes = 0
    grid.onInsert = { text += $0 }; grid.onKeyPress = { feedback += 1 }; grid.onDelete = { deletes += 1 }
    let start = CGPoint(x: rect.maxX + 6, y: rect.midY)
    grid.beginPress(1, at: start)
    grid.endPress(1, at: CGPoint(x: start.x + 3, y: start.y))
    XCTAssertEqual(text, "M")
    grid.beginPress(2, at: start); grid.movePress(2, to: erase); grid.endPress(2, at: start)
    XCTAssertEqual(text, "Mm")
    XCTAssertEqual(deletes, 0)
    XCTAssertEqual(feedback, 2)
    grid.beginPress(3, at: erase); grid.endPress(3, at: start)
    XCTAssertEqual(deletes, 1)
    XCTAssertEqual(text, "Mm")
  }

  func testSlidingReleaseOverlapsAndCancelledTouchesDoNotLoseOrDuplicateLetters() async throws {
    try await MainActor.run {
      let grid = KeyGridView(frame: CGRect(x: 0, y: 0, width: 393, height: KeyboardKeySizing.standard.gridHeight)); grid.layoutIfNeeded()
      @MainActor func key(_ title: String) throws -> UIButton {
        try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.title(for: .normal) == title })
      }
      @MainActor func center(_ key: UIButton) -> CGPoint { key.convert(CGPoint(x: key.bounds.midX, y: key.bounds.midY), to: grid) }
      let q = try key("Q"), w = try key("W")
      let qPoint = center(q), wPoint = center(w)
      var text = ""; grid.onInsert = { text += $0 }
      grid.beginPress(1, at: qPoint); grid.movePress(1, to: wPoint); grid.endPress(1, at: wPoint)
      XCTAssertEqual(text, "W", "Sliding onto a neighbouring key must insert it exactly once")
      grid.layoutIfNeeded()
      let a = try key("a"), s = try key("s")
      grid.beginPress(2, at: center(a)); grid.beginPress(3, at: center(s))
      grid.endPress(2, at: center(a)); grid.model.shift = .once; grid.rebuild()
      XCTAssertTrue(s.isDescendant(of: grid), "Keep the second finger's key during a casing update")
      grid.endPress(3, at: center(s)); XCTAssertEqual(text, "WaS")
      grid.layoutIfNeeded()
      grid.beginPress(4, at: qPoint); grid.cancelPress(4); grid.endPress(4, at: qPoint)
      XCTAssertEqual(text, "WaS", "System cancellations must not insert a key")
      grid.beginPress(5, at: CGPoint(x: 1, y: qPoint.y))
      grid.endPress(5, at: CGPoint(x: -4, y: qPoint.y))
      XCTAssertEqual(text.lowercased(), "wasq", "Small edge drift must not discard a tap")
      grid.model.shift = .once; grid.rebuild(); grid.layoutIfNeeded()
      let upperQ = try key("Q"), upperW = try key("W")
      let first = center(upperQ), second = center(upperW)
      grid.beginPress(6, at: first); grid.beginPress(7, at: second)
      grid.endPress(6, at: first); grid.endPress(7, at: second)
      XCTAssertTrue(text.hasSuffix("Qw"), "Two overlapping fingers consume one-shot shift only once")
      let letters = text
      let mode = try key("123"), modePoint = center(mode)
      grid.beginPress("number-tap", at: modePoint)
      XCTAssertEqual(grid.model.page, .numbers, "Show the number page while the finger is held")
      XCTAssertTrue(mode.isDescendant(of: grid), "Keep UIKit's original touch receiver attached")
      grid.endPress("number-tap", at: modePoint)
      XCTAssertEqual(grid.model.page, .numbers, "A plain 123 tap must keep the number page")
      XCTAssertEqual(text, letters)
      try key("ABC").sendActions(for: .touchUpInside)
      grid.beginPress("number-slide", at: center(try key("123")))
      let one = center(try key("1"))
      grid.movePress("number-slide", to: one); grid.endPress("number-slide", at: one)
      grid.endPress("number-slide", at: one)
      XCTAssertEqual(text, letters + "1", "A number slide inserts its release target exactly once")
      XCTAssertEqual(grid.model.page, .letters)
      for cancel in [true, false] {
        grid.beginPress("aborted-slide", at: center(try key("123")))
        let point = center(try key("1")); grid.movePress("aborted-slide", to: point)
        if cancel { grid.cancelPress("aborted-slide") }
        else { grid.endPress("aborted-slide", at: CGPoint(x: -30, y: -60)) }
        grid.endPress("aborted-slide", at: point)
        XCTAssertEqual(text, letters + "1", "Cancelled or outside slides must not insert")
        XCTAssertEqual(grid.model.page, .letters)
      }
      grid.beginPress("number-owner", at: center(try key("123")))
      let heldPoint = center(try key("1")), two = center(try key("2"))
      grid.beginPress("held-digit", at: heldPoint)
      grid.movePress("number-owner", to: two); grid.endPress("number-owner", at: two)
      grid.endPress("held-digit", at: heldPoint)
      XCTAssertEqual(text, letters + "121", "Changing the page must not lose another finger's digit")
      XCTAssertEqual(grid.model.page, .letters)
      grid.onInsert = { [weak grid] value in
        text += value; grid?.returnType = .search; grid?.rebuild()
      }
      grid.beginPress("space-slide", at: center(try key("123")))
      let space = try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.accessibilityLabel == L("espaço") })
      grid.endPress("space-slide", at: center(space))
      XCTAssertEqual(text, letters + "121 ")
      XCTAssertEqual(grid.model.page, .letters)
      XCTAssertNotNil(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.accessibilityLabel == L("buscar") },
                      "Apply host traits to the retained row when insertion changes pages")
      grid.onInsert = { text += $0 }
      @MainActor func shiftKey() throws -> UIButton {
        try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.accessibilityLabel == L("Maiúsculas") })
      }
      for (state, selected) in [(KeyboardState.Shift.off, false), (.once, true), (.caps, true)] {
        grid.model.shift = state; grid.rebuild(); grid.layoutIfNeeded()
        let label = state == .caps ? L("Desativar maiúsculas") : L("Maiúsculas")
        let control = try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.accessibilityLabel == label })
        XCTAssertTrue(control.accessibilityTraits.contains(.keyboardKey))
        XCTAssertEqual(control.accessibilityTraits.contains(.selected), selected, "Accessibility must expose the current Shift state")
      }
      grid.model.shift = .off; grid.rebuild(); grid.layoutIfNeeded()
      let beforeShift = text, shift = try shiftKey(), lowerQ = try key("q"), lowerFrame = lowerQ.frame
      let shiftPoint = center(shift), letterPoint = center(lowerQ)
      grid.beginPress("shift-slide", at: shiftPoint)
      XCTAssertTrue(shift.accessibilityTraits.contains(.selected))
      XCTAssertTrue(shift.isDescendant(of: grid) && lowerQ.isDescendant(of: grid), "Casing must keep both UIKit touch receivers attached")
      XCTAssertEqual(lowerQ.title(for: .normal), "Q")
      XCTAssertEqual(lowerQ.frame, lowerFrame, "A casing change must keep the key's hit bounds")
      let accent = try key("A")
      XCTAssertTrue(accent.accessibilityCustomActions?.contains { $0.name == "Á" } == true)
      grid.endPress("shift-slide", at: letterPoint); grid.endPress("shift-slide", at: letterPoint)
      XCTAssertEqual(text, beforeShift + "Q", "A Shift slide inserts its capital exactly once")
      XCTAssertEqual(lowerQ.title(for: .normal), "q")
      XCTAssertFalse(shift.accessibilityTraits.contains(.selected), "Releasing a consumed Shift must clear its accessibility state")
      grid.model.toggleShift(); grid.model.toggleShift(); grid.rebuild()
      for cancel in [true, false] {
        grid.beginPress("aborted-shift", at: center(try shiftKey()))
        if cancel { grid.cancelPress("aborted-shift") }
        else { grid.endPress("aborted-shift", at: CGPoint(x: -30, y: -60)) }
        grid.endPress("aborted-shift", at: letterPoint)
        XCTAssertEqual(text, beforeShift + "Q")
        XCTAssertEqual(grid.model.shift, .off)
        XCTAssertFalse(try shiftKey().accessibilityTraits.contains(.selected))
        XCTAssertTrue(grid.model.shiftIsManual, "Cancelled Shift must preserve the user's explicit lowercase choice")
      }
      let chordShift = try shiftKey(), chordPoint = center(chordShift)
      grid.beginPress("shift-chord", at: chordPoint)
      for title in ["Q", "W"] {
        let point = center(try key(title))
        grid.beginPress("chord-letter", at: point); grid.endPress("chord-letter", at: point)
        XCTAssertTrue(chordShift.isDescendant(of: grid))
      }
      grid.endPress("shift-chord", at: chordPoint)
      XCTAssertEqual(text, beforeShift + "QQW")
      XCTAssertEqual(grid.model.shift, .off, "A consumed Shift chord must not arm the next letter")
      grid.beginPress("cancelled-owner", at: center(try shiftKey()))
      let heldLetter = try key("Q"), heldLetterPoint = center(heldLetter)
      grid.beginPress("held-letter", at: heldLetterPoint); grid.cancelPress("cancelled-owner")
      XCTAssertTrue(heldLetter.isDescendant(of: grid))
      grid.endPress("held-letter", at: heldLetterPoint)
      XCTAssertEqual(text, beforeShift + "QQWq", "Releasing Shift must not lose another finger's letter")
      let tapPoint = center(try shiftKey())
      grid.beginPress("shift-tap", at: tapPoint); grid.endPress("shift-tap", at: tapPoint)
      XCTAssertEqual(grid.model.shift, .once, "A plain Shift tap still arms one capital")
      XCTAssertTrue(try shiftKey().accessibilityTraits.contains(.selected))
      let capitalPoint = center(try key("Q"))
      grid.beginPress("capital", at: capitalPoint); grid.endPress("capital", at: capitalPoint)
      XCTAssertEqual(text, beforeShift + "QQWqQ")
      XCTAssertEqual(grid.model.shift, .off)
      XCTAssertFalse(try shiftKey().accessibilityTraits.contains(.selected))
      let pageShift = center(try shiftKey()), pageMode = center(try key("123"))
      grid.beginPress("page-shift", at: pageShift); grid.beginPress("page-mode", at: pageMode)
      grid.endPress("page-mode", at: pageMode); grid.endPress("page-shift", at: pageShift)
      XCTAssertEqual(grid.model.page, .numbers, "A late Shift release must not toggle another finger's page choice")
      XCTAssertEqual(text, beforeShift + "QQWqQ")
    }
  }
  @MainActor
  func testHeldLetterOpensItsAccentsAndTypesOneChoice() throws {
    let typing = GridTyping(), grid = typing.grid
    try typing.hold("e")
    let first = try XCTUnwrap(typing.picker)
    XCTAssertEqual(first.value, "e")
    try typing.release("e"); try typing.release("e")
    XCTAssertNil(typing.picker)
    try typing.tap("q")
    XCTAssertEqual(typing.text, "eq", "Release must commit the displayed base letter exactly once and free the next tap")
    try typing.hold("e")
    let dragged = try XCTUnwrap(typing.picker), grave = try typing.point(of: "è")
    grid.movePress("hold", to: grave)
    XCTAssertEqual(dragged.value, "è")
    grid.endPress("hold", at: grave); grid.endPress("hold", at: grave)
    XCTAssertEqual(typing.text, "eqè", "Release must keep the last highlighted drag choice")
    // The next touch proves that the held letter was complete.
    try typing.hold("e"); try typing.tap("q"); try typing.release("e")
    XCTAssertEqual(typing.text, "eqèeq")
    try typing.hold("e")
    grid.movePress("hold", to: try typing.point(of: "é")); grid.cancelPress("hold"); try typing.release("e")
    XCTAssertNil(typing.picker)
    XCTAssertEqual(typing.text, "eqèeq", "Cancelled and stale callbacks must not insert")
    try typing.hold("e")
    typing.text = ""
    grid.onInsert = { value in
      typing.text += value
      if value == "e" { try? typing.tap("q") }
    }
    try typing.release("e")
    XCTAssertEqual(typing.text, "eq", "An insertion callback must see the completed accent")
  }
  @MainActor
  func testAccentRowStaysAlignedInsideTheKeyboardAndAboveTheToolbar() throws {
    let typing = GridTyping(), grid = typing.grid
    let host = UIView(frame: CGRect(x: 0, y: 0, width: 393, height: grid.bounds.height + KeyboardKeySizing.standard.toolbarHeight))
    let toolbar = UIView(frame: CGRect(x: 0, y: 7, width: 393, height: 44))
    grid.frame.origin.y = KeyboardKeySizing.standard.toolbarHeight
    let window = UIWindow(frame: CGRect(x: 0, y: 0, width: 440, height: 956)); window.isHidden = false
    defer { window.isHidden = true }
    window.addSubview(host)
    for title in ["a", "e", "i", "n", "o", "u"] {
      for width in [CGFloat(320), 393, 402, 430] {
        host.addSubview(grid); host.addSubview(toolbar)
        host.frame.size.width = width; toolbar.frame.size.width = width
        grid.frame.size.width = width; grid.layoutIfNeeded()
        let place = "\(title) at \(width)", key = try typing.key(title), before = typing.text
        try typing.hold(title)
        let picker = try XCTUnwrap(typing.picker), base = try typing.point(of: title)
        if #available(iOS 26.0, *), let slots = ["n": 1, "i": 6, "u": 5][title] {
          // The iOS 26 cells are wider, so the smallest width leaves one slot free.
          let narrow = width == 320 && !KeyPreview.floats && title != "n"
          XCTAssertEqual(picker.choices.firstIndex(of: title), narrow ? slots - 1 : slots,
                         "Prefer the rightmost aligned base slot: \(place)")
        }
        // On iOS 27 the ten forms of o fill the width, so the row stops at the screen edge.
        let fills = KeyPreview.floats && title == "o", margin: CGFloat = fills ? 0 : 6
        XCTAssertEqual(base.x, try typing.center(title).x, accuracy: fills ? key.bounds.width / 2 : 0.5, "The base choice must align with the held key: \(place)")
        XCTAssertGreaterThanOrEqual(picker.convert(picker.bounds, to: host).minY, 0, place)
        XCTAssertLessThanOrEqual(picker.frame.maxY, key.convert(key.bounds, to: grid).minY, place)
        XCTAssertGreaterThanOrEqual(picker.frame.minX, margin, place); XCTAssertLessThanOrEqual(picker.frame.maxX, width - margin, place)
        XCTAssertTrue(host.subviews.last === grid, "Sibling toolbars must not cover the picker above the held key")
        XCTAssertTrue(host.hitTest(grid.convert(base, to: host), with: nil) === grid,
                      "A second finger on the picker must not reach toolbar actions: \(place)")
        if width == 430 {
          for style in [UIUserInterfaceStyle.light, .dark] {
            host.overrideUserInterfaceStyle = style; host.layoutIfNeeded()
            let capture = XCTAttachment(image: UIGraphicsImageRenderer(bounds: host.bounds).image { host.layer.render(in: $0.cgContext) })
            capture.name = "accent-\(title)-430-\(style == .dark ? "dark" : "light")"; capture.lifetime = .keepAlways; add(capture)
          }
          host.overrideUserInterfaceStyle = .unspecified
        }
        if title == "e", width == 402 {
          grid.movePress("hold", to: CGPoint(x: try typing.center("r").x, y: base.y))
          XCTAssertEqual(picker.value, "é", "The installed E-to-R drag must select the acute accent")
          grid.movePress("hold", to: base)
        }
        let rest = try typing.center(title)
        grid.endPress("hold", at: CGPoint(x: rest.x + 1, y: rest.y))
        XCTAssertEqual(typing.text, before + title, "Small finger movement must retain the displayed base choice")
      }
    }
    for (title, choice) in [("e", "ę"), ("e", "ė"), ("e", "ē"), ("i", "ī"), ("i", "į"), ("u", "ū"),
                            ("a", "å"), ("a", "æ"), ("o", "ō"), ("o", "ø"), ("o", "œ"),
                            ("a", "ª"), ("o", "º"), ("n", "ñ")] {
      let before = typing.text
      XCTAssertTrue(try typing.key(title).accessibilityCustomActions?.contains { $0.name == choice } == true)
      try typing.hold(title); grid.endPress("hold", at: try typing.point(of: choice))
      XCTAssertEqual(typing.text, before + choice, "An offered accent must commit exactly once")
    }
  }
  @MainActor
  func testAssistiveActivationNeedsAnAvailableCurrentKey() throws {
    let typing = GridTyping(), grid = typing.grid
    let window = UIWindow(frame: CGRect(x: 0, y: 0, width: 393, height: 852)); window.isHidden = false
    defer { window.isHidden = true }
    window.addSubview(grid)
    func acute() throws -> UIAccessibilityCustomAction {
      try XCTUnwrap(try typing.key("e").accessibilityCustomActions?.first { $0.name == "é" })
    }
    func activate(_ action: UIAccessibilityCustomAction) throws -> Bool { try XCTUnwrap(action.actionHandler)(action) }
    var deletes = 0
    grid.onDelete = { deletes += 1 }
    let action = try acute(), letter = try typing.key("e"), delete = try typing.key(L("Apagar"))
    XCTAssertTrue(try activate(action)); XCTAssertTrue(try activate(action))
    XCTAssertTrue(delete.accessibilityActivate()); XCTAssertTrue(delete.accessibilityActivate())
    XCTAssertEqual(typing.text, "éé", "A current accent action must remain repeatable"); XCTAssertEqual(deletes, 2)

    func reject(_ reason: String, _ change: () throws -> Void, _ restore: () throws -> Void) rethrows {
      try change()
      XCTAssertFalse(try activate(action), reason); XCTAssertFalse(delete.accessibilityActivate(), reason)
      XCTAssertEqual(typing.text, "éé", reason); XCTAssertEqual(deletes, 2, reason)
      try restore()
    }
    try reject("hidden grid", { grid.isHidden = true }, { grid.isHidden = false })
    try reject("disabled grid", { grid.isUserInteractionEnabled = false }, { grid.isUserInteractionEnabled = true })
    try reject("transparent grid", { grid.alpha = 0 }, { grid.alpha = 1 })
    try reject("disabled key", { letter.isEnabled = false; delete.isEnabled = false }, { letter.isEnabled = true; delete.isEnabled = true })
    try reject("hidden key", { letter.isHidden = true; delete.isHidden = true }, { letter.isHidden = false; delete.isHidden = false })
    try reject("another page", { grid.model.page = .numbers; grid.rebuild() }, { grid.model.page = .letters; grid.rebuild() })
    try reject("detached grid", { grid.removeFromSuperview() }, { window.addSubview(grid) })
    try reject("open accent row", { try typing.hold("e") }, { grid.cancelPress("hold") })
    try reject("cursor mode", { try typing.hold(L("espaço")) }, { grid.cancelPress("hold") })
    grid.beginPress("shift", at: try typing.center(L("Maiúsculas")))
    XCTAssertEqual(letter.title(for: .normal), "E")
    XCTAssertFalse(try activate(action), "A retained lowercase action must reject changed key casing")
    grid.cancelPress("shift")
    XCTAssertTrue(try activate(try acute())); XCTAssertTrue(delete.accessibilityActivate())
    XCTAssertEqual(typing.text, "ééé"); XCTAssertEqual(deletes, 3)
  }
  @MainActor
  func testClosingTheKeyboardDropsAnOpenAccentRow() throws {
    let typing = GridTyping(), grid = typing.grid
    let window = UIWindow(frame: CGRect(x: 0, y: 0, width: 393, height: 852)); window.isHidden = false
    defer { window.isHidden = true }
    let closings: [(String, () -> Void)] = [("cancel", { grid.cancelAllPresses() }), ("hide", { grid.isHidden = true }),
                                            ("detach", { grid.removeFromSuperview() })]
    for (name, close) in closings {
      window.addSubview(grid); grid.isHidden = false; typing.text = ""
      try typing.hold("e")
      let picker = try XCTUnwrap(typing.picker)
      grid.movePress("hold", to: try typing.point(of: "é"))
      close()
      XCTAssertNil(picker.superview, name)
      try typing.release("e")
      XCTAssertEqual(typing.text, "", "A cancelled accent must reject late callbacks: \(name)")
      grid.isHidden = false
      try typing.hold("e"); try typing.release("e"); try typing.tap("q")
      XCTAssertEqual(typing.text, "eq", "A stale owner must not consume a new picker or tap: \(name)")
    }
  }
  @MainActor
  func testHeldSpaceMovesTheCursorWithoutTyping() throws {
    let typing = GridTyping(), grid = typing.grid, space = L("espaço")
    var offsets: [Int] = [], starts = 0, finishes = 0
    grid.onPrepareCursor = { starts += 1 }
    grid.onMoveCursor = { offsets.append($0); return true }
    grid.onEndCursor = { finishes += 1 }
    let rest = try typing.center(space), other = try typing.center("q")
    grid.beginPress("space", at: rest); typing.clock += 0.1; grid.updateHold(); grid.endPress("space", at: rest)
    XCTAssertEqual(typing.text, " ", "A short Space press still inserts")
    XCTAssertEqual(starts, 0)

    typing.clock += 1
    try typing.hold(space)
    XCTAssertEqual(starts, 1)
    grid.model.shift = .once; grid.rebuild()
    grid.beginPress("second", at: other); grid.endPress("second", at: other)
    grid.movePress("hold", to: CGPoint(x: rest.x - 14, y: rest.y - 100)); grid.movePress("hold", to: rest)
    grid.endPress("hold", at: rest); grid.endPress("hold", at: other)
    XCTAssertEqual(offsets, [-2, 2]); XCTAssertEqual(finishes, 1)
    XCTAssertEqual(typing.text, " ", "The held release and a second finger must not insert")
    XCTAssertEqual(grid.model.shift, .once)
    grid.model.shift = .off; grid.rebuild()
    for hide in [true, false] {
      try typing.hold(space)
      if hide { grid.isHidden = true; grid.isHidden = false } else { grid.cancelPress("hold") }
      grid.movePress("hold", to: other); grid.endPress("hold", at: other)
      XCTAssertEqual(typing.text, " ", "Cancellation, hiding and late releases must not insert")
    }
    grid.beginPress("again", at: rest); grid.cancelPress("again")
    grid.beginPress("again", at: rest); grid.updateHold(); grid.endPress("again", at: rest)
    XCTAssertEqual(typing.text, "  ", "A reused touch ID must get a new hold interval")
    XCTAssertEqual(finishes, 3)
    func travel(step: CGFloat) throws -> Int {
      offsets = []; try typing.hold(space)
      for x in stride(from: step, through: 60, by: step) {
        typing.clock += 1.0 / 60; grid.movePress("hold", to: CGPoint(x: rest.x + x, y: rest.y))
      }
      grid.endPress("hold", at: CGPoint(x: rest.x + 60, y: rest.y))
      return offsets.reduce(0, +)
    }
    XCTAssertEqual(try travel(step: 1), 8, "A slow drag must move the cursor as far as the finger")
    XCTAssertEqual(try travel(step: 20), 22, "A quick drag must move it farther")

    // Space right after a letter waits longer, because it is part of the typing.
    typing.text = ""; try typing.tap("q")
    grid.beginPress("space", at: rest); typing.clock += 0.5; grid.updateHold(); grid.endPress("space", at: rest)
    XCTAssertEqual(typing.text, "q ")
    typing.text = ""
    grid.beginPress("space", at: rest); grid.beginPress("letter", at: other)
    typing.clock += 1; grid.updateHold()
    grid.endPress("letter", at: other); grid.endPress("space", at: rest)
    XCTAssertEqual(typing.text, " q", "An overlapping tap must keep normal typing instead of entering cursor mode")
    grid.onMoveCursor = { _ in grid.cancelPress("hold"); return true }
    typing.clock += 1; typing.text = ""
    try typing.hold(space)
    grid.movePress("hold", to: CGPoint(x: rest.x - 20, y: rest.y)); grid.endPress("hold", at: other)
    XCTAssertEqual(typing.text, "", "Movement callbacks must not revive a cancelled owner")
  }
  func testHeldDeleteDoesNotRestartAfterReentrantCancellation() async throws {
    for cancelOnDelete in [1, 2] {
      let cancelled = expectation(description: "Delete callback cancels its press")
      let lateDelete = expectation(description: "Cancelled hold must not delete again")
      lateDelete.isInverted = true
      let grid = await MainActor.run { KeyGridView(frame: CGRect(x: 0, y: 0, width: 393, height: KeyboardKeySizing.standard.gridHeight)) }
      try await MainActor.run {
        grid.layoutIfNeeded()
        let key = try XCTUnwrap(self.descendants(grid).compactMap { $0 as? UIButton }.first { $0.accessibilityLabel == L("Apagar") })
        let point = key.convert(CGPoint(x: key.bounds.midX, y: key.bounds.midY), to: grid)
        var deletions = 0
        grid.onDelete = { [weak grid] in
          deletions += 1
          if deletions == cancelOnDelete {
            grid?.cancelPress("delete"); cancelled.fulfill()
          } else if deletions > cancelOnDelete { lateDelete.fulfill() }
        }
        grid.beginPress("delete", at: point)
        XCTAssertEqual(deletions, 1, "Delete must begin before observing repeat cancellation")
      }
      await fulfillment(of: [cancelled], timeout: 2)
      await fulfillment(of: [lateDelete], timeout: 0.55)
      await MainActor.run { grid.cancelAllPresses(); grid.onDelete = nil }
    }
  }
  func testCustomVocabularyIsNotReplacedAndQuotedWordsStillCorrect() async {
    await MainActor.run {
      let field = Field(), assistant = TypingAssistant()
      assistant.protectVocabulary(["helllo", "obrigaddo"])
      for word in ["helllo", "obrigaddo"] {
        field.before = word; assistant.insert(" ", into: field); XCTAssertEqual(field.before, word + " ")
      }
      assistant.protectVocabulary([]); field.before = "“helllo"
      assistant.insert(" ", into: field); XCTAssertEqual(field.before, "“hello ")
    }
  }
  func testContactNamesAndTextShortcutsOfTheSystem() async throws {
    try await MainActor.run {
      // The system dictionaries accept the contacts too, but not the plural of a name.
      let field = ChatField(), assistant = TypingAssistant(spelling: FixedSpelling(guesses: ["zakroffs": [], "zakroffes": []]))
      assistant.useLexicons([FrequencyLexicon(language: "pt_BR", text: "mãe 500000\nmae 5000\nvendas 40000\nzero 30000")])
      assistant.useSystemEntries([("Zakroff", "Zakroff"), ("Vendas", "Vendas"), ("Mae", "Mae"), ("omw", "On my way!"), ("vc", "você")])
      @MainActor func type(_ text: String) -> String {
        assistant.reset(); field.before = ""
        for key in text { assistant.insert(String(key), into: field) }
        return field.before
      }
      XCTAssertEqual(type("oi zakroff "), "oi Zakroff ")
      XCTAssertEqual(type("as vendas "), "as vendas ", "A contact can hold an ordinary word")
      XCTAssertEqual(type("a mae "), "a mãe ", "A contact does not stop a correction")
      XCTAssertEqual(type("oi zakr"), "oi zakr")
      XCTAssertEqual(assistant.suggestions(field).map(\.value), ["zakr", "Zakroff"])
      XCTAssertEqual(type("omw"), "omw")
      XCTAssertEqual(assistant.suggestions(field).map(\.title), ["“omw”", "On my way!"])
      XCTAssertEqual(assistant.suggestions(field).map(\.automatic), [false, true])
      assistant.insert(" ", into: field)
      XCTAssertEqual(field.before, "On my way! ")
      assistant.choose(try XCTUnwrap(assistant.suggestions(field).first(where: \.undo)), in: field)
      XCTAssertEqual(field.before, "omw ")
      // The system keyboard expands a shortcut in these fields too.
      field.textContentType = .familyName; XCTAssertEqual(type("vc zakroff "), "você zakroff ")
      XCTAssertTrue(assistant.suggestions(field).isEmpty); XCTAssertEqual(type("mae"), "mae")
      XCTAssertTrue(assistant.suggestions(field).isEmpty, "The system row is empty here too")
      field.textContentType = nil
      field.autocorrectionType = .no; XCTAssertEqual(type("vc, zakroff "), "você, zakroff ")
      field.keyboardType = .emailAddress; XCTAssertEqual(type("omw "), "On my way! ")
      field.isSecureTextEntry = true; XCTAssertEqual(type("omw "), "omw ")
    }
  }
  func testANameOfSeveralWordsGetsItsCapitals() async throws {
    try await MainActor.run {
      let field = Field(), assistant = TypingAssistant(spelling: FixedSpelling(guesses: [:]))
      assistant.useLexicons([FrequencyLexicon(language: "pt_BR", text: "são 9000000\npaulo 110000", predictions: "são\tpaulo\n")])
      for key in "em são paulo " { assistant.insert(String(key), into: field) }
      XCTAssertEqual(field.before, "em São Paulo ")
      assistant.choose(try XCTUnwrap(assistant.suggestions(field).first(where: \.undo)), in: field)
      XCTAssertEqual(field.before, "em são paulo ")
      field.before = "em são "
      let next = try XCTUnwrap(assistant.suggestions(field).first)
      XCTAssertEqual(next.value, "Paulo"); XCTAssertTrue(next.prediction)
      assistant.choose(next, in: field)
      XCTAssertEqual(field.before, "em São Paulo ")
    }
  }
  func testWordSavedFromTheKeyboardIsProtectedBeforeTheNextSpace() async throws {
    try await MainActor.run {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer {
        keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
        window.isHidden = true; try? FileManager.default.removeItem(at: store.root)
      }
      try store.publishKeyboardDictionary(KeyboardDictionaryContext(scope: "guest", words: []))
      keyboard.field.before = "helllo"; keyboard.field.selectedText = "helllo"
      keyboard.selectionDidChange(nil)
      let save = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }
        .first { $0.accessibilityIdentifier == "clarify.output-preferences" })
      XCTAssertTrue(save.isEnabled); keyboard.saveSelectedTerm()
      XCTAssertEqual(store.keyboardAdditions(scope: "guest").map { $0.1.term }, ["helllo"])
      keyboard.field.selectedText = nil; keyboard.selectionDidChange(nil)
      let space = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }
        .first { $0.accessibilityLabel == L("espaço") })
      space.sendActions(for: .touchUpInside)
      XCTAssertEqual(keyboard.field.before, "helllo ", "A newly saved word must not wait for the vocabulary cache to expire")
    }
  }
  @MainActor
  private func makeDictationFixture(spelling: SpellingDictionary? = nil) throws -> (SelectionKeyboard, SharedState, UIWindow) {
    let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
    let store = SharedState(root: root)
    var state = DictationSnapshot(); state.sessionActive = true; state.configured = true
    state.textActions = .unsupported; state.legacyRewriteReady = true; state.legacyTranslateReady = true
    state.outputPreferencesSupported = true; state.toneAllowed = true
    state.dictationMode = "clarity"; state.dictationModes = ["legacy", "natural", "preserve", "light", "clarity", "action"]
    try store.write(state, to: "state.json")
    let keyboard = SelectionKeyboard(); keyboard.store = store; keyboard.spelling = spelling
    let window = UIWindow(frame: CGRect(x: 0, y: 0, width: 393, height: 852))
    let host = UIViewController(); window.rootViewController = host; window.makeKeyAndVisible()
    host.addChild(keyboard); host.view.addSubview(keyboard.view); keyboard.didMove(toParent: host)
    keyboard.view.frame = CGRect(x: 0, y: 852 - KeyboardInputView.contentHeight, width: 393, height: KeyboardInputView.contentHeight)
    keyboard.beginAppearanceTransition(true, animated: false); keyboard.endAppearanceTransition()
    return (keyboard, store, window)
  }
  @MainActor
  private func replaceKeyboard(_ keyboard: SelectionKeyboard, store: SharedState, window: UIWindow) throws -> SelectionKeyboard {
    let host = try XCTUnwrap(window.rootViewController)
    keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
    keyboard.willMove(toParent: nil); keyboard.view.removeFromSuperview(); keyboard.removeFromParent()
    let replacement = SelectionKeyboard(); replacement.store = SharedState(root: store.root)
    replacement.field.before = keyboard.field.before; replacement.field.after = keyboard.field.after
    replacement.field.documentIdentifier = keyboard.field.documentIdentifier
    host.addChild(replacement); host.view.addSubview(replacement.view); replacement.didMove(toParent: host)
    replacement.view.frame = CGRect(x: 0, y: 852 - KeyboardInputView.contentHeight, width: 393, height: KeyboardInputView.contentHeight)
    replacement.beginAppearanceTransition(true, animated: false); replacement.endAppearanceTransition()
    return replacement
  }
  @MainActor
  private func descendants(_ view: UIView) -> [UIView] { view.subviews.flatMap { [$0] + descendants($0) } }
  @MainActor private func outputCapsule(_ keyboard: KeyboardViewController) throws -> UIButton {
    try XCTUnwrap(descendants(keyboard.view).compactMap { $0 as? UIButton }.first { $0.accessibilityIdentifier == "clarify.output-preferences" })
  }
  @MainActor private func menuElements(_ menu: UIMenu?) -> [UIMenuElement] {
    (menu?.children ?? []).flatMap { [$0] + (($0 as? UIMenu).map { menuElements($0) } ?? []) }
  }
  @MainActor private func invoke(_ action: UIAction) {
    UIButton(type: .system, primaryAction: action).sendActions(for: .primaryActionTriggered)
  }
  @MainActor
  private func attemptExplicitInsertion(_ keyboard: KeyboardViewController) {
    // Invoke the same private Objective-C action as the Insert button.
    let action = NSSelectorFromString("insertResult")
    XCTAssertTrue(keyboard.responds(to: action))
    _ = keyboard.perform(action)
  }
  @MainActor
  private func beginProcessing(in keyboard: SelectionKeyboard, store: SharedState) throws -> String {
    var state = store.snapshot(); state.heartbeat = Date().timeIntervalSince1970
    try store.write(state, to: "state.json")
    let beforeRefresh = Date().timeIntervalSince1970
    keyboard.refreshFromStore()
    let afterRefresh = Date().timeIntervalSince1970
    let mic = try XCTUnwrap(descendants(keyboard.view).compactMap { $0 as? RecordControl }.first)
    let beforeActivation = Date().timeIntervalSince1970
    let microphoneEnabled = mic.isEnabled; let microphoneHidden = mic.isHidden
    XCTAssertTrue(mic.accessibilityActivate())
    let commands = store.commands()
    if commands.isEmpty {
      // Keep metadata only. A true accessibility return does not prove that
      // the controller accepted Start or that its command file was readable.
      var report = [
        "heartbeatAgeBeforeRefresh=\(beforeRefresh - state.heartbeat)",
        "heartbeatAgeAfterRefresh=\(afterRefresh - state.heartbeat)",
        "heartbeatAgeBeforeActivation=\(beforeActivation - state.heartbeat)",
        "microphoneEnabled=\(microphoneEnabled), microphoneHidden=\(microphoneHidden)",
        "sessionActive=\(state.sessionActive), configured=\(state.configured), phase=\(state.phase.rawValue)"
      ]
      do {
        _ = try JSONDecoder().decode(DictationSnapshot.self, from: Data(contentsOf: store.root.appendingPathComponent("state.json")))
        let files = try FileManager.default.contentsOfDirectory(at: store.root, includingPropertiesForKeys: nil)
          .filter { $0.lastPathComponent.hasPrefix("command-") && $0.pathExtension == "json" }
        report.append("commandFiles=\(files.count)")
        for file in files.prefix(8) {
          do { _ = try JSONDecoder().decode(DictationCommand.self, from: Data(contentsOf: file)); report.append("commandDecode=ok") }
          catch { report.append("commandDecode=\(String(reflecting: type(of: error)))") }
        }
      } catch { report.append("fixtureRead=\(String(reflecting: type(of: error)))") }
      let attachment = XCTAttachment(string: report.joined(separator: "\n"))
      attachment.name = "dictation-start-fixture"; attachment.lifetime = .keepAlways; add(attachment)
    }
    let start = try XCTUnwrap(commands.last?.1, "Start command missing; see dictation-start-fixture attachment")
    XCTAssertEqual(start.action, "start")
    state.operationID = start.operationID; state.phase = .recording; state.text = nil
    state.heartbeat = Date().timeIntervalSince1970
    try store.write(state, to: "state.json"); keyboard.refreshFromStore()
    let finish = try XCTUnwrap(descendants(keyboard.view).compactMap { $0 as? UIButton }
      .first { $0.accessibilityIdentifier == "clarify.keyboard.finish" })
    XCTAssertTrue(finish.isEnabled); finish.sendActions(for: .touchUpInside)
    XCTAssertEqual(store.commands().last?.1.action, "finish")
    state.phase = .transcribing; state.heartbeat = Date().timeIntervalSince1970
    try store.write(state, to: "state.json"); keyboard.refreshFromStore()
    return start.operationID
  }
  @MainActor
  private func publish(_ text: String, to keyboard: SelectionKeyboard, store: SharedState) throws {
    // The real containing app refreshes its heartbeat during editing. This
    // isolated fixture has no audio session or background heartbeat producer.
    var live = store.snapshot(); live.heartbeat = Date().timeIntervalSince1970
    try store.write(live, to: "state.json"); keyboard.refreshFromStore()
    let mic = try XCTUnwrap(descendants(keyboard.view).compactMap { $0 as? RecordControl }.first)
    XCTAssertTrue(mic.accessibilityActivate())
    let start = try XCTUnwrap(store.commands().last?.1)
    var recording = store.snapshot(); recording.heartbeat = Date().timeIntervalSince1970
    recording.operationID = start.operationID; recording.phase = .recording
    try store.write(recording, to: "state.json"); keyboard.refreshFromStore()
    let finish = try XCTUnwrap(descendants(keyboard.view).compactMap { $0 as? UIButton }.first { $0.accessibilityIdentifier == "clarify.keyboard.finish" })
    XCTAssertTrue(finish.isEnabled); finish.sendActions(for: .touchUpInside)
    let command = try XCTUnwrap(store.commands().last?.1)
    XCTAssertEqual(command.action, "finish")
    var state = store.snapshot(); state.heartbeat = Date().timeIntervalSince1970
    state.operationID = command.operationID; state.phase = .ready; state.text = text
    try store.write(state, to: "state.json")
    keyboard.refreshFromStore()
    XCTAssertEqual(store.receipt(), command.operationID)
  }
  func testDictationUndoRedoPreservesExistingTextAndStopsAfterTyping() async throws {
    try await MainActor.run {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer {
        keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
        window.isHidden = true; try? FileManager.default.removeItem(at: store.root)
      }
      let edit = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }
        .first { $0.accessibilityIdentifier == "clarify.undo-dictation" })
      XCTAssertTrue(edit.isHidden)
      keyboard.field.before = "Keep this. "; keyboard.field.after = " Keep this too."
      let text = String(repeating: "Texto com ação e 👨‍👩‍👧‍👦. ", count: 60)
      try self.publish(text, to: keyboard, store: store)
      XCTAssertFalse(edit.isHidden); XCTAssertEqual(edit.accessibilityLabel, L("Desfazer ditado"))
      XCTAssertEqual(keyboard.field.before, "Keep this. " + text)
      for _ in 0..<3 {
        edit.sendActions(for: .touchUpInside)
        XCTAssertEqual(keyboard.field.before, "Keep this. ")
        XCTAssertEqual(keyboard.field.after, " Keep this too.")
        XCTAssertEqual(edit.accessibilityLabel, L("Refazer ditado")); XCTAssertFalse(edit.isHidden)
        edit.sendActions(for: .touchUpInside)
        XCTAssertEqual(keyboard.field.before, "Keep this. " + text)
        XCTAssertEqual(edit.accessibilityLabel, L("Desfazer ditado"))
      }
      keyboard.view.layoutIfNeeded()
      let capture = XCTAttachment(image: UIGraphicsImageRenderer(bounds: keyboard.view.bounds).image { keyboard.view.layer.render(in: $0.cgContext) })
      capture.name = "dictation-undo"; capture.lifetime = .keepAlways; self.add(capture)
      let key = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }.first { $0.title(for: .normal) == "Q" })
      key.sendActions(for: .touchUpInside)
      XCTAssertTrue(edit.isHidden)
      let current = keyboard.field.before; edit.sendActions(for: .touchUpInside)
      XCTAssertEqual(keyboard.field.before, current, "A stale action must never delete typed text")
      keyboard.field.before = ""; keyboard.field.after = ""
      try self.publish("Empty field", to: keyboard, store: store)
      edit.sendActions(for: .touchUpInside); XCTAssertEqual(keyboard.field.before, "")
      edit.sendActions(for: .touchUpInside); XCTAssertEqual(keyboard.field.before, "Empty field")
      keyboard.field.before = "Prefix "; keyboard.field.selectedText = "original selection"
      try self.publish("Replacement", to: keyboard, store: store)
      edit.sendActions(for: .touchUpInside); XCTAssertEqual(keyboard.field.before, "Prefix original selection")
      edit.sendActions(for: .touchUpInside); XCTAssertEqual(keyboard.field.before, "Prefix Replacement")
    }
  }
  @MainActor
  func testAWindowThatStartsInsideTheWordLeavesTheWordAsTyped() {
    let field = Field(), assistant = TypingAssistant(spelling: FixedSpelling(guesses: [:]))
    assistant.useLexicons([FrequencyLexicon(language: "pt_BR", text: "você 7800000\nque 17000000\ntambém 580000\noceano 9000")])
    field.contextLimit = 3
    for key in "voce" { assistant.insert(String(key), into: field) }
    XCTAssertTrue(assistant.suggestions(field).isEmpty, "The host shows only \"oce\"")
    assistant.insert(" ", into: field)
    XCTAssertEqual(field.before, "voce ", "Before the repair: \"vvocê \"")
    field.before = ""; field.contextLimit = 8; assistant.reset()
    for key in "que voce tambem " { assistant.insert(String(key), into: field) }
    XCTAssertEqual(field.before, "que você também ", "Before the repair: \"que vocvocê também \"")
  }

  @MainActor
  func testALetterDirectlyAfterADotKeepsTheFirstLabelAsTyped() {
    let field = Field(), assistant = TypingAssistant(spelling: FixedSpelling(guesses: [:]))
    assistant.useLexicons([FrequencyLexicon(language: "pt_BR", text: "não 12000000\no 15000000\narquivo 30000\ncom 9000000")])
    for key in "o arquivo nao.txt " { assistant.insert(String(key), into: field) }
    XCTAssertEqual(field.before, "o arquivo nao.txt ", "Before the repair: \"não.txt\"")
    field.before = ""; assistant.reset()
    for key in "google.com " { assistant.insert(String(key), into: field) }
    XCTAssertEqual(field.before, "google.com ", "Before the repair: \"Google.com\"")
    field.before = ""; assistant.reset()
    for key in "nao. " { assistant.insert(String(key), into: field) }
    XCTAssertEqual(field.before, "não. ", "A dot before a space still corrects the word")
  }

  @MainActor
  func testBackspaceAfterACorrectionOffersTheTypedWordFirst() throws {
    let field = Field(), assistant = TypingAssistant(spelling: FixedSpelling(guesses: [:]))
    assistant.useLexicons([FrequencyLexicon(language: "pt_BR", text: "também 580000\nele 3000000\né 9000000")])
    for key in "ele tambem " { assistant.insert(String(key), into: field) }
    XCTAssertEqual(field.before, "ele também ")
    assistant.delete(in: field)
    let undo = try XCTUnwrap(assistant.suggestions(field).first)
    XCTAssertTrue(undo.undo); XCTAssertEqual(undo.value, "tambem")
    assistant.choose(undo, in: field)
    XCTAssertEqual(field.before, "ele tambem")
    for key in " e tambem " { assistant.insert(String(key), into: field) }
    XCTAssertEqual(field.before, "ele tambem e tambem ", "The refused word stays until a reset")
  }

  @MainActor
  func testTheKeyIsInsertedWhenTheHostStillReportsTheOldText() {
    // The host reports the text from before deleteBackward one time.
    final class SlowField: Field {
      var stale: String?
      override var documentContextBeforeInput: String? { if let old = stale { stale = nil; return old }; return super.documentContextBeforeInput }
      override func deleteBackward() { stale = before; super.deleteBackward() }
    }
    var clock: TimeInterval = 100
    let field = SlowField(), assistant = TypingAssistant(spelling: FixedSpelling(guesses: [:]), now: { clock })
    field.before = "oi"
    assistant.insert(" ", into: field); clock += 0.2; assistant.insert(" ", into: field)
    XCTAssertEqual(field.before, "oi ", "Before the repair the second Space and the first one were both gone: \"oi\"")
  }

  @MainActor
  func testALearnedPairHasOnlyTwoWordsOfLetters() {
    let field = Field(), assistant = TypingAssistant(spelling: FixedSpelling(guesses: [:]))
    assistant.useLexicons([FrequencyLexicon(language: "pt_BR", text: "bom 2000000\ndia 1500000")])
    var saved: [String: Int] = [:]
    assistant.configureLearning { saved = $0 }
    for key in "x\nbom dia " { assistant.insert(String(key), into: field) }
    XCTAssertEqual(saved, ["bom": 1, "dia": 1, "bom dia": 1], "Before the repair the pair was \"x\\nbom dia\"")
    XCTAssertTrue(saved.keys.allSatisfy { $0.count <= 65 })
  }

  @MainActor
  func testTheRowIsRankedOnceForTheSameFieldAndChangesWithEveryCall() {
    struct Counting: CorrectionRanker {
      let calls: () -> Void
      func choose(_ word: String, before: String, following: String?, doubts: [TapDoubts]) -> CorrectionChoice? {
        calls(); return CorrectionChoice(candidates: ["você"], automatic: true)
      }
    }
    var calls = 0, clock: TimeInterval = 100
    let field = Field(), assistant = TypingAssistant(spelling: FixedSpelling(guesses: [:]), now: { clock })
    assistant.ranker = Counting { calls += 1 }
    field.before = "voce"
    for _ in 0..<3 { XCTAssertEqual(assistant.suggestions(field).last?.value, "você") }
    XCTAssertEqual(calls, 1)
    field.after = "x"; XCTAssertTrue(assistant.suggestions(field).isEmpty, "The text after the cursor is a part of the key")
    field.after = ""; field.autocorrectionType = .no; XCTAssertTrue(assistant.suggestions(field).isEmpty)
    field.autocorrectionType = .yes
    calls = 0
    assistant.protectVocabulary(["voce"]); XCTAssertEqual(assistant.suggestions(field).map(\.value), ["voce"])
    assistant.protectVocabulary([]); _ = assistant.suggestions(field); XCTAssertEqual(calls, 1)
    assistant.insert("s", into: field); _ = assistant.suggestions(field); XCTAssertEqual(calls, 2)
    assistant.delete(in: field); _ = assistant.suggestions(field); XCTAssertEqual(calls, 3)
    assistant.reset(); _ = assistant.suggestions(field); XCTAssertEqual(calls, 4)
    clock += 1; _ = assistant.suggestions(field); XCTAssertEqual(calls, 5, "The row is kept for half a second at most")
  }
  @MainActor
  func testDictationStaysApartFromTheWordBeforeItAndUndoRemovesTheSpace() throws {
    let (keyboard, store, window) = try makeDictationFixture()
    defer {
      keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
      window.isHidden = true; try? FileManager.default.removeItem(at: store.root)
    }
    let edit = try XCTUnwrap(descendants(keyboard.view).compactMap { $0 as? UIButton }
      .first { $0.accessibilityIdentifier == "clarify.undo-dictation" })
    keyboard.field.before = "Hello."
    try publish("How are you", to: keyboard, store: store)
    XCTAssertEqual(keyboard.field.before, "Hello. How are you")
    edit.sendActions(for: .touchUpInside); XCTAssertEqual(keyboard.field.before, "Hello.")
    edit.sendActions(for: .touchUpInside); XCTAssertEqual(keyboard.field.before, "Hello. How are you")
    keyboard.field.before = "Hello. "
    try publish("Fine", to: keyboard, store: store)
    XCTAssertEqual(keyboard.field.before, "Hello. Fine", "A space that is already there is enough")
    keyboard.field.before = "user"; keyboard.field.keyboardType = .emailAddress
    try publish("name", to: keyboard, store: store)
    XCTAssertEqual(keyboard.field.before, "username", "An address has no spaces")
  }
  @MainActor
  func testShiftFollowsAddressFieldsACursorThatTheHostMovesAndASilentClear() throws {
    let (keyboard, store, window) = try makeDictationFixture()
    defer {
      keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
      window.isHidden = true; try? FileManager.default.removeItem(at: store.root)
    }
    keyboard.view.layoutIfNeeded()
    let grid = try XCTUnwrap(descendants(keyboard.view).compactMap { $0 as? KeyGridView }.first)
    func tap(_ label: String) throws {
      let key = try XCTUnwrap(descendants(grid).first { $0.accessibilityLabel == label }, label)
      let point = key.convert(CGPoint(x: key.bounds.midX, y: key.bounds.midY), to: grid)
      grid.beginPress(label, at: point); grid.endPress(label, at: point)
    }
    for type in [UIKeyboardType.emailAddress, .URL] {
      keyboard.field.keyboardType = type; keyboard.textDidChange(nil)
      XCTAssertEqual(grid.model.shift, .off, "An address starts with a small letter")
    }
    keyboard.field.keyboardType = .default; keyboard.textDidChange(nil)
    XCTAssertEqual(grid.model.shift, .once)
    keyboard.field.before = "hello wor"; keyboard.textDidChange(nil)
    XCTAssertEqual(grid.model.shift, .off)
    try tap(L("Maiúsculas")); keyboard.textDidChange(nil)
    XCTAssertEqual(keyboard.field.before, "hello wor"); XCTAssertTrue(grid.model.shiftIsManual)
    XCTAssertEqual(grid.model.shift, .once, "A late host message must not undo a tap on Shift")
    keyboard.field.before = "hello "; keyboard.field.after = "wor"; keyboard.selectionDidChange(nil)
    XCTAssertEqual(grid.model.shift, .off, "The tap on Shift was for the old place of the cursor")
    keyboard.field.before = "Ok"; keyboard.field.after = ""; keyboard.textDidChange(nil)
    XCTAssertEqual(grid.model.shift, .off)
    keyboard.field.before = ""; keyboard.refreshFromStore()
    XCTAssertEqual(grid.model.shift, .once, "A host can clear the field after Send and send no message")
  }
  @MainActor
  func testAKeyboardThatAppearsAgainKeepsItsSuggestionSlots() throws {
    let (keyboard, store, window) = try makeDictationFixture()
    defer {
      keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
      window.isHidden = true; try? FileManager.default.removeItem(at: store.root)
    }
    keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
    keyboard.beginAppearanceTransition(true, animated: false); keyboard.endAppearanceTransition()
    let row = try XCTUnwrap(descendants(keyboard.view).first { $0.accessibilityIdentifier == "clarify.keyboard.suggestions" } as? UIStackView)
    XCTAssertEqual(row.arrangedSubviews.compactMap { $0 as? SuggestionButton }.count, 3)
  }
  @MainActor
  func testDictationAndUndoRefreshSentenceCasingWithoutAHostNotification() async throws {
    let (keyboard, store, window) = try makeDictationFixture()
    defer {
      keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
      window.isHidden = true; try? FileManager.default.removeItem(at: store.root)
    }
    keyboard.field.before = "hello"; keyboard.textDidChange(nil)
    let grid = try XCTUnwrap(descendants(keyboard.view).compactMap { $0 as? KeyGridView }.first)
    XCTAssertEqual(grid.model.shift, .off)
    // Cold simulator setup can outlast the three-second session heartbeat.
    // This fixture has no containing app to refresh it during keyboard setup.
    var live = store.snapshot(); live.heartbeat = Date().timeIntervalSince1970
    try store.write(live, to: "state.json"); keyboard.refreshFromStore()
    XCTAssertTrue(store.snapshot().isLive, "The isolated containing-app heartbeat must be current before recording")
    let mic = try XCTUnwrap(descendants(keyboard.view).compactMap { $0 as? RecordControl }.first)
    XCTAssertTrue(mic.accessibilityActivate())
    let start = try XCTUnwrap(store.commands().last?.1)
    var recording = store.snapshot(); recording.heartbeat = Date().timeIntervalSince1970
    recording.operationID = start.operationID; recording.phase = .recording
    try store.write(recording, to: "state.json"); keyboard.refreshFromStore()
    let finish = try XCTUnwrap(descendants(keyboard.view).compactMap { $0 as? UIButton }.first { $0.accessibilityIdentifier == "clarify.keyboard.finish" })
    XCTAssertTrue(finish.isEnabled); finish.sendActions(for: .touchUpInside)
    let command = try XCTUnwrap(store.commands().last?.1)
    XCTAssertEqual(command.action, "finish")
    var state = store.snapshot(); state.heartbeat = Date().timeIntervalSince1970
    state.operationID = command.operationID; state.phase = .ready; state.text = " world. "
    let inserted = expectation(description: "The periodic refresh inserts the ready dictation")
    keyboard.field.didInsert = { [weak field = keyboard.field] text in
      guard text == "hello world. " else { return }
      field?.didInsert = nil
      inserted.fulfill()
    }
    defer { keyboard.field.didInsert = nil }
    try store.write(state, to: "state.json")
    await fulfillment(of: [inserted], timeout: 5)
    XCTAssertEqual(grid.model.shift, .once)
    let undo = try XCTUnwrap(descendants(keyboard.view).compactMap { $0 as? UIButton }
      .first { $0.accessibilityIdentifier == "clarify.undo-dictation" })
    undo.sendActions(for: .touchUpInside)
    XCTAssertEqual(keyboard.field.before, "hello"); XCTAssertEqual(grid.model.shift, .off)
    undo.sendActions(for: .touchUpInside)
    XCTAssertEqual(keyboard.field.before, "hello world. "); XCTAssertEqual(grid.model.shift, .once)
  }
  func testDictationEditInvalidatesForExternalEditsSelectionAndAnotherDocument() async throws {
    try await MainActor.run {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer {
        keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
        window.isHidden = true; try? FileManager.default.removeItem(at: store.root)
      }
      let edit = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }
        .first { $0.accessibilityIdentifier == "clarify.undo-dictation" })
      try self.publish("Result", to: keyboard, store: store)
      keyboard.field.before += "x"
      let external = keyboard.field.before; edit.sendActions(for: .touchUpInside)
      XCTAssertEqual(keyboard.field.before, external, "Validate again on tap even before the host notifies the keyboard")
      keyboard.textDidChange(nil); XCTAssertTrue(edit.isHidden)
      try self.publish("Next", to: keyboard, store: store)
      keyboard.field.selectedText = "Next"; keyboard.selectionDidChange(nil); XCTAssertTrue(edit.isHidden)
      keyboard.field.selectedText = nil
      try self.publish("Other", to: keyboard, store: store)
      keyboard.field.documentIdentifier = UUID(); keyboard.textDidChange(nil); XCTAssertTrue(edit.isHidden)
      let current = keyboard.field.before; edit.sendActions(for: .touchUpInside)
      XCTAssertEqual(keyboard.field.before, current)
      keyboard.field.contextAvailable = false
      try self.publish("Unavailable", to: keyboard, store: store); XCTAssertTrue(edit.isHidden)
    }
  }
  func testLastChangeOfAClosingFieldKeepsTheKeyboardRunning() async throws {
    try await MainActor.run {
      let (keyboard, store, window) = try self.makeDictationFixture(spelling: FixedSpelling(guesses: [:]))
      defer {
        keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
        window.isHidden = true; try? FileManager.default.removeItem(at: store.root)
      }
      try store.setKeyboardAutocorrectEnabled(true)
      // The keyboard checks the document for its suggestions and for this edit.
      try self.publish("Result", to: keyboard, store: store)
      let grid = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? KeyGridView }.first)
      keyboard.field.before = ""; keyboard.field.closed = true
      keyboard.textDidChange(nil); keyboard.selectionDidChange(nil); keyboard.refreshFromStore()
      grid.onPrepareCursor?(); XCTAssertEqual(grid.onMoveCursor?(1), false)
      let edit = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }
        .first { $0.accessibilityIdentifier == "clarify.undo-dictation" })
      XCTAssertTrue(edit.isHidden)
    }
  }
  @MainActor
  private func assertSavedTitleIsVisible(_ button: UIButton, in appearance: UIUserInterfaceStyle) throws {
    button.overrideUserInterfaceStyle = appearance; button.layoutIfNeeded()
    let label = try XCTUnwrap(button.titleLabel)
    let image = UIGraphicsImageRenderer(bounds: button.bounds).image { button.layer.render(in: $0.cgContext) }
    let cgImage = try XCTUnwrap(image.cgImage), width = cgImage.width, height = cgImage.height
    let bitmap = try XCTUnwrap(CGContext(data: nil, width: width, height: height, bitsPerComponent: 8,
      bytesPerRow: width * 4, space: CGColorSpaceCreateDeviceRGB(),
      bitmapInfo: CGBitmapInfo.byteOrder32Big.rawValue | CGImageAlphaInfo.premultipliedLast.rawValue))
    bitmap.draw(cgImage, in: CGRect(x: 0, y: 0, width: CGFloat(width), height: CGFloat(height)))
    let data = try XCTUnwrap(bitmap.data).assumingMemoryBound(to: UInt8.self)
    let scale = image.scale, rect = label.convert(label.bounds, to: button).insetBy(dx: 1, dy: 1)
    guard !rect.isEmpty else { XCTFail("Saved title has no visible area"); return }
    var visiblePixels = 0
    for y in max(0, Int(rect.minY * scale))..<min(height, Int(rect.maxY * scale)) {
      for x in max(0, Int(rect.minX * scale))..<min(width, Int(rect.maxX * scale)) {
        let offset = (y * width + x) * 4
        let luminance = (Int(data[offset]) + Int(data[offset + 1]) + Int(data[offset + 2])) / 3
        if appearance == .dark ? luminance < 100 : luminance > 155 { visiblePixels += 1 }
      }
    }
    XCTAssertGreaterThan(visiblePixels, 5, "Saved must remain readable against the disabled capsule background")
  }
  func testDictionaryMenuSavesOnceOfflineWithoutChangingTheSelection() async throws {
    try await MainActor.run {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer { window.isHidden = true; try? FileManager.default.removeItem(at: store.root) }
      try store.publishKeyboardDictionary(KeyboardDictionaryContext(scope: "guest", words: []))
      var state = store.snapshot(); state.sessionActive = false
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      keyboard.field.before = "Untouched "; keyboard.field.selectedText = "World Health Organization Regional Office"; keyboard.selectionDidChange(nil)
      let capsule = try self.outputCapsule(keyboard)
      let save = try XCTUnwrap(self.menuElements(capsule.menu).compactMap { $0 as? UIAction }.first { $0.title == L("Adicionar ao dicionário") })
      self.invoke(save)
      XCTAssertEqual(store.keyboardAdditions(scope: "guest").map { $0.1.term }, ["World Health Organization Regional Office"])
      let saved = try XCTUnwrap(self.menuElements(capsule.menu).compactMap { $0 as? UIAction }.first { $0.title == L("Salvo") })
      XCTAssertTrue(saved.attributes.contains(.disabled)); self.invoke(save)
      XCTAssertEqual(store.keyboardAdditions(scope: "guest").count, 1)
      XCTAssertEqual(keyboard.field.before, "Untouched "); XCTAssertEqual(keyboard.field.selectedText, "World Health Organization Regional Office")
      for selection in ["one two three four five six", "", "+ …"] {
        keyboard.field.selectedText = selection; keyboard.selectionDidChange(nil)
        XCTAssertFalse(capsule.isHidden)
        XCTAssertFalse(self.menuElements(capsule.menu).contains { ($0 as? UIAction)?.title == L("Adicionar ao dicionário") })
      }
      keyboard.field.selectedText = "New"; keyboard.field.isSecureTextEntry = true; keyboard.selectionDidChange(nil)
      XCTAssertFalse(capsule.isHidden); XCTAssertNil(capsule.configuration?.image)
      XCTAssertFalse(self.menuElements(capsule.menu).contains { ($0 as? UIAction)?.title == L("Adicionar ao dicionário") })
      // The user can change this setting only while the keyboard is closed.
      keyboard.fullAccess = false; keyboard.viewWillAppear(false); XCTAssertFalse(capsule.isEnabled)
    }
  }
  func testShortSelectionOffersDictionaryActionWithoutChangingTheDocument() async {
    await MainActor.run {
      let keyboard = SelectionKeyboard()
      keyboard.loadViewIfNeeded()
      keyboard.field.before = "Original text "
      keyboard.field.selectedText = "Clarify"
      keyboard.selectionDidChange(nil)
      func descendants(_ view: UIView) -> [UIView] { view.subviews.flatMap { [$0] + descendants($0) } }
      let action = descendants(keyboard.view).compactMap { $0 as? UIButton }
        .first { $0.accessibilityIdentifier == "clarify.output-preferences" && !$0.isHidden }
      XCTAssertNotNil(action, "A selected word must offer the dictionary action")
      XCTAssertEqual(keyboard.field.before, "Original text ")
      XCTAssertEqual(keyboard.field.selectedText, "Clarify")
    }
  }
  func testKeyboardPublishesHeightBeforeTheSystemLoadsItsView() async {
    await MainActor.run {
      let keyboard = KeyboardViewController()
      XCTAssertFalse(keyboard.isViewLoaded)
      XCTAssertEqual(keyboard.preferredContentSize.height, keyboard.keySizing.contentHeight,
        "The host needs the final height before it measures the unloaded extension")
      keyboard.loadViewIfNeeded()
      for proposedHeight in [CGFloat(0), 278, 540, 956] {
        keyboard.view.bounds.size = CGSize(width: 393, height: proposedHeight)
        XCTAssertEqual(keyboard.view.sizeThatFits(CGSize(width: 393, height: proposedHeight)).height, keyboard.keySizing.contentHeight,
          "A temporary host frame must not become the requested keyboard height")
      }
    }
  }
  @MainActor
  func testRepeatedOpeningThroughTheSystemInputHostKeepsOneHeight() async throws {
    let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: root) }
    let window = UIWindow(frame: UIScreen.main.bounds)
    let host = UIViewController(); window.rootViewController = host
    let field = InputField(frame: CGRect(x: 20, y: 100, width: 250, height: 44))
    field.keyboard.store = SharedState(root: root)
    host.view.addSubview(field); window.makeKeyAndVisible()
    defer { field.resignFirstResponder(); window.isHidden = true }
    var heights: [CGFloat] = []
    var requestedHeights: [CGFloat] = []
    let frameObserver = NotificationCenter.default.addObserver(forName: UIResponder.keyboardWillChangeFrameNotification,
      object: nil, queue: .main) { note in
        guard field.isFirstResponder,
              let frame = note.userInfo?[UIResponder.keyboardFrameEndUserInfoKey] as? CGRect,
              frame.height > 0 else { return }
        requestedHeights.append(frame.height)
      }
    defer { NotificationCenter.default.removeObserver(frameObserver) }
    for _ in 0..<3 {
      let shown = expectation(description: "System keyboard finished presenting")
      var didShow = false
      let observer = NotificationCenter.default.addObserver(forName: UIResponder.keyboardDidShowNotification,
        object: nil, queue: .main) { note in
          guard !didShow else { return }
          didShow = true
          if let frame = note.userInfo?[UIResponder.keyboardFrameEndUserInfoKey] as? CGRect {
            heights.append(frame.height)
          }
          shown.fulfill()
        }
      XCTAssertTrue(field.becomeFirstResponder(), "The fixture must reach the real input host")
      await fulfillment(of: [shown], timeout: 5)
      NotificationCenter.default.removeObserver(observer)
      XCTAssertEqual(field.keyboard.view.bounds.height, field.keyboard.keySizing.contentHeight, accuracy: 0.5)
      let hidden = expectation(description: "System keyboard finished dismissing")
      var didHide = false
      let hideObserver = NotificationCenter.default.addObserver(forName: UIResponder.keyboardDidHideNotification,
        object: nil, queue: .main) { _ in
          guard !didHide else { return }
          didHide = true; hidden.fulfill()
        }
      field.resignFirstResponder()
      await fulfillment(of: [hidden], timeout: 5)
      NotificationCenter.default.removeObserver(hideObserver)
    }
    XCTAssertEqual(heights.count, 3)
    if let height = heights.first {
      XCTAssertLessThan(height, window.bounds.height / 2, "Opening must not reserve a screen-sized keyboard")
      XCTAssertTrue(heights.allSatisfy { abs($0 - height) < 0.5 })
      XCTAssertFalse(requestedHeights.isEmpty)
      XCTAssertTrue(requestedHeights.allSatisfy { $0 <= height + 0.5 }, "No presentation frame may reserve an oversized keyboard")
    }
  }
  func testKeyboardPublishesItsHeightBeforeAttachment() async {
    await MainActor.run {
      let keyboard = KeyboardViewController()
      keyboard.loadViewIfNeeded()
      XCTAssertEqual(keyboard.preferredContentSize.height, keyboard.keySizing.contentHeight)
      XCTAssertEqual(keyboard.inputView?.bounds.height, keyboard.keySizing.contentHeight)
      XCTAssertFalse(keyboard.view.autoresizingMask.contains(.flexibleHeight))
      let window = UIWindow(frame: CGRect(x: 0, y: 0, width: 393, height: 852))
      let host = UIViewController(); window.rootViewController = host
      window.makeKeyAndVisible()
      host.addChild(keyboard); host.view.addSubview(keyboard.view); keyboard.didMove(toParent: host)
      keyboard.view.translatesAutoresizingMaskIntoConstraints = false
      NSLayoutConstraint.activate([
        keyboard.view.leadingAnchor.constraint(equalTo: host.view.leadingAnchor),
        keyboard.view.trailingAnchor.constraint(equalTo: host.view.trailingAnchor),
        keyboard.view.bottomAnchor.constraint(equalTo: host.view.bottomAnchor)
      ])
      for height in [CGFloat(852), 393, 956, 852] {
        host.view.frame.size.height = height
        host.view.setNeedsLayout(); host.view.layoutIfNeeded()
        XCTAssertEqual(keyboard.view.bounds.height, keyboard.keySizing.contentHeight, accuracy: 0.5)
        XCTAssertEqual(keyboard.view.frame.maxY, host.view.bounds.maxY, accuracy: 0.5)
      }
      window.isHidden = true
    }
  }
  func testLegacySourceLookupFailsClosedWhenDetachedOrTheOSParentHasChanged() async {
    await MainActor.run {
      let keyboard = KeyboardViewController()
      XCTAssertNil(KBHostArbiterHook.legacyHostBundleID(for: keyboard))
      XCTAssertNil(KBHostArbiterHook.currentHostBundleID(for: keyboard))
      let window = UIWindow(frame: CGRect(x: 0, y: 0, width: 393, height: 852))
      let host = UIViewController(); window.rootViewController = host; window.makeKeyAndVisible()
      host.addChild(keyboard); host.view.addSubview(keyboard.view); keyboard.didMove(toParent: host)
      // A plain parent has no _hostPID. KVC must not crash the extension.
      XCTAssertNil(KBHostArbiterHook.legacyHostBundleID(for: keyboard))
      XCTAssertNil(KBHostArbiterHook.currentHostBundleID(for: keyboard))
      window.isHidden = true
    }
  }
  func testCurrentSourceStateRequiresTheCurrentHostProcess() throws {
    let state = SourceProcessState()
    XCTAssertEqual(KBHostArbiterHook.sourceBundleID(from: state, matchingProcessID: 5127), "com.clarify.fixture.host")
    XCTAssertNil(KBHostArbiterHook.sourceBundleID(from: state, matchingProcessID: 5128), "Reject a previous app's state")
    XCTAssertNil(KBHostArbiterHook.sourceBundleID(from: state, matchingProcessID: 0))
    state.pid = 0
    XCTAssertNil(KBHostArbiterHook.sourceBundleID(from: state, matchingProcessID: 5127))
    state.pid = 5127
    let invalidSources: [Any] = ["", "unknown", NSNumber(value: 5127), try XCTUnwrap(Bundle.main.bundleIdentifier)]
    for source in invalidSources {
      state.source = source
      XCTAssertNil(KBHostArbiterHook.sourceBundleID(from: state, matchingProcessID: 5127))
    }
    state.source = "com.clarify.fixture.host"; state.replacementPID = 5128
    XCTAssertNil(KBHostArbiterHook.sourceBundleID(from: state, matchingProcessID: 5127), "Reject identity changes during the read")
    XCTAssertNil(KBHostArbiterHook.sourceBundleID(from: NSObject(), matchingProcessID: 5127))
    XCTAssertNil(KBHostArbiterHook.sourceBundleID(from: UnexpectedSourceProcessState(), matchingProcessID: 5127), "Do not invoke an unexpected runtime signature")
  }
  func testTypingAndRecordingUseOneStandardImpactPerEvent() async {
    await MainActor.run {
      let key = ImpactFeedbackSpy(style: .light), recording = ImpactFeedbackSpy(style: .medium)
      var clicks = 0
      let feedback = HapticFeedback(key: key, recording: recording, inputClick: { clicks += 1 })
      feedback.prepare()
      feedback.type(); feedback.type()
      XCTAssertEqual(key.pulses, 2)
      XCTAssertEqual(recording.pulses, 0)
      for action in ["start", "lock", "finish"] { feedback.record(action) }
      XCTAssertEqual(recording.pulses, 3)
      for action in ["cancel", "invalid"] { feedback.record(action) }
      XCTAssertEqual(recording.pulses, 3)
      XCTAssertEqual(key.preparations, 3)
      XCTAssertEqual(recording.preparations, 4)
      XCTAssertEqual(clicks, 0, "Non-key typing and recording feedback must not request keyboard clicks")
      feedback.pressKey(); feedback.pressKey()
      XCTAssertEqual(clicks, 2)
      XCTAssertEqual(key.pulses, 4)
      XCTAssertEqual(recording.pulses, 3)
    }
  }
  func testKeysDoNotStretchDuringTheInitialHostHeightTransition() async {
    await MainActor.run {
      final class ProfileKeyboard: KeyboardViewController {
        var fixtureSizing = KeyboardKeySizing.standard
        override var keySizing: KeyboardKeySizing { fixtureSizing }
      }
      var widths: [CGFloat] = [393, 402]
      if #available(iOS 26.0, *) { widths += [430, 440] }
      for width in widths {
        let keyboard = ProfileKeyboard()
        keyboard.fixtureSizing = KeyboardKeySizing.portrait(width: width)
        let expectedHeight: CGFloat
        if #available(iOS 26.0, *) { expectedHeight = width >= 430 ? 276 : 266 }
        else { expectedHeight = 274 }
        XCTAssertFalse(keyboard.isViewLoaded)
        XCTAssertEqual(keyboard.preferredContentSize.height, expectedHeight,
          "The selected profile must be published before the view loads")
        keyboard.loadViewIfNeeded()
        XCTAssertTrue((keyboard.view as? UIInputView)?.allowsSelfSizing == true)
        XCTAssertTrue((keyboard.view as? UIInputViewAudioFeedback)?.enableInputClicksWhenVisible == true)
        for height in [CGFloat(0), expectedHeight, 540, 956] {
          XCTAssertEqual(keyboard.view.systemLayoutSizeFitting(CGSize(width: width, height: height)).height, expectedHeight)
          XCTAssertEqual(keyboard.view.systemLayoutSizeFitting(CGSize(width: width, height: height),
            withHorizontalFittingPriority: .required, verticalFittingPriority: .fittingSizeLevel).height, expectedHeight)
        }
        keyboard.view.frame = CGRect(x: 0, y: 0, width: width, height: 540)
        keyboard.view.layoutIfNeeded()
        func descendants(_ view: UIView) -> [UIView] { view.subviews.flatMap { [$0] + descendants($0) } }
        let grid = descendants(keyboard.view).compactMap { $0 as? KeyGridView }.first!
        XCTAssertEqual(grid.bounds.height, expectedHeight - 54, accuracy: 0.5)
        XCTAssertEqual(grid.frame.minY, 54)
        let mic = descendants(keyboard.view).compactMap { $0 as? RecordControl }.first!
        XCTAssertEqual(mic.frame.minY, 7)
        XCTAssertEqual(mic.bounds.height, 44)
        let buttons = descendants(grid).compactMap { $0 as? UIButton }
        XCTAssertFalse(buttons.isEmpty)
        XCTAssertTrue(buttons.allSatisfy { $0.bounds.height < 50 })
        if #available(iOS 26.0, *) {
          let q = buttons.first { $0.currentTitle?.lowercased() == "q" }!
          let a = buttons.first { $0.currentTitle?.lowercased() == "a" }!
          XCTAssertEqual(q.bounds.height, width >= 430 ? 45 : 43, accuracy: 0.01)
          let qFrame = q.convert(q.bounds, to: grid), aFrame = a.convert(a.bounds, to: grid)
          XCTAssertEqual(qFrame.minY, 4)
          XCTAssertEqual(aFrame.minY - qFrame.minY, width >= 430 ? 56 : 54, accuracy: 0.01)
          // UIStackView aligns horizontal frames to the display's pixel grid.
          let pixel = 1 / max(UIScreen.main.scale, 1)
          XCTAssertEqual(qFrame.minX, 6.5, accuracy: pixel)
          XCTAssertEqual(qFrame.width, (width - 13 - 54) / 10, accuracy: pixel)
        }
      }
    }
  }
  // UIKit gives the host a new height only after its own measurement. Without it
  // a keyboard that opened in landscape lost its bottom row in portrait.
  // UIKit keeps the input view of every opening until the process ends.
  @MainActor
  func testAClosedKeyboardFreesItsKeys() throws {
    weak var grid: KeyGridView?
    try autoreleasepool {
      let keyboard = SelectionKeyboard()
      grid = try XCTUnwrap(descendants(keyboard.view).compactMap { $0 as? KeyGridView }.first)
    }
    XCTAssertNil(grid)
  }
  @MainActor
  func testATurnOfAnOpenKeyboardPublishesTheOtherHeight() throws {
    final class Host: UIViewController {
      var changes = 0
      override func systemLayoutFittingSizeDidChange(forChildContentContainer container: UIContentContainer) { changes += 1 }
    }
    let keyboard = SelectionKeyboard(), host = Host()
    let window = UIWindow(frame: CGRect(x: 0, y: 0, width: 956, height: 956)); window.rootViewController = host; window.isHidden = false
    defer { window.isHidden = true }
    host.addChild(keyboard); host.view.addSubview(keyboard.view); keyboard.didMove(toParent: host)
    let portrait = KeyboardKeySizing.portrait.contentHeight
    keyboard.view.frame = CGRect(x: 0, y: 0, width: 402, height: portrait); keyboard.view.layoutIfNeeded()
    let grid = try XCTUnwrap(descendants(keyboard.view).compactMap { $0 as? KeyGridView }.first)
    for (size, width, height) in [(UIUserInterfaceSizeClass.compact, CGFloat(722), CGFloat(204)), (.regular, 402, portrait)] {
      host.changes = 0
      host.setOverrideTraitCollection(UITraitCollection(verticalSizeClass: size), forChild: keyboard)
      keyboard.view.setNeedsLayout(); keyboard.view.layoutIfNeeded()
      XCTAssertGreaterThan(host.changes, 0, "The host must hear about the new height")
      XCTAssertEqual(keyboard.preferredContentSize.height, height)
      keyboard.view.frame.size = CGSize(width: width, height: height); keyboard.view.layoutIfNeeded()
      let caps = descendants(grid).compactMap { $0 as? KeyButton }
      XCTAssertTrue(caps.allSatisfy { keyboard.view.bounds.contains($0.convert($0.bounds, to: keyboard.view)) }, "Every key stays inside")
      if size == .compact {
        // Measured on the system keyboard: 32-point keys on a 40-point pitch.
        let q = try XCTUnwrap(caps.first { $0.text == "q" || $0.text == "Q" }), a = try XCTUnwrap(caps.first { $0.text == "a" || $0.text == "A" })
        XCTAssertEqual(q.bounds.height, 32, accuracy: 0.01)
        XCTAssertEqual(a.convert(a.bounds, to: grid).minY - q.convert(q.bounds, to: grid).minY, 40, accuracy: 0.01)
      }
    }
  }
  func testRecordingWaveformFollowsTheDesktopAttackReleaseAndIndependentBars() async {
    await MainActor.run {
      let waveform = RecordingWaveform(frame: CGRect(x: 0, y: 0, width: 144, height: 56))
      waveform.update(level: 1, recording: true, reduceMotion: false)
      waveform.advanceFrame(by: 0.016)
      XCTAssertEqual(waveform.displayedLevel, 0.38, accuracy: 0.0001, "Speech attacks on the desktop's 16 ms clock")
      let first = waveform.subviews.map { $0.frame.height }
      waveform.update(level: 0, recording: true, reduceMotion: false)
      waveform.advanceFrame(by: 0.016)
      XCTAssertEqual(waveform.displayedLevel, 0.3344, accuracy: 0.0001, "Release must be slower than attack")
      for _ in 0..<45 { waveform.advanceFrame(by: 0.016) }
      let resting = waveform.subviews.map { $0.frame.height }
      XCTAssertEqual(resting.count, 12)
      XCTAssertTrue(zip(first, resting).contains { $0.0 > $0.1 + 4 }, "Measured speech must expand the bars")
      XCTAssertTrue(resting.allSatisfy { $0 >= 6.4 && $0 <= 39.2 }, "The desktop envelope stays bounded at silence")
      waveform.advanceFrame(by: 0.08)
      XCTAssertNotEqual(resting, waveform.subviews.map { $0.frame.height }, "Neighbouring bars need independent motion, rather than one static pulse")
      waveform.update(level: AudioLevel.measure([Float](repeating: 0.01, count: 2048)), recording: true, reduceMotion: true)
      XCTAssertEqual(waveform.displayedLevel, 0.16, accuracy: 0.000001, "The same RMS input must have the desktop's gain, including quiet speech")
      waveform.update(level: .nan, recording: true, reduceMotion: true)
      XCTAssertEqual(waveform.displayedLevel, 0)
      XCTAssertTrue(waveform.subviews.allSatisfy { $0.frame.height.isFinite })
    }
  }
  func testWaveformClockStopsForHiddenDetachedProcessingAndReducedMotion() async {
    await MainActor.run {
      let window = UIWindow(frame: CGRect(x: 0, y: 0, width: 393, height: 852))
      let host = UIViewController(); window.rootViewController = host; window.makeKeyAndVisible()
      defer { window.isHidden = true }
      let waveform = RecordingWaveform(frame: CGRect(x: 0, y: 0, width: 144, height: 56))
      host.view.addSubview(waveform)
      waveform.update(level: 1, recording: true, reduceMotion: false)
      XCTAssertTrue(waveform.isAnimating)
      waveform.isHidden = true; XCTAssertFalse(waveform.isAnimating)
      waveform.isHidden = false; XCTAssertTrue(waveform.isAnimating)
      waveform.update(level: 1, recording: true, reduceMotion: true)
      XCTAssertFalse(waveform.isAnimating, "Reduced motion must not leave a background animation clock")
      NotificationCenter.default.post(name: UIAccessibility.reduceMotionStatusDidChangeNotification, object: nil)
      XCTAssertEqual(waveform.isAnimating, !UIAccessibility.isReduceMotionEnabled, "A runtime accessibility change must reconcile the active clock")
      waveform.update(level: 1, recording: true, reduceMotion: false)
      waveform.removeFromSuperview(); XCTAssertFalse(waveform.isAnimating)
      host.view.addSubview(waveform); XCTAssertTrue(waveform.isAnimating)
      waveform.update(level: 1, recording: false, reduceMotion: false)
      XCTAssertFalse(waveform.isAnimating); XCTAssertEqual(waveform.displayedLevel, 0)
    }
  }
  func testTapRecordingPanelUsesAcknowledgedStateAndMeasuredEnergy() async throws {
    try await MainActor.run {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer {
        keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
        window.isHidden = true; try? FileManager.default.removeItem(at: store.root)
      }
      var live = store.snapshot(); live.heartbeat = Date().timeIntervalSince1970
      try store.write(live, to: "state.json"); keyboard.refreshFromStore()
      let mic = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? RecordControl }.first)
      keyboard.view.layoutIfNeeded()
      let startTarget = mic.convert(mic.bounds, to: keyboard.view)
      mic.sendActions(for: .touchDown)
      XCTAssertTrue(store.commands().isEmpty, "Touch down does not start a held gesture")
      mic.sendActions(for: .touchUpInside)
      XCTAssertEqual(store.commands().map { $0.1.action }, ["start"])
      XCTAssertFalse(mic.accessibilityActivate(), "Pending start cannot submit a duplicate clip")
      let views = self.descendants(keyboard.view)
      let panel = try XCTUnwrap(views.first { $0.accessibilityIdentifier == "clarify.keyboard.recording-panel" })
      let label = try XCTUnwrap(views.compactMap { $0 as? UILabel }.first { $0.accessibilityIdentifier == "clarify.keyboard.recording-status" })
      let finish = try XCTUnwrap(views.compactMap { $0 as? UIButton }.first { $0.accessibilityIdentifier == "clarify.keyboard.finish" })
      let waveform = try XCTUnwrap(views.compactMap { $0 as? RecordingWaveform }.first)
      XCTAssertFalse(panel.isHidden); XCTAssertEqual(label.text, L("Preparando…")); XCTAssertFalse(finish.isEnabled)
      XCTAssertEqual(waveform.displayedLevel, 0); XCTAssertFalse(waveform.isAnimating)
      let command = try XCTUnwrap(store.commands().last?.1)
      var state = store.snapshot(); state.phase = .recording; state.operationID = command.operationID
      state.heartbeat = Date().timeIntervalSince1970
      try store.write(state, to: "state.json")
      try store.publishAudioMeter(AudioMeterReading(operationID: command.operationID, measuredAt: Date().timeIntervalSince1970, level: 0))
      keyboard.refreshFromStore(); keyboard.view.layoutIfNeeded()
      XCTAssertTrue(finish.isEnabled); XCTAssertEqual(label.text, L("Ouvindo…"))
      XCTAssertFalse(finish.isHidden)
      XCTAssertEqual(finish.convert(finish.bounds, to: keyboard.view), startTarget,
        "Start and Finish must share the same tap area")
      XCTAssertEqual(keyboard.view.bounds.height, keyboard.keySizing.contentHeight)
      XCTAssertTrue(try XCTUnwrap(views.compactMap { $0 as? KeyGridView }.first).isHidden)
      for appearance in [UIUserInterfaceStyle.light, .dark] {
        keyboard.view.overrideUserInterfaceStyle = appearance
        for (name, level) in [("quiet", 0.0), ("voice", AudioLevel.measure([Float](repeating: 0.1, count: 2048)))] {
          state.heartbeat = Date().timeIntervalSince1970
          try store.write(state, to: "state.json")
          try store.publishAudioMeter(AudioMeterReading(operationID: command.operationID, measuredAt: Date().timeIntervalSince1970, level: level))
          keyboard.refreshFromStore(); keyboard.view.layoutIfNeeded()
          // Advance the actual presentation boundary without a timing-sensitive
          // sleep or a live microphone; the store still supplies measured RMS.
          for _ in 0..<48 { waveform.advanceFrame(by: 0.016) }
          if level == 0 { XCTAssertLessThan(waveform.displayedLevel, 0.01) } else { XCTAssertGreaterThan(waveform.displayedLevel, 0.9) }
          let image = UIGraphicsImageRenderer(bounds: keyboard.view.bounds).image { keyboard.view.layer.render(in: $0.cgContext) }
          let capture = XCTAttachment(image: image)
          capture.name = "recording-\(name)-\(appearance == .dark ? "dark" : "light")"; capture.lifetime = .keepAlways; self.add(capture)
        }
      }
      state.heartbeat = Date().timeIntervalSince1970
      try store.write(state, to: "state.json")
      try store.publishAudioMeter(AudioMeterReading(operationID: "another", measuredAt: Date().timeIntervalSince1970, level: 1))
      keyboard.refreshFromStore()
      for _ in 0..<48 { waveform.advanceFrame(by: 0.016) }
      XCTAssertLessThan(waveform.displayedLevel, 0.01, "A different operation cannot sustain a speech level")
      try store.publishAudioMeter(AudioMeterReading(operationID: command.operationID, measuredAt: Date().timeIntervalSince1970 - 1, level: 1))
      keyboard.refreshFromStore()
      for _ in 0..<48 { waveform.advanceFrame(by: 0.016) }
      XCTAssertLessThan(waveform.displayedLevel, 0.01, "A stale meter cannot restore a speech level")
      finish.sendActions(for: .touchUpInside)
      XCTAssertEqual(store.commands().map { $0.1.action }, ["start", "finish"])
      XCTAssertFalse(finish.isEnabled); XCTAssertEqual(waveform.displayedLevel, 0); XCTAssertFalse(waveform.isAnimating)
      state.phase = .transcribing; state.heartbeat = Date().timeIntervalSince1970
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      XCTAssertFalse(panel.isHidden); XCTAssertEqual(label.text, L("Transcrevendo…"))
      XCTAssertTrue(waveform.isHidden, "Processing must not look like live audio")
      let cancel = try XCTUnwrap(views.compactMap { $0 as? UIButton }.first { $0.accessibilityIdentifier == "clarify.keyboard.cancel" })
      cancel.sendActions(for: .touchUpInside)
      XCTAssertEqual(store.commands().last?.1.action, "cancel")
      state.phase = .idle; state.operationID = nil; state.heartbeat = Date().timeIntervalSince1970
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      XCTAssertTrue(panel.isHidden); XCTAssertEqual(waveform.displayedLevel, 0); XCTAssertFalse(waveform.isAnimating)
      XCTAssertFalse(try XCTUnwrap(views.compactMap { $0 as? KeyGridView }.first).isHidden)
    }
  }
  func testRecreatedKeyboardCanFinishWithoutPublishingIntoAnotherDocument() async throws {
    try await MainActor.run {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer { window.isHidden = true; try? FileManager.default.removeItem(at: store.root) }
      var state = store.snapshot(); state.phase = .recording; state.operationID = "resumed"; state.heartbeat = Date().timeIntervalSince1970
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      let finish = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }.first { $0.accessibilityIdentifier == "clarify.keyboard.finish" })
      XCTAssertTrue(finish.isEnabled); finish.sendActions(for: .touchUpInside)
      XCTAssertEqual(store.commands().last?.1.operationID, "resumed")
      state.phase = .ready; state.text = "Must not auto-insert"; state.heartbeat = Date().timeIntervalSince1970
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      XCTAssertNil(store.receipt()); XCTAssertFalse(keyboard.field.before.contains("Must not auto-insert"))
      self.attemptExplicitInsertion(keyboard); self.attemptExplicitInsertion(keyboard); keyboard.refreshFromStore()
      XCTAssertEqual(keyboard.field.before, "Must not auto-insert", "Explicit insertion remains available exactly once")
      XCTAssertEqual(store.receipt(), "resumed")
    }
  }
  func testInsertDrawsAtTheToolbarHeightAndFillsTheErrorPanelRow() async throws {
    try await MainActor.run {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer { window.isHidden = true; try? FileManager.default.removeItem(at: store.root) }
      let buttons = self.descendants(keyboard.view).compactMap { $0 as? UIButton }
      let insert = try XCTUnwrap(buttons.first { $0.accessibilityIdentifier == "clarify.keyboard.insert" })
      let mic = try XCTUnwrap(buttons.first { $0 is RecordControl })
      let cancel = try XCTUnwrap((insert.superview as? UIStackView)?.arrangedSubviews.first as? UIButton)
      let capsule = try self.outputCapsule(keyboard)
      func drawnHeight(_ button: UIButton) throws -> CGFloat {
        guard let background = button.configuration?.background else { return button.bounds.height }
        return button.bounds.height - background.backgroundInsets.top - background.backgroundInsets.bottom
      }
      // Run the error state between two ready states. The shared row must restore the toolbar style.
      for phase in [DictationPhase.ready, .error, .ready] {
        var state = store.snapshot(); state.phase = phase; state.operationID = UUID().uuidString
        state.text = "Ready"; state.message = phase == .error ? "Failed" : nil
        state.heartbeat = Date().timeIntervalSince1970
        try store.write(state, to: "state.json"); keyboard.refreshFromStore(); keyboard.view.layoutIfNeeded()
        XCTAssertFalse(insert.isHidden); XCTAssertGreaterThanOrEqual(insert.bounds.height, 44)
        // UIKit detaches the label, but keeps its text, when a new configuration has no title.
        let label = try XCTUnwrap(insert.titleLabel)
        XCTAssertEqual(label.text, L("Inserir"), "\(phase)"); XCTAssertTrue(label.isDescendant(of: insert), "\(phase)")
        let expected = try phase == .error ? drawnHeight(cancel) : drawnHeight(mic)
        XCTAssertEqual(try drawnHeight(insert), expected, accuracy: 0.5, "\(phase)")
        if phase == .ready { XCTAssertEqual(try drawnHeight(capsule), expected, accuracy: 0.5) }
      }
    }
  }
  func testClosedErrorStaysClosedAcrossKeyboardOpeningsUntilAnotherError() async throws {
    try await MainActor.run {
      let (original, store, window) = try self.makeDictationFixture()
      var keyboard = original
      defer {
        keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
        window.isHidden = true; try? FileManager.default.removeItem(at: store.root)
      }
      @MainActor func button(_ identifier: String) throws -> UIButton {
        try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }.first { $0.accessibilityIdentifier == identifier })
      }
      @MainActor func panelHidden() throws -> Bool {
        let views = self.descendants(keyboard.view)
        let panel = try XCTUnwrap(views.first { $0.accessibilityIdentifier == "clarify.keyboard.recording-panel" })
        XCTAssertEqual(try XCTUnwrap(views.compactMap { $0 as? KeyGridView }.first).isHidden, !panel.isHidden)
        return panel.isHidden
      }
      @MainActor func reopen() throws {
        keyboard = try self.replaceKeyboard(keyboard, store: store, window: window)
        keyboard.refreshFromStore(); keyboard.view.layoutIfNeeded()
      }
      for (index, control) in ["clarify.keyboard.cancel", "clarify.keyboard.insert"].enumerated() {
        // The same message in another operation is a new error.
        var state = store.snapshot(); state.phase = .error; state.operationID = UUID().uuidString
        state.message = "Failed"; state.text = "Kept \(index)"; state.heartbeat = Date().timeIntervalSince1970
        try store.write(state, to: "state.json"); keyboard.refreshFromStore()
        XCTAssertFalse(try panelHidden(), control)
        try reopen(); XCTAssertFalse(try panelHidden(), "An open error must remain available")
        if control == "clarify.keyboard.insert" { self.attemptExplicitInsertion(keyboard) }
        else { try button(control).sendActions(for: .touchUpInside) }
        XCTAssertTrue(try panelHidden(), control)
        for _ in 0..<2 {
          try reopen(); XCTAssertTrue(try panelHidden(), control)
          XCTAssertEqual(try button("clarify.keyboard.insert").isHidden, control == "clarify.keyboard.insert",
            "Close keeps the text available in the toolbar")
        }
      }
    }
  }
  func testErrorPanelShowsTheTextThatInsertWillAdd() async throws {
    try await MainActor.run {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer { window.isHidden = true; try? FileManager.default.removeItem(at: store.root) }
      let labels = self.descendants(keyboard.view).compactMap { $0 as? UILabel }
      let caption = try XCTUnwrap(labels.first { $0.accessibilityIdentifier == "clarify.keyboard.recording-status" })
      let preview = try XCTUnwrap(labels.first { $0.accessibilityIdentifier == "clarify.keyboard.insert-preview" })
      let insert = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }
        .first { $0.accessibilityIdentifier == "clarify.keyboard.insert" })
      func show(_ phase: DictationPhase, _ text: String?) throws {
        var state = store.snapshot(); state.phase = phase; state.operationID = UUID().uuidString; state.text = text
        state.message = phase == .error ? L(OutputPreferences.unappliedMessage) : nil
        state.heartbeat = Date().timeIntervalSince1970
        try store.write(state, to: "state.json"); keyboard.refreshFromStore(); keyboard.view.layoutIfNeeded()
      }
      let long = "First line\n\nsecond line " + String(repeating: "with more words ", count: 60)
      for width in [CGFloat(320), 430] {
        keyboard.view.frame.size.width = width
        for text in ["Short", long] {
          try show(.error, text)
          XCTAssertFalse(insert.isHidden); XCTAssertFalse(preview.isHidden)
          XCTAssertTrue(preview.text?.hasPrefix(text == long ? "“First line second line with" : "“Short”") == true)
          let space = keyboard.view!
          let shown = preview.convert(preview.bounds, to: space)
          XCTAssertGreaterThanOrEqual(shown.height, preview.font.lineHeight)
          XCTAssertGreaterThanOrEqual(shown.minY, caption.convert(caption.bounds, to: space).maxY)
          XCTAssertLessThanOrEqual(shown.maxY, insert.convert(insert.bounds, to: space).minY)
        }
      }
      try show(.error, nil)
      XCTAssertTrue(insert.isHidden); XCTAssertTrue(preview.isHidden)
      try show(.error, "Kept text"); try show(.ready, "Next result")
      XCTAssertFalse(insert.isHidden); XCTAssertTrue(preview.isHidden, "The toolbar has no preview")
    }
  }
  func testCancelAfterCompletionBeforePollSuppressesAutomaticAndExplicitInsertion() async throws {
    try await MainActor.run {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer {
        keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
        window.isHidden = true; try? FileManager.default.removeItem(at: store.root)
      }
      keyboard.field.before = "Keep this"; keyboard.field.after = " and this"
      try store.acknowledge("previous")
      let id = try self.beginProcessing(in: keyboard, store: store)
      let cancel = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }
        .first { $0.accessibilityIdentifier == "clarify.keyboard.cancel" })
      let insert = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }
        .first { $0.accessibilityIdentifier == "clarify.keyboard.insert" })
      var state = store.snapshot(); state.phase = .ready; state.text = "Cancelled result"
      state.heartbeat = Date().timeIntervalSince1970
      // Do not poll here: the app completes while the keyboard still shows Cancel.
      try store.write(state, to: "state.json")
      XCTAssertTrue(cancel.isEnabled); cancel.sendActions(for: .touchUpInside)
      XCTAssertEqual(store.commands().last?.1.action, "cancel")
      XCTAssertEqual(store.commands().last?.1.operationID, id)
      XCTAssertEqual(keyboard.field.before, "Keep this")
      XCTAssertEqual(store.receipt(), "previous", "Cancel must not claim an insertion receipt")
      // AudioSession.cancel leaves an already completed result in ready and
      // acknowledges the command by publishing a fresh heartbeat.
      for _ in 0..<3 {
        state.heartbeat = Date().timeIntervalSince1970
        try store.write(state, to: "state.json"); keyboard.refreshFromStore()
        XCTAssertTrue(insert.isHidden)
        insert.sendActions(for: .touchUpInside); self.attemptExplicitInsertion(keyboard)
        XCTAssertEqual(keyboard.field.before, "Keep this")
        XCTAssertEqual(keyboard.field.after, " and this")
        XCTAssertEqual(store.receipt(), "previous")
      }
      state.phase = .error; state.text = "Cancelled rewrite fallback"
      try store.write(state, to: "state.json"); keyboard.refreshFromStore(); self.attemptExplicitInsertion(keyboard)
      XCTAssertTrue(insert.isHidden); XCTAssertEqual(keyboard.field.before, "Keep this")
      XCTAssertEqual(store.receipt(), "previous")
    }
  }
  func testCancelledReadyResultCannotBeInsertedByReplacementKeyboard() async throws {
    try await MainActor.run {
      for delivery in ["cached heartbeat expired", "pending", "acknowledged", "command expired", "session expired"] {
        let (original, store, window) = try self.makeDictationFixture()
        var keyboard = original
        defer {
          keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
          window.isHidden = true; try? FileManager.default.removeItem(at: store.root)
        }
        keyboard.field.before = "Keep this"; keyboard.field.after = " and this"
        try store.acknowledge("previous")
        let id = try self.beginProcessing(in: keyboard, store: store)
        let cancel = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }
          .first { $0.accessibilityIdentifier == "clarify.keyboard.cancel" })
        if delivery == "cached heartbeat expired" {
          var expired = store.snapshot(); expired.heartbeat = Date().timeIntervalSince1970 - 4
          try store.write(expired, to: "state.json"); keyboard.refreshFromStore()
          XCTAssertFalse(store.snapshot().isLive, delivery)
        }
        var result = store.snapshot(); result.phase = .ready; result.text = "Cancelled result"
        result.heartbeat = Date().timeIntervalSince1970
        // Publish a fresh result without refreshing the controller's cached snapshot.
        XCTAssertTrue(cancel.isEnabled, delivery)
        try store.write(result, to: "state.json"); cancel.sendActions(for: .touchUpInside)
        XCTAssertTrue(store.commands().contains { $0.1.action == "cancel" && $0.1.operationID == id }, delivery)
        XCTAssertTrue(store.isCancelled(id), "Cancel must persist intent before recreating the keyboard: \(delivery)")
        XCTAssertEqual(store.receipt(), "previous", "Cancel must not claim an insertion receipt")
        keyboard = try self.replaceKeyboard(keyboard, store: store, window: window)
        self.attemptExplicitInsertion(keyboard)
        XCTAssertEqual(keyboard.field.before, "Keep this", delivery)
        XCTAssertEqual(store.receipt(), "previous", "Recreation before app acknowledgement cannot restore Insert")
        if delivery == "acknowledged" {
          var acknowledged = result; acknowledged.phase = .idle; acknowledged.operationID = nil; acknowledged.text = nil
          acknowledged.heartbeat = Date().timeIntervalSince1970
          try store.write(acknowledged, to: "state.json"); keyboard.refreshFromStore()
        }
        if delivery == "session expired" {
          var expired = result; expired.heartbeat -= 4
          try store.write(expired, to: "state.json"); keyboard.refreshFromStore()
        }
        if delivery != "pending" {
          // The app consumes acknowledged commands and discards expired ones.
          for (url, _) in store.commands() { try FileManager.default.removeItem(at: url) }
        }
        for phase in [DictationPhase.ready, .error] {
          result.phase = phase; result.heartbeat = Date().timeIntervalSince1970
          try store.write(result, to: "state.json")
          keyboard = try self.replaceKeyboard(keyboard, store: store, window: window)
          let insert = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }
            .first { $0.accessibilityIdentifier == "clarify.keyboard.insert" })
          XCTAssertTrue(insert.isHidden, delivery)
          insert.sendActions(for: .touchUpInside); self.attemptExplicitInsertion(keyboard); keyboard.refreshFromStore()
          XCTAssertEqual(keyboard.field.before, "Keep this", delivery)
          XCTAssertEqual(keyboard.field.after, " and this", delivery)
          XCTAssertEqual(store.receipt(), "previous", delivery)
        }
        try self.publish("New result", to: keyboard, store: store)
        let next = try XCTUnwrap(store.receipt()); XCTAssertNotEqual(next, id)
        keyboard = try self.replaceKeyboard(keyboard, store: store, window: window)
        self.attemptExplicitInsertion(keyboard); keyboard.refreshFromStore()
        XCTAssertEqual(keyboard.field.before, "Keep this New result", "The new operation inserts exactly once")
        result.heartbeat = Date().timeIntervalSince1970
        try store.write(result, to: "state.json"); keyboard.refreshFromStore(); self.attemptExplicitInsertion(keyboard)
        XCTAssertEqual(keyboard.field.before, "Keep this New result", delivery)
        XCTAssertEqual(store.receipt(), next, "A cancelled operation cannot replace the new receipt")
      }
    }
  }
  func testCancelWithExpiredCachedHeartbeatKeepsItsOwnedOperationTarget() async throws {
    try await MainActor.run {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer {
        keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
        window.isHidden = true; try? FileManager.default.removeItem(at: store.root)
      }
      keyboard.field.before = "Keep this"; keyboard.field.after = " and this"
      try store.acknowledge("previous")
      let id = try self.beginProcessing(in: keyboard, store: store)
      let cancel = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }
        .first { $0.accessibilityIdentifier == "clarify.keyboard.cancel" })
      var state = store.snapshot(); state.heartbeat = Date().timeIntervalSince1970 - 4
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      XCTAssertFalse(store.snapshot().isLive)
      let next = UUID().uuidString
      state.operationID = next; state.phase = .ready; state.text = "New result"
      state.heartbeat = Date().timeIntervalSince1970
      try store.write(state, to: "state.json"); cancel.sendActions(for: .touchUpInside)
      XCTAssertEqual(store.commands().filter { $0.1.action == "cancel" }.map { $0.1.operationID }, [id])
      XCTAssertTrue(store.isCancelled(id)); XCTAssertFalse(store.isCancelled(next))
      XCTAssertEqual(store.receipt(), "previous")
      self.attemptExplicitInsertion(keyboard); keyboard.refreshFromStore(); self.attemptExplicitInsertion(keyboard)
      XCTAssertEqual(keyboard.field.before, "Keep this New result")
      XCTAssertEqual(keyboard.field.after, " and this")
      XCTAssertEqual(store.receipt(), next, "Cancelling the owned operation must not cancel the newer result")
    }
  }
  func testLateReadyAfterAcknowledgedCancelAllowsAnotherClipExactlyOnce() async throws {
    try await MainActor.run {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer {
        keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
        window.isHidden = true; try? FileManager.default.removeItem(at: store.root)
      }
      var inserted: [String] = []; keyboard.field.didInsert = { inserted.append($0) }
      defer { keyboard.field.didInsert = nil }
      let id = try self.beginProcessing(in: keyboard, store: store)
      let cancel = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }
        .first { $0.accessibilityIdentifier == "clarify.keyboard.cancel" })
      cancel.sendActions(for: .touchUpInside); cancel.sendActions(for: .touchUpInside)
      XCTAssertEqual(store.commands().filter { $0.1.action == "cancel" }.count, 1)
      var state = store.snapshot(); state.phase = .idle; state.operationID = nil; state.text = nil
      state.heartbeat = Date().timeIntervalSince1970
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      let mic = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? RecordControl }.first)
      XCTAssertTrue(mic.isEnabled)
      state.operationID = id; state.phase = .ready; state.text = "Late cancelled result"
      try store.write(state, to: "state.json"); keyboard.refreshFromStore(); self.attemptExplicitInsertion(keyboard)
      XCTAssertTrue(inserted.isEmpty); XCTAssertNil(store.receipt())
      try self.publish("New result", to: keyboard, store: store)
      let next = try XCTUnwrap(store.receipt()); XCTAssertNotEqual(next, id)
      keyboard.refreshFromStore(); self.attemptExplicitInsertion(keyboard); keyboard.refreshFromStore()
      XCTAssertEqual(inserted, ["New result"]); XCTAssertEqual(keyboard.field.before, "New result")
      // A stale cancelled result must not overwrite the new operation's receipt.
      state.heartbeat = Date().timeIntervalSince1970
      try store.write(state, to: "state.json"); keyboard.refreshFromStore(); self.attemptExplicitInsertion(keyboard)
      XCTAssertEqual(store.receipt(), next); XCTAssertEqual(inserted, ["New result"])
    }
  }
  func testCancelledResultStaysSuppressedWhenTheSessionExpiresAndReturns() async throws {
    try await MainActor.run {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer {
        keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
        window.isHidden = true; try? FileManager.default.removeItem(at: store.root)
      }
      _ = try self.beginProcessing(in: keyboard, store: store)
      let cancel = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }
        .first { $0.accessibilityIdentifier == "clarify.keyboard.cancel" })
      cancel.sendActions(for: .touchUpInside)
      var state = store.snapshot(); state.heartbeat = Date().timeIntervalSince1970 - 4
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      state.phase = .ready; state.text = "Late result after expiry"; state.heartbeat = Date().timeIntervalSince1970
      try store.write(state, to: "state.json"); keyboard.refreshFromStore(); self.attemptExplicitInsertion(keyboard)
      XCTAssertEqual(keyboard.field.before, ""); XCTAssertNil(store.receipt())
      let mic = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? RecordControl }.first)
      XCTAssertTrue(mic.isEnabled, "Expired command state must not block another operation")
    }
  }
  func testKeyPressRequestsFeedbackOncePerPress() async {
    await MainActor.run {
      let grid = KeyGridView(frame: CGRect(x: 0, y: 0, width: 393, height: KeyboardKeySizing.standard.gridHeight))
      grid.layoutIfNeeded()
      let point = CGPoint(x: 20, y: 20)
      var pulses = 0, clicks = 0
      let feedback = HapticFeedback(inputClick: { clicks += 1 })
      grid.onKeyPress = { pulses += 1; feedback.pressKey() }
      grid.beginPress(1, at: point)
      grid.beginPress(1, at: point)
      XCTAssertEqual(pulses, 1)
      XCTAssertEqual(clicks, 1)
      grid.endPress(1, at: point)
      XCTAssertEqual(pulses, 1)
      XCTAssertEqual(clicks, 1)
      grid.beginPress(2, at: point)
      XCTAssertEqual(pulses, 2)
      XCTAssertEqual(clicks, 2)
    }
  }
  @MainActor
  func testATapNearABorderTypesTheLikelierLetter() throws {
    let typing = GridTyping(), grid = typing.grid
    grid.onDelete = { typing.text += "<" }
    func typed(_ point: CGPoint, _ odds: [Character: Float]) -> String {
      typing.text = ""; typing.clock += 1; grid.onNextLetters = { odds }
      defer { grid.model.shift = .off; grid.model.page = .letters; grid.rebuild() }
      grid.beginPress("tap", at: point); grid.endPress("tap", at: point)
      return typing.text
    }
    let e = try typing.center("e"), r = try typing.center("r"), f = try typing.center("f"), b = try typing.center("b")
    let a = try typing.center("a"), l = try typing.center("l"), space = try typing.center(L("espaço"))
    let besideE = CGPoint(x: (e.x + r.x) / 2 + 4, y: e.y), belowR = CGPoint(x: r.x, y: (r.y + f.y) / 2 + 6)
    let belowB = CGPoint(x: b.x, y: (b.y + space.y) / 2 + 4)
    XCTAssertEqual([typed(besideE, [:]), typed(belowB, [:])], ["r", " "], "The nearest key wins without a likely word")
    XCTAssertTrue(["d", "f"].contains(typed(belowR, [:])))
    XCTAssertEqual(typed(besideE, ["e": 0, "r": -3]), "e")
    XCTAssertEqual(typed(besideE, ["e": -3, "r": 0]), "r")
    XCTAssertEqual(typed(belowR, ["r": 0, "d": -3, "f": -3]), "r")
    XCTAssertEqual(typed(belowB, ["b": 0, " ": -3]), "b")
    // Delete gives way to a likely letter, but not while the user erases.
    let delete = try typing.center(L("Apagar")), belowL = CGPoint(x: l.x, y: (l.y + delete.y) / 2 + 7)
    XCTAssertEqual(typed(belowL, ["l": -3]), "<")
    XCTAssertEqual(typed(a, ["a": 0]) + typed(belowL, ["l": 0]), "al")
    XCTAssertEqual(typed(delete, ["l": 0]) + typed(belowL, ["l": 0]), "<<")
    // A return can send half a message, so a low M inside a word stays M. A low Z does not open 123.
    let m = try typing.center("m"), z = try typing.center("z"), row = KeyboardKeySizing.standard.gridHeight / 4
    let belowM = CGPoint(x: m.x, y: m.y + row * 0.6), belowZ = CGPoint(x: z.x, y: z.y + row * 0.55)
    XCTAssertEqual(typed(belowM, ["m": 0, " ": -3]), "m")
    XCTAssertEqual(typed(CGPoint(x: m.x, y: m.y + row), ["m": 0, " ": -3]), "\n")
    XCTAssertEqual(typed(belowM, ["m": -3, " ": 0]), "\n", "The word is complete")
    XCTAssertEqual(typed(belowZ, ["z": 0]), "z")
    XCTAssertEqual(typed(CGPoint(x: z.x, y: z.y + row), ["z": 0]), "")
    // The cap of Shift is always Shift.
    let shift = try typing.key(L("Maiúsculas")), cap = shift.convert(shift.bounds, to: grid)
    XCTAssertEqual(typed(CGPoint(x: a.x, y: cap.minY - 2), ["a": 0]), "a")
    XCTAssertEqual(typed(CGPoint(x: a.x, y: cap.minY + 4), ["a": 0]), "")
    // A clear tap always types its own letter, also in a word that no list has.
    let letters = "qwertyuiopasdfghjklzxcvbnm"
    for letter in letters {
      let odds = Dictionary(uniqueKeysWithValues: letters.map { ($0, Float($0 == letter ? -3 : 0)) }), center = try typing.center(String(letter))
      for x in [CGFloat(-5), 0, 5] {
        for y in [CGFloat(-10), 0, 10] {
          XCTAssertEqual(typed(CGPoint(x: center.x + x, y: center.y + y), odds), String(letter))
        }
      }
      if "qa".contains(letter) { XCTAssertEqual(typed(CGPoint(x: 1, y: center.y), odds), String(letter)) }
      if "pl".contains(letter) { XCTAssertEqual(typed(CGPoint(x: grid.bounds.maxX - 1, y: center.y), odds), String(letter)) }
    }
  }
  @MainActor
  func testTheTopRowReachesHigherRightAfterATouch() throws {
    let typing = GridTyping(), grid = typing.grid, top = KeyboardKeySizing.standard.toolbarHeight
    let input = KeyboardInputView(frame: CGRect(x: 0, y: 0, width: 393, height: 400), inputViewStyle: .keyboard)
    let slots = UIView(frame: CGRect(x: 100, y: 0, width: 200, height: top - 3)), menu = UIButton(frame: CGRect(x: 0, y: 0, width: 60, height: top - 3))
    grid.frame.origin.y = top; input.keys = grid; input.suggestions = slots
    for view in [slots, menu, grid] { input.addSubview(view) }
    func hit(_ x: CGFloat, _ height: CGFloat) -> UIView? { input.hitTest(CGPoint(x: x, y: top - height), with: nil) }
    XCTAssertTrue(hit(200, 2) === grid); XCTAssertTrue(hit(200, 6) === slots); XCTAssertTrue(hit(30, 6) === menu)
    try typing.tap("h"); typing.clock += 0.15
    XCTAssertTrue(hit(200, 28) === grid); XCTAssertTrue(hit(30, 28) === grid); XCTAssertTrue(hit(200, 32) === slots)
    typing.clock += 0.15
    XCTAssertTrue(hit(200, 11) === grid); XCTAssertTrue(hit(200, 15) === slots)
    typing.clock += 0.1
    XCTAssertTrue(hit(200, 6) === slots); XCTAssertTrue(hit(30, 6) === menu)
    // Such a tap also lifts higher, but a finger that leaves the keys types nothing.
    let o = try typing.center("o").x
    for (landing, lift) in [(CGFloat(-28), CGFloat(-40)), (-28, -48), (10, -34)] {
      grid.beginPress("high", at: CGPoint(x: o, y: landing)); grid.endPress("high", at: CGPoint(x: o, y: lift))
    }
    XCTAssertEqual(typing.text, "ho")
  }
  @MainActor
  func testTheWordRepairsATapNearABorder() throws {
    let typing = GridTyping(), grid = typing.grid, field = Field()
    let assistant = TypingAssistant(spelling: FixedSpelling(guesses: [:]))
    assistant.useLexicons([FrequencyLexicon(language: "en", text: "go 3000000\nho 3000")])
    grid.onInsert = { [weak grid] in assistant.insert($0, doubts: grid?.doubts ?? [:], into: field) }
    grid.onDelete = { assistant.delete(in: field) }
    let g = try typing.center("g"), h = try typing.center("h"), border = CGPoint(x: (g.x + h.x) / 2 + 1, y: h.y)
    func tap(_ point: CGPoint) { grid.beginPress("tap", at: point); grid.endPress("tap", at: point); typing.clock += 1 }
    tap(border)
    XCTAssertEqual(field.before, "h"); XCTAssertEqual(Array(grid.doubts.keys), ["g"])
    try typing.tap("p"); try typing.tap(L("Apagar")); try typing.tap("o"); try typing.tap(L("espaço"))
    XCTAssertEqual(field.before, "go ", "A deleted letter takes only its own tap with it")
    XCTAssertTrue(grid.doubts.isEmpty)
    field.before = ""
    tap(border); try typing.tap("o"); assistant.insert(".", into: field)
    XCTAssertEqual(field.before, "go.", "A mark repairs the word before it too")
    field.before = ""
    tap(h); try typing.tap("o"); try typing.tap(L("espaço"))
    XCTAssertEqual(field.before, "ho ")
    // A slide shows its key before the finger lifts.
    grid.beginPress("slide", at: g); grid.movePress("slide", to: border); grid.endPress("slide", at: CGPoint(x: h.x - 8, y: h.y))
    XCTAssertEqual(field.before, "ho h"); XCTAssertTrue(grid.doubts.isEmpty)
  }
  @MainActor
  func testSpaceAndTheLetterAboveItCanStandForEachOther() throws {
    let typing = GridTyping(), grid = typing.grid, field = Field()
    let assistant = TypingAssistant(spelling: FixedSpelling(guesses: ["horavde": []]))
    assistant.useLexicons([FrequencyLexicon(language: "pt_BR", text: "de 10000000\nme 3800000\nhora 900000\nmensagem 50000\nsagem 3000")])
    var saved: [String: Int] = [:]
    assistant.configureLearning { saved = $0 }
    grid.onInsert = { [weak grid] in assistant.insert($0, doubts: grid?.doubts ?? [:], into: field) }
    grid.onDelete = { assistant.delete(in: field) }
    let space = try typing.center(L("espaço"))
    func tap(_ letter: String, towardSpace part: CGFloat) throws {
      var point = try typing.center(letter)
      point.y += (space.y - point.y) * part
      grid.beginPress("low", at: point); grid.endPress("low", at: point)
      typing.clock += 1
    }
    func type(_ letters: String) throws { for letter in letters { try typing.tap(String(letter)); typing.clock += 1 } }
    try type("me"); try tap("n", towardSpace: 0.55); try type("sagem")
    XCTAssertEqual(field.before, "me sagem"); XCTAssertEqual(grid.doubts, [:])
    let option = try XCTUnwrap(assistant.suggestions(field).first { $0.automatic })
    XCTAssertEqual(option.value, "mensagem")
    try typing.tap(L("espaço"))
    XCTAssertEqual(field.before, "mensagem ")
    XCTAssertNil(saved["sagem"], "The end of a word is no new word")
    let undo = try XCTUnwrap(assistant.suggestions(field).first { $0.undo })
    XCTAssertEqual(undo.value, "me sagem")
    assistant.choose(undo, in: field); XCTAssertEqual(field.before, "me sagem ")
    // The row replaces both words too.
    field.before = ""; assistant.reset()
    try type("me"); try tap("n", towardSpace: 0.55); try type("sagem")
    assistant.choose(try XCTUnwrap(assistant.suggestions(field).first { $0.automatic }), in: field)
    XCTAssertEqual(field.before, "mensagem ")
    // A clear space stays, and a letter near Space can be one.
    field.before = ""; assistant.reset()
    try type("me"); try typing.tap(L("espaço")); try type("sagem"); try typing.tap(L("espaço"))
    XCTAssertEqual(field.before, "me sagem ")
    field.before = ""
    try type("hora"); try tap("v", towardSpace: 0.4); try type("de"); try typing.tap(L("espaço"))
    XCTAssertEqual(field.before, "hora de ")
  }
  @MainActor
  func testAStraySpaceInsideAWordGoesAway() {
    let assistant = TypingAssistant(spelling: FixedSpelling(guesses: ["ape": [], "nas": []])), field = Field()
    // The word after "e" shows that it is "é", and this same space cuts "apenas".
    assistant.useLexicons([FrequencyLexicon(language: "pt_BR", text: "a 14000000\né 8000000\nvida 900000\napenas 500000\numa 5000000",
                                            accents: "e\t=é\t50")])
    field.before = "vida\n"
    for character in "e ape " { assistant.insert(String(character), into: field) }
    XCTAssertEqual(field.before, "vida\né ape ")
    for character in "nas" { assistant.insert(String(character), into: field) }
    XCTAssertEqual(assistant.suggestions(field).first { $0.automatic }?.value, "apenas")
    for character in " uma" { assistant.insert(String(character), into: field) }
    XCTAssertEqual(field.before, "vida\né apenas uma")
  }
  func testKeyGapsRouteToNearestKeyAndAcceptTheTouch() async {
    await MainActor.run {
      let window = UIWindow(frame: CGRect(x: 0, y: 0, width: 393, height: 852))
      let host = UIViewController(); window.rootViewController = host; window.makeKeyAndVisible()
      let grid = KeyGridView(); host.view.addSubview(grid)
      grid.frame = CGRect(x: 0, y: 200, width: 393, height: 218)
      grid.layoutIfNeeded()
      func descendants(_ view: UIView) -> [UIView] { view.subviews.flatMap { [$0] + descendants($0) } }
      let buttons = descendants(grid).compactMap { $0 as? UIButton }
      let q = buttons.first { $0.title(for: .normal) == "Q" }!
      let w = buttons.first { $0.title(for: .normal) == "W" }!
      let qFrame = q.convert(q.bounds, to: grid), wFrame = w.convert(w.bounds, to: grid)
      let gap = wFrame.minX - qFrame.maxX
      XCTAssertGreaterThan(gap, 0)
      var inserted: [String] = [], presses = 0
      grid.onInsert = { inserted.append($0) }; grid.onKeyPress = { presses += 1 }
      for (fraction, expected) in [(CGFloat(0.25), "q"), (0.75, "w")] {
        let point = CGPoint(x: qFrame.maxX + gap * fraction, y: qFrame.midY)
        inserted = []
        grid.beginPress("gap", at: point); grid.endPress("gap", at: point)
        XCTAssertEqual(inserted.map { $0.lowercased() }, [expected], "Gap must select its nearest key")
      }
      for page in [KeyboardState.Page.letters, .numbers, .symbols] {
        grid.model.page = page; grid.rebuild()
        for width in [CGFloat(320), 393, 852] {
          grid.frame.size.width = width; grid.layoutIfNeeded()
          let currentButtons = descendants(grid).compactMap { $0 as? UIButton }
          if page == .letters {
            let q = currentButtons.first { $0.title(for: .normal)?.lowercased() == "q" }!
            let a = currentButtons.first { $0.title(for: .normal)?.lowercased() == "a" }!
            let l = currentButtons.first { $0.title(for: .normal)?.lowercased() == "l" }!
            let z = currentButtons.first { $0.title(for: .normal)?.lowercased() == "z" }!
            XCTAssertEqual(a.bounds.width, q.bounds.width, accuracy: 0.5)
            XCTAssertEqual(z.bounds.width, q.bounds.width, accuracy: 0.5)
            let qRect = q.convert(q.bounds, to: grid), aRect = a.convert(a.bounds, to: grid)
            XCTAssertEqual(aRect.midX, qRect.midX + (q.bounds.width + 6) / 2, accuracy: 0.5)
            // Each row owns its side margins, including points near its top and
            // bottom. A global rectangle search can select the row above here.
            for (x, expected) in [(CGFloat(1), a), (width - 1, l)] {
              for y in [aRect.minY + 1, aRect.midY, aRect.maxY - 1] {
                let point = CGPoint(x: x, y: y)
                inserted = []
                grid.beginPress("row-margin", at: point); grid.endPress("row-margin", at: point)
                XCTAssertEqual(inserted.map { $0.lowercased() }, [expected.title(for: .normal)!.lowercased()],
                               "Row margin selected another row at \(point), width \(width)")
              }
            }
          }
          for y in stride(from: CGFloat(1), to: grid.bounds.height, by: 12) {
            for x in stride(from: CGFloat(1), to: width, by: 12) {
              let point = CGPoint(x: x, y: y)
              XCTAssertTrue(grid.hitTest(point, with: nil) === grid, "The grid must own the touch at \(point)")
              // Exercise the touch owner too, because a hit test alone does
              // not prove that a touch in a gap types anything.
              inserted = []; presses = 0
              grid.beginPress("gap-sweep", at: point)
              let pressed = currentButtons.first { $0.isHighlighted }
              grid.endPress("gap-sweep", at: point)
              XCTAssertEqual(presses, 1, "Dead area at \(point), page \(page), width \(width)")
              if let text = (pressed as? KeyButton)?.text, text.count == 1 {
                XCTAssertEqual(inserted.map { $0.lowercased() }, [text.lowercased()])
              }
              grid.model.page = page; grid.rebuild()
            }
          }
        }
      }
      XCTAssertNil(grid.hitTest(CGPoint(x: -1, y: 100), with: nil))
      XCTAssertNil(grid.hitTest(CGPoint(x: 100, y: -1), with: nil))
      grid.isUserInteractionEnabled = false
      XCTAssertNil(grid.hitTest(CGPoint(x: 100, y: 100), with: nil))
      window.isHidden = true
    }
  }
  func testKeyboardDoesNotCoverSystemMaterialWithAnOpaqueBackground() async {
    await MainActor.run {
      let keyboard = KeyboardViewController()
      keyboard.loadViewIfNeeded()
      XCTAssertTrue(keyboard.view is UIInputView)
      XCTAssertFalse(keyboard.view.isOpaque)
      for appearance in [UIUserInterfaceStyle.light, .dark] {
        let traits = UITraitCollection(userInterfaceStyle: appearance)
        let color = keyboard.view.backgroundColor?.resolvedColor(with: traits)
        // iOS drops the touches on a fully transparent pixel of an extension.
        XCTAssertGreaterThan(color?.cgColor.alpha ?? 0, 0.005, "The gaps between the keys must accept touches")
        XCTAssertLessThan(color?.cgColor.alpha ?? 1, 0.05)
      }
    }
  }
  func testSpacingAfterCorrectionAndManualChoice() async throws {
    try await MainActor.run {
      let field = Field(), assistant = TypingAssistant(spelling: FixedSpelling(guesses: ["resolvrr": ["resolver"]]))
      field.before = "Vou resolvrr"
      assistant.insert(" ", into: field)
      assistant.delete(in: field)
      XCTAssertEqual(field.before, "Vou resolver")
      assistant.insert(".", into: field)
      XCTAssertEqual(field.before, "Vou resolver.")
      @MainActor func choose() throws {
        assistant.reset(); field.before = "Vou resolvrr"
        assistant.choose(try XCTUnwrap(assistant.suggestions(field).last), in: field)
        XCTAssertEqual(field.before, "Vou resolver ")
      }
      for mark in [".", ",", "?", "!", ":", ";", ")", "-", "/"] {
        try choose()
        assistant.insert(mark, into: field)
        XCTAssertEqual(field.before, "Vou resolver" + mark)
        assistant.choose(try XCTUnwrap(assistant.suggestions(field).first), in: field)
        XCTAssertEqual(field.before, "Vou resolvrr" + mark)
        // A space that the user typed stays, like on the system keyboard.
        assistant.reset(); field.before = "Vou resolvrr"
        assistant.insert(" ", into: field); assistant.insert(mark, into: field)
        XCTAssertEqual(field.before, "Vou resolver " + mark)
      }
      for text in ["(", "'", "1", "a"] {
        try choose(); assistant.insert(text, into: field)
        XCTAssertEqual(field.before, "Vou resolver " + text)
      }
      try choose(); assistant.insert(" ", into: field)
      XCTAssertEqual(field.before, "Vou resolver ", "A typed Space takes the place of the automatic one")
      field.before = "texto "
      assistant.insert("!", into: field)
      XCTAssertEqual(field.before, "texto !")
    }
  }
  // A one-line field takes a line break as Return only when it comes alone. A web form takes a Return that
  // comes too early before the corrected word, and sends an incomplete text.
  @MainActor
  func testReturnWaitsUntilTheCorrectedWordIsInTheField() async throws {
    let field = Field(), assistant = TypingAssistant(spelling: FixedSpelling(guesses: ["resolvrr": ["resolver"], "casaa": ["casa"]]))
    for (typed, corrected) in [("Vou resolvrr", "Vou resolver"), ("Uma casaa", "Uma casa")] {
      let sent = expectation(description: "Return follows the corrected word")
      assistant.reset(); field.before = typed
      assistant.insert("\n", into: field) { sent.fulfill() }
      XCTAssertEqual(field.before, corrected)
      await fulfillment(of: [sent], timeout: 5)
      XCTAssertEqual(field.before, corrected + "\n")
      assistant.choose(try XCTUnwrap(assistant.suggestions(field).first(where: \.undo)), in: field)
      XCTAssertEqual(field.before, typed + "\n", "An undo puts the line break back at once")
    }
    // The next key never overtakes Return, and Return never goes to another field.
    assistant.reset(); field.before = "Vou resolvrr"
    assistant.insert("\n", into: field); assistant.insert("a", into: field)
    XCTAssertEqual(field.before, "Vou resolver\na")
    let dropped = expectation(description: "Another field gets no Return")
    assistant.reset(); field.before = "Vou resolvrr"
    assistant.insert("\n", into: field) { dropped.fulfill() }
    field.documentIdentifier = UUID()
    await fulfillment(of: [dropped], timeout: 5)
    XCTAssertEqual(field.before, "Vou resolver")
    // A word that stays needs no wait.
    assistant.reset(); field.before = "Vou sair"
    assistant.insert("\n", into: field)
    XCTAssertEqual(field.before, "Vou sair\n")
  }
  func testTheNextWordAddsOrRemovesAnAccent() async throws {
    try await MainActor.run {
      let field = Field(), assistant = TypingAssistant(spelling: FixedSpelling(guesses: [:]))
      assistant.useLexicons([FrequencyLexicon(language: "pt_BR", text: "é 9000000\ne 7600000\nestá 4000000\nainda 900000\ncasa 500000\nesta 470000\nsemana 90000\nbonita 40000",
        accents: "e\t=é\t-50\ne\t>bonita\t200\nesta\t=está\t110\nesta\t>semana\t-200\n")])
      @MainActor func type(_ text: String, after before: String = "") -> String {
        if before.isEmpty { assistant.reset() }
        field.before = before
        for key in text { assistant.insert(String(key), into: field) }
        return field.before
      }
      XCTAssertEqual(type("a casa e bonita "), "a casa é bonita ")
      assistant.choose(try XCTUnwrap(assistant.suggestions(field).first(where: \.undo)), in: field)
      XCTAssertEqual(field.before, "a casa e bonita ")
      XCTAssertEqual(type("ainda esta "), "ainda está ")
      XCTAssertEqual(type("semana ", after: field.before), "ainda esta semana ")
      XCTAssertEqual(type("ainda está semana "), "ainda está semana ", "The user typed this accent")
      field.before = "ainda esta"
      assistant.choose(try XCTUnwrap(assistant.suggestions(field).first { $0.value == "está" }), in: field)
      XCTAssertEqual(type("semana ", after: field.before), "ainda está semana ", "The user chose this accent")
    }
  }

  func testSpaceAfterAPauseRestartsPredictionsUntilIdle() {
    var bar = TypingBarMode()
    bar.key(" ", at: 4)
    bar.refresh(at: 4, options: false, undo: false, emptyField: false, selection: false)
    XCTAssertTrue(bar.active)
    bar.refresh(at: 4 + TypingBarMode.idle, options: false, undo: false, emptyField: false, selection: false)
    XCTAssertFalse(bar.active)
  }

  func testChatSuggestionsFromFirstLetterThroughNextWord() async throws {
    try await MainActor.run {
      let assistant = TypingAssistant(spelling: FixedSpelling(guesses: [:]))
      assistant.useLexicons([FrequencyLexicon(language: "pt_BR",
        text: "que 98000\nnão 89000\nde 75000\ncomo 70000\ncom 60000\ncasa 50000\ncasas 40000\ncasal 30000\nvou 20000\nsair 10000",
        predictions: "eu\tvou sair de\nvou\tsair de casa\n")])
      let field = ChatField()
      for type in [nil, UITextContentType(rawValue: "")] {
        field.textContentType = type
        for fragment in ["c", "ca", "cas", "casa", "casa "] {
          field.before = "Amanhã eu vou sair de " + fragment
          let row = assistant.suggestions(field)
          XCTAssertEqual(Set(row.map(\.value)).count, 3, fragment)
          if fragment == "c" { XCTAssertEqual(row.map(\.value), ["como", "c", "com"]) }
          if fragment == "casa" { XCTAssertEqual(row.dropFirst().first?.title, "casa") }
        }
        field.before = "Amanhã eu "
        XCTAssertEqual(assistant.suggestions(field).map(\.value), ["vou", "sair", "de"])
      }
      field.before = "Vou c"
      let item = try XCTUnwrap(assistant.suggestions(field).first { $0.value == "como" })
      assistant.choose(item, in: field)
      XCTAssertEqual(field.before, "Vou como ")
      field.before = "C"
      XCTAssertEqual(assistant.suggestions(field).map(\.value), ["Como", "C", "Com"])
      assistant.insert(" ", into: field)
      XCTAssertEqual(field.before, "C ")
      for type in [UITextContentType.password, .oneTimeCode, .emailAddress] {
        field.textContentType = type
        field.before = "Amanhã eu "
        XCTAssertTrue(assistant.suggestions(field).isEmpty)
        field.before = "c"
        XCTAssertTrue(assistant.suggestions(field).isEmpty)
      }
    }
  }

  func testNextWordTapsRespectUndoCursorAndPunctuation() async throws {
    try await MainActor.run {
      let assistant = TypingAssistant(spelling: FixedSpelling(guesses: [:]))
      assistant.useLexicons([FrequencyLexicon(language: "pt_BR",
        text: "você 9000000\nestá 90000\nvai 12000\nsabe 9000\nnão 15000",
        predictions: "você\tnão vai sabe\ncomo você\testá vai\n")])
      let field = Field()
      field.before = "Como voce"
      assistant.insert(" ", into: field)
      let items = assistant.suggestions(field)
      XCTAssertEqual(items.map(\.value), ["voce", "está", "vai"])
      XCTAssertTrue(try XCTUnwrap(items.first).undo)
      let next = try XCTUnwrap(items.first { $0.prediction })
      field.before = "Outra "
      assistant.choose(next, in: field)
      XCTAssertEqual(field.before, "Outra ")
      field.before = "Como você "
      assistant.choose(next, in: field)
      XCTAssertEqual(field.before, "Como você está ")
      assistant.insert("?", into: field)
      XCTAssertEqual(field.before, "Como você está?")
      for prefix in ["Como você. ", "Como você\n", "www.você ", "teste@você "] {
        field.before = prefix
        XCTAssertTrue(assistant.suggestions(field).isEmpty)
      }
    }
  }

  func testLearningRequiresRepeatedTypedWordsInAnEligibleField() async {
    await MainActor.run {
      let field = Field(), assistant = TypingAssistant(spelling: FixedSpelling(guesses: [:]))
      assistant.useLexicons([FrequencyLexicon(language: "pt_BR",
        text: "bom 70000\ndia 60000\ntrabalho 50000\ntrato 90000\ntraje 80000",
        predictions: "bom\tdia")])
      var saved: [String: Int] = [:]
      @MainActor func typePhrase() {
        field.before = ""
        for letter in "bom trabalho " { assistant.insert(String(letter), into: field) }
      }
      typePhrase()
      assistant.configureLearning { saved = $0 }
      field.before = "bom trabalho"
      assistant.insert(" ", into: field)
      XCTAssertTrue(saved.isEmpty)
      field.isSecureTextEntry = true
      typePhrase()
      field.isSecureTextEntry = false
      field.keyboardType = .emailAddress
      typePhrase()
      field.keyboardType = .default
      XCTAssertTrue(saved.isEmpty)
      typePhrase()
      field.before = "bom "
      XCTAssertEqual(assistant.suggestions(field).first?.value, "dia")
      typePhrase()
      XCTAssertEqual(saved["bom trabalho"], 2)
      field.before = "bom "
      XCTAssertEqual(assistant.suggestions(field).first?.value, "trabalho")
      field.before = "tra"
      XCTAssertTrue(assistant.suggestions(field).contains { $0.value == "trabalho" })
      assistant.configureLearning()
      field.before = "bom "
      XCTAssertEqual(assistant.suggestions(field).first?.value, "dia")
    }
  }

  func testEnglishDoubleKeyCorrectionAndUndoOnSpace() async throws {
    try await MainActor.run {
      let spelling = FixedSpelling(guesses: ["wamma": [], "wama": []])
      let list = FrequencyLexicon(language: "en", text: "i 27000000\nwanna 243109\namma 339\nama 30000\ndo 4419883")
      for typed in ["wamma", "wama"] {
        let field = Field(), assistant = TypingAssistant(spelling: spelling)
        assistant.useLexicons([list])
        for key in "I " + typed { assistant.insert(String(key), into: field) }
        XCTAssertEqual(field.before, "I " + typed)
        XCTAssertTrue(assistant.suggestions(field).contains { $0.value == "wanna" })
        assistant.insert(" ", into: field)
        XCTAssertEqual(field.before, "I wanna ")
        let undo = try XCTUnwrap(assistant.suggestions(field).first { $0.undo })
        assistant.choose(undo, in: field)
        XCTAssertEqual(field.before, "I " + typed + " ")
        assistant.delete(in: field)
        assistant.insert(" ", into: field)
        XCTAssertEqual(field.before, "I " + typed + " ")
        assistant.reset()
        field.before = ""
        for key in "I " + typed + " do" { assistant.insert(String(key), into: field) }
        XCTAssertEqual(field.before, "I wanna do")
      }
    }
  }

  func testTheNextTextStartsInTheLanguageOfTheLastText() async throws {
    try await MainActor.run {
      let assistant = TypingAssistant(spelling: FixedSpelling(guesses: ["quemsabe": []]))
      var languages: [String] = []
      assistant.onLanguageChange = { languages.append($0) }
      assistant.useLexicons([FrequencyLexicon(language: "en", text: "you 28000000\nthe 22000000\nwant 5000000"),
                             FrequencyLexicon(language: "pt_BR", text: "quem 900000\nsabe 500000\nvou 1000000\nchegar 90000")])
      @MainActor func type(_ text: String, secure: Bool = false) -> String {
        let field = Field(); field.isSecureTextEntry = secure
        for key in text { assistant.insert(String(key), into: field) }
        return field.before
      }
      XCTAssertEqual(type("quemsabe "), "quemsabe ")
      _ = type("vou chegar vou ")
      XCTAssertEqual(type("quemsabe "), "quem sabe ")
      _ = type("you want the ", secure: true)
      XCTAssertEqual(languages, ["pt_BR"])
    }
  }

  func testTheSecondWordCanChangeTheFirstOneForItsLanguage() async throws {
    try await MainActor.run {
      let english = FrequencyLexicon(language: "en", text: "i 27000000\nm 4000000\ngoing 1900000\nthink 2000000")
      let portuguese = FrequencyLexicon(language: "pt_BR", text: "o 15000000\ne 12000000\num 6000000\ncarro 200000\nacho 600000")
      for lists in [[english, portuguese], [portuguese, english]] {
        let assistant = TypingAssistant(spelling: FixedSpelling(guesses: ["im": [], "LINUX": []])); assistant.useLexicons(lists)
        for (text, taps, expected) in [
          ("im going ", ["i": "u"], "I'm going "), ("im carro ", ["i": "u"], "um carro "), ("i think ", ["i": "o"], "I think "),
          ("o carro ", ["o": "i"], "o carro "), ("im giing ", ["i": "o"], "I'm going "), ("LINUX e ", [:], "LINUX e ")
        ] as [(String, [Character: Character], String)] {
          let field = Field()
          for key in text { assistant.insert(String(key), doubts: taps[key].map { [$0: 0.6] } ?? [:], into: field) }
          XCTAssertEqual(field.before, expected, "on a phone in " + lists[0].language)
        }
      }
    }
  }

  func testSuggestionPositionsFollowTheTypedWord() async throws {
    try await MainActor.run {
      let assistant = TypingAssistant(spelling: FixedSpelling(guesses: [:]))
      assistant.useLexicons([FrequencyLexicon(language: "pt_BR",
        text: "corri 4246\ncorrida 25301\ncorrigindo 513\nvocê 7800000\nvoce 12\nestá 4000000\nestava 900000\nesta 4700000")])
      let field = Field()
      field.before = "Eu corri"
      let valid = assistant.suggestions(field)
      XCTAssertEqual(valid.map(\.title), ["corrida", "corri", "corrigindo"])
      XCTAssertFalse(valid.contains(where: \.automatic))
      assistant.choose(try XCTUnwrap(valid.first), in: field)
      XCTAssertEqual(field.before, "Eu corrida ")
      field.before = "Eu corri"
      assistant.choose(try XCTUnwrap(valid.dropFirst().first), in: field)
      XCTAssertEqual(field.before, "Eu corri ")
      field.before = "Eu corrig"
      let prefix = assistant.suggestions(field)
      XCTAssertEqual(prefix.first?.title, "“corrig”")
      XCTAssertTrue(prefix.dropFirst().contains { $0.value == "corrigindo" })
      field.before = "Como voce"
      XCTAssertEqual(assistant.suggestions(field).prefix(2).map(\.title), ["“voce”", "você"])
      XCTAssertEqual(assistant.suggestions(field).prefix(2).map(\.automatic), [false, true])
      // No key gives the accent, so that form comes before a longer word.
      field.before = "Eu vi esta"
      XCTAssertEqual(assistant.suggestions(field).map(\.title), ["está", "esta", "estava"])
      for word in ["x", "xkzpto"] {
        field.before = word
        let single = assistant.suggestions(field)
        XCTAssertEqual(single.map(\.title), ["“\(word)”"])
        assistant.choose(try XCTUnwrap(single.first), in: field)
        XCTAssertEqual(field.before, word + " ")
      }
    }
  }

  func testLongCompletionIsAvailableWithoutReplacingThePrefix() async throws {
    try await MainActor.run {
      let field = Field(), assistant = TypingAssistant(spelling: FixedSpelling(guesses: ["reun": []]))
      assistant.useLexicons([FrequencyLexicon(language: "pt_BR", text: "responsabilidade 100\nreunião 45000\npreço 60000\npreciso 50000"),
                             FrequencyLexicon(language: "en", text: "run 5000000")])
      field.before = "reun"
      XCTAssertEqual(assistant.suggestions(field).map(\.value), ["reun", "run", "reunião"], "Space inserts the word in the middle")
      field.before = "prec"
      XCTAssertEqual(assistant.suggestions(field).dropFirst().first?.value, "preciso")
      field.before = "Minha responsabil"
      let item = try XCTUnwrap(assistant.suggestions(field).first { $0.value == "responsabilidade" })
      assistant.choose(item, in: field)
      XCTAssertEqual(field.before, "Minha responsabilidade ")
    }
  }

  func testCompletionOnlyOnTap() async throws {
    try await MainActor.run {
      let field = Field(), assistant = TypingAssistant(spelling: FixedSpelling(guesses: [:]))
      assistant.useLexicons([FrequencyLexicon(language: "pt_BR", text: "resolver 10000")])
      field.before = "Vou reso"
      let item = try XCTUnwrap(assistant.suggestions(field).first { $0.value == "resolver" })
      assistant.insert(" ", into: field)
      XCTAssertEqual(field.before, "Vou reso ")
      assistant.choose(item, in: field)
      XCTAssertEqual(field.before, "Vou reso ")
      field.before = "Vou reso"
      assistant.choose(item, in: field)
      XCTAssertEqual(field.before, "Vou resolver ")
    }
  }

  func testLocalDictionaryCorrectionAndUndo() async {
    await MainActor.run {
      let field = Field(), assistant = TypingAssistant()
      let portuguese = UITextChecker.availableLanguages.contains { $0.hasPrefix("pt") }
      field.before = portuguese ? "obrigaddo" : "helllo"
      let expected = portuguese ? "obrigado" : "hello"
      XCTAssertTrue(assistant.suggestions(field).contains { $0.value == expected })
      let original = field.before
      assistant.insert(" ", into: field)
      XCTAssertEqual(field.before, expected + " ")
      assistant.choose(assistant.suggestions(field)[0], in: field)
      XCTAssertEqual(field.before, original + " ")
      assistant.delete(in: field)
      XCTAssertEqual(field.before, original)
      assistant.insert(" ", into: field)
      XCTAssertEqual(field.before, original + " ")
    }
  }
  func testFrequencyListsRankCorrectionsAndANilRankingKeepsTheSystemPath() async {
    await MainActor.run {
      // The fixed system dictionary accepts "voce", so only the lists can correct it.
      let spelling = FixedSpelling(guesses: ["helllo": ["hello"]])
      let lexicon = FrequencyLexicon(language: "pt_BR", text: "você 7800000\nhello 900000\n")
      let assistant = TypingAssistant(spelling: spelling)
      assistant.useLexicons([lexicon])
      let field = Field(); field.before = "Oi, voce"
      XCTAssertEqual(assistant.suggestions(field).map(\.value), ["voce", "você"])
      assistant.insert(" ", into: field)
      XCTAssertEqual(field.before, "Oi, você ")
      struct Abstain: CorrectionRanker {
        func choose(_ word: String, before: String, following: String?, doubts: [TapDoubts]) -> CorrectionChoice? { nil }
      }
      assistant.ranker = Abstain(); field.before = "Oi, helllo"
      assistant.insert(" ", into: field)
      XCTAssertEqual(field.before, "Oi, hello ")
      assistant.useLexicons([]); XCTAssertNil(assistant.ranker)
    }
  }
  func testFieldsThatDisableCorrectionAndEmailRemainUntouched() async {
    await MainActor.run {
      let field = Field(), assistant = TypingAssistant()
      field.before = "obrigaddo"; field.autocorrectionType = .no
      XCTAssertTrue(assistant.suggestions(field).isEmpty)
      assistant.insert(" ", into: field); XCTAssertEqual(field.before, "obrigaddo ")
      field.autocorrectionType = .yes; field.before = "victor@obrigaddo"
      assistant.insert(" ", into: field); XCTAssertEqual(field.before, "victor@obrigaddo ")
      var time: TimeInterval = 10
      let shortcut = TypingAssistant(autocorrectionEnabled: false, now: { time })
      @MainActor func start(_ text: String = "word") {
        shortcut.reset(); field.before = text; field.after = ""; field.selectedText = nil
        field.contextAvailable = true; field.isSecureTextEntry = false; field.keyboardType = .default
        field.didInsert = nil; field.didAdjust = nil; field.deferCaretContext = false
        field.afterContextLimit = nil; field.flushCaretContext(); time += 1
      }
      start("1QQQQeq"); shortcut.insert(" ", into: field); time += 0.1
      shortcut.insert(" ", into: field); XCTAssertEqual(field.before, "1QQQQeq. ")
      shortcut.insert(" ", into: field); XCTAssertEqual(field.before, "1QQQQeq.  ")
      start(String(repeating: "word ", count: 20) + "word")
      shortcut.insert(" ", into: field); shortcut.insert(" ", into: field)
      XCTAssertTrue(field.before.hasSuffix("word. "), "Bounded proxy context must support the shortcut")
      for text in ["", "word.", "word!", "word ", "\n"] {
        start(text); shortcut.insert(" ", into: field); shortcut.insert(" ", into: field)
        XCTAssertEqual(field.before, text + "  ")
      }
      start(); shortcut.insert(" ", into: field); time += 1
      shortcut.insert(" ", into: field); XCTAssertEqual(field.before, "word. ", "The system accepts a slow double tap")
      start(); shortcut.insert(" ", into: field); time += 1.3
      shortcut.insert(" ", into: field); XCTAssertEqual(field.before, "word  ")
      start(); shortcut.insert(" ", into: field); field.documentIdentifier = UUID()
      shortcut.insert(" ", into: field); XCTAssertEqual(field.before, "word  ")
      start(); shortcut.insert(" ", into: field); field.after = "changed"
      shortcut.insert(" ", into: field); XCTAssertEqual(field.before, "word  ")
      start(); shortcut.insert(" ", into: field); field.selectedText = "selection"
      shortcut.insert(" ", into: field); XCTAssertEqual(field.before, "word  ")
      start(); shortcut.insert(" ", into: field); shortcut.reset()
      shortcut.insert(" ", into: field); XCTAssertEqual(field.before, "word  ")
      start(); shortcut.insert(" ", into: field); shortcut.delete(in: field); field.before = "word "
      shortcut.insert(" ", into: field); XCTAssertEqual(field.before, "word  ")
      for type in [UIKeyboardType.emailAddress, .URL, .numberPad] {
        start(); field.keyboardType = type
        shortcut.insert(" ", into: field); shortcut.insert(" ", into: field)
        XCTAssertEqual(field.before, "word  ")
      }
      start(); field.isSecureTextEntry = true
      shortcut.insert(" ", into: field); shortcut.insert(" ", into: field)
      XCTAssertEqual(field.before, "word  ")
      start(); field.contextAvailable = false
      shortcut.insert(" ", into: field); shortcut.insert(" ", into: field)
      XCTAssertEqual(field.before, "word  ")
      start(); field.didInsert = { value in
        if value == "word " { shortcut.insert("q", into: field) }
      }
      shortcut.insert(" ", into: field); field.didInsert = nil; field.before = "word "
      shortcut.insert(" ", into: field)
      XCTAssertEqual(field.before, "word  ", "Reentrant input must invalidate the earlier Space")
      start(); shortcut.insert(" ", into: field); shortcut.prepareCursor(in: field)
      XCTAssertTrue(shortcut.moveCursor(-1, in: field)); XCTAssertEqual(field.before, "word"); XCTAssertEqual(field.after, " ")
      XCTAssertTrue(shortcut.moveCursor(1, in: field)); shortcut.endCursor()
      shortcut.insert(" ", into: field)
      XCTAssertEqual(field.before, "word  ", "Moving away and back must invalidate the pending double-Space shortcut")
    }
  }
  @MainActor
  func testSpaceDragNeedsNoMatchingText() throws {
    let field = Field()
    var time: TimeInterval = 10
    let assistant = TypingAssistant(autocorrectionEnabled: false, now: { time })
    func start(_ before: String, _ after: String = "", selected: String? = nil) {
      field.before = before; field.after = after; field.selectedText = selected; field.contextLimit = 50
      assistant.prepareCursor(in: field)
    }
    func move(_ offset: Int) -> Bool { assistant.moveCursor(offset, in: field) }
    start("", "word")
    XCTAssertTrue(move(1)); XCTAssertEqual(field.before, "w", "iOS reports no text at the start of a field")
    start("\n", "word"); XCTAssertTrue(move(1)); field.contextLimit = 1
    XCTAssertTrue(move(1)); XCTAssertEqual(field.before, "\nwo", "iOS shortens its window after a line break")
    start("a👩🏼‍🏫e\u{301}")
    XCTAssertTrue(move(-1)); XCTAssertEqual(field.before, "a👩🏼‍🏫")
    XCTAssertTrue(move(-1)); XCTAssertEqual(field.before, "a")
    XCTAssertTrue(move(2)); XCTAssertEqual(field.before, "a👩🏼‍🏫e\u{301}")
    start("one ", " three", selected: "two")
    XCTAssertEqual(field.before, "one "); XCTAssertEqual(field.after, "two three"); XCTAssertNil(field.selectedText)

    start("one\ntwo"); XCTAssertTrue(move(-5))
    XCTAssertEqual(field.before, "one\n", "A quick drag must stop at the start of the line")
    time += 0.1; XCTAssertTrue(move(-1)); XCTAssertEqual(field.before, "one\n")
    time += 0.2; XCTAssertTrue(move(-1)); XCTAssertEqual(field.before, "one", "A drag that continues must reach the other lines")
    for proxyUpdate in [true, false] {
      start("abcdef"); field.deferCaretContext = true
      XCTAssertTrue(move(-1)); if proxyUpdate { field.flushCaretContext() }
      XCTAssertTrue(move(-1)); XCTAssertEqual(field.before, "abcd", "Late context must not stop the cursor")
      field.deferCaretContext = false; field.flushCaretContext()
    }

    start("word"); field.didAdjust = { assistant.endCursor() }
    XCTAssertFalse(move(-1)); field.didAdjust = nil
    XCTAssertFalse(move(-1), "A cancelled drag must not start again")
    start("word"); field.documentIdentifier = UUID(); XCTAssertFalse(move(-1))
    start("word"); field.isSecureTextEntry = true; XCTAssertFalse(move(-1))
    XCTAssertEqual(field.before, "word", "Another field or a password must not move")
  }
  func testFailedRecordingOffersOneRetryWithoutStartingTheMicrophone() async throws {
    try await MainActor.run {
      for changedDocument in [false, true] {
        let (keyboard, store, window) = try self.makeDictationFixture()
        defer { window.isHidden = true; try? FileManager.default.removeItem(at: store.root) }
        let failedID = try self.beginProcessing(in: keyboard, store: store)
        var state = store.snapshot(); state.phase = .error; state.text = nil
        state.message = "Connection failed"; state.retryAvailable = true
        state.heartbeat = Date().timeIntervalSince1970
        try store.write(state, to: "state.json"); keyboard.refreshFromStore()
        let retry = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }
          .first { $0.accessibilityIdentifier == "clarify.keyboard.retry" })
        XCTAssertFalse(retry.isHidden); XCTAssertTrue(retry.isEnabled)
        if changedDocument { keyboard.field.documentIdentifier = UUID() }
        let before = store.commands().count
        retry.sendActions(for: .touchUpInside); retry.sendActions(for: .touchUpInside)
        let commands = Array(store.commands().dropFirst(before))
        XCTAssertEqual(commands.count, 1)
        let command = try XCTUnwrap(commands.first?.1)
        XCTAssertEqual(command.action, "retry"); XCTAssertEqual(command.retryOfOperationID, failedID)
        XCTAssertNotEqual(command.operationID, failedID); XCTAssertTrue(retry.isHidden)
        state.operationID = command.operationID; state.phase = .transcribing; state.retryAvailable = false
        state.heartbeat = Date().timeIntervalSince1970
        try store.write(state, to: "state.json"); keyboard.refreshFromStore()
        state.phase = .ready; state.text = "Recovered audio"; state.heartbeat = Date().timeIntervalSince1970
        try store.write(state, to: "state.json"); keyboard.refreshFromStore(); keyboard.refreshFromStore()
        XCTAssertEqual(keyboard.field.before.contains("Recovered audio"), !changedDocument)
        XCTAssertEqual(store.receipt() == command.operationID, !changedDocument)
      }
    }
  }
  func testInsertionRejectsAResultClearedByAnotherDestinationBeforeTheNextPoll() async throws {
    try await MainActor.run {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer { window.isHidden = true; try? FileManager.default.removeItem(at: store.root) }
      let id = try self.beginProcessing(in: keyboard, store: store)
      var state = store.snapshot(); state.phase = .error; state.text = "Former result"; state.heartbeat = Date().timeIntervalSince1970
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      XCTAssertNotEqual(store.receipt(), id)
      state.processingContext = "other-destination"; state.operationID = nil; state.text = nil; state.phase = .idle
      try store.write(state, to: "state.json")
      self.attemptExplicitInsertion(keyboard)
      XCTAssertFalse(keyboard.field.before.contains("Former result")); XCTAssertNotEqual(store.receipt(), id)
    }
  }
  func testSelectedTextInBothDestinationsReusesCommandsAndRejectsChangedDocument() async throws {
    try await MainActor.run {
      for computerMode in [false, true] {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer { window.isHidden = true; try? FileManager.default.removeItem(at: store.root) }
      let context = computerMode ? "computer-fixture" : "account-fixture"
      var state = store.snapshot(); state.computerMode = computerMode; state.processingContext = context
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      keyboard.field.selectedText = "Selected text with several words"
      keyboard.selectionDidChange(nil)
      let button = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }.first { $0.accessibilityIdentifier == "clarify.output-preferences" })
      XCTAssertFalse(button.isHidden); XCTAssertTrue(button.showsMenuAsPrimaryAction); XCTAssertNotNil(button.menu)
      keyboard.processSelection("translate", language: "es")
      let command = try XCTUnwrap(store.commands().last?.1)
      XCTAssertEqual(command.action, "translate"); XCTAssertEqual(command.language, "es")
        XCTAssertEqual(command.outputPreferences?.language, .es)
        XCTAssertEqual(store.outputPreferences().language, .es)
      XCTAssertEqual(command.text, "Selected text with several words"); XCTAssertEqual(command.context, context)
      state.operationID = command.operationID; state.textOperation = true; state.phase = .rewriting
      state.heartbeat = Date().timeIntervalSince1970
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      keyboard.field.documentIdentifier = UUID(); keyboard.selectionDidChange(nil)
      XCTAssertTrue(store.isCancelled(command.operationID))
      state.phase = .ready; state.text = "Old translation"; state.heartbeat = Date().timeIntervalSince1970
      try store.write(state, to: "state.json"); keyboard.refreshFromStore(); self.attemptExplicitInsertion(keyboard)
      XCTAssertFalse(keyboard.field.before.contains("Old translation"))
      }
    }
  }
  func testPermanentCapsuleCapturesAtCompactWidthsBothThemesAndExpandedText() async throws {
    try await MainActor.run {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer { window.isHidden = true; try? FileManager.default.removeItem(at: store.root) }
      _ = try store.setOutputPreference("language", value: "ru")
      _ = try store.setOutputPreference("style", value: "very_casual")
      let capsule = try self.outputCapsule(keyboard)
      for expanded in [false, true] {
        window.rootViewController!.setOverrideTraitCollection(UITraitCollection(preferredContentSizeCategory: expanded ? .accessibilityExtraExtraExtraLarge : .large), forChild: keyboard)
        for appearance in [UIUserInterfaceStyle.light, .dark] {
          keyboard.overrideUserInterfaceStyle = appearance
          for width in [CGFloat(320), 375, 430] {
            var plainWidth: CGFloat = 0
            for selected in [false, true] {
              keyboard.field.selectedText = selected ? "Clarify" : nil; keyboard.selectionDidChange(nil)
              keyboard.view.frame.size.width = width; keyboard.view.layoutIfNeeded(); capsule.layoutIfNeeded()
              XCTAssertFalse(capsule.isHidden); XCTAssertTrue(capsule.showsMenuAsPrimaryAction)
              XCTAssertEqual(capsule.configuration?.title, "🇷🇺 " + OutputStyle.very_casual.title)
              XCTAssertEqual(capsule.configuration?.image != nil, selected)
              if !selected { plainWidth = capsule.bounds.width }
              else if capsule.intrinsicContentSize.width < width - 80 {
                XCTAssertGreaterThan(capsule.bounds.width, plainWidth)
                XCTAssertEqual(capsule.bounds.width, capsule.intrinsicContentSize.width, accuracy: 1,
                  "A long label and wand must fit when toolbar space is available")
              }
              XCTAssertEqual(capsule.accessibilityLabel, L("Saída do ditado") + ": Русский, " + OutputStyle.very_casual.title)
              XCTAssertTrue(keyboard.view.bounds.contains(capsule.frame)); XCTAssertGreaterThanOrEqual(capsule.bounds.height, 44)
              XCTAssertEqual(keyboard.view.bounds.height, keyboard.keySizing.contentHeight); XCTAssertFalse(capsule.hasAmbiguousLayout)
              let title = try XCTUnwrap(capsule.titleLabel)
              let titleRect = title.textRect(forBounds: CGRect(x: 0, y: 0, width: title.bounds.width,
                height: .greatestFiniteMagnitude), limitedToNumberOfLines: 0)
              XCTAssertLessThanOrEqual(ceil(titleRect.height), ceil(title.font.lineHeight) + 1,
                "The output style must stay on one line after width, selection and text-size changes")
              let capture = XCTAttachment(image: UIGraphicsImageRenderer(bounds: keyboard.view.bounds).image { keyboard.view.layer.render(in: $0.cgContext) })
              capture.name = "output-capsule-\(Int(width))-\(appearance == .dark ? "dark" : "light")-\(selected ? "selection" : "no-selection")-\(expanded ? "expanded" : "normal")"
              capture.lifetime = .keepAlways; self.add(capture)
            }
          }
        }
      }
      var state = store.snapshot(); state.phase = .recording; state.operationID = UUID().uuidString
      try store.write(state, to: "state.json"); keyboard.refreshFromStore(); keyboard.view.layoutIfNeeded()
      XCTAssertFalse(capsule.isHidden); XCTAssertTrue(keyboard.view.bounds.contains(capsule.frame))
      XCTAssertFalse(self.menuElements(capsule.menu).compactMap { $0 as? UIAction }.filter { $0.title == L("Reescrever") }.contains { !$0.attributes.contains(.disabled) })
    }
  }
  func testTranslationMenuSurvivesRefreshAndStillCancelsWhenSelectionChanges() async throws {
    try await MainActor.run {
      for computerMode in [false, true] {
        let (keyboard, store, window) = try self.makeDictationFixture()
        defer {
          keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
          window.isHidden = true; try? FileManager.default.removeItem(at: store.root)
        }
        var state = store.snapshot(); state.computerMode = computerMode
        // Window setup does not run the containing app's heartbeat producer.
        state.heartbeat = Date().timeIntervalSince1970
        state.processingContext = computerMode ? "computer-fixture" : "account-fixture"
        try store.write(state, to: "state.json"); keyboard.refreshFromStore()
        keyboard.field.before = "Prefix "; keyboard.field.selectedText = "Original selection"
        keyboard.selectionDidChange(nil)
        let button = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }.first { $0.accessibilityIdentifier == "clarify.output-preferences" })
        let menu = try XCTUnwrap(button.menu)
        let translate = try XCTUnwrap(self.menuElements(menu).compactMap { $0 as? UIMenu }.first { $0.title == L("Traduzir") })
        let spanish = try XCTUnwrap(translate.children.compactMap { $0 as? UIAction }.first { $0.title == "🇪🇸 Español" })
        XCTAssertFalse(spanish.attributes.contains(.disabled)); XCTAssertTrue(button.isEnabled)
        for _ in 0..<20 {
          state.heartbeat = Date().timeIntervalSince1970; state.libraryRevision += 1
          try store.write(state, to: "state.json"); keyboard.refreshFromStore()
          keyboard.selectionDidChange(nil); keyboard.textDidChange(nil)
          XCTAssertTrue(button.menu === menu, "Polling must preserve the menu that owns the open language submenu")
          XCTAssertTrue(self.menuElements(button.menu).contains { $0 === translate })
          XCTAssertEqual(keyboard.field.selectedText, "Original selection"); XCTAssertTrue(store.commands().isEmpty)
        }
        // Invoke the retained language action through UIKit's public control event.
        let choice = UIButton(type: .system, primaryAction: spanish)
        choice.sendActions(for: .primaryActionTriggered)
        let command = try XCTUnwrap(store.commands().last?.1)
        XCTAssertEqual(command.action, "translate"); XCTAssertEqual(command.language, "es")
        XCTAssertEqual(command.outputPreferences?.language, .es)
        XCTAssertEqual(store.outputPreferences().language, .es)
        XCTAssertEqual(command.text, "Original selection"); XCTAssertEqual(command.context, state.processingContext)
        state.operationID = command.operationID; state.textOperation = true; state.phase = .rewriting
        try store.write(state, to: "state.json"); keyboard.refreshFromStore()
        keyboard.field.selectedText = "Changed selection"; keyboard.selectionDidChange(nil)
        XCTAssertTrue(store.isCancelled(command.operationID))
        state.phase = .ready; state.text = "Stale translation"; state.heartbeat = Date().timeIntervalSince1970
        try store.write(state, to: "state.json"); keyboard.refreshFromStore(); self.attemptExplicitInsertion(keyboard)
        XCTAssertEqual(keyboard.field.before, "Prefix "); XCTAssertEqual(keyboard.field.selectedText, "Changed selection")
        XCTAssertNotEqual(store.receipt(), command.operationID)
      }
    }
  }
  func testCapsuleSeparatesPreferencesFromSelectionAndNeverFallsBackForEmptyOrUnavailableCatalog() async throws {
    try await MainActor.run {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer { window.isHidden = true; try? FileManager.default.removeItem(at: store.root) }
      let capsule = try self.outputCapsule(keyboard)
      keyboard.field.selectedText = nil; keyboard.selectionDidChange(nil)
      XCTAssertFalse(capsule.isHidden); XCTAssertNil(capsule.configuration?.image)
      XCTAssertEqual(capsule.configuration?.title, "🌐 " + OutputStyle.default.title)
      XCTAssertFalse(self.menuElements(capsule.menu).contains { ($0 as? UIMenu)?.title == L("Texto selecionado") })
      let output = try XCTUnwrap(capsule.menu?.children.first as? UIMenu)
      XCTAssertEqual(output.children.map(\.title), [L("Idioma de saída")], "An unsupported action must not open an empty picker")
      let tones = try XCTUnwrap(capsule.menu?.children.compactMap { $0 as? UIMenu }.first { $0.title == L("Tom") })
      XCTAssertTrue(tones.options.contains(.displayInline), "Changing tone must not require another menu")
      XCTAssertEqual(tones.children.prefix(3).map(\.title), [OutputStyle.natural, .formal, .casual].map(\.title))
      XCTAssertFalse(self.menuElements(capsule.menu).contains { $0.title == L("Edição do texto") || $0.title == L("Mais opções") || $0.title == L("Manter minhas palavras") || $0.title == L("Revisar clareza") })
      let outputLanguage = try XCTUnwrap(self.menuElements(capsule.menu).compactMap { $0 as? UIMenu }.first { $0.title == L("Idioma de saída") })
      XCTAssertEqual(outputLanguage.children.compactMap { ($0 as? UIAction)?.title }, OutputLanguage.allCases.map(\.menuTitle))
      let german = try XCTUnwrap(outputLanguage.children.compactMap { $0 as? UIAction }.first { $0.title == "🇩🇪 Deutsch" })
      self.invoke(german); XCTAssertEqual(store.outputPreferences().language, .de)
      let updated = try XCTUnwrap(self.menuElements(capsule.menu).first { $0.title == L("Idioma de saída") })
      XCTAssertEqual(updated.subtitle, "Deutsch")
      self.invoke(try XCTUnwrap(tones.children.first as? UIAction))
      XCTAssertEqual(store.outputPreferences().style, .default, "An old menu cannot overwrite a newer choice")
      keyboard.field.selectedText = "Original"; keyboard.selectionDidChange(nil)
      let translation = try XCTUnwrap(self.menuElements(capsule.menu).compactMap { $0 as? UIMenu }.first { $0.title == L("Traduzir") })
      XCTAssertEqual(translation.children.compactMap { ($0 as? UIAction)?.title }, OutputLanguage.allCases.filter { $0 != .auto }.map(\.menuTitle))
      let spanish = try XCTUnwrap(translation.children.compactMap { $0 as? UIAction }.first { $0.title == "🇪🇸 Español" })
      keyboard.field.selectedText = "Changed before poll"
      self.invoke(spanish); XCTAssertTrue(store.commands().isEmpty, "A retained closure cannot adopt a changed selection")
      keyboard.selectionDidChange(nil)
      for catalog in [TextActionCatalog(status: .ready, actions: []), .unavailable, .loading] {
        var state = store.snapshot(); state.textActions = catalog
        try store.write(state, to: "state.json"); keyboard.refreshFromStore()
        XCTAssertFalse(self.menuElements(capsule.menu).contains { ($0 as? UIAction)?.title == L("Reescrever") })
        let translation = try XCTUnwrap(self.menuElements(capsule.menu).compactMap { $0 as? UIMenu }.first { $0.title == L("Traduzir") })
        XCTAssertTrue(translation.children.compactMap { $0 as? UIAction }.allSatisfy { $0.attributes.contains(.disabled) })
      }
      let custom = TextActionDescriptor(id: "summary", revision: "9223372036854775807", name: "Summary", kind: "custom", enabled: true, ready: true)
      var state = store.snapshot(); state.textActions = TextActionCatalog(status: .ready, actions: [custom])
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      let selectedText = try XCTUnwrap(self.menuElements(capsule.menu).compactMap { $0 as? UIMenu }.first { $0.title == L("Texto selecionado") })
      XCTAssertEqual(selectedText.children.map(\.title), [L("Traduzir"), L("Alterar tom"), L("Executar ação"), L("Adicionar ao dicionário")])
      XCTAssertFalse(self.menuElements(capsule.menu).contains { $0.title == L("Saída do ditado") || $0.title == L("Ação automática") })
      let action = try XCTUnwrap(self.menuElements(selectedText).compactMap { $0 as? UIAction }.first { $0.title == "Summary" })
      let menu = capsule.menu; keyboard.refreshFromStore(); XCTAssertTrue(capsule.menu === menu)
      self.invoke(action)
      let command = try XCTUnwrap(store.commands().last?.1)
      XCTAssertEqual(command.action, "text_action"); XCTAssertEqual(command.actionID, custom.id); XCTAssertEqual(command.actionRevision, custom.revision)
      XCTAssertEqual(command.outputPreferences?.language, .de)
      XCTAssertEqual(command.language, "de"); XCTAssertEqual(store.outputPreferences().language, .de)
      // Complete this operation before testing another settings change.
      state.operationID = command.operationID; state.textOperation = true; state.phase = .ready
      state.text = "Summary result"; state.heartbeat = Date().timeIntervalSince1970
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      XCTAssertEqual(store.receipt(), command.operationID)
      keyboard.field.selectedText = nil; keyboard.selectionDidChange(nil)
      let commandCount = store.commands().count
      let automaticTranslation = TextActionDescriptor(id: "translation", revision: "4", name: "Translate dictation", kind: "translation", enabled: true, ready: true)
      state.textActions = TextActionCatalog(status: .ready, actions: [custom, automaticTranslation])
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      let automatic = try XCTUnwrap(self.menuElements(capsule.menu).compactMap { $0 as? UIMenu }.first { $0.title == L("Ação automática") })
      XCTAssertFalse(automatic.children.contains { $0.title == automaticTranslation.name })
      XCTAssertEqual(automatic.subtitle, L("Desativada"))
      self.invoke(try XCTUnwrap(automatic.children.first as? UIAction))
      XCTAssertEqual(store.commands().count, commandCount, "Off must not change another editing mode")
      state.dictationMode = "action"; state.dictationActionID = automaticTranslation.id
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      let retired = try XCTUnwrap(self.menuElements(capsule.menu).compactMap { $0 as? UIAction }.first { $0.title == automaticTranslation.name })
      XCTAssertTrue(retired.attributes.contains(.disabled)); XCTAssertEqual(retired.state, .on)
      XCTAssertEqual(store.commands().count, commandCount)
      for (mode, title) in [("legacy", "Usar configuração do destino"), ("natural", "Usar instruções de ditado"), ("light", "Ajustar apenas espaços")] {
        state.dictationMode = mode
        try store.write(state, to: "state.json"); keyboard.refreshFromStore()
        XCTAssertFalse(self.menuElements(capsule.menu).contains { $0.title == L(title) })
        XCTAssertEqual(store.snapshot().dictationMode, mode, "Opening the simpler menu must preserve the app's editing choice")
        XCTAssertEqual(store.commands().count, commandCount)
      }
      state.dictationMode = "preserve"; state.toneAllowed = false
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      let tone = try XCTUnwrap(self.menuElements(capsule.menu).compactMap { $0 as? UIAction }.first { $0.title == L("Tom") })
      XCTAssertTrue(tone.attributes.contains(.disabled))
      XCTAssertEqual(tone.subtitle, L("Manter minhas palavras"))
      XCTAssertFalse(self.menuElements(capsule.menu).contains { $0.title == OutputStyle.formal.title })
      let previousStyle = store.outputPreferences().style
      self.invoke(tone)
      XCTAssertEqual(store.outputPreferences().style, previousStyle)
      XCTAssertEqual(store.snapshot().dictationMode, "preserve")
      state.toneAllowed = true
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      for style in [OutputStyle.very_casual, .informal, .organized] {
        _ = try store.setOutputPreference("style", value: style.rawValue); keyboard.refreshFromStore()
        let oldTone = try XCTUnwrap(self.menuElements(capsule.menu).compactMap { $0 as? UIAction }.first { $0.title == style.title })
        XCTAssertEqual(oldTone.state, .on); XCTAssertTrue(oldTone.attributes.contains(.disabled))
        XCTAssertEqual(store.outputPreferences().style, style)
      }
      state.dictationMode = "action"; state.dictationActionID = custom.id
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      XCTAssertEqual(self.menuElements(capsule.menu).first { $0.title == L("Ação automática") }?.subtitle, custom.name)
      let turnOff = try XCTUnwrap(self.menuElements(capsule.menu).compactMap { $0 as? UIAction }.first { $0.title == L("Desativada") })
      XCTAssertFalse(turnOff.attributes.contains(.disabled)); self.invoke(turnOff)
      let policyCommand = try XCTUnwrap(store.commands().last?.1)
      XCTAssertEqual(policyCommand.action, "dictation_policy"); XCTAssertEqual(policyCommand.text, "clarity")
      XCTAssertEqual(store.outputPreferences().style, .organized)
    }
  }
  func testSelectedToneKeepsDictationPreferencesAndUsesAdvertisedRewrite() async throws {
    try await MainActor.run {
      for computerMode in [false, true] {
        let (keyboard, store, window) = try self.makeDictationFixture()
        defer { window.isHidden = true; try? FileManager.default.removeItem(at: store.root) }
        _ = try store.setOutputPreference("language", value: "ru")
        let original = try store.setOutputPreference("style", value: "casual")
        var state = store.snapshot(); state.computerMode = computerMode
        state.processingContext = computerMode ? "computer-fixture" : "account-fixture"
        state.dictationMode = "preserve"; state.toneAllowed = false
        keyboard.field.selectedText = "Selected text"
        let capsule = try self.outputCapsule(keyboard)
        for catalog in [TextActionCatalog(status: .ready, actions: []), .unavailable] {
          state.textActions = catalog
          try store.write(state, to: "state.json"); keyboard.refreshFromStore(); keyboard.selectionDidChange(nil)
          let tone = try XCTUnwrap(self.menuElements(capsule.menu).compactMap { $0 as? UIMenu }.first { $0.title == L("Alterar tom") })
          XCTAssertTrue(tone.children.compactMap { $0 as? UIAction }.allSatisfy { $0.attributes.contains(.disabled) })
        }
        let rewrite = TextActionDescriptor(id: "rewrite", revision: "9223372036854775807", name: "Rewrite", kind: "rewrite", enabled: true, ready: true)
        state.textActions = TextActionCatalog(status: .ready, actions: [rewrite])
        try store.write(state, to: "state.json"); keyboard.refreshFromStore()
        let tone = try XCTUnwrap(self.menuElements(capsule.menu).compactMap { $0 as? UIMenu }.first { $0.title == L("Alterar tom") })
        let formal = try XCTUnwrap(tone.children.compactMap { $0 as? UIAction }.first { $0.title == OutputStyle.formal.title })
        XCTAssertFalse(formal.attributes.contains(.disabled), "Dictation's preserve-words setting must not block selected-text editing")
        keyboard.field.selectedText = "Changed selection"
        self.invoke(formal); XCTAssertTrue(store.commands().isEmpty)
        keyboard.field.selectedText = "Selected text"
        self.invoke(formal)
        let command = try XCTUnwrap(store.commands().last?.1)
        XCTAssertEqual(command.action, "text_action"); XCTAssertEqual(command.actionID, rewrite.id)
        XCTAssertEqual(command.actionRevision, rewrite.revision); XCTAssertEqual(command.context, state.processingContext)
        XCTAssertEqual(command.text, "Selected text"); XCTAssertEqual(command.language, "auto")
        XCTAssertEqual(command.outputPreferences, OutputPreferences(language: .auto, style: .formal))
        XCTAssertEqual(store.outputPreferences(), original)
        XCTAssertEqual(store.snapshot().dictationMode, "preserve")
      }
    }
  }
  func testAccountSelectedTextMenuPreservesDictionaryAndRejectsSecureOrOversizedSelections() async throws {
    try await MainActor.run {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer { window.isHidden = true; try? FileManager.default.removeItem(at: store.root) }
      try store.publishKeyboardDictionary(KeyboardDictionaryContext(scope: "guest", words: []))
      keyboard.field.selectedText = "Clarify"; keyboard.selectionDidChange(nil)
      let button = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }.first { $0.accessibilityIdentifier == "clarify.output-preferences" })
      XCTAssertFalse(button.isHidden); XCTAssertTrue(button.showsMenuAsPrimaryAction)
      keyboard.view.layoutIfNeeded(); button.layoutIfNeeded()
      XCTAssertEqual(button.configuration?.title, "🌐 " + OutputStyle.default.title)
      let menu = try XCTUnwrap(button.menu)
      let selectedText = try XCTUnwrap(menu.children.first as? UIMenu)
      XCTAssertTrue(selectedText.children.contains { ($0 as? UIAction)?.title == L("Adicionar ao dicionário") })
      let runAction = try XCTUnwrap(selectedText.children.compactMap { $0 as? UIMenu }.first { $0.title == L("Executar ação") })
      XCTAssertFalse(runAction.children.contains { $0.title == L("Adicionar ao dicionário") })
      XCTAssertTrue(self.menuElements(menu).contains { ($0 as? UIAction)?.title == L("Reescrever") })
      XCTAssertTrue(self.menuElements(menu).contains { ($0 as? UIMenu)?.title == L("Traduzir") })
      XCTAssertTrue(self.menuElements(menu).contains { ($0 as? UIAction)?.title == L("Adicionar ao dicionário") })
      button.sendActions(for: .touchUpInside)
      XCTAssertTrue(store.keyboardAdditions(scope: "guest").isEmpty, "Opening the menu must not save a word")
      keyboard.saveSelectedTerm()
      XCTAssertEqual(store.keyboardAdditions(scope: "guest").map { $0.1.term }, ["Clarify"])
      let saved = try XCTUnwrap(self.menuElements(button.menu).compactMap { $0 as? UIAction }.first { $0.title == L("Salvo") })
      XCTAssertTrue(saved.attributes.contains(.disabled))
      XCTAssertFalse(button.menu === menu, "Saving must update the dictionary entry in the selected-text menu")
      let savedMenu = button.menu
      keyboard.refreshFromStore(); XCTAssertTrue(button.menu === savedMenu)
      var renewed = store.snapshot(); renewed.processingContext = "renewed-account-session"
      try store.write(renewed, to: "state.json"); keyboard.refreshFromStore()
      XCTAssertFalse(button.menu === savedMenu, "A new destination or session must invalidate the old menu")
      XCTAssertEqual(keyboard.field.selectedText, "Clarify"); XCTAssertTrue(store.commands().isEmpty)
      for width in [CGFloat(320), 393, 852] {
        keyboard.view.frame.size.width = width; keyboard.view.layoutIfNeeded()
        XCTAssertTrue(keyboard.view.bounds.contains(button.frame)); XCTAssertEqual(keyboard.view.bounds.height, keyboard.keySizing.contentHeight)
      }
      keyboard.field.isSecureTextEntry = true; keyboard.selectionDidChange(nil)
      XCTAssertFalse(button.isHidden); XCTAssertNil(button.configuration?.image)
      keyboard.processSelection("translate", language: "en"); XCTAssertTrue(store.commands().isEmpty)
      keyboard.field.isSecureTextEntry = false; keyboard.field.selectedText = String(repeating: "é", count: 8001)
      keyboard.selectionDidChange(nil); XCTAssertFalse(button.isHidden); XCTAssertNil(button.configuration?.image)
      keyboard.processSelection("rewrite", language: "pt"); XCTAssertTrue(store.commands().isEmpty)
      keyboard.field.selectedText = "Text"; keyboard.fullAccess = false; keyboard.viewWillAppear(false)
      XCTAssertFalse(button.isEnabled)
      keyboard.processSelection("translate", language: "en"); XCTAssertTrue(store.commands().isEmpty)
    }
  }
  func testCommandKeepsTheKeyboardContextWhenTheAppChangesDestinationBeforeSend() async throws {
    try await MainActor.run {
      for action in ["start", "rewrite"] {
        let (keyboard, store, window) = try self.makeDictationFixture()
        defer {
          keyboard.beginAppearanceTransition(false, animated: false); keyboard.endAppearanceTransition()
          window.isHidden = true; try? FileManager.default.removeItem(at: store.root)
        }
        var state = store.snapshot(); state.computerMode = true; state.processingContext = "computer-A"
        try store.write(state, to: "state.json"); keyboard.refreshFromStore()
        keyboard.field.selectedText = "Text authorized for computer A"
        // The containing app publishes B before the extension's next timer poll.
        state.processingContext = "computer-B"
        try store.write(state, to: "state.json")
        if action == "rewrite" { keyboard.processSelection(action, language: "pt") }
        else {
          let mic = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? RecordControl }.first)
          XCTAssertTrue(mic.accessibilityActivate())
        }
        let command = try XCTUnwrap(store.commands().last?.1)
        XCTAssertEqual(command.action, action)
        XCTAssertEqual(command.text, action == "rewrite" ? "Text authorized for computer A" : nil)
        XCTAssertEqual(command.context, "computer-A", "Delivery must retain the destination that authorized the action")
        XCTAssertNotEqual(command.context, store.snapshot().processingContext, "The app must see this command as stale")
      }
    }
  }
  func testRecoveredSelectionResultHidesInsertAfterSelectionOrDocumentChanges() async throws {
    try await MainActor.run {
      for changeDocument in [false, true] {
        let (keyboard, store, window) = try self.makeDictationFixture()
        defer { window.isHidden = true; try? FileManager.default.removeItem(at: store.root) }
        keyboard.field.selectedText = "Original"
        keyboard.processSelection("rewrite", language: "pt")
        let command = try XCTUnwrap(store.commands().last?.1)
        var state = store.snapshot(); state.operationID = command.operationID
        state.textOperation = true; state.phase = .error; state.text = "Original"
        state.message = L(OutputPreferences.unappliedMessage); state.heartbeat = Date().timeIntervalSince1970
        try store.write(state, to: "state.json"); keyboard.refreshFromStore()
        let insert = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UIButton }
          .first { $0.accessibilityIdentifier == "clarify.keyboard.insert" })
        XCTAssertFalse(insert.isHidden)
        if changeDocument { keyboard.field.documentIdentifier = UUID() }
        else { keyboard.field.selectedText = "Changed" }
        keyboard.selectionDidChange(nil); keyboard.refreshFromStore()
        XCTAssertTrue(insert.isHidden)
        self.attemptExplicitInsertion(keyboard)
        XCTAssertEqual(keyboard.field.before, "")
        XCTAssertNotEqual(store.receipt(), command.operationID)
      }
    }
  }
  func testOutputPreferenceWriteFailureIsVisibleAndClearsAfterSuccessfulSave() async throws {
    try await MainActor.run {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer { window.isHidden = true; try? FileManager.default.removeItem(at: store.root) }
      keyboard.field.selectedText = nil; keyboard.selectionDidChange(nil)
      let capsule = try self.outputCapsule(keyboard)
      let language = try XCTUnwrap(self.menuElements(capsule.menu).compactMap { $0 as? UIMenu }.first { $0.title == L("Idioma de saída") })
      let german = try XCTUnwrap(language.children.compactMap { $0 as? UIAction }.first { $0.title == "🇩🇪 Deutsch" })
      let blocked = store.root.appendingPathComponent("output-preferences.json")
      try FileManager.default.createDirectory(at: blocked, withIntermediateDirectories: false)
      self.invoke(german)
      let status = try XCTUnwrap(self.descendants(keyboard.view).compactMap { $0 as? UILabel }
        .first { $0.accessibilityIdentifier == "clarify.keyboard.recording-status" })
      let panel = try XCTUnwrap(self.descendants(keyboard.view).first { $0.accessibilityIdentifier == "clarify.keyboard.recording-panel" })
      XCTAssertTrue(status.isDescendant(of: panel))
      XCTAssertFalse(panel.isHidden)
      XCTAssertEqual(status.text, L("Não foi possível salvar a preferência de saída. Tente novamente."))
      XCTAssertEqual(store.outputPreferences().language, .auto)
      try FileManager.default.removeItem(at: blocked)
      self.invoke(german)
      XCTAssertEqual(store.outputPreferences().language, .de)
      XCTAssertTrue(panel.isHidden)
      XCTAssertNotEqual(capsule.accessibilityHint, L("Não foi possível salvar a preferência de saída. Tente novamente."))
    }
  }
  func testSelectedTextResultInBothDestinationsInsertsOnlyIntoOriginalSelection() async throws {
    try await MainActor.run {
      for computerMode in [false, true] {
      let (keyboard, store, window) = try self.makeDictationFixture()
      defer { window.isHidden = true; try? FileManager.default.removeItem(at: store.root) }
      var state = store.snapshot(); state.computerMode = computerMode; state.processingContext = computerMode ? "computer-fixture" : "account-fixture"
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      keyboard.field.selectedText = "Original"
      keyboard.processSelection("rewrite", language: "pt")
      let command = try XCTUnwrap(store.commands().last?.1)
      state.operationID = command.operationID; state.textOperation = true; state.phase = .ready
      state.text = "Revised"; state.heartbeat = Date().timeIntervalSince1970
      try store.write(state, to: "state.json"); keyboard.refreshFromStore()
      XCTAssertEqual(keyboard.field.before, "Revised"); XCTAssertEqual(store.receipt(), command.operationID)
      self.attemptExplicitInsertion(keyboard); XCTAssertEqual(keyboard.field.before, "Revised")
      }
    }
  }
  func testKeyboardLayoutAndPressPreviewInBothAppearances() async {
    await MainActor.run {
      let window = UIWindow(frame: CGRect(x: 0, y: 0, width: 393, height: 852))
      let host = UIViewController(); window.rootViewController = host; window.makeKeyAndVisible()
      let keyboard = KeyboardViewController()
      host.addChild(keyboard); host.view.addSubview(keyboard.view); keyboard.didMove(toParent: host)
      keyboard.view.translatesAutoresizingMaskIntoConstraints = false
      NSLayoutConstraint.activate([
        keyboard.view.leadingAnchor.constraint(equalTo: host.view.leadingAnchor),
        keyboard.view.trailingAnchor.constraint(equalTo: host.view.trailingAnchor),
        keyboard.view.bottomAnchor.constraint(equalTo: host.view.bottomAnchor)
      ])
      host.view.layoutIfNeeded()
      func descendants(_ view: UIView) -> [UIView] { view.subviews.flatMap { [$0] + descendants($0) } }
      for appearance in [UIUserInterfaceStyle.light, .dark] {
        keyboard.view.overrideUserInterfaceStyle = appearance
        guard let grid = descendants(keyboard.view).compactMap({ $0 as? KeyGridView }).first else {
          XCTFail("Missing key grid"); return
        }
        for page in [KeyboardState.Page.letters, .numbers, .symbols] {
          grid.model.page = page; grid.rebuild(); host.view.layoutIfNeeded()
          let buttons = descendants(grid).compactMap { $0 as? UIButton }
          XCTAssertGreaterThan(buttons.count, 25)
          XCTAssertTrue(buttons.allSatisfy { $0.bounds.width > 20 && $0.bounds.height > 30 })
        }
        grid.model.page = .letters; grid.rebuild(); host.view.layoutIfNeeded()
        guard let button = descendants(grid).compactMap({ $0 as? UIButton }).first(where: { $0.title(for: .normal)?.lowercased() == "a" }) else {
          XCTFail("Missing A key"); return
        }
        button.isHighlighted = true
        let preview = descendants(keyboard.view).compactMap { $0 as? KeyPreview }.first
        XCTAssertNotNil(preview)
        if let preview = preview {
          XCTAssertTrue(keyboard.view.bounds.contains(preview.frame))
          // The grid includes a top inset; compare with an actual first-row
          // key rather than treating the container's edge as the key row.
          let firstRowKey = descendants(grid).compactMap { $0 as? UIButton }
            .first { $0.title(for: .normal)?.lowercased() == "q" }
          XCTAssertNotNil(firstRowKey)
          if let firstRowKey = firstRowKey {
            XCTAssertLessThan(preview.frame.minY, firstRowKey.convert(firstRowKey.bounds, to: keyboard.view).minY)
          }
        }
        let renderer = UIGraphicsImageRenderer(bounds: keyboard.view.bounds)
        let image = renderer.image { keyboard.view.layer.render(in: $0.cgContext) }
        let capture = XCTAttachment(image: image)
        capture.name = appearance == .dark ? "keyboard-dark-press" : "keyboard-light-press"
        capture.lifetime = .keepAlways; self.add(capture)
        if let preview = preview,
           let shape = preview.layer.sublayers?.compactMap({ $0 as? CAShapeLayer }).first {
          let heldFrame = preview.frame
          for next in [appearance == .light ? UIUserInterfaceStyle.dark : .light, appearance] {
            keyboard.view.overrideUserInterfaceStyle = next; host.view.layoutIfNeeded()
            XCTAssertTrue(preview.superview === keyboard.view)
            XCTAssertEqual(preview.traitCollection.userInterfaceStyle, next)
            XCTAssertEqual(preview.frame, heldFrame)
            XCTAssertTrue(button.isHighlighted)
            XCTAssertEqual(descendants(preview).compactMap { $0 as? UILabel }.first?.text, button.title(for: .normal))
            if let fill = shape.fillColor {
              var red: CGFloat = 0, green: CGFloat = 0, blue: CGFloat = 0, alpha: CGFloat = 0
              XCTAssertTrue(UIColor(cgColor: fill).getRed(&red, green: &green, blue: &blue, alpha: &alpha))
              let expected: CGFloat = next == .dark ? 0.33 : 1
              XCTAssertEqual(red, expected, accuracy: 0.001)
              XCTAssertEqual(green, expected, accuracy: 0.001)
              XCTAssertEqual(blue, expected, accuracy: 0.001)
              XCTAssertEqual(alpha, 1, accuracy: 0.001)
            } else { XCTFail("Missing held preview fill") }
            if next != appearance {
              let changed = XCTAttachment(image: renderer.image { keyboard.view.layer.render(in: $0.cgContext) })
              changed.name = appearance == .light ? "keyboard-held-preview-light-to-dark" : "keyboard-held-preview-dark-to-light"
              changed.lifetime = .keepAlways; self.add(changed)
            }
          }
        } else { XCTFail("Missing held preview shape") }
        button.isHighlighted = false
        XCTAssertTrue(descendants(keyboard.view).allSatisfy { !($0 is KeyPreview) || $0.isHidden })
        // Capture keys against lighter host materials as well as the transparent
        // fixture. A fixed dark-gray fill can disappear against these surfaces.
        for background in [CGFloat(0.12), 0.28, 0.4] where appearance == .dark {
          keyboard.view.backgroundColor = UIColor(white: background, alpha: 1)
          let material = XCTAttachment(image: renderer.image { keyboard.view.layer.render(in: $0.cgContext) })
          material.name = "keyboard-dark-material-\(background)"
          material.lifetime = .keepAlways; self.add(material)
        }
        keyboard.view.backgroundColor = .clear
      }
      window.isHidden = true
    }
  }
}
