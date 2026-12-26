import UIKit
import SwiftUI
#if SWIFT_PACKAGE
import KeyboardHostSupport
#endif

final class KeyboardInputView: UIInputView, UIInputViewAudioFeedback {
  static var contentHeight: CGFloat { KeyboardKeySizing.current.contentHeight }
  // Measured behind the keys of the iOS 27 system keyboard.
  static let material = UIColor {
    $0.userInterfaceStyle == .dark ? UIColor(white: 32.0 / 255, alpha: 1)
      : UIColor(red: 226.0 / 255, green: 227.0 / 255, blue: 232.0 / 255, alpha: 1)
  }
  // It changes only when the phone turns. UIKit sends the new height to the host
  // when it differs from the last size that UIKit measured without our overrides.
  var layoutHeight: CGFloat {
    didSet {
      guard oldValue != layoutHeight else { return }
      _ = super.systemLayoutSizeFitting(bounds.size, withHorizontalFittingPriority: .fittingSizeLevel, verticalFittingPriority: .fittingSizeLevel)
      heightConstraint.constant = layoutHeight; invalidateIntrinsicContentSize()
    }
  }
  private lazy var heightConstraint = heightAnchor.constraint(equalToConstant: layoutHeight)
  var enableInputClicksWhenVisible: Bool { true }
  weak var keys: KeyGridView?
  weak var suggestions: UIView?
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
    heightConstraint.isActive = true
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
  // Right after a key, the reach of the top row also crosses the toolbar.
  override func hitTest(_ point: CGPoint, with event: UIEvent?) -> UIView? {
    let hit = super.hitTest(point, with: event)
    guard let hit, let keys, !keys.isHidden else { return hit }
    let reach = keys.reach(at: event?.timestamp ?? keys.uptime())
    guard (keys.frame.minY - reach..<keys.frame.minY).contains(point.y) else { return hit }
    // UIKit has its own views behind the controls, and these would take the touch.
    let isTool = hit is UIControl && suggestions.map { hit.isDescendant(of: $0) } != true
    return isTool && reach <= 4 ? hit : keys
  }
  // The window can hold back touches near the screen edges for the system
  // gestures. That delay makes the outer keys feel late.
  override func didMoveToWindow() {
    super.didMoveToWindow()
    window?.gestureRecognizers?.forEach { $0.delaysTouchesBegan = false }
  }
}

final class RecordControl: UIButton {
  var onAction: ((String) -> Void)?
  override init(frame: CGRect) {
    super.init(frame: frame)
    addAction(UIAction { [weak self] _ in self?.startRecording() }, for: .touchUpInside)
  }
  required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }
  override var isHighlighted: Bool {
    didSet {
      guard oldValue != isHighlighted else { return }
      let pressed = isHighlighted
      UIView.animate(withDuration: pressed ? 0.07 : 0.14, delay: 0,
        options: [.allowUserInteraction, .beginFromCurrentState, .curveEaseOut]) {
        self.alpha = pressed ? 0.72 : 1
        self.transform = pressed && !UIAccessibility.isReduceMotionEnabled ? CGAffineTransform(scaleX: 0.94, y: 0.94) : .identity
      }
    }
  }
  @objc private func startRecording() { if isEnabled && !isHidden { onAction?("start") } }
  override func accessibilityActivate() -> Bool {
    guard isEnabled, !isHidden else { return false }
    startRecording(); return true
  }
}

// One word of the suggestion row. A box marks the word that Space inserts and a
// word below a finger. The look was measured on the iOS 27 system keyboard.
final class SuggestionButton: UIButton {
  static let lineColor = tint(light: 0.066, dark: 0.08)
  private static func tint(light: CGFloat, dark: CGFloat) -> UIColor {
    UIColor { $0.userInterfaceStyle == .dark ? UIColor(white: 1, alpha: dark) : UIColor(white: 0, alpha: light) }
  }
  private let box = UIView()
  var onMark: (() -> Void)?
  var isPending = false { didSet { if oldValue != isPending { showMark() } } }
  override var isHighlighted: Bool { didSet { if oldValue != isHighlighted { showMark() } } }
  var isMarked: Bool { !box.isHidden }
  override init(frame: CGRect) {
    super.init(frame: frame)
    titleLabel?.font = UIFontMetrics(forTextStyle: .body).scaledFont(for: .systemFont(ofSize: 17), maximumPointSize: 24)
    titleLabel?.adjustsFontSizeToFitWidth = true
    titleLabel?.minimumScaleFactor = 0.8
    // The end tells long forms of a word apart.
    titleLabel?.lineBreakMode = .byTruncatingHead
    contentEdgeInsets = UIEdgeInsets(top: 0, left: 4, bottom: 0.7, right: 4)
    box.backgroundColor = UIColor { UIColor(white: 1, alpha: $0.userInterfaceStyle == .dark ? 0.37 : 0.34) }
    box.layer.cornerRadius = 19; box.layer.cornerCurve = .continuous; box.layer.zPosition = -1
    box.isUserInteractionEnabled = false
    addSubview(box)
    showMark()
  }
  required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }
  override func layoutSubviews() {
    super.layoutSubviews()
    box.frame = CGRect(x: 0, y: bounds.midY - 19, width: bounds.width, height: 38)
  }
  private func showMark() {
    box.isHidden = !isPending && !isHighlighted
    let color = isMarked ? Self.tint(light: 0.82, dark: 1) : Self.tint(light: 0.67, dark: 0.58)
    setTitleColor(color, for: .normal); setTitleColor(color, for: .highlighted)
    accessibilityTraits = isPending ? [.button, .selected] : .button
    onMark?()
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
    for (index, bar) in bars.enumerated() {
      let distance = abs(CGFloat(index) - 5.5)
      bar.backgroundColor = UIColor.label.withAlphaComponent(1 - distance * 0.075)
      bar.layer.cornerRadius = 2
      addSubview(bar)
    }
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
        .frame(maxWidth: .infinity).frame(height: 40)
        .background(Color(uiColor: .label), in: Capsule())
        .frame(height: 44).contentShape(Rectangle())
    }.buttonStyle(.plain).disabled(opening).accessibilityLabel(L("Começar no Clarify"))
      .accessibilityIdentifier("clarify.keyboard.start")
      .accessibilityHint(L("Abre o Clarify para ativar o microfone."))
      .onDisappear { launchTask?.cancel(); launchTask = nil; opening = false }
  }
}

class KeyboardViewController: UIInputViewController {
  var store = SharedState()
  private let mic = RecordControl()
  // Every toolbar control draws at 40 points inside a 44-point tap target.
  private static let toolbarInset: CGFloat = 2
  private static func recordingButton(symbol: String, pointSize: CGFloat) -> UIButton.Configuration {
    var configuration = UIButton.Configuration.filled()
    configuration.image = UIImage(systemName: symbol)
    configuration.preferredSymbolConfigurationForImage = UIImage.SymbolConfiguration(pointSize: pointSize, weight: .medium)
    configuration.contentInsets = .zero
    configuration.baseForegroundColor = .systemBackground
    configuration.baseBackgroundColor = .label
    configuration.cornerStyle = .capsule
    configuration.background.backgroundInsets = NSDirectionalEdgeInsets(
      top: toolbarInset, leading: toolbarInset, bottom: toolbarInset, trailing: toolbarInset)
    return configuration
  }
  // The toolbar label matches the output capsule. The panel label matches Cancel and Retry.
  private static func insertButton(inToolbar: Bool) -> UIButton.Configuration {
    var configuration = UIButton.Configuration.filled()
    configuration.title = L("Inserir")
    configuration.titleLineBreakMode = .byTruncatingTail
    configuration.contentInsets = NSDirectionalEdgeInsets(top: 0, leading: 8, bottom: 0, trailing: 8)
    configuration.baseForegroundColor = .systemBackground
    configuration.baseBackgroundColor = .label
    configuration.cornerStyle = .capsule
    let inset = inToolbar ? toolbarInset : 0
    configuration.background.backgroundInsets = NSDirectionalEdgeInsets(top: inset, leading: 0, bottom: inset, trailing: 0)
    configuration.titleTextAttributesTransformer = UIConfigurationTextAttributesTransformer { attributes in
      var result = attributes
      result.font = UIFontMetrics(forTextStyle: inToolbar ? .subheadline : .callout)
        .scaledFont(for: .systemFont(ofSize: inToolbar ? 15 : 16, weight: .semibold), maximumPointSize: 20)
      return result
    }
    return configuration
  }

  private let insert = UIButton(type: .system)
  private let cancel = UIButton(type: .system)
  private let finishRecordingButton = UIButton(type: .system)
  private let retryRecordingButton = UIButton(type: .system)
  private let recordingPanel = UIView()
  private let waveform = RecordingWaveform()
  private let recordingStatus = UILabel()
  private let insertPreview = UILabel()
  private let elapsed = UILabel()
  private let clock = UIStackView()
  private let recordingContent = UIStackView()
  private let actions = UIStackView()
  private var toolbarPlacement: [NSLayoutConstraint] = []
  private var panelPlacement: [NSLayoutConstraint] = []
  private var globeClearance: NSLayoutConstraint?
  private var dismissedError: String?
  private let processingSpinner = UIActivityIndicatorView(style: .medium)
  private let globe = UIButton(type: .system)
  private var recordingRequest = RecordingRequest()
  private var recordingPanelVisible = false
  private var recordingError: String?
  // Only the screen knows the orientation before the view loads, and only the
  // traits follow a rotation of an open keyboard.
  private lazy var landscape = KeyboardKeySizing.screenIsLandscape
  var keySizing: KeyboardKeySizing { landscape ? .landscape : .portrait }
  private lazy var keys = KeyGridView(frame: .zero, sizing: keySizing)
  private var sized: [NSLayoutConstraint] = []
  private lazy var keysTrailing = keys.trailingAnchor.constraint(equalTo: view.trailingAnchor)
  private var turning = false
  private var requestedNumbersAndPunctuation = false
  private struct ShiftPlace: Equatable { let document: UUID?, before: String?, after: String? }
  private var manualShiftPlace: ShiftPlace?
  private var inputDocument: UUID?
  private var learningToken: UUID?
  private static let learningQueue = DispatchQueue(label: "clarify.keyboard.learning", qos: .utility)
  private lazy var typing = TypingAssistant(autocorrectionEnabled: false, spelling: makeSpelling())
  // Tests replace the system dictionaries, which a fresh simulator may not have loaded.
  func makeSpelling() -> SpellingDictionary { SystemSpelling() }
  private var frequencyListLanguage: String?
  private var typingVocabularyRevision = -1
  private var typingVocabularyCheckedAt = Date.distantPast
  private let suggestions = UIStackView()
  private var suggestionSlots: [SuggestionButton] { suggestions.arrangedSubviews.compactMap { $0 as? SuggestionButton } }
  private let suggestionSeparators = [UIView(), UIView()]
  private var barMode = TypingBarMode()
  private var barOptions = false
  private var barUndo = false
  private var typingBarShown = false
  private var panelHidesMic = false
  private var panelHidesActivation = true
  // Times the return of the output pill and microphone. Tests replace it.
  var barClock: () -> TimeInterval = { ProcessInfo.processInfo.systemUptime }
  private let addToDictionary = UIButton(type: .system)
  private let undoDictation = UIButton(type: .system)
  private var dictationEdit: DictationEdit?
  private var applyingDictationEdit = false
  private var dictionaryTrailing: NSLayoutConstraint?
  private var matchingCapsuleWidth: NSLayoutConstraint?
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
  // Every read of hasFullAccess waits for another process, so typing uses this
  // copy. The setting can change only while the keyboard is off the screen.
  private var fullAccess = false
  private var accessChecks = 0
  private var state = DictationSnapshot()

  // The remote input host can ask before loadView, and can propose another size
  // during presentation. Both measurement paths must advertise the same height.
  override var preferredContentSize: CGSize {
    get { CGSize(width: super.preferredContentSize.width, height: keySizing.contentHeight) }
    set { super.preferredContentSize = CGSize(width: newValue.width, height: keySizing.contentHeight) }
  }

  override func loadView() {
    let input = KeyboardInputView(frame: CGRect(x: 0, y: 0, width: 0, height: keySizing.contentHeight), inputViewStyle: .keyboard, layoutHeight: keySizing.contentHeight)
    input.keys = keys; input.suggestions = suggestions
    inputView = input
    // Let the system keyboard material remain visible behind the extension.
    // iOS drops every touch on a fully transparent pixel of an extension, so an
    // invisible tint makes the gaps between the keys accept touches.
    view.backgroundColor = KeyboardInputView.material.withAlphaComponent(0.02)
    view.isOpaque = false
  }

  override func traitCollectionDidChange(_ previous: UITraitCollection?) {
    super.traitCollectionDidChange(previous)
    let size = traitCollection.verticalSizeClass
    guard size != .unspecified, landscape != (size == .compact) else { return }
    landscape.toggle()
    if !sized.isEmpty { applySizing() }
  }
  // During a turn to landscape the view is wider than at the end, and iOS cuts
  // its right side. The last landscape width puts the keys in place at once.
  private static var landscapeWidth: CGFloat {
    get { UserDefaults.standard.double(forKey: "landscapeWidth") }
    set { UserDefaults.standard.set(newValue, forKey: "landscapeWidth") }
  }
  override func viewWillTransition(to size: CGSize, with coordinator: UIViewControllerTransitionCoordinator) {
    super.viewWillTransition(to: size, with: coordinator)
    turning = true
    // iOS forgets until the end of the turn that the field asked for dark keys.
    view.overrideUserInterfaceStyle = traitCollection.userInterfaceStyle
    coordinator.animate(alongsideTransition: { [weak self] _ in self?.hideTurnBorders() }) { [weak self] _ in
      // The final size arrives a moment after the turn.
      DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) {
        guard let self else { return }
        self.turning = false; self.view.setNeedsLayout()
        self.view.overrideUserInterfaceStyle = .unspecified
        if self.landscape { Self.landscapeWidth = self.view.bounds.width }
      }
    }
  }
  // UIKit puts black views around the window while it turns. In portrait the
  // host shows the lower one until this view gets its new height.
  private func hideTurnBorders() {
    var inner: UIView = view
    while let outer = inner.superview {
      for other in outer.subviews where other !== inner && other.subviews.contains(where: { $0.backgroundColor == .black }) {
        other.isHidden = true
      }
      inner = outer
    }
  }
  override func viewWillLayoutSubviews() {
    super.viewWillLayoutSubviews()
    let known = turning && landscape ? Self.landscapeWidth : 0
    keysTrailing.constant = known > 0 ? min(0, known - view.bounds.width) : 0
  }
  private func applySizing() {
    let sizing = keySizing
    (view as? KeyboardInputView)?.layoutHeight = sizing.contentHeight
    keys.sizing = sizing
    NSLayoutConstraint.deactivate(sized)
    sized = [
      mic.topAnchor.constraint(equalTo: view.topAnchor, constant: sizing.toolbarTop),
      keys.topAnchor.constraint(equalTo: view.topAnchor, constant: sizing.toolbarHeight),
      keys.heightAnchor.constraint(equalToConstant: sizing.gridHeight),
      recordingPanel.heightAnchor.constraint(equalToConstant: sizing.contentHeight),
      // The landscape panel is wide, so its content can use the height beside the clock.
      recordingContent.centerYAnchor.constraint(equalTo: recordingPanel.centerYAnchor, constant: sizing.isLandscape ? -29 : 0),
      recordingContent.topAnchor.constraint(greaterThanOrEqualTo: recordingPanel.topAnchor, constant: sizing.isLandscape ? 4 : 60)
    ]
    NSLayoutConstraint.activate(sized)
  }

  override func viewDidLoad() {
    super.viewDidLoad()
    // Public API disables the OS dictation action. iOS owns its bottom-bar icon.
    hasDictationKey = true
    // The microphone is taller than the checkmark at the same symbol point size.
    mic.configuration = Self.recordingButton(symbol: "mic.fill", pointSize: 11.5)
    mic.isAccessibilityElement = true; mic.accessibilityTraits = .button
    mic.accessibilityIdentifier = "clarify.keyboard.record"
    mic.accessibilityLabel = L("Gravar")
    mic.accessibilityHint = L("Toque para começar o ditado.")
    mic.onAction = { [weak self] action in self?.send(action) }
    insert.accessibilityIdentifier = "clarify.keyboard.insert"
    insert.addTarget(self, action: #selector(insertResult), for: .touchUpInside)
    keys.previewContainer = view
    keys.onKeyPress = { [weak self] in self?.feedback.pressKey() }
    keys.onPrepareCursor = { [weak self] in
      guard let self, self.attached else { return }
      self.typing.prepareCursor(in: self.textDocumentProxy)
    }
    keys.onMoveCursor = { [weak self] offset in
      guard let self, self.attached, !self.keys.isHidden else { return false }
      self.dictationEdit = nil; self.barMode.touch(at: self.barClock())
      let accepted = self.typing.moveCursor(offset, in: self.textDocumentProxy)
      self.updateCapitalization(edited: true); self.updateSuggestions()
      return accepted
    }
    keys.onEndCursor = { [weak self] in self?.typing.endCursor() }
    keys.onNextLetters = { [weak self] in self.map { $0.typing.nextLetters($0.textDocumentProxy) } ?? [:] }
    keys.onInsert = { [weak self] text in
      guard let self = self else { return }
      self.dictationEdit = nil; self.barMode.key(text, at: self.barClock())
      self.typing.insert(text, doubts: self.keys.doubts, into: self.textDocumentProxy) { [weak self] in
        self?.updateCapitalization(edited: true); self?.updateSuggestions()
      }
    }
    keys.onDelete = { [weak self] in
      guard let self = self else { return }
      self.dictationEdit = nil; self.barMode.touch(at: self.barClock())
      self.typing.delete(in: self.textDocumentProxy); self.updateCapitalization(edited: true); self.updateSuggestions()
    }
    keys.onDeleteWord = { [weak self] in
      guard let self = self else { return }
      self.dictationEdit = nil; self.barMode.touch(at: self.barClock())
      self.typing.deleteWord(in: self.textDocumentProxy); self.updateCapitalization(edited: true); self.updateSuggestions()
    }
    keys.onNextKeyboard = { [weak self] button, event in
      if let event = event { self?.handleInputModeList(from: button, with: event) }
      else { self?.advanceToNextInputMode() }
    }
    suggestions.axis = .horizontal; suggestions.distribution = .fillEqually
    suggestions.clipsToBounds = true
    for _ in 0..<3 {
      // System buttons cross-fade every title change, even between rapid keystrokes.
      let slot = SuggestionButton(type: .custom)
      // The undo symbol is quieter than the word that it restores.
      slot.tintColor = .secondaryLabel
      slot.setPreferredSymbolConfiguration(UIImage.SymbolConfiguration(textStyle: .subheadline), forImageIn: .normal)
      slot.onMark = { [weak self] in self?.updateSeparators() }
      // A letter that is still held belongs to the word that this slot replaces.
      slot.addAction(UIAction { [weak self] _ in self?.keys.commitHeldKeys() }, for: .touchDown)
      suggestions.addArrangedSubview(slot)
    }
    for (line, slot) in zip(suggestionSeparators, suggestions.arrangedSubviews) {
      line.backgroundColor = SuggestionButton.lineColor; line.isUserInteractionEnabled = false
      line.translatesAutoresizingMaskIntoConstraints = false
      suggestions.addSubview(line)
      NSLayoutConstraint.activate([
        line.trailingAnchor.constraint(equalTo: slot.trailingAnchor),
        line.centerYAnchor.constraint(equalTo: suggestions.centerYAnchor),
        line.widthAnchor.constraint(equalToConstant: 1),
        line.heightAnchor.constraint(equalToConstant: 24)
      ])
    }
    suggestions.accessibilityIdentifier = "clarify.keyboard.suggestions"
    addToDictionary.accessibilityIdentifier = "clarify.output-preferences"
    addToDictionary.showsMenuAsPrimaryAction = true
    addToDictionary.setContentHuggingPriority(UILayoutPriority(997), for: .horizontal)
    addToDictionary.setContentCompressionResistancePriority(UILayoutPriority(999), for: .horizontal)
    undoDictation.accessibilityIdentifier = "clarify.undo-dictation"
    undoDictation.setPreferredSymbolConfiguration(UIImage.SymbolConfiguration(pointSize: 22, weight: .medium), forImageIn: .normal)
    undoDictation.tintColor = .label; undoDictation.isHidden = true
    undoDictation.addAction(UIAction { [weak self] _ in self?.toggleDictationEdit() }, for: .touchUpInside)
    for element in [mic, keys, suggestions, addToDictionary, undoDictation] {
      element.translatesAutoresizingMaskIntoConstraints = false; view.addSubview(element)
    }
    NSLayoutConstraint.activate([
      mic.trailingAnchor.constraint(equalTo: keys.trailingAnchor, constant: -10),
      mic.widthAnchor.constraint(equalToConstant: 44), mic.heightAnchor.constraint(equalToConstant: 44),
      keys.leadingAnchor.constraint(equalTo: view.leadingAnchor), keysTrailing,
      // While typing, the corrections use the whole row.
      suggestions.leadingAnchor.constraint(equalTo: keys.leadingAnchor),
      suggestions.trailingAnchor.constraint(equalTo: keys.trailingAnchor),
      suggestions.topAnchor.constraint(equalTo: mic.topAnchor),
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
    let match = addToDictionary.widthAnchor.constraint(equalTo: host.view.widthAnchor)
    // Let long output labels grow and narrow hosts compress the control.
    match.priority = UILayoutPriority(998)
    matchingCapsuleWidth = match
    activation = host
    configureRecordingPanel()
    applySizing()
    requestSupplementaryLexicon { [weak self] lexicon in
      DispatchQueue.main.async { [weak self] in
        self?.typing.useSystemEntries(lexicon.entries.map { ($0.userInput, $0.documentText) }); self?.updateSuggestions()
      }
    }
  }
  override func viewDidLayoutSubviews() {
    super.viewDidLayoutSubviews()
    ClarifyKeyboardHeightDidLayout(self)
    let needsGlobe = needsInputModeSwitchKey
    if keys.needsGlobe != needsGlobe {
      UIView.performWithoutAnimation { keys.needsGlobe = needsGlobe; keys.rebuild(); keys.layoutIfNeeded() }
    }
  }
  override func viewDidAppear(_ animated: Bool) {
    super.viewDidAppear(animated)
    updateInputTraits()
    prepareTyping()
    ClarifyKeyboardHeightDidAppear(self)
  }
  // One dictionary at a time, so a key press never waits for all of them.
  private func prepareTyping() {
    DispatchQueue.main.async { [weak self] in
      if let self, self.typing.autocorrectionEnabled, self.typing.prepare() { self.prepareTyping() }
    }
  }
  override func textDidChange(_ textInput: UITextInput?) {
    super.textDidChange(textInput)
    updateInputTraits()
    // Context is used only locally for casing; it is never saved or sent to Groq.
    updateCapitalization()
    updateSuggestions()
  }
  private func updateInputTraits() {
    let document = textDocumentProxy.openDocument
    if let inputDocument, inputDocument != document { keys.fieldDidChange() }
    inputDocument = document
    let numeric = [.numbersAndPunctuation, .numberPad, .decimalPad, .phonePad, .asciiCapableNumberPad]
      .contains(textDocumentProxy.keyboardType ?? .default)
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
  // An edit by this keyboard ends a tap on Shift. A late message from the host
  // does not, because the next letter still needs that Shift.
  private func updateCapitalization(edited: Bool = false) {
    if edited { keys.model.didChangeText() }
    let proxy = textDocumentProxy
    if keys.model.shiftIsManual, keys.model.shift != .caps {
      // A tap on Shift is for the place where the cursor was. A late message about
      // the same text keeps it. A cursor that the host moved does not.
      let place = ShiftPlace(document: proxy.openDocument, before: proxy.documentContextBeforeInput, after: proxy.documentContextAfterInput)
      if let manualShiftPlace, manualShiftPlace != place { keys.model.didChangeText() }
      else { manualShiftPlace = place }
    }
    if !keys.model.shiftIsManual { manualShiftPlace = nil }
    guard !keys.model.shiftIsManual else { return }
    // The system keyboard starts an address with a small letter.
    let address = proxy.keyboardType == .emailAddress || proxy.keyboardType == .URL
    let type = address ? .none : proxy.autocapitalizationType ?? .sentences
    let next: KeyboardState.Shift
    switch type {
    case .none: next = .off
    case .allCharacters: next = .caps
    default:
      guard let context = proxy.textBeforeCursor else { return }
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
    super.viewWillAppear(animated); attached = true; fullAccess = hasFullAccess; accessChecks = 30; barMode.end(); updateInputTraits(); feedback.prepare(); refreshFromStore(); updateCapitalization(); updateSuggestions(); timer?.invalidate()
    timer = Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { [weak self] _ in self?.refreshFromStore() }
  }
  override func viewDidDisappear(_ animated: Bool) {
    super.viewDidDisappear(animated); attached = false; timer?.invalidate(); timer = nil
    keys.cancelAllPresses()
    waveform.update(level: 0, recording: false)
    processingSpinner.stopAnimating()
    dictationEdit = nil; undoDictation.isHidden = true
    invalidateActivationSource()
    typing.reset()
    // A tapped recording continues while switching apps/keyboards. Publication
    // still requires the original attached document or an explicit Insert tap.
    ClarifyKeyboardHeightDidDisappear(self)
  }
  deinit {
    timer?.invalidate()
    // UIKit never frees a UIInputView, and iOS makes a new controller in the
    // same process for each opening. Without this, all the keys stay in memory.
    viewIfLoaded?.subviews.forEach { $0.removeFromSuperview() }
  }
  private func send(_ action: String) {
    guard fullAccess, let store else { return }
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
      let document = textDocumentProxy.openDocument
      let ownsDocument = operationID == retryOf && documentID == document
      dictationEdit = nil; recordingError = nil
      operationID = id; documentID = action == "start" ? document : ownsDocument ? documentID : nil
    }
    do { try store.send(action, operationID: id, context: state.processingContext, retryOfOperationID: retryOf); if action != "retry" { feedback.record(action) } }
    catch { recordingRequest.reset(); recordingError = L("Abra o Clarify para configurar o teclado.") }
    refreshFromStore()
  }
  private func currentTextSelection() -> TextSelectionOwner? {
    let proxy = textDocumentProxy
    guard let document = proxy.openDocument, proxy.isSecureTextEntry != true, let text = proxy.selectedText,
      !text.contains("\0"), !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
      text.utf8.count <= (state.computerMode ? 32_768 : 16_000) else { return nil }
    return TextSelectionOwner(document: document, text: text,
      before: proxy.documentContextBeforeInput, after: proxy.documentContextAfterInput)
  }
  func processSelection(_ action: String, language: String, savedAction: TextActionDescriptor? = nil, outputPreferences: OutputPreferences? = nil) {
    guard attached, fullAccess, state.isLive, state.configured, !state.phase.busy,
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
    // In the first moments the answer can be missing, until the host connection is ready.
    if !fullAccess, accessChecks > 0 { accessChecks -= 1; fullAccess = hasFullAccess }
    let autocorrect = store?.keyboardAutocorrectEnabled() ?? false
    if typing.autocorrectionEnabled != autocorrect {
      typing.autocorrectionEnabled = autocorrect
      updateSuggestions()
    }
    loadFrequencyLists()
    let token = autocorrect ? store?.learningToken() : nil
    if token != learningToken {
      learningToken = token
      if let token, let store {
        typing.configureLearning(counts: store.learnedCounts(for: token)) { counts in
          Self.learningQueue.async { try? store.saveLearnedCounts(counts, for: token) }
        }
      } else {
        typing.configureLearning()
      }
      updateSuggestions()
    }
    let previousContext = state.processingContext
    state = store?.snapshot() ?? DictationSnapshot()
    if previousContext != state.processingContext {
      recordingError = nil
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
    // Some hosts clear the field after Send and send no message about it.
    if attached { updateCapitalization(); updateReturnAvailability() }
    let available = fullAccess && state.configured
    mic.isEnabled = available && state.isLive && !state.phase.busy && recordingRequest.action == nil
    updateRecordingPanel()
    if attached, state.phase == .ready, let id = operationID, state.operationID == id,
       !isCancelled(id), let document = textDocumentProxy.openDocument, documentID == document,
       store?.receipt() != id { insertResult() }
  }
  private func configureRecordingPanel() {
    recordingPanel.accessibilityIdentifier = "clarify.keyboard.recording-panel"
    recordingPanel.isHidden = true
    recordingStatus.font = UIFontMetrics(forTextStyle: .body).scaledFont(for: .systemFont(ofSize: 17, weight: .medium), maximumPointSize: 23)
    recordingStatus.adjustsFontForContentSizeCategory = true
    recordingStatus.textAlignment = .center
    recordingStatus.adjustsFontSizeToFitWidth = true
    recordingStatus.minimumScaleFactor = 0.75
    recordingStatus.accessibilityIdentifier = "clarify.keyboard.recording-status"
    elapsed.font = .monospacedDigitSystemFont(ofSize: 16, weight: .medium)
    elapsed.accessibilityIdentifier = "clarify.keyboard.elapsed"
    elapsed.accessibilityTraits.insert(.updatesFrequently)
    let dot = UIView()
    dot.backgroundColor = .systemRed
    dot.layer.cornerRadius = 4
    clock.spacing = 6
    clock.alignment = .center
    clock.addArrangedSubview(dot)
    clock.addArrangedSubview(elapsed)
    processingSpinner.hidesWhenStopped = true
    processingSpinner.isHidden = true
    processingSpinner.color = .label

    cancel.accessibilityIdentifier = "clarify.keyboard.cancel"
    cancel.addAction(UIAction { [weak self] _ in self?.cancelRecording() }, for: .touchUpInside)
    finishRecordingButton.accessibilityIdentifier = "clarify.keyboard.finish"
    finishRecordingButton.configuration = Self.recordingButton(symbol: "checkmark", pointSize: 13.5)
    finishRecordingButton.accessibilityLabel = L("Finalizar gravação")
    finishRecordingButton.addAction(UIAction { [weak self] _ in self?.send("finish") }, for: .touchUpInside)
    retryRecordingButton.accessibilityIdentifier = "clarify.keyboard.retry"
    retryRecordingButton.setTitle(L("Tentar novamente"), for: .normal)
    retryRecordingButton.accessibilityLabel = L("Tentar transcrição novamente")
    retryRecordingButton.addAction(UIAction { [weak self] _ in self?.send("retry") }, for: .touchUpInside)
    globe.setImage(UIImage(systemName: "globe"), for: .normal)
    globe.tintColor = .label
    globe.accessibilityIdentifier = "clarify.keyboard.recording-globe"
    globe.accessibilityLabel = L("Próximo teclado")
    globe.addTarget(self, action: #selector(nextRecordingKeyboard(_:event:)), for: .allTouchEvents)

    insertPreview.font = UIFontMetrics(forTextStyle: .subheadline).scaledFont(for: .systemFont(ofSize: 15), maximumPointSize: 18)
    insertPreview.adjustsFontForContentSizeCategory = true
    insertPreview.textColor = .secondaryLabel
    insertPreview.textAlignment = .center
    insertPreview.numberOfLines = 2
    insertPreview.isHidden = true
    insertPreview.accessibilityIdentifier = "clarify.keyboard.insert-preview"
    // The complete error comes first when both labels cannot fit.
    insertPreview.setContentCompressionResistancePriority(.defaultLow, for: .vertical)

    let content = recordingContent
    for element in [waveform, processingSpinner, recordingStatus, insertPreview] { content.addArrangedSubview(element) }
    content.axis = .vertical
    content.alignment = .center
    content.spacing = 12
    actions.spacing = 10
    actions.distribution = .fillEqually
    insert.configuration = Self.insertButton(inToolbar: true)
    for button in [cancel, retryRecordingButton, insert] {
      if button !== insert {
        button.layer.cornerRadius = 22
        button.backgroundColor = button === cancel ? .secondarySystemFill : .label
        button.setTitleColor(button === cancel ? .label : .systemBackground, for: .normal)
        button.titleLabel?.font = UIFontMetrics(forTextStyle: .callout).scaledFont(for: .systemFont(ofSize: 16, weight: .semibold), maximumPointSize: 20)
      }
      button.titleLabel?.adjustsFontSizeToFitWidth = true
      button.titleLabel?.minimumScaleFactor = 0.65
      button.titleLabel?.lineBreakMode = .byTruncatingTail
      button.isHidden = true
      actions.addArrangedSubview(button)
    }
    for element in [recordingPanel, actions] {
      view.addSubview(element)
      element.translatesAutoresizingMaskIntoConstraints = false
    }
    for element in [content, clock, globe, finishRecordingButton] {
      recordingPanel.addSubview(element)
      element.translatesAutoresizingMaskIntoConstraints = false
    }
    // Insert shares the action row. Outside the panel it lives beside the mic.
    toolbarPlacement = [
      actions.centerYAnchor.constraint(equalTo: mic.centerYAnchor),
      actions.trailingAnchor.constraint(equalTo: mic.leadingAnchor, constant: -6),
      actions.widthAnchor.constraint(equalToConstant: 80)
    ]
    let preferredWidth = cancel.widthAnchor.constraint(equalToConstant: 123)
    preferredWidth.priority = .defaultHigh
    panelPlacement = [
      actions.centerXAnchor.constraint(equalTo: recordingPanel.centerXAnchor),
      actions.bottomAnchor.constraint(equalTo: recordingPanel.bottomAnchor, constant: -14),
      actions.leadingAnchor.constraint(greaterThanOrEqualTo: recordingPanel.leadingAnchor, constant: 12),
      preferredWidth
    ]
    globeClearance = actions.leadingAnchor.constraint(greaterThanOrEqualTo: globe.trailingAnchor, constant: 4)
    NSLayoutConstraint.activate(toolbarPlacement + [
      recordingPanel.leadingAnchor.constraint(equalTo: view.leadingAnchor), recordingPanel.trailingAnchor.constraint(equalTo: keys.trailingAnchor),
      recordingPanel.topAnchor.constraint(equalTo: view.topAnchor),
      finishRecordingButton.centerXAnchor.constraint(equalTo: mic.centerXAnchor),
      finishRecordingButton.centerYAnchor.constraint(equalTo: mic.centerYAnchor),
      finishRecordingButton.widthAnchor.constraint(equalTo: mic.widthAnchor),
      finishRecordingButton.heightAnchor.constraint(equalTo: mic.heightAnchor),
      clock.trailingAnchor.constraint(equalTo: finishRecordingButton.leadingAnchor, constant: -14),
      clock.centerYAnchor.constraint(equalTo: mic.centerYAnchor),
      dot.widthAnchor.constraint(equalToConstant: 8), dot.heightAnchor.constraint(equalToConstant: 8),
      content.centerXAnchor.constraint(equalTo: recordingPanel.centerXAnchor),
      content.widthAnchor.constraint(equalTo: recordingPanel.widthAnchor, constant: -40),
      waveform.widthAnchor.constraint(equalToConstant: 132), waveform.heightAnchor.constraint(equalToConstant: 52),
      actions.heightAnchor.constraint(equalToConstant: 44),
      globe.leadingAnchor.constraint(equalTo: recordingPanel.leadingAnchor, constant: 6),
      globe.bottomAnchor.constraint(equalTo: recordingPanel.bottomAnchor, constant: -14),
      globe.widthAnchor.constraint(equalToConstant: 44), globe.heightAnchor.constraint(equalToConstant: 44)
    ])
    view.bringSubviewToFront(addToDictionary)
  }

  private func updateRecordingPanel() {
    let pending = recordingRequest.action
    // An interruption from an expired session must never cover the keys.
    let sessionError = state.isLive && state.phase == .error && !errorDismissed ? state.message : nil
    let error = pending == nil ? outputPreferenceError ?? recordingError ?? sessionError : nil
    let visible = fullAccess && ((state.isLive && (state.phase.busy || pending != nil)) || error != nil)
    insert.isHidden = (visible && error == nil) || !canInsertResult
    actions.isHidden = !visible && insert.isHidden
    // updateToolbar applies these, because typing can also hide both.
    panelHidesMic = visible
    panelHidesActivation = visible || !fullAccess || state.isLive
    guard visible || recordingPanelVisible else { updateToolbar(); return }

    let recording = visible && pending == nil && error == nil && [.recording, .locked].contains(state.phase)
    let processing = visible && !recording && error == nil
    let partial = recording ? state.livePartial : nil
    let caption: String
    if let error { caption = error }
    else if let partial { caption = String(partial.suffix(240)) }
    else if pending == "cancel" { caption = L("Cancelando…") }
    else if pending == "start" { caption = L("Preparando…") }
    else if recording { caption = L("Ouvindo…") }
    else if state.phase == .rewriting { caption = L("Reescrevendo…") }
    else { caption = L("Transcrevendo…") }

    let panelChanged = visible != recordingPanelVisible
    if panelChanged {
      recordingPanelVisible = visible
      NSLayoutConstraint.deactivate(visible ? toolbarPlacement : panelPlacement)
      NSLayoutConstraint.activate(visible ? panelPlacement : toolbarPlacement)
      insert.configuration = Self.insertButton(inToolbar: !visible)
    }
    globe.isHidden = !needsInputModeSwitchKey
    globeClearance?.isActive = visible && !globe.isHidden
    cancel.isHidden = !visible
    cancel.isEnabled = pending != "cancel"
    let dismiss = error != nil
    let cancelTitle = dismiss ? L("Fechar") : L("Cancelar")
    if cancel.currentTitle != cancelTitle { cancel.setTitle(cancelTitle, for: .normal) }
    cancel.accessibilityLabel = dismiss ? L("Fechar") : recording ? L("Cancelar gravação") : L("Cancelar")
    finishRecordingButton.isEnabled = recording
    finishRecordingButton.isHidden = !recording && pending != "start"
    finishRecordingButton.alpha = recording ? 1 : 0.38
    retryRecordingButton.isHidden = !dismiss || outputPreferenceError != nil || recordingError != nil || !state.canRetryRecording
    retryRecordingButton.isEnabled = pending == nil
    if recording, let start = state.recordingStartedAt, start.isFinite {
      let seconds = Int(min(300, max(0, Date().timeIntervalSince1970 - start)))
      let stamp = String(format: "%d:%02d", seconds / 60, seconds % 60)
      if elapsed.text != stamp { elapsed.text = stamp }
      clock.isHidden = false
    } else { clock.isHidden = true }

    let spinning = processing && attached && !UIAccessibility.isReduceMotionEnabled
    if spinning != processingSpinner.isAnimating {
      if spinning { processingSpinner.startAnimating() } else { processingSpinner.stopAnimating() }
    }
    if recording || !waveform.isHidden {
      waveform.isHidden = !recording
      let level = recording ? store?.audioMeter()?.level(for: state.operationID) ?? 0 : 0
      waveform.update(level: level, recording: attached && recording)
    }
    recordingStatus.lineBreakMode = partial == nil ? .byTruncatingTail : .byTruncatingHead
    recordingStatus.accessibilityLabel = partial.map { L("Transcrição ao vivo") + ": " + $0 }
    recordingStatus.numberOfLines = dismiss ? 0 : 2
    // An error can appear while an earlier result still waits. Show the text that Insert will add.
    let kept = dismiss && !insert.isHidden ? state.text : nil
    let excerpt = kept.map { "“" + $0.prefix(240).split(whereSeparator: \.isWhitespace).joined(separator: " ") + "”" }
    if insertPreview.text != excerpt {
      insertPreview.text = excerpt
      insertPreview.accessibilityLabel = excerpt.map { L("Texto a inserir") + ": " + $0 }
    }
    insertPreview.isHidden = excerpt == nil
    if visible, partial == nil, recordingStatus.text != caption, UIAccessibility.isVoiceOverRunning {
      UIAccessibility.post(notification: .announcement, argument: caption)
    }
    if recordingStatus.text != caption || !visible { recordingStatus.text = visible ? caption : nil }
    updateToolbar()
    if panelChanged {
      let change = {
        self.recordingPanel.isHidden = !visible
        self.keys.isHidden = visible
      }
      if UIAccessibility.isReduceMotionEnabled || !attached { UIView.performWithoutAnimation(change) }
      else { UIView.transition(with: view, duration: 0.15, options: [.transitionCrossDissolve, .beginFromCurrentState, .allowUserInteraction], animations: change) }
      if UIAccessibility.isVoiceOverRunning {
        let focus: UIView = visible ? recordingStatus : mic
        UIAccessibility.post(notification: .layoutChanged, argument: focus)
      }
    }
  }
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
    // As system dictation does, keep the new words apart from the word before them.
    let address = proxy.keyboardType == .emailAddress || proxy.keyboardType == .URL
    let joins = !state.textOperation && replaced.isEmpty && !address &&
      KeyboardState.needsSpace(after: proxy.documentContextBeforeInput ?? "", before: text)
    let inserted = joins ? " " + text : text
    typing.reset(); dictationEdit = nil; proxy.insertText(inserted)
    dictationEdit = DictationEdit(text: inserted, replaced: replaced, proxy: proxy)
    if state.phase == .error { dismissError() }
    updateRecordingPanel()
    updateCapitalization(edited: true); updateSuggestions()
  }
  private var canInsertResult: Bool {
    guard let id = state.operationID, let store, state.isLive, !state.phase.busy,
      state.text?.isEmpty == false, !isCancelled(id), store.receipt() != id else { return false }
    return !state.textOperation || (textOperationID == id && textSelection == currentTextSelection())
  }
  // Portuguese and English rank corrections with bundled frequency lists. The keys
  // use the same lists near their borders, so they load without autocorrect too.
  // Parsing takes about 0.1 s. iOS makes a new controller for each opening in the
  // same process, so the parsed lists stay for the next one.
  private static var frequencyLists: (language: String, lexicons: [FrequencyLexicon])?
  // A keyboard that opens again during the parse waits for it. A second parse
  // would double the memory peak of the extension.
  private static var frequencyListWaiters: [String: [([FrequencyLexicon]) -> Void]] = [:]
  private func loadFrequencyLists() {
    let language = ClarifyLocale.language
    guard frequencyListLanguage != language else { return }
    frequencyListLanguage = language
    typing.language = UserDefaults.standard.string(forKey: "typingLanguage")
    typing.onLanguageChange = { UserDefaults.standard.set($0, forKey: "typingLanguage") }
    if let lists = Self.frequencyLists, lists.language == language { typing.useLexicons(lists.lexicons); return }
    typing.ranker = nil
    typing.awaitsLexicons = FrequencyLists.isBundled(for: language, bundle: .main)
    guard typing.awaitsLexicons else { return }
    let use: ([FrequencyLexicon]) -> Void = { [weak self] lexicons in
      guard let self, self.frequencyListLanguage == language else { return }
      self.typing.useLexicons(lexicons); self.updateSuggestions()
    }
    if Self.frequencyListWaiters[language] != nil { Self.frequencyListWaiters[language]?.append(use); return }
    Self.frequencyListWaiters[language] = [use]
    DispatchQueue.global(qos: .userInitiated).async {
      let lexicons = FrequencyLists.load(for: language, bundle: .main) ?? []
      DispatchQueue.main.async {
        if !lexicons.isEmpty { Self.frequencyLists = (language, lexicons) }
        for waiter in Self.frequencyListWaiters.removeValue(forKey: language) ?? [] { waiter(lexicons) }
      }
    }
  }
  private func updateSuggestions() {
    updateReturnAvailability()
    if typingVocabularyRevision != state.libraryRevision || Date().timeIntervalSince(typingVocabularyCheckedAt) >= 1 {
      let vocabulary = store?.keyboardDictionary()
      let pending = vocabulary.map { store?.keyboardAdditions(scope: $0.scope).map { $0.1.term } ?? [] } ?? []
      typing.protectVocabulary((vocabulary?.words.filter(\.enabled).map(\.term) ?? []) + pending)
      typingVocabularyRevision = state.libraryRevision; typingVocabularyCheckedAt = Date()
    }
    let items = typing.suggestions(textDocumentProxy)
    barUndo = items.first?.undo == true
    barOptions = items.contains { !$0.undo && !$0.prediction && !$0.original }
    let slots = TypingAssistant.slots(items)
    for (button, suggestion) in zip(suggestionSlots, slots) {
      button.enumerateEventHandlers { action, _, event, _ in
        if let action, event == .touchUpInside { button.removeAction(action, for: event) }
      }
      // Replace only the label that changed. Keep the hit target live,
      // including when another keystroke interrupts the dissolve.
      let previous = button.title(for: .normal)
      if previous != suggestion?.title || (button.currentImage != nil) != (suggestion?.undo == true) {
        let key = kCATransition
        if !suggestions.isHidden, previous != nil, suggestion != nil, !UIAccessibility.isReduceMotionEnabled {
          let fade = CATransition()
          fade.type = .fade
          fade.duration = 0.075
          fade.timingFunction = CAMediaTimingFunction(name: .easeOut)
          button.layer.add(fade, forKey: key)
        } else {
          button.layer.removeAnimation(forKey: key)
        }
        button.setTitle(suggestion?.title, for: .normal)
        button.setImage(suggestion?.undo == true ? UIImage(systemName: "arrow.uturn.backward") : nil, for: .normal)
        let gap: CGFloat = suggestion?.undo == true ? 3 : 0
        button.imageEdgeInsets = UIEdgeInsets(top: 0, left: -gap, bottom: 0, right: gap)
        button.titleEdgeInsets = UIEdgeInsets(top: 0, left: gap, bottom: 0, right: -gap)
      }
      button.isPending = suggestion?.automatic == true
      button.isEnabled = suggestion != nil; button.isAccessibilityElement = suggestion != nil
      guard let suggestion else { button.accessibilityLabel = nil; continue }
      button.accessibilityLabel = suggestion.undo ? L("Desfazer correção: {word}", ["word": suggestion.value]) : L("Usar {word}", ["word": suggestion.value])
      button.addAction(UIAction { [weak self] _ in
        guard let self = self else { return }
        self.dictationEdit = nil; self.barMode.touch(at: self.barClock())
        self.feedback.type(); self.typing.choose(suggestion, in: self.textDocumentProxy); self.updateCapitalization(edited: true); self.updateSuggestions()
      }, for: .touchUpInside)
    }
    updateSeparators()
    updateToolbar()
  }
  // A box replaces the lines at its sides.
  private func updateSeparators() {
    for (line, (left, right)) in zip(suggestionSeparators, zip(suggestionSlots, suggestionSlots.dropFirst())) {
      line.isHidden = !right.isEnabled || left.isMarked || right.isMarked
    }
  }
  private func updateToolbar(forceDictionaryRefresh: Bool = false) {
    if state.textOperation, state.phase.busy, let id = textOperationID, state.operationID == id,
      textSelection != currentTextSelection(), recordingRequest.action != "cancel" { send("cancel") }
    let proxy = textDocumentProxy
    let selection = currentTextSelection()
    let term = proxy.isSecureTextEntry == true ? nil : KeyboardSelection.term(proxy.selectedText)
    let document = term == nil ? nil : proxy.openDocument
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
    let showEdit = !recordingPanelVisible && dictationEdit != nil && available && insert.isHidden
    undoDictation.isHidden = !showEdit
    if let edit = dictationEdit {
      undoDictation.setImage(UIImage(systemName: edit.removed ? "arrow.uturn.forward" : "arrow.uturn.backward"), for: .normal)
      undoDictation.accessibilityLabel = edit.removed ? L("Refazer ditado") : L("Desfazer ditado")
    }
    let preferences = store?.outputPreferences() ?? OutputPreferences()
    let title = preferences.language.flag + " " + (state.toneAllowed ? preferences.style.title : L("Saída do ditado"))
    let wand = selection != nil
    let setupTitle = !fullAccess ? L("Ative o Acesso Total") : !state.configured ?
      (state.computerMode ? L("Conecte seu computador") : L("Entre no Clarify")) : nil
    if addToDictionary.configuration?.title != title || addToDictionary.configuration?.subtitle != setupTitle || (addToDictionary.configuration?.image != nil) != wand {
      var configuration = UIButton.Configuration.filled()
      configuration.title = title; configuration.image = wand ? UIImage(systemName: "pencil.line") : nil
      configuration.subtitle = setupTitle
      configuration.titleAlignment = .center
      configuration.titleLineBreakMode = .byTruncatingTail
      configuration.imagePlacement = .trailing; configuration.imagePadding = 8
      configuration.contentInsets = NSDirectionalEdgeInsets(top: 0, leading: 12, bottom: 0, trailing: 12)
      configuration.baseBackgroundColor = wand ? .systemBackground : .tertiarySystemFill
      configuration.baseForegroundColor = .label
      let inset: CGFloat = setupTitle == nil ? Self.toolbarInset : 0
      configuration.background.backgroundInsets = NSDirectionalEdgeInsets(top: inset, leading: 0, bottom: inset, trailing: 0)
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
    addToDictionary.isEnabled = fullAccess && store != nil
    addToDictionary.accessibilityLabel = L("Saída do ditado") + ": " + preferences.language.title + (state.toneAllowed ? ", " + preferences.style.title : "")
    addToDictionary.accessibilityHint = dictionaryError ?? (wand ? L("Preferências e ações para o texto selecionado.") : L("Altera o idioma e o estilo do próximo ditado."))
    if !fullAccess { addToDictionary.accessibilityHint = L("Ajustes > Geral > Teclado > Clarify") }
    else if !state.configured { addToDictionary.accessibilityHint = L("Abra o Clarify para configurar.") }
    let menuState = SelectedTextMenuState(selection: selection, context: state.processingContext,
      computerMode: state.computerMode, language: ClarifyLocale.language,
      enabled: fullAccess && state.isLive && state.configured && available,
      preferences: preferences, catalog: state.textActions, rewriteReady: state.legacyRewriteReady, translateReady: state.legacyTranslateReady,
      dictationMode: state.dictationMode, dictationModes: state.dictationModes,
      dictationActionID: state.dictationActionID, toneAllowed: state.toneAllowed,
      preferencesSupported: state.outputPreferencesSupported,
      dictionaryTitle: !state.computerMode && term != nil && selection != nil ? (selectedTermSaved ? L("Salvo") : L("Adicionar ao dicionário")) : nil,
      dictionaryEnabled: fullAccess && available && !selectedTermSaved && dictionaryContext != nil)
    if selectedTextMenuState != menuState {
      addToDictionary.menu = outputMenu(menuState); selectedTextMenuState = menuState
    }
    matchingCapsuleWidth?.isActive = !panelHidesActivation && setupTitle == nil
    capsuleLeading?.constant = showEdit ? 60 : 10
    dictionaryTrailing?.constant = recordingPanelVisible ? (clock.isHidden ? -8 : -84) :
      !state.isLive ? -82 : insert.isHidden ? -8 : -94
    // The recording panel shows complete errors without changing the
    // keyboard's fixed height.
    let showingError = fullAccess && state.isLive && state.phase == .error && !errorDismissed
    // Correction is local, so it does not wait for a live app session.
    // Recording, Insert, dictation undo and errors keep the row.
    let emptyField = (proxy.documentContextBeforeInput ?? "").isEmpty && (proxy.documentContextAfterInput ?? "").isEmpty
    barMode.refresh(at: barClock(), options: barOptions, undo: barUndo, emptyField: emptyField, selection: selection != nil)
    if recordingPanelVisible || !available { barMode.end() }
    let typingBar = barMode.active && typing.autocorrectionEnabled && proxy.isSecureTextEntry != true &&
      selection == nil && !showEdit && insert.isHidden && !showingError
    suggestions.isHidden = !typingBar
    addToDictionary.isHidden = typingBar
    mic.isHidden = panelHidesMic || typingBar
    activation?.view.isHidden = panelHidesActivation || typingBar
    if typingBarShown, !typingBar, attached, !UIAccessibility.isReduceMotionEnabled {
      // The tools return after a pause, not on a keystroke, so a short fade is calm.
      let tools = [addToDictionary, mic, activation?.view].compactMap { $0 }.filter { !$0.isHidden }
      tools.forEach { $0.alpha = 0 }
      UIView.animate(withDuration: 0.15, delay: 0, options: [.curveEaseOut, .allowUserInteraction, .beginFromCurrentState]) {
        tools.forEach { $0.alpha = 1 }
      }
    }
    typingBarShown = typingBar
    if showingError { addToDictionary.accessibilityHint = state.message }
    if let outputPreferenceError { addToDictionary.accessibilityHint = outputPreferenceError }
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
        guard let self, self.menuIsCurrent(captured), self.fullAccess, enabled, captured.preferencesSupported || value == "auto" || value == "default" else { return }
        do {
          _ = try self.store?.setOutputPreference(key, value: value)
          self.outputPreferenceError = nil
        } catch {
          self.outputPreferenceError = L("Não foi possível salvar a preferência de saída. Tente novamente.")
          UIAccessibility.post(notification: .announcement, argument: self.outputPreferenceError)
        }
        self.updateRecordingPanel()
      }
    }
    let language = UIMenu(title: L("Idioma de saída"), children: OutputLanguage.allCases.map {
      preference("language", $0.rawValue, $0.menuTitle, selected: $0 == captured.preferences.language)
    })
    let keepsOriginal = ["preserve", "light"].contains(captured.dictationMode)
    let savedLanguage = captured.preferences.language
    language.subtitle = keepsOriginal && savedLanguage != .auto
      ? L("{language} · não aplicado", ["language": savedLanguage.title]) : savedLanguage.title
    var output: [UIMenuElement] = [language]
    if let automatic = automaticActionMenu(captured) { output.append(automatic) }

    // Only offer a tone picker if it can change the next dictation. Older
    // services must still let the user reset a saved style to Default.
    let canReset = !captured.preferencesSupported && captured.preferences.style != .default
    var groups: [UIMenuElement] = []
    if (captured.toneAllowed && captured.preferencesSupported) || canReset {
      let styles: [OutputStyle] = [.natural, .formal, .casual]
      let current = captured.preferences.style
      var choices: [UIMenuElement] = styles.map {
        preference("style", $0.rawValue, $0.title, selected: $0 == current, enabled: captured.toneAllowed)
      }
      if !styles.contains(current), captured.preferencesSupported || current != .default {
        choices.append(UIAction(title: current.title, attributes: .disabled, state: .on) { _ in })
      }
      if !captured.preferencesSupported {
        choices.append(preference("style", "default", L("Padrão"), selected: current == .default))
      }
      groups.append(UIMenu(title: L("Tom"), options: .displayInline, children: choices))
    } else {
      let tone = UIAction(title: L("Tom"), attributes: .disabled) { _ in }
      switch captured.dictationMode {
      case "preserve": tone.subtitle = L("Manter minhas palavras")
      case "light": tone.subtitle = L("Ajustar apenas espaços")
      default: tone.subtitle = L("Indisponível")
      }
      output.append(tone)
    }
    groups.insert(UIMenu(title: L("Saída do ditado"), options: .displayInline, children: output), at: 0)
    if !captured.preferencesSupported, captured.preferences.language != .auto || captured.preferences.style != .default {
      groups.append(UIAction(title: L("Atualize o serviço para usar estas preferências de saída."), attributes: .disabled) { _ in })
    }
    return UIMenu(children: groups)
  }

  private func automaticActionMenu(_ captured: SelectedTextMenuState) -> UIMenu? {
    let active = captured.dictationMode == "action"
    let current = active ? captured.catalog.actions.first { $0.id == captured.dictationActionID } : nil
    let actions = captured.catalog.actions.filter { $0.enabled && $0.kind != "translation" }
    // Keep an exit for a retired or missing action, even with an empty catalog.
    guard active || (actions.contains(where: \.ready) && captured.dictationModes.contains("action")) else { return nil }

    func choice(_ saved: TextActionDescriptor?) -> UIAction {
      let mode = saved == nil ? "clarity" : "action"
      let selected = saved.map { $0.id == current?.id } ?? !active
      let enabled = captured.enabled && captured.dictationModes.contains(mode) && (saved?.ready ?? true)
      return UIAction(title: saved?.name ?? L("Desativada"), attributes: enabled ? [] : .disabled,
        state: selected ? .on : .off) { [weak self] _ in
        // Off also represents modes like Keep my words. Tapping it again
        // must not replace the user's editing mode with clarity.
        guard let self, enabled, self.menuIsCurrent(captured), saved != nil || active else { return }
        do {
          try self.store?.send("dictation_policy", operationID: UUID().uuidString, context: captured.context,
            text: mode, language: captured.preferences.language.rawValue, actionID: saved?.id, actionRevision: saved?.revision)
        } catch { self.outputPreferenceError = error.localizedDescription; self.updateRecordingPanel() }
      }
    }

    var choices: [UIMenuElement] = [choice(nil)]
    if let current, !current.enabled || current.kind == "translation" {
      choices.append(UIAction(title: current.name, attributes: .disabled, state: .on) { _ in })
    }
    choices += actions.map(choice)
    let menu = UIMenu(title: L("Ação automática"), children: choices)
    menu.subtitle = active ? (current?.name ?? L("Indisponível")) : L("Desativada")
    return menu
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
        guard let self, self.menuIsCurrent(captured), captured.enabled, enabled, self.fullAccess else { return }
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
    typing.reset(); feedback.type(); updateCapitalization(edited: true); updateSuggestions()
  }
  func saveSelectedTerm() {
    guard !state.computerMode else { return }
    guard let term = selectedTerm, let scope = selectedScope, let store,
          fullAccess, selectedDocument == textDocumentProxy.openDocument,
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
  // The local value keeps the panel closed if the shared write fails.
  private var errorDismissed: Bool { dismissedError == errorIdentity || store?.dismissedError() == errorIdentity }
  private func dismissError() {
    dismissedError = errorIdentity
    try? store?.dismissError(errorIdentity)
  }
  @objc private func cancelRecording() {
    if recordingError != nil { recordingError = nil; updateRecordingPanel(); return }
    if outputPreferenceError != nil { outputPreferenceError = nil; updateRecordingPanel(); return }
    if state.phase == .error, recordingRequest.action == nil { dismissError(); updateRecordingPanel(); return }
    send("cancel")
  }
}
