import UIKit
import SwiftUI
#if SWIFT_PACKAGE
import KeyboardHostSupport
#endif

final class KeyboardInputView: UIInputView, UIInputViewAudioFeedback {
  static var contentHeight: CGFloat { KeyboardKeySizing.current.contentHeight }
  private let layoutHeight: CGFloat
  var enableInputClicksWhenVisible: Bool { true }
  override convenience init(frame: CGRect, inputViewStyle: UIInputView.Style) {
    self.init(frame: frame, inputViewStyle: inputViewStyle, layoutHeight: Self.contentHeight)
  }
  init(frame: CGRect, inputViewStyle: UIInputView.Style, layoutHeight: CGFloat) {
    self.layoutHeight = layoutHeight
    super.init(frame: frame, inputViewStyle: inputViewStyle)
    // Publish one height before UIKit attaches and animates this input view.
    // The host can resize its width without changing the keyboard's height.
    autoresizingMask = [.flexibleWidth]
    allowsSelfSizing = true
    heightAnchor.constraint(equalToConstant: layoutHeight).isActive = true
  }
  required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }
  override var intrinsicContentSize: CGSize { CGSize(width: UIView.noIntrinsicMetric, height: layoutHeight) }
  override func sizeThatFits(_ size: CGSize) -> CGSize {
    CGSize(width: size.width, height: layoutHeight)
  }
  override func systemLayoutSizeFitting(_ targetSize: CGSize) -> CGSize {
    CGSize(width: targetSize.width, height: layoutHeight)
  }
  override func systemLayoutSizeFitting(_ targetSize: CGSize, withHorizontalFittingPriority horizontal: UILayoutPriority,
                                      verticalFittingPriority vertical: UILayoutPriority) -> CGSize {
    systemLayoutSizeFitting(targetSize)
  }
}

final class RecordingGlyph: UIView {
  private let icon = UIImageView(image: UIImage(systemName: "mic.fill"))
  override init(frame: CGRect) {
    super.init(frame: frame)
    isUserInteractionEnabled = false; isAccessibilityElement = false
    icon.tintColor = .systemBackground; icon.contentMode = .scaleAspectFit
    icon.translatesAutoresizingMaskIntoConstraints = false; addSubview(icon)
    NSLayoutConstraint.activate([
      icon.widthAnchor.constraint(equalToConstant: 22), icon.heightAnchor.constraint(equalToConstant: 22),
      icon.centerXAnchor.constraint(equalTo: centerXAnchor), icon.centerYAnchor.constraint(equalTo: centerYAnchor)
    ])
  }
  required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }
}

final class RecordControl: UIButton {
  var onAction: ((String) -> Void)?
  override init(frame: CGRect) {
    super.init(frame: frame)
    addAction(UIAction { [weak self] _ in self?.startRecording() }, for: .touchUpInside)
  }
  required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }
  @objc private func startRecording() { if isEnabled && !isHidden { onAction?("start") } }
  override func accessibilityActivate() -> Bool {
    guard isEnabled, !isHidden else { return false }
    startRecording(); return true
  }
}

// Match the desktop pill's envelope, energy response and independent bar motion.
// Only this view owns its display clock; the app remains the audio owner.
final class RecordingWaveform: UIView {
  private let bars = (0..<12).map { _ in UIView() }
  private var targetLevel = 0.0
  private var motionPhase = 0.0
  private var recording = false
  private var reduceMotion = UIAccessibility.isReduceMotionEnabled
  private var frameTimer: Timer?
  private var lastFrameTime: CFTimeInterval?
  private var motionObserver: NSObjectProtocol?
  private(set) var displayedLevel = 0.0
  var isAnimating: Bool { frameTimer != nil }
  override var isHidden: Bool { didSet { syncClock() } }
  override init(frame: CGRect) {
    super.init(frame: frame)
    isUserInteractionEnabled = false; isAccessibilityElement = false
    for bar in bars { bar.backgroundColor = .label; bar.layer.cornerRadius = 2; addSubview(bar) }
    motionObserver = NotificationCenter.default.addObserver(forName: UIAccessibility.reduceMotionStatusDidChangeNotification,
      object: nil, queue: .main) { [weak self] _ in
        guard let self else { return }
        self.reduceMotion = UIAccessibility.isReduceMotionEnabled
        if self.reduceMotion { self.motionPhase = 0; self.displayedLevel = self.targetLevel; self.layoutBars() }
        self.syncClock()
      }
  }
  required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }
  deinit {
    frameTimer?.invalidate()
    if let motionObserver { NotificationCenter.default.removeObserver(motionObserver) }
  }
  override func layoutSubviews() { super.layoutSubviews(); layoutBars() }
  override func didMoveToWindow() { super.didMoveToWindow(); syncClock() }
  private func layoutBars(blend: Double = 1) {
    let step = bounds.width / CGFloat(bars.count)
    for (index, bar) in bars.enumerated() {
      let position = Double(index) / 11
      let envelope = 0.58 + 0.42 * sin(position * .pi)
      let motion = reduceMotion ? 0 : 0.12 * sin(motionPhase + Double(index) * 0.82)
      let amplitude = max(0.22, min(0.98, (displayedLevel * 1.45 + 0.24 + motion) * envelope))
      let target = max(6.4, Double(max(0, bounds.height - 16)) * amplitude)
      let current = max(6.4, Double(bar.bounds.height))
      let height = CGFloat(current + (target - current) * blend)
      bar.frame = CGRect(x: step * CGFloat(index) + (step - 4) / 2, y: (bounds.height - height) / 2, width: 4, height: height)
    }
  }
  func update(level: Double, recording: Bool, reduceMotion: Bool? = nil) {
    let measured = level.isFinite ? min(1, max(0, level)) : 0
    // The shared meter uses a -52...-9 dB scale. Convert only its presentation
    // back to the RMS x16 input used by the desktop pill, without changing audio.
    targetLevel = measured > 0 ? min(1, pow(10, (measured * 43 - 52) / 20) * 16) : 0
    self.recording = recording; self.reduceMotion = reduceMotion ?? UIAccessibility.isReduceMotionEnabled
    if !recording { targetLevel = 0; displayedLevel = 0; motionPhase = 0; layoutBars() }
    else if self.reduceMotion { displayedLevel = targetLevel; motionPhase = 0; layoutBars() }
    syncClock()
  }
  // An elapsed-time boundary keeps smoothing stable if UIKit misses a frame.
  func advanceFrame(by elapsed: TimeInterval) {
    guard recording, !reduceMotion, elapsed.isFinite, elapsed > 0 else { return }
    let interval = min(0.064, elapsed)
    let blend = targetLevel > displayedLevel ? 0.38 : 0.12
    displayedLevel += (targetLevel - displayedLevel) * (1 - pow(1 - blend, interval / 0.016))
    motionPhase = (motionPhase + 0.085 * interval / 0.016).truncatingRemainder(dividingBy: 2 * .pi)
    // Desktop bars retarget a 45 ms OutCubic interpolation on each 16 ms tick.
    layoutBars(blend: 1 - pow(1 - min(1, interval / 0.045), 3))
  }
  private func syncClock() {
    guard recording, !reduceMotion, !isHidden, window != nil else {
      frameTimer?.invalidate(); frameTimer = nil; lastFrameTime = nil; return
    }
    guard frameTimer == nil else { return }
    lastFrameTime = CACurrentMediaTime()
    let timer = Timer(timeInterval: 0.016, repeats: true) { [weak self] _ in
      guard let self else { return }
      let now = CACurrentMediaTime()
      self.advanceFrame(by: now - (self.lastFrameTime ?? now)); self.lastFrameTime = now
    }
    frameTimer = timer; RunLoop.main.add(timer, forMode: .common)
  }
}

// SwiftUI opens the container; the experimental source resolver supplies a nonce.
private struct ActivationLink: View {
  @Environment(\.openURL) private var openURL
  @State private var launchTask: Task<Void, Never>?
  @State private var opening = false
  let destination: () async -> URL?
  var body: some View {
    Button {
      guard !opening else { return }; opening = true
      launchTask = Task {
        defer { opening = false; launchTask = nil }
        guard let url = await destination(), !Task.isCancelled else { return }
        openURL(url)
      }
    } label: {
      HStack(spacing: 7) {
        ClarifyMark().fill(Color(uiColor: .systemBackground)).frame(width: 22, height: 24)
        Text(L("Começar")).font(.system(size: 14, weight: .semibold))
      }.foregroundStyle(Color(uiColor: .systemBackground))
        .frame(width: 118, height: 44).background(Color(uiColor: .label), in: Capsule())
    }.buttonStyle(.plain).disabled(opening).accessibilityLabel(L("Começar no Clarify"))
      .accessibilityIdentifier("clarify.keyboard.start")
      .accessibilityHint(L("Abre o Clarify para ativar o microfone."))
      .onDisappear { launchTask?.cancel(); launchTask = nil; opening = false }
  }
}

class KeyboardViewController: UIInputViewController {
  var store = SharedState()
  private let mic = RecordControl()
  private let glyph = RecordingGlyph()
  private let status = UILabel()
  private let detail = UILabel()
  private var detailTop: NSLayoutConstraint?
  private var detailCenter: NSLayoutConstraint?
  private var detailTrailing: NSLayoutConstraint?
  private var errorTrailing: NSLayoutConstraint?
  private let insert = UIButton(type: .system)
  private let cancel = UIButton(type: .system)
  private let finishRecordingButton = UIButton(type: .system)
  private let retryRecordingButton = UIButton(type: .system)
  private let recordingPanel = UIView()
  private let waveform = RecordingWaveform()
  private let recordingStatus = UILabel()
  private var recordingStatusTop: NSLayoutConstraint?
  private var errorStatusTop: NSLayoutConstraint?
  private var dismissedError: String?
  private let processingSpinner = UIActivityIndicatorView(style: .medium)
  private let globe = UIButton(type: .system)
  private var recordingRequest = RecordingRequest()
  private var recordingPanelVisible = false
  private var recordingError: String?
  var keySizing: KeyboardKeySizing { .current }
  private lazy var keys = KeyGridView(frame: .zero, sizing: keySizing)
  private var requestedNumbersAndPunctuation = false
  private lazy var typing = TypingAssistant(autocorrectionEnabled: false, spelling: makeSpelling())
  // Tests replace the system dictionaries, which a fresh simulator may not have loaded.
  func makeSpelling() -> SpellingDictionary { SystemSpelling() }
  private var typingVocabularyRevision = -1
  private var typingVocabularyCheckedAt = Date.distantPast
  private let suggestions = UIStackView()
  private let addToDictionary = UIButton(type: .system)
  private let undoDictation = UIButton(type: .system)
  private var dictationEdit: DictationEdit?
  private var applyingDictationEdit = false
  private var dictionaryTrailing: NSLayoutConstraint?
  private var capsuleLeading: NSLayoutConstraint?
  private var selectedTerm: String?
  private var selectedScope: String?
  private var selectedDocument: UUID?
  private var dictionaryError: String?
  private var outputPreferenceError: String?
  private var dictionaryContext: KeyboardDictionaryContext?
  private var dictionaryCheckedAt = Date.distantPast
  private var dictionaryRevision = -1
  private var selectedTermSaved = false
  private struct SelectedTextMenuState: Equatable {
    let selection: TextSelectionOwner?
    let context: String?
    let computerMode: Bool
    let language: String
    let enabled: Bool
    let preferences: OutputPreferences
    let catalog: TextActionCatalog
    let rewriteReady: Bool
    let translateReady: Bool
    let dictationMode: String
    let dictationModes: [String]
    let dictationActionID: String
    let toneAllowed: Bool
    let preferencesSupported: Bool
    let dictionaryTitle: String?
    let dictionaryEnabled: Bool
  }
  private var selectedTextMenuState: SelectedTextMenuState?
  private let feedback = HapticFeedback()
  private var activation: UIHostingController<ActivationLink>?
  private var timer: Timer?
  private var operationID: String?
  private var documentID: UUID?
  private var textOperationID: String?
  private var textSelection: TextSelectionOwner?
  private var attached = false
  private var state = DictationSnapshot()

  // The remote input host can ask before loadView, and can propose another size
  // during presentation. Both measurement paths must advertise the same height.
  override var preferredContentSize: CGSize {
    get { CGSize(width: super.preferredContentSize.width, height: keySizing.contentHeight) }
    set { super.preferredContentSize = CGSize(width: newValue.width, height: keySizing.contentHeight) }
  }

  override func loadView() {
    let input = KeyboardInputView(frame: CGRect(x: 0, y: 0, width: 0, height: keySizing.contentHeight), inputViewStyle: .keyboard, layoutHeight: keySizing.contentHeight)
    inputView = input
    // Let the system keyboard material remain visible behind the extension.
    view.backgroundColor = .clear
    view.isOpaque = false
  }

  override func viewDidLoad() {
    super.viewDidLoad()
    // Public API disables the OS dictation action. iOS owns its bottom-bar icon.
    hasDictationKey = true
    status.font = .systemFont(ofSize: 15, weight: .semibold)
    status.accessibilityIdentifier = "clarify.keyboard.status"
    detail.font = .systemFont(ofSize: 11); detail.textColor = .secondaryLabel
    detail.accessibilityIdentifier = "clarify.keyboard.detail"
    detail.numberOfLines = 1; detail.lineBreakMode = .byTruncatingTail
    mic.backgroundColor = .label; mic.layer.cornerRadius = 22
    mic.isAccessibilityElement = true; mic.accessibilityTraits = .button
    mic.accessibilityIdentifier = "clarify.keyboard.record"
    mic.accessibilityLabel = L("Gravar")
    mic.accessibilityHint = L("Toque para começar o ditado.")
    mic.onAction = { [weak self] action in self?.send(action) }
    mic.addSubview(glyph); glyph.translatesAutoresizingMaskIntoConstraints = false
    detailTop = detail.topAnchor.constraint(equalTo: status.bottomAnchor, constant: 3)
    detailCenter = detail.centerYAnchor.constraint(equalTo: mic.centerYAnchor)
    detailTrailing = detail.trailingAnchor.constraint(equalTo: insert.leadingAnchor, constant: -4)
    errorTrailing = detail.trailingAnchor.constraint(equalTo: mic.leadingAnchor, constant: -8)
    NSLayoutConstraint.activate([
      glyph.leadingAnchor.constraint(equalTo: mic.leadingAnchor), glyph.trailingAnchor.constraint(equalTo: mic.trailingAnchor),
      glyph.topAnchor.constraint(equalTo: mic.topAnchor), glyph.bottomAnchor.constraint(equalTo: mic.bottomAnchor)
    ])
    insert.setTitle(L("Inserir"), for: .normal)
    insert.isHidden = true; cancel.isHidden = true
    insert.titleLabel?.font = .systemFont(ofSize: 13, weight: .medium)
    insert.addTarget(self, action: #selector(insertResult), for: .touchUpInside)
    cancel.setImage(UIImage(systemName: "xmark"), for: .normal); cancel.accessibilityLabel = L("Cancelar gravação")
    cancel.tintColor = .label
    cancel.accessibilityIdentifier = "clarify.keyboard.cancel"
    cancel.addAction(UIAction { [weak self] _ in self?.cancelRecording() }, for: .touchUpInside)
    keys.previewContainer = view
    keys.onKeyPress = { [weak self] in self?.feedback.pressKey() }
    keys.onPrepareCursor = { [weak self] in
      guard let self, self.attached else { return }
      self.typing.prepareCursor(in: self.textDocumentProxy)
    }
    keys.onMoveCursor = { [weak self] offset in
      guard let self, self.attached, !self.keys.isHidden else { return false }
      self.dictationEdit = nil
      let accepted = self.typing.moveCursor(offset, in: self.textDocumentProxy)
      self.updateCapitalization(); self.updateSuggestions()
      return accepted
    }
    keys.onEndCursor = { [weak self] in self?.typing.endCursor() }
    keys.onInsert = { [weak self] text in
      guard let self = self else { return }
      self.dictationEdit = nil
      self.typing.insert(text, into: self.textDocumentProxy); self.updateCapitalization(); self.updateSuggestions()
    }
    keys.onDelete = { [weak self] in
      guard let self = self else { return }
      self.dictationEdit = nil
      self.typing.delete(in: self.textDocumentProxy); self.updateCapitalization(); self.updateSuggestions()
    }
    keys.onNextKeyboard = { [weak self] button, event in
      if let event = event { self?.handleInputModeList(from: button, with: event) }
      else { self?.advanceToNextInputMode() }
    }
    suggestions.axis = .horizontal; suggestions.distribution = .fillEqually
    suggestions.clipsToBounds = true
    suggestions.accessibilityIdentifier = "clarify.keyboard.suggestions"
    addToDictionary.accessibilityIdentifier = "clarify.output-preferences"
    addToDictionary.titleLabel?.font = .systemFont(ofSize: 15, weight: .semibold)
    addToDictionary.titleLabel?.adjustsFontSizeToFitWidth = true
    addToDictionary.titleLabel?.minimumScaleFactor = 0.75
    addToDictionary.setPreferredSymbolConfiguration(UIImage.SymbolConfiguration(pointSize: 16, weight: .regular), forImageIn: .normal)
    addToDictionary.imageEdgeInsets = UIEdgeInsets(top: 0, left: 10, bottom: 0, right: -10)
    addToDictionary.layer.cornerRadius = 22
    addToDictionary.showsMenuAsPrimaryAction = true
    addToDictionary.setContentHuggingPriority(UILayoutPriority(999), for: .horizontal)
    addToDictionary.setContentCompressionResistancePriority(UILayoutPriority(999), for: .horizontal)
    undoDictation.accessibilityIdentifier = "clarify.undo-dictation"
    undoDictation.setPreferredSymbolConfiguration(UIImage.SymbolConfiguration(pointSize: 22, weight: .medium), forImageIn: .normal)
    undoDictation.tintColor = .label; undoDictation.isHidden = true
    undoDictation.addAction(UIAction { [weak self] _ in self?.toggleDictationEdit() }, for: .touchUpInside)
    for element in [status, detail, mic, insert, keys, suggestions, addToDictionary, undoDictation] {
      element.translatesAutoresizingMaskIntoConstraints = false; view.addSubview(element)
    }
    NSLayoutConstraint.activate([
      mic.topAnchor.constraint(equalTo: view.topAnchor, constant: 7), mic.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -10),
      mic.widthAnchor.constraint(equalToConstant: 44), mic.heightAnchor.constraint(equalToConstant: 44),
      status.topAnchor.constraint(equalTo: view.topAnchor, constant: 10), status.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 12),
      status.trailingAnchor.constraint(lessThanOrEqualTo: insert.leadingAnchor, constant: -4),
      detailTop!, detail.leadingAnchor.constraint(equalTo: status.leadingAnchor), detailTrailing!,
      detail.heightAnchor.constraint(lessThanOrEqualToConstant: 44),
      insert.centerYAnchor.constraint(equalTo: mic.centerYAnchor), insert.trailingAnchor.constraint(equalTo: mic.leadingAnchor, constant: -4),
      insert.widthAnchor.constraint(equalToConstant: 48),
      keys.topAnchor.constraint(equalTo: view.topAnchor, constant: 58), keys.heightAnchor.constraint(equalToConstant: keySizing.gridHeight),
      keys.leadingAnchor.constraint(equalTo: view.leadingAnchor), keys.trailingAnchor.constraint(equalTo: view.trailingAnchor),
      suggestions.leadingAnchor.constraint(equalTo: addToDictionary.trailingAnchor, constant: 4),
      suggestions.trailingAnchor.constraint(equalTo: mic.leadingAnchor, constant: -8),
      suggestions.topAnchor.constraint(equalTo: view.topAnchor, constant: 7),
      suggestions.heightAnchor.constraint(equalToConstant: 44)
    ])
    NSLayoutConstraint.activate([
      undoDictation.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 10),
      undoDictation.centerYAnchor.constraint(equalTo: mic.centerYAnchor),
      undoDictation.widthAnchor.constraint(equalToConstant: 44), undoDictation.heightAnchor.constraint(equalToConstant: 44)
    ])
    dictionaryTrailing = addToDictionary.trailingAnchor.constraint(lessThanOrEqualTo: mic.leadingAnchor, constant: -8)
    capsuleLeading = addToDictionary.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 10)
    NSLayoutConstraint.activate([
      capsuleLeading!,
      dictionaryTrailing!, addToDictionary.centerYAnchor.constraint(equalTo: mic.centerYAnchor),
      addToDictionary.heightAnchor.constraint(equalToConstant: 44)
    ])
    let host = UIHostingController(rootView: ActivationLink { [weak self] in await self?.activationURL() })
    if #available(iOS 16.4, *) { host.safeAreaRegions = [] }
    addChild(host); view.addSubview(host.view); host.didMove(toParent: self)
    host.view.backgroundColor = .clear; host.view.translatesAutoresizingMaskIntoConstraints = false
    NSLayoutConstraint.activate([
      host.view.trailingAnchor.constraint(equalTo: mic.trailingAnchor), host.view.centerYAnchor.constraint(equalTo: mic.centerYAnchor),
      host.view.widthAnchor.constraint(equalToConstant: 118), host.view.heightAnchor.constraint(equalToConstant: 44)
    ])
    activation = host
    configureRecordingPanel()
    requestSupplementaryLexicon { [weak self] lexicon in
      DispatchQueue.main.async { [weak self] in
        self?.typing.protect(lexicon); self?.updateSuggestions()
      }
    }
  }
  override func viewDidLayoutSubviews() {
    super.viewDidLayoutSubviews()
    ClarifyKeyboardHeightDidLayout(self)
    if keys.needsGlobe != needsInputModeSwitchKey {
      UIView.performWithoutAnimation { keys.needsGlobe = needsInputModeSwitchKey; keys.rebuild(); keys.layoutIfNeeded() }
    }
  }
  override func viewDidAppear(_ animated: Bool) {
    super.viewDidAppear(animated)
    updateInputTraits()
    ClarifyKeyboardHeightDidAppear(self)
  }
  override func textDidChange(_ textInput: UITextInput?) {
    super.textDidChange(textInput)
    updateInputTraits()
    // Context is used only locally for casing; it is never saved or sent to Groq.
    updateCapitalization()
    updateSuggestions()
  }
  private func updateInputTraits() {
    let numeric = textDocumentProxy.keyboardType == .numbersAndPunctuation
    if requestedNumbersAndPunctuation != numeric {
      requestedNumbersAndPunctuation = numeric
      keys.model.page = numeric ? .numbers : .letters
      keys.rebuild()
    }
    // UIKit updates the controller's appearance traits even when the proxy's
    // keyboardAppearance still describes the previous host appearance.
    // Let the view inherit those traits instead of pinning it to stale data.
    let returnType = textDocumentProxy.returnKeyType ?? .default
    if keys.returnType != returnType { keys.returnType = returnType; keys.rebuild() }
    updateReturnAvailability()
  }
  private func updateReturnAvailability() {
    keys.returnEnabled = textDocumentProxy.enablesReturnKeyAutomatically != true || textDocumentProxy.hasText
  }
  private func updateCapitalization() {
    let proxy = textDocumentProxy
    guard !keys.model.shiftIsManual else { return }
    let type = proxy.autocapitalizationType ?? .sentences
    let next: KeyboardState.Shift
    switch type {
    case .none: next = .off
    case .allCharacters: next = .caps
    default:
      // An empty host field may expose nil context. Do not mistake unavailable
      // context in a nonempty field for the beginning of a sentence.
      guard let context = proxy.documentContextBeforeInput ?? (proxy.hasText ? nil : "") else { return }
      next = ((type == .sentences && KeyboardState.startsSentence(after: context)) ||
       (type == .words && (context.isEmpty || context.last?.isWhitespace == true)) ? .once : .off)
    }
    if keys.model.shift != next { keys.model.shift = next; keys.rebuild() }
  }
  override func selectionDidChange(_ textInput: UITextInput?) {
    super.selectionDidChange(textInput)
    updateInputTraits()
    updateCapitalization()
    updateSuggestions()
  }
  override func viewWillAppear(_ animated: Bool) {
    super.viewWillAppear(animated); attached = true; updateInputTraits(); feedback.prepare(); refreshFromStore(); updateCapitalization(); updateSuggestions(); timer?.invalidate()
    timer = Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { [weak self] _ in self?.refreshFromStore() }
  }
  override func viewDidDisappear(_ animated: Bool) {
    super.viewDidDisappear(animated); attached = false; timer?.invalidate(); timer = nil
    keys.cancelAllPresses()
    waveform.update(level: 0, recording: false)
    dictationEdit = nil; undoDictation.isHidden = true
    invalidateActivationSource()
    typing.reset()
    suggestions.arrangedSubviews.forEach { $0.removeFromSuperview() }
    // A tapped recording continues while switching apps/keyboards. Publication
    // still requires the original attached document or an explicit Insert tap.
    ClarifyKeyboardHeightDidDisappear(self)
  }
  deinit { timer?.invalidate() }
  private func send(_ action: String) {
    guard hasFullAccess, let store else { return }
    // Cancel preserves intent for the operation this controller already owns.
    guard action == "cancel" || state.isLive else { return }
    let id: String
    let retryOf = action == "retry" ? state.operationID : nil
    if action == "start" || action == "retry" {
      if action == "retry", !state.canRetryRecording { return }
      textOperationID = nil; textSelection = nil
      guard !state.phase.busy, recordingRequest.action == nil else { return }
      id = UUID().uuidString
    } else {
      guard let current = operationID else { return }; id = current
      if action == "finish" {
        guard state.operationID == id, [.recording, .locked].contains(state.phase) else { return }
      }
    }
    guard recordingRequest.submit(action, operationID: id, now: Date().timeIntervalSince1970) else { return }
    if action == "start" || action == "retry" {
      let ownsDocument = operationID == retryOf && documentID == textDocumentProxy.documentIdentifier
      dictationEdit = nil; recordingError = nil
      operationID = id; documentID = action == "start" ? textDocumentProxy.documentIdentifier : ownsDocument ? documentID : nil
    }
    do { try store.send(action, operationID: id, context: state.processingContext, retryOfOperationID: retryOf); if action != "retry" { feedback.record(action) } }
    catch { recordingRequest.reset(); recordingError = L("Abra o Clarify para configurar o teclado.") }
    refreshFromStore()
  }
  private func currentTextSelection() -> TextSelectionOwner? {
    let proxy = textDocumentProxy
    guard proxy.isSecureTextEntry != true, let text = proxy.selectedText,
      !text.contains("\0"), !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
      text.utf8.count <= (state.computerMode ? 32_768 : 16_000) else { return nil }
    return TextSelectionOwner(document: proxy.documentIdentifier, text: text,
      before: proxy.documentContextBeforeInput, after: proxy.documentContextAfterInput)
  }
  func processSelection(_ action: String, language: String, savedAction: TextActionDescriptor? = nil, outputPreferences: OutputPreferences? = nil) {
    guard attached, hasFullAccess, state.isLive, state.configured, !state.phase.busy,
      recordingRequest.action == nil, let store, let selection = currentTextSelection() else { return }
    let id = UUID().uuidString
    guard recordingRequest.submit("start", operationID: id, now: Date().timeIntervalSince1970) else { return }
    do {
      let preferences = try outputPreferences ?? store.setOutputPreference("language", value: language)
      try store.send(action, operationID: id, context: state.processingContext, text: selection.text, language: language,
        actionID: savedAction?.id, actionRevision: savedAction?.revision, preferences: preferences)
      operationID = id; documentID = selection.document
      textOperationID = id; textSelection = selection; dictationEdit = nil
      feedback.type()
    } catch { recordingRequest.reset(); recordingError = L("Abra o Clarify para configurar o teclado.") }
  }
  private func isCancelled(_ id: String?) -> Bool {
    recordingRequest.isCancelled(id) || store?.isCancelled(id) == true
  }
  // The lifecycle and timer share this state refresh. It does not simulate a
  // UIKit appearance transition when a snapshot or microphone meter changes.
  func refreshFromStore() {
    let autocorrect = store?.keyboardAutocorrectEnabled() ?? false
    if typing.autocorrectionEnabled != autocorrect {
      typing.autocorrectionEnabled = autocorrect
      updateSuggestions()
    }
    let previousContext = state.processingContext
    state = store?.snapshot() ?? DictationSnapshot()
    if previousContext != state.processingContext {
      dismissedError = nil
      operationID = nil; documentID = nil; textOperationID = nil; textSelection = nil; recordingRequest.reset()
    }
    let requestTimedOut = recordingRequest.observe(state, now: Date().timeIntervalSince1970)
    if requestTimedOut { recordingError = L("O ditado não iniciou. Tente novamente.") }
    if state.phase.busy || !state.isLive { recordingError = nil }
    if state.isLive, state.phase.busy, operationID != state.operationID {
      // A recreated extension can stop/cancel the clip but cannot claim its
      // original document. The explicit Insert action remains available later.
      operationID = state.operationID; documentID = nil; recordingRequest.reset()
    }
    let available = hasFullAccess && state.configured
    activation?.view.isHidden = !hasFullAccess || state.isLive
    mic.isEnabled = available && state.isLive && !state.phase.busy && recordingRequest.action == nil
    insert.isHidden = !canInsertResult
    if !hasFullAccess {
      status.text = L("Ative o Acesso Total"); detail.text = L("Ajustes > Geral > Teclado > Clarify")
    } else if state.isLive, state.phase == .error {
      status.text = L("Não foi possível concluir"); detail.text = state.message
    } else if !state.configured {
      status.text = state.computerMode ? L("Conecte seu computador") : L("Entre no Clarify")
      detail.text = L("Abra o Clarify para configurar.")
    } else if !state.isLive {
      status.text = L("Ative o microfone"); detail.text = L("Toque em Começar.")
    } else {
      status.text = nil; detail.text = recordingError
    }
    updateToolbar()
    updateRecordingPanel()
    if attached, state.phase == .ready, let id = operationID, state.operationID == id,
       !isCancelled(id), documentID == textDocumentProxy.documentIdentifier,
       store?.receipt() != id { insertResult() }
  }
  private func configureRecordingPanel() {
    recordingPanel.accessibilityIdentifier = "clarify.keyboard.recording-panel"
    recordingPanel.backgroundColor = .clear; recordingPanel.isOpaque = false
    recordingPanel.isHidden = true
    recordingStatus.font = .preferredFont(forTextStyle: .subheadline)
    recordingStatus.textAlignment = .center; recordingStatus.textColor = .secondaryLabel
    recordingStatus.adjustsFontForContentSizeCategory = true
    recordingStatus.adjustsFontSizeToFitWidth = true; recordingStatus.minimumScaleFactor = 0.75
    recordingStatus.accessibilityIdentifier = "clarify.keyboard.recording-status"
    recordingStatus.numberOfLines = 2
    finishRecordingButton.backgroundColor = .label; finishRecordingButton.tintColor = .systemBackground
    finishRecordingButton.layer.cornerRadius = 22
    finishRecordingButton.accessibilityIdentifier = "clarify.keyboard.finish"
    finishRecordingButton.accessibilityLabel = L("Finalizar gravação")
    finishRecordingButton.addAction(UIAction { [weak self] _ in self?.finishRecording() }, for: .touchUpInside)
    cancel.isHidden = false
    cancel.backgroundColor = .tertiarySystemFill; cancel.layer.cornerRadius = 22
    globe.setImage(UIImage(systemName: "globe"), for: .normal); globe.tintColor = .label
    globe.accessibilityIdentifier = "clarify.keyboard.recording-globe"
    globe.accessibilityLabel = L("Próximo teclado")
    globe.addTarget(self, action: #selector(nextRecordingKeyboard(_:event:)), for: .allTouchEvents)
    processingSpinner.color = .systemBackground; processingSpinner.hidesWhenStopped = true
    retryRecordingButton.setImage(UIImage(systemName: "arrow.clockwise"), for: .normal)
    retryRecordingButton.backgroundColor = .secondarySystemFill; retryRecordingButton.layer.cornerRadius = 22
    retryRecordingButton.accessibilityIdentifier = "clarify.keyboard.retry"
    retryRecordingButton.accessibilityLabel = L("Tentar transcrição novamente")
    retryRecordingButton.addAction(UIAction { [weak self] _ in self?.send("retry") }, for: .touchUpInside)
    view.addSubview(recordingPanel); recordingPanel.translatesAutoresizingMaskIntoConstraints = false
    for element in [cancel, finishRecordingButton, retryRecordingButton, waveform, recordingStatus, globe] {
      recordingPanel.addSubview(element); element.translatesAutoresizingMaskIntoConstraints = false
    }
    finishRecordingButton.addSubview(processingSpinner); processingSpinner.translatesAutoresizingMaskIntoConstraints = false
    recordingStatusTop = recordingStatus.topAnchor.constraint(equalTo: waveform.bottomAnchor, constant: 12)
    errorStatusTop = recordingStatus.topAnchor.constraint(equalTo: recordingPanel.topAnchor, constant: 76)
    NSLayoutConstraint.activate([
      recordingPanel.leadingAnchor.constraint(equalTo: view.leadingAnchor), recordingPanel.trailingAnchor.constraint(equalTo: view.trailingAnchor),
      recordingPanel.topAnchor.constraint(equalTo: view.topAnchor), recordingPanel.bottomAnchor.constraint(equalTo: view.topAnchor, constant: keySizing.contentHeight),
      cancel.leadingAnchor.constraint(equalTo: recordingPanel.leadingAnchor, constant: 10), cancel.topAnchor.constraint(equalTo: recordingPanel.topAnchor, constant: 7),
      cancel.widthAnchor.constraint(equalToConstant: 44), cancel.heightAnchor.constraint(equalToConstant: 44),
      finishRecordingButton.trailingAnchor.constraint(equalTo: recordingPanel.trailingAnchor, constant: -10), finishRecordingButton.topAnchor.constraint(equalTo: cancel.topAnchor),
      finishRecordingButton.widthAnchor.constraint(equalToConstant: 44), finishRecordingButton.heightAnchor.constraint(equalToConstant: 44),
      retryRecordingButton.trailingAnchor.constraint(equalTo: finishRecordingButton.trailingAnchor),
      retryRecordingButton.topAnchor.constraint(equalTo: finishRecordingButton.topAnchor),
      retryRecordingButton.widthAnchor.constraint(equalToConstant: 44), retryRecordingButton.heightAnchor.constraint(equalToConstant: 44),
      processingSpinner.centerXAnchor.constraint(equalTo: finishRecordingButton.centerXAnchor), processingSpinner.centerYAnchor.constraint(equalTo: finishRecordingButton.centerYAnchor),
      waveform.centerXAnchor.constraint(equalTo: recordingPanel.centerXAnchor), waveform.centerYAnchor.constraint(equalTo: recordingPanel.centerYAnchor, constant: -16),
      waveform.widthAnchor.constraint(equalToConstant: 144), waveform.heightAnchor.constraint(equalToConstant: 56),
      recordingStatusTop!, recordingStatus.centerXAnchor.constraint(equalTo: recordingPanel.centerXAnchor),
      recordingStatus.leadingAnchor.constraint(greaterThanOrEqualTo: recordingPanel.leadingAnchor, constant: 20), recordingStatus.trailingAnchor.constraint(lessThanOrEqualTo: recordingPanel.trailingAnchor, constant: -20),
      recordingStatus.bottomAnchor.constraint(lessThanOrEqualTo: recordingPanel.bottomAnchor, constant: -58),
      globe.leadingAnchor.constraint(equalTo: cancel.leadingAnchor), globe.bottomAnchor.constraint(equalTo: recordingPanel.bottomAnchor, constant: -6),
      globe.widthAnchor.constraint(equalToConstant: 44), globe.heightAnchor.constraint(equalToConstant: 44)
    ])
  }
  private func updateRecordingPanel() {
    let pending = recordingRequest.action
    // A saved audio interruption must not cover the keys after the session ends.
    let error = pending != "retry" && (outputPreferenceError != nil || (state.isLive && state.phase == .error && state.message != nil && dismissedError != errorIdentity))
    let visible = hasFullAccess && ((state.isLive && (state.phase.busy || pending != nil)) || error)
    let recording = [.recording, .locked].contains(state.phase) && pending != "cancel"
    let processing = [.transcribing, .rewriting].contains(state.phase) || pending == "finish" || pending == "retry"
    retryRecordingButton.isHidden = !error || outputPreferenceError != nil || !state.canRetryRecording
    retryRecordingButton.isEnabled = pending == nil
    finishRecordingButton.isEnabled = recording && pending == nil
    finishRecordingButton.setImage(processing ? nil : UIImage(systemName: "checkmark"), for: .normal)
    finishRecordingButton.alpha = (recording && pending == nil) || processing ? 1 : 0.4
    if processing { processingSpinner.startAnimating() } else { processingSpinner.stopAnimating() }
    cancel.isEnabled = pending != "cancel"
    cancel.accessibilityLabel = error ? L("Fechar") : L("Cancelar gravação")
    cancel.alpha = cancel.isEnabled ? 1 : 0.4
    globe.isHidden = !needsInputModeSwitchKey
    let partial = recording && !processing && !error ? state.livePartial : nil
    let caption = partial.map { String($0.suffix(240)) } ?? (error ? (outputPreferenceError ?? state.message!) : pending == "cancel" ? L("Cancelando…") : pending == "start" ? L("Preparando…") :
      state.phase == .rewriting ? L("Reescrevendo…") : processing ? L("Transcrevendo…") : L("Ouvindo…"))
    recordingStatus.lineBreakMode = partial == nil ? .byTruncatingTail : .byTruncatingHead
    recordingStatus.accessibilityLabel = partial.map { L("Transcrição ao vivo") + ": " + $0 }
    waveform.isHidden = error; finishRecordingButton.isHidden = error
    recordingStatus.numberOfLines = error ? 0 : 2
    if errorStatusTop?.isActive != error {
      (error ? recordingStatusTop : errorStatusTop)?.isActive = false
      (error ? errorStatusTop : recordingStatusTop)?.isActive = true
    }
    if visible, partial == nil, recordingStatus.text != caption, UIAccessibility.isVoiceOverRunning {
      UIAccessibility.post(notification: .announcement, argument: caption)
    }
    recordingStatus.text = caption
    let level = visible && recording && !processing ? store?.audioMeter()?.level(for: state.operationID) ?? 0 : 0
    waveform.update(level: level, recording: attached && visible && recording && !processing)
    if visible != recordingPanelVisible {
      recordingPanelVisible = visible
      let change = { self.recordingPanel.isHidden = !visible; self.keys.isHidden = visible }
      if UIAccessibility.isReduceMotionEnabled || !attached { UIView.performWithoutAnimation(change) }
      else { UIView.transition(with: view, duration: 0.16, options: [.transitionCrossDissolve, .allowUserInteraction], animations: change) }
      if UIAccessibility.isVoiceOverRunning {
        let focus: UIView = visible ? recordingStatus : mic
        UIAccessibility.post(notification: .layoutChanged, argument: focus)
      }
    }
    if visible {
      // These may also be updated by a host selection callback while recording.
      for element in [status, detail, mic, insert, suggestions, undoDictation] { element.isHidden = true }
      activation?.view.isHidden = true
      view.bringSubviewToFront(recordingPanel)
      view.bringSubviewToFront(addToDictionary)
      if error, canInsertResult {
        insert.isHidden = false; view.bringSubviewToFront(insert)
      }
      updateToolbar()
    } else { mic.isHidden = false; updateToolbar() }
  }
  @objc private func finishRecording() { send("finish") }
  @objc private func nextRecordingKeyboard(_ sender: UIButton, event: UIEvent?) {
    if let event { handleInputModeList(from: sender, with: event) } else { advanceToNextInputMode() }
  }
  @objc private func insertResult() {
    guard attached, canInsertResult, let store = store, let text = state.text, !text.isEmpty,
          let id = state.operationID, !isCancelled(id), store.receipt() != id else { return }
    let current = store.snapshot()
    guard current.isLive, current.operationID == id, current.processingContext == state.processingContext,
      !current.phase.busy, current.text == text else { return }
    if state.textOperation, id != textOperationID || textSelection != currentTextSelection() { return }
    // Claim publication before insertion, so repeated polling cannot insert twice.
    do { try store.acknowledge(id) } catch { return }
    let proxy = textDocumentProxy, replaced = textDocumentProxy.selectedText ?? ""
    typing.reset(); dictationEdit = nil; proxy.insertText(text)
    dictationEdit = DictationEdit(text: text, replaced: replaced, proxy: proxy)
    insert.isHidden = true; updateCapitalization(); updateSuggestions()
  }
  private var canInsertResult: Bool {
    guard let id = state.operationID, let store, state.isLive, !state.phase.busy,
      state.text?.isEmpty == false, !isCancelled(id), store.receipt() != id else { return false }
    return !state.textOperation || (textOperationID == id && textSelection == currentTextSelection())
  }
  private func updateSuggestions() {
    updateReturnAvailability()
    if typingVocabularyRevision != state.libraryRevision || Date().timeIntervalSince(typingVocabularyCheckedAt) >= 1 {
      let vocabulary = store?.keyboardDictionary()
      let pending = vocabulary.map { store?.keyboardAdditions(scope: $0.scope).map { $0.1.term } ?? [] } ?? []
      typing.protectVocabulary((vocabulary?.words.filter(\.enabled).map(\.term) ?? []) + pending)
      typingVocabularyRevision = state.libraryRevision; typingVocabularyCheckedAt = Date()
    }
    suggestions.arrangedSubviews.forEach { $0.removeFromSuperview() }
    for suggestion in typing.suggestions(textDocumentProxy) {
      let button = UIButton(type: .system)
      button.setTitle(suggestion.title, for: .normal); button.tintColor = .label
      button.titleLabel?.font = .systemFont(ofSize: 18)
      button.titleLabel?.adjustsFontSizeToFitWidth = true
      button.titleLabel?.minimumScaleFactor = 0.65
      button.accessibilityLabel = suggestion.undo ? L("Desfazer correção: {word}", ["word": suggestion.value]) : L("Usar {word}", ["word": suggestion.value])
      button.addAction(UIAction { [weak self] _ in
        guard let self = self else { return }
        self.dictationEdit = nil
        self.feedback.type(); self.typing.choose(suggestion, in: self.textDocumentProxy); self.updateCapitalization(); self.updateSuggestions()
      }, for: .touchUpInside)
      suggestions.addArrangedSubview(button)
    }
    updateToolbar()
  }
  private func updateToolbar(forceDictionaryRefresh: Bool = false) {
    if state.textOperation, state.phase.busy, let id = textOperationID, state.operationID == id,
      textSelection != currentTextSelection(), recordingRequest.action != "cancel" { send("cancel") }
    let proxy = textDocumentProxy
    let selection = currentTextSelection()
    let term = proxy.isSecureTextEntry == true ? nil : KeyboardSelection.term(proxy.selectedText)
    let document = term == nil ? nil : proxy.documentIdentifier
    let selectionChanged = term != selectedTerm || selectedDocument != document
    if selectionChanged { dictionaryError = nil; dictionaryCheckedAt = .distantPast }
    selectedTerm = term; selectedDocument = document
    let available = !state.phase.busy && recordingRequest.action == nil
    if !state.computerMode, let term,
      selectionChanged || forceDictionaryRefresh || dictionaryRevision != state.libraryRevision || Date().timeIntervalSince(dictionaryCheckedAt) >= 1 {
      dictionaryContext = store?.keyboardDictionary()
      selectedScope = dictionaryContext?.scope
      selectedTermSaved = dictionaryContext.map { store?.isKeyboardTermSaved(term, context: $0) == true } ?? false
      dictionaryRevision = state.libraryRevision; dictionaryCheckedAt = Date()
    }
    if !applyingDictationEdit, let edit = dictationEdit, !edit.isCurrent(proxy) { dictationEdit = nil }
    let showEdit = dictationEdit != nil && available && insert.isHidden
    undoDictation.isHidden = !showEdit
    if let edit = dictationEdit {
      undoDictation.setImage(UIImage(systemName: edit.removed ? "arrow.uturn.forward" : "arrow.uturn.backward"), for: .normal)
      undoDictation.accessibilityLabel = edit.removed ? L("Refazer ditado") : L("Desfazer ditado")
    }
    let preferences = store?.outputPreferences() ?? OutputPreferences()
    let title = preferences.language.flag + " " + (state.toneAllowed ? preferences.style.title : L("Saída do ditado"))
    let wand = selection != nil
    let setupTitle = !hasFullAccess ? L("Ative o Acesso Total") : !state.configured ?
      (state.computerMode ? L("Conecte seu computador") : L("Entre no Clarify")) : nil
    if addToDictionary.configuration?.title != title || addToDictionary.configuration?.subtitle != setupTitle || (addToDictionary.configuration?.image != nil) != wand {
      var configuration = UIButton.Configuration.filled()
      configuration.title = title; configuration.image = wand ? UIImage(systemName: "wand.and.stars") : nil
      configuration.subtitle = setupTitle
      configuration.titleAlignment = .center
      configuration.titleLineBreakMode = .byTruncatingTail
      configuration.imagePlacement = .trailing; configuration.imagePadding = 8
      configuration.contentInsets = NSDirectionalEdgeInsets(top: 0, leading: 12, bottom: 0, trailing: 12)
      configuration.baseBackgroundColor = .label; configuration.baseForegroundColor = .systemBackground
      configuration.cornerStyle = .capsule
      configuration.preferredSymbolConfigurationForImage = UIImage.SymbolConfiguration(pointSize: 14, weight: .regular)
      configuration.titleTextAttributesTransformer = UIConfigurationTextAttributesTransformer { attributes in
        var result = attributes
        result.font = UIFontMetrics(forTextStyle: .subheadline).scaledFont(for: .systemFont(ofSize: 15, weight: .semibold), maximumPointSize: 20)
        return result
      }
      configuration.subtitleTextAttributesTransformer = UIConfigurationTextAttributesTransformer { attributes in
        var result = attributes; result.font = .systemFont(ofSize: 10); return result
      }
      addToDictionary.configuration = configuration
      addToDictionary.titleLabel?.adjustsFontSizeToFitWidth = true
      addToDictionary.titleLabel?.minimumScaleFactor = 0.65
      addToDictionary.semanticContentAttribute = .forceLeftToRight; addToDictionary.tintColor = .label
    }
    addToDictionary.isHidden = false; addToDictionary.isEnabled = hasFullAccess && store != nil
    addToDictionary.accessibilityLabel = L("Saída do ditado") + ": " + preferences.language.title + (state.toneAllowed ? ", " + preferences.style.title : "")
    addToDictionary.accessibilityHint = dictionaryError ?? (wand ? L("Preferências e ações para o texto selecionado.") : L("Altera o idioma e o estilo do próximo ditado."))
    if !hasFullAccess || !state.configured { addToDictionary.accessibilityHint = detail.text }
    let menuState = SelectedTextMenuState(selection: selection, context: state.processingContext,
      computerMode: state.computerMode, language: ClarifyLocale.language,
      enabled: hasFullAccess && state.isLive && state.configured && available,
      preferences: preferences, catalog: state.textActions, rewriteReady: state.legacyRewriteReady, translateReady: state.legacyTranslateReady,
      dictationMode: state.dictationMode, dictationModes: state.dictationModes,
      dictationActionID: state.dictationActionID, toneAllowed: state.toneAllowed,
      preferencesSupported: state.outputPreferencesSupported,
      dictionaryTitle: !state.computerMode && term != nil && selection != nil ? (selectedTermSaved ? L("Salvo") : L("Adicionar ao dicionário")) : nil,
      dictionaryEnabled: hasFullAccess && available && !selectedTermSaved && dictionaryContext != nil)
    if selectedTextMenuState != menuState {
      addToDictionary.menu = outputMenu(menuState); selectedTextMenuState = menuState
    }
    capsuleLeading?.constant = recordingPanelVisible ? 64 : showEdit ? 60 : 10
    dictionaryTrailing?.constant = recordingPanelVisible ? (insert.isHidden ? -8 : -56) : !state.isLive ? -82 : insert.isHidden ? -8 : -56
    // Suggestions use the remaining toolbar width. The existing recording panel
    // also shows complete errors without changing the keyboard's fixed height.
    let showingError = hasFullAccess && state.isLive && state.phase == .error
    suggestions.isHidden = !typing.autocorrectionEnabled || selection != nil || showEdit || !insert.isHidden || !available || showingError || !state.isLive
    status.isHidden = true; detail.isHidden = true
    if showingError { addToDictionary.accessibilityHint = state.message }
    if let outputPreferenceError { addToDictionary.accessibilityHint = outputPreferenceError }
    if recordingPanelVisible {
      for element in [status, detail, mic, suggestions, undoDictation] { element.isHidden = true }
    }
  }
  private func menuIsCurrent(_ captured: SelectedTextMenuState) -> Bool {
    guard selectedTextMenuState == captured, currentTextSelection() == captured.selection,
      store?.snapshot().processingContext == captured.context,
      store?.outputPreferences() == captured.preferences else { return false }
    return true
  }
  private func outputMenu(_ captured: SelectedTextMenuState) -> UIMenu {
    if captured.selection != nil { return selectionMenu(captured) }
    func preference(_ key: String, _ value: String, _ title: String, selected: Bool, enabled: Bool = true) -> UIAction {
      UIAction(title: title, attributes: enabled && (captured.preferencesSupported || value == "auto" || value == "default") ? [] : .disabled, state: selected ? .on : .off) { [weak self] _ in
        guard let self, self.menuIsCurrent(captured), self.hasFullAccess, enabled, captured.preferencesSupported || value == "auto" || value == "default" else { return }
        do {
          _ = try self.store?.setOutputPreference(key, value: value)
          self.outputPreferenceError = nil
        } catch {
          self.outputPreferenceError = L("Não foi possível salvar a preferência de saída. Tente novamente.")
          UIAccessibility.post(notification: .announcement, argument: self.outputPreferenceError)
        }
        self.updateToolbar(); self.updateRecordingPanel()
      }
    }
    let language = UIMenu(title: L("Idioma de saída"), children: OutputLanguage.allCases.map {
      preference("language", $0.rawValue, $0.menuTitle, selected: $0 == captured.preferences.language)
    })
    let styles: [OutputStyle] = [.natural, .formal, .casual]
    var styleChoices: [UIMenuElement] = styles.map {
      preference("style", $0.rawValue, $0.title, selected: $0 == captured.preferences.style, enabled: captured.toneAllowed)
    }
    if [.default, .very_casual, .informal, .organized].contains(captured.preferences.style), captured.preferencesSupported || captured.preferences.style != .default {
      let old = captured.preferences.style
      styleChoices.append(UIAction(title: old.title, attributes: .disabled, state: .on) { _ in })
    }

    func policy(_ mode: String, title: String, saved: TextActionDescriptor? = nil) -> UIAction {
      let supported = captured.dictationModes.contains(mode) && (saved == nil || (saved!.enabled && saved!.ready && (saved!.kind != "translation" || captured.preferences.language != .auto)))
      return UIAction(title: title, attributes: captured.enabled && supported ? [] : .disabled,
        state: captured.dictationMode == mode && (saved == nil || captured.dictationActionID == saved!.id) ? .on : .off) { [weak self] _ in
        guard let self, self.menuIsCurrent(captured), supported, captured.enabled else { return }
        do {
          try self.store?.send("dictation_policy", operationID: UUID().uuidString, context: captured.context,
            text: mode, language: captured.preferences.language.rawValue, actionID: saved?.id, actionRevision: saved?.revision)
        } catch { self.outputPreferenceError = error.localizedDescription; self.updateToolbar() }
      }
    }
    if !captured.preferencesSupported {
      styleChoices.append(preference("style", "default", L("Padrão"), selected: captured.preferences.style == .default))
    }
    let automaticActionOff = policy("clarity", title: L("Não aplicar ação automaticamente"))
    automaticActionOff.state = captured.dictationMode == "action" ? .off : .on
    var automaticChoices: [UIMenuElement] = [automaticActionOff]
    if captured.dictationMode == "action", let selected = captured.catalog.actions.first(where: {
      $0.id == captured.dictationActionID && $0.kind == "translation"
    }) {
      automaticChoices.append(UIAction(title: selected.name, attributes: .disabled, state: .on) { _ in })
    }
    automaticChoices += captured.catalog.actions.filter { $0.enabled && $0.kind != "translation" }.map {
      policy("action", title: $0.name, saved: $0)
    }
    let automaticAction = UIMenu(title: L("Aplicar ação de texto"), children: automaticChoices)
    let output: [UIMenuElement] = [language, UIMenu(title: L("Tom"), children: styleChoices), automaticAction]
    var groups: [UIMenuElement] = [UIMenu(title: L("Saída do ditado"), options: .displayInline, children: output)]
    if !captured.preferencesSupported, captured.preferences.language != .auto || captured.preferences.style != .default {
      groups.append(UIAction(title: L("Atualize o serviço para usar estas preferências de saída."), attributes: .disabled) { _ in })
    }
    return UIMenu(children: groups)
  }
  private func selectionMenu(_ captured: SelectedTextMenuState) -> UIMenu {
    // Quick edits use only the advertised default definition. A deleted or
    // unavailable default must not silently select another saved prompt.
    func definition(_ id: String, kind: String) -> TextActionDescriptor? {
      captured.catalog.actions.first { $0.id == id && $0.kind == kind && $0.enabled && $0.ready }
    }
    let rewrite = definition("rewrite", kind: "rewrite")
    let translation = definition("translation", kind: "translation")
    let legacy = captured.catalog.status == .unsupported
    func choice(_ title: String, action: String, language: String, saved: TextActionDescriptor? = nil,
      style: OutputStyle? = nil, enabled: Bool) -> UIAction {
      UIAction(title: title, attributes: enabled && captured.enabled ? [] : .disabled) { [weak self] _ in
        guard let self, self.menuIsCurrent(captured), captured.enabled, enabled, self.hasFullAccess else { return }
        let preferences = style.map { OutputPreferences(language: .auto, style: $0) }
        self.processSelection(saved == nil ? action : "text_action", language: language, savedAction: saved, outputPreferences: preferences)
      }
    }
    let languageChoices: [UIMenuElement] = OutputLanguage.allCases.filter { $0 != .auto }.map {
      choice($0.menuTitle, action: "translate", language: $0.rawValue, saved: translation,
        enabled: translation != nil || (legacy && captured.translateReady))
    }
    let tones: [OutputStyle] = [.natural, .formal, .casual]
    let toneChoices: [UIMenuElement] = tones.map {
      choice($0.title, action: "rewrite", language: "auto", saved: rewrite, style: $0,
        enabled: captured.preferencesSupported && (rewrite != nil || (legacy && captured.rewriteReady)))
    }
    var actions: [UIMenuElement] = []
    if captured.catalog.status == .ready {
      for saved in captured.catalog.actions {
        if saved.kind == "translation" {
          actions.append(UIMenu(title: saved.name, children: OutputLanguage.allCases.filter { $0 != .auto }.map {
            choice($0.menuTitle, action: "translate", language: $0.rawValue, saved: saved, enabled: saved.enabled && saved.ready)
          }))
        } else {
          actions.append(choice(saved.name, action: "rewrite", language: captured.preferences.language.rawValue,
            saved: saved, enabled: saved.enabled && saved.ready))
        }
      }
      if actions.isEmpty { actions.append(UIAction(title: L("Nenhuma ação salva."), attributes: .disabled) { _ in }) }
      if captured.catalog.actions.isEmpty || captured.catalog.actions.contains(where: { !$0.enabled || !$0.ready }) {
        actions.append(UIAction(title: L("Atualize as ações no Clarify."), attributes: .disabled) { _ in })
      }
    } else if legacy {
      actions.append(choice(L("Reescrever"), action: "rewrite", language: captured.preferences.language.rawValue, enabled: captured.rewriteReady))
    } else { actions.append(UIAction(title: L("Atualize as ações no Clarify."), attributes: .disabled) { _ in }) }
    var output: [UIMenuElement] = [UIMenu(title: L("Traduzir"), children: languageChoices),
      UIMenu(title: L("Alterar tom"), children: toneChoices), UIMenu(title: L("Executar ação"), children: actions)]
    if let title = captured.dictionaryTitle {
      output.append(UIAction(title: title, image: UIImage(systemName: selectedTermSaved ? "checkmark" : "plus"),
        attributes: captured.dictionaryEnabled ? [] : .disabled) { [weak self] _ in
        guard let self, self.menuIsCurrent(captured) else { return }; self.saveSelectedTerm()
      })
    }
    return UIMenu(children: [UIMenu(title: L("Texto selecionado"), options: .displayInline, children: output)])
  }
  private func toggleDictationEdit() {
    guard !state.phase.busy, !applyingDictationEdit, var edit = dictationEdit else { return }
    applyingDictationEdit = true
    dictationEdit = edit.toggle(in: textDocumentProxy) ? edit : nil
    applyingDictationEdit = false
    typing.reset(); feedback.type(); updateCapitalization(); updateSuggestions()
  }
  func saveSelectedTerm() {
    guard !state.computerMode else { return }
    guard let term = selectedTerm, let scope = selectedScope, let store,
          hasFullAccess, selectedDocument == textDocumentProxy.documentIdentifier,
          term == KeyboardSelection.term(textDocumentProxy.selectedText), !state.phase.busy else { updateToolbar(); return }
    do {
      try store.addKeyboardTerm(term, scope: scope); dictionaryError = nil
      // Protect a durable keyboard addition before the next key, including
      // hosts that do not send a selection-change callback after the save.
      typingVocabularyCheckedAt = .distantPast; updateSuggestions(); feedback.type()
    }
    catch { dictionaryError = error.localizedDescription; UIAccessibility.post(notification: .announcement, argument: dictionaryError) }
    updateToolbar(forceDictionaryRefresh: true)
  }
  private var errorIdentity: String { (state.operationID ?? "") + "|" + (state.message ?? "") }
  @objc private func cancelRecording() {
    if outputPreferenceError != nil { outputPreferenceError = nil; updateRecordingPanel(); return }
    if state.phase == .error, recordingRequest.action == nil { dismissedError = errorIdentity; updateRecordingPanel(); return }
    send("cancel")
  }
}
