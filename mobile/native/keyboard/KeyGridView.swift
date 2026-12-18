import UIKit

private final class KeyButton: UIButton {
  var restingColor = UIColor.clear
  var accessibleAction: (() -> Void)?
  var onHighlight: ((KeyButton, Bool) -> Void)?
  var acceptsPoint: ((CGPoint) -> Bool)?
  weak var grid: KeyGridView?
  var isCharacter = false
  var isDelete = false
  var isGlobe = false
  var isShift = false
  var isSpace = false
  var isReturn = false
  var startsNumberSlide = false
  var titleVerticalOffset: CGFloat = 0
  override func titleRect(forContentRect contentRect: CGRect) -> CGRect {
    super.titleRect(forContentRect: contentRect).offsetBy(dx: 0, dy: titleVerticalOffset)
  }
  // Keep the original UIKit touch identity, but let the grid transfer a press
  // to a neighbouring key. UIButton's default tracking drops such releases.
  override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent?) { grid?.track(touches, phase: .began, event: event) }
  override func touchesMoved(_ touches: Set<UITouch>, with event: UIEvent?) { grid?.track(touches, phase: .moved, event: event) }
  override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent?) { grid?.track(touches, phase: .ended, event: event) }
  override func touchesCancelled(_ touches: Set<UITouch>, with event: UIEvent?) { grid?.track(touches, phase: .cancelled, event: event) }
  override func point(inside point: CGPoint, with event: UIEvent?) -> Bool {
    acceptsPoint?(point) ?? super.point(inside: point, with: event)
  }
  override func accessibilityActivate() -> Bool {
    guard let grid, grid.canActivateKey(self) else { return false }
    if let action = accessibleAction { action(); return true }
    return super.accessibilityActivate()
  }
  override var isHighlighted: Bool {
    didSet {
      backgroundColor = isHighlighted ? .systemGray2 : restingColor
      if oldValue != isHighlighted { onHighlight?(self, isHighlighted) }
    }
  }
}

// One profile is selected before the host measures or attaches the keyboard.
@MainActor
struct KeyboardKeySizing {
  let gridHeight: CGFloat
  let bottomInset: CGFloat
  static let toolbarTop: CGFloat = 7
  // The grid supplies the last four points of the lower margin.
  static let toolbarHeight = toolbarTop + 44 + 3
  var contentHeight: CGFloat { Self.toolbarHeight + gridHeight }
  static let standard: KeyboardKeySizing = {
    if #available(iOS 26.0, *) { return KeyboardKeySizing(gridHeight: 212, bottomInset: 3) }
    return KeyboardKeySizing(gridHeight: 220, bottomInset: 3)
  }()
  static func portrait(width: CGFloat) -> KeyboardKeySizing {
    // Both large portrait references use 45-point keys on a 56-point pitch.
    if abs(width - 430) < 0.5 || abs(width - 440) < 0.5 {
      return KeyboardKeySizing(gridHeight: 222, bottomInset: 5)
    }
    return .standard
  }
  static let current: KeyboardKeySizing = {
    if #available(iOS 26.0, *) {
      let size = UIScreen.main.bounds.size
      if size.height > size.width { return portrait(width: size.width) }
    }
    return .standard
  }()
}

// UIKit keys styled like the system keyboard. No private Apple keyboard engine.
final class KeyGridView: UIView {
  var onInsert: ((String) -> Void)?
  var onDelete: (() -> Void)?
  var onNextKeyboard: ((UIButton, UIEvent?) -> Void)?
  var onKeyPress: (() -> Void)?
  var onPrepareCursor: (() -> Void)?
  var onMoveCursor: ((Int) -> Bool)?
  var onEndCursor: (() -> Void)?
  var cursorUptime: () -> TimeInterval = { ProcessInfo.processInfo.systemUptime }
  weak var previewContainer: UIView?
  var model = KeyboardState()
  var needsGlobe = false
  var returnType: UIReturnKeyType = .default
  var returnEnabled = true { didSet { updateReturnAvailability() } }
  private weak var returnKey: KeyButton?
  private let stack = UIStackView()
  private var repeatTimer: Timer?
  private var lastShift = Date.distantPast
  private var accentBar: UIStackView?
  private weak var activeAccentGesture: UILongPressGestureRecognizer?
  private var accentKeys: [UIButton] = []
  private var selectedAccent: String?
  private var suppressKey = false
  private let preview = KeyPreview()
  private var touchRows: [(view: UIView, keys: [KeyButton])] = []
  private struct Press {
    let key: KeyButton
    let anchor: CGPoint
  }
  private var presses: [AnyHashable: Press] = [:]
  private enum Tap {
    case tracking(AnyHashable, started: TimeInterval)
    case released(KeyButton)
    var isReleased: Bool {
      if case .released = self { return true }
      return false
    }
  }
  private var taps: [Tap] = []
  private var overlapTimer: Timer?
  private weak var previewKey: KeyButton?
  private var numberSlide: (id: AnyHashable, key: KeyButton, row: UIStackView)?
  private var shiftSlide: (id: AnyHashable, key: KeyButton, used: Bool)?
  private struct SpacePress {
    let token = UUID()
    let id: AnyHashable
    let key: KeyButton
    let started: TimeInterval
    var x: CGFloat
    var remainder: CGFloat = 0
    var active = false
    var movable = true
  }
  private var spacePress: SpacePress?
  private var spaceTimer: Timer?
  private var rebuildPending = false
  private var layoutSignature = ""
  private var displayedShift: KeyboardState.Shift?
  private var usesModernKeyAppearance: Bool {
    if #available(iOS 26.0, *) { return true }
    return false
  }

  func track(_ touches: Set<UITouch>, phase: UITouch.Phase, event: UIEvent?) {
    for touch in touches.sorted(by: { $0.timestamp < $1.timestamp }) {
      let id = AnyHashable(ObjectIdentifier(touch)), point = touch.location(in: self)
      switch phase {
      case .began: beginPress(id, at: point, event: event)
      case .moved: movePress(id, to: point, event: event)
      case .ended: endPress(id, at: point, event: event)
      default: cancelPress(id)
      }
    }
  }
  func beginPress(_ id: AnyHashable, at point: CGPoint, event: UIEvent? = nil) {
    guard presses[id] == nil, accentBar == nil, spacePress?.active != true,
          let key = nearestKey(at: point) else { return }
    if spacePress != nil { finishSpacePress() }
    let startsCursor = key.isSpace && presses.isEmpty
    if key.startsNumberSlide, model.page == .letters, presses.isEmpty,
       let bottom = stack.arrangedSubviews.last as? UIStackView {
      numberSlide = (id, key, bottom)
      model.page = .numbers; rebuild()
    }
    presses[id] = Press(key: key, anchor: point)
    if key.isCharacter || key.isSpace {
      taps.append(.tracking(id, started: event?.timestamp ?? cursorUptime()))
    }
    key.isHighlighted = true
    onKeyPress?()
    guard presses[id]?.key === key else { return }
    if key.isShift, model.page == .letters, model.shift == .off, presses.count == 1 {
      shiftSlide = (id, key, false); refreshLetterCasing()
    }
    if startsCursor {
      let press = SpacePress(id: id, key: key, started: cursorUptime(), x: point.x)
      spacePress = press
      let timer = Timer(timeInterval: 0.45, repeats: false) { [weak self, token = press.token] _ in
        guard self?.spacePress?.token == token else { return }
        self?.updateSpaceHold()
      }
      spaceTimer = timer; RunLoop.main.add(timer, forMode: .common)
      onPrepareCursor?()
    }
    if key.isGlobe { onNextKeyboard?(key, event) }
    if key.isDelete { beginDelete() }
  }
  func movePress(_ id: AnyHashable, to point: CGPoint, event: UIEvent? = nil) {
    guard let press = presses[id], accentBar == nil else { return }
    let previous = press.key
    if var space = spacePress, space.id == id {
      guard point.x.isFinite else { return }
      if space.active {
        let distance = space.remainder + min(192, max(-192, point.x - space.x))
        let offset = Int(distance / 6)
        space.x = point.x; space.remainder = distance - CGFloat(offset) * 6
        spacePress = space
        if offset != 0, space.movable, onMoveCursor?(offset) != true,
           spacePress?.token == space.token { spacePress?.movable = false }
        return
      }
      if releaseKey(at: point) === space.key { spacePress?.x = point.x }
      else { finishSpacePress() }
    }
    if previous.isGlobe { onNextKeyboard?(previous, event); return }
    // Keep a tap near a boundary on its original key through small lift-off
    // movements. Compare with the anchor, so a slow deliberate slide still works.
    if hypot(point.x - press.anchor.x, point.y - press.anchor.y) <= 6 { return }
    let next = releaseKey(at: point)
    if previous.isDelete {
      // Delete already acted on touch-down. Leaving it stops repeat and must
      // never insert a second character or restart deletion on re-entry.
      if next !== previous { cancelPress(id) }
      return
    }
    guard let next, next !== previous else { return }
    // Sliding from a character can correct the character, but must never
    // erase text, switch keyboards, change pages or send the message.
    if previous.isCharacter && !next.isCharacter { return }
    guard !next.isDelete, !next.isGlobe else { return }
    presses[id] = Press(key: next, anchor: point)
    releaseHighlight(previous)
    next.isHighlighted = true
  }
  func endPress(_ id: AnyHashable, at point: CGPoint, event: UIEvent? = nil) {
    movePress(id, to: point, event: event)
    guard let key = presses.removeValue(forKey: id)?.key else { return }
    if spacePress?.id == id {
      let consumed = spacePress?.active == true
      finishSpacePress()
      if consumed {
        finishTap(id, releasing: nil)
        key.isHighlighted = false; key.sendActions(for: .touchCancel); finishPresses(); return
      }
    }
    let slide = numberSlide
    let ownsSlide = slide?.id == id
    let shift = shiftSlide
    let ownsShift = shift?.id == id
    let inside = releaseKey(at: point) != nil && accentBar == nil
    releaseHighlight(key)
    if key.isDelete { stopDelete(); finishPresses(); return }
    if finishTap(id, releasing: inside ? key : nil, event: event) { finishPresses(); return }
    if ownsSlide, key === slide?.key { key.sendActions(for: .touchCancel) }
    else if ownsShift, key === shift?.key,
            (!inside || shift?.used == true || model.page != .letters) { key.sendActions(for: .touchCancel) }
    else if key.isGlobe { onNextKeyboard?(key, event) }
    else { key.sendActions(for: inside ? .touchUpInside : .touchCancel) }
    if ownsSlide {
      numberSlide = nil
      if key !== slide?.key || !inside { model.page = .letters }
      // Refresh the retained row too, even if insertion already changed pages.
      layoutSignature = ""; rebuild()
    }
    if ownsShift { shiftSlide = nil; refreshLetterCasing() }
    finishPresses()
  }
  func cancelPress(_ id: AnyHashable) {
    guard let key = presses.removeValue(forKey: id)?.key else { return }
    if spacePress?.id == id { finishSpacePress() }
    releaseHighlight(key)
    if key.isDelete { stopDelete() }
    finishTap(id, releasing: nil)
    key.sendActions(for: .touchCancel)
    if shiftSlide?.id == id { shiftSlide = nil; refreshLetterCasing() }
    if numberSlide?.id == id { numberSlide = nil; model.page = .letters; layoutSignature = ""; rebuild() }
    finishPresses()
  }
  private func releaseHighlight(_ key: KeyButton) {
    if !presses.values.contains(where: { $0.key === key }) { key.isHighlighted = false }
  }

  // A fast second thumb can lift first. Keep its final key until the earlier
  // tap ends or cancels. Remove each entry before calling into the document.
  @discardableResult
  private func finishTap(_ id: AnyHashable, releasing key: KeyButton?, event: UIEvent? = nil) -> Bool {
    guard let index = taps.firstIndex(where: { tap in
      if case .tracking(let owner, _) = tap { return owner == id }
      return false
    }) else { return false }
    if let key { taps[index] = .released(key) } else { taps.remove(at: index) }
    flushTaps(at: event?.timestamp ?? cursorUptime())
    return true
  }

  private func flushTaps(at time: TimeInterval) {
    // Wait only for reversed releases. A resting thumb must not block other
    // keys. After the grace period the held key can still finish normally.
    while let first = taps.first, taps.contains(where: \.isReleased) {
      switch first {
      case .released(let button):
        taps.removeFirst()
        button.sendActions(for: .touchUpInside)
      case .tracking(_, let started):
        if time - started >= 0.15 {
          taps.removeFirst()
          continue
        }
        if overlapTimer == nil {
          let timer = Timer(timeInterval: 0.06, repeats: false) { [weak self] fired in
            guard let self, self.overlapTimer === fired else { return }
            self.overlapTimer = nil; self.flushTaps(at: .infinity)
          }
          overlapTimer = timer; RunLoop.main.add(timer, forMode: .common)
        }
        return
      }
    }
    overlapTimer?.invalidate(); overlapTimer = nil
  }

  // Both the timer and controlled native tests use this elapsed-time boundary.
  func updateSpaceHold() {
    guard let space = spacePress, !space.active, presses.count == 1,
          presses[space.id]?.key === space.key, cursorUptime() - space.started >= 0.45 else { return }
    spaceTimer?.invalidate(); spaceTimer = nil
    spacePress?.active = true
    space.key.isHighlighted = false; preview.removeFromSuperview()
    setCursorTitlesHidden(true)
  }
  private func setCursorTitlesHidden(_ hidden: Bool) {
    for key in touchRows.flatMap({ $0.keys }) {
      key.titleLabel?.alpha = hidden ? 0 : 1; key.imageView?.alpha = hidden ? 0 : 1
    }
  }
  private func finishSpacePress() {
    guard let space = spacePress else { return }
    spaceTimer?.invalidate(); spaceTimer = nil; spacePress = nil
    if space.active { setCursorTitlesHidden(false) }
    onEndCursor?()
  }
  func cancelAllPresses() {
    overlapTimer?.invalidate(); overlapTimer = nil
    taps.removeAll()
    clearAccentPicker()
    for id in Array(presses.keys) { cancelPress(id) }
    finishPresses()
  }
  private func finishPresses() {
    if presses.isEmpty, rebuildPending { rebuildPending = false; rebuild() }
  }
  private func releaseKey(at point: CGPoint) -> KeyButton? {
    guard bounds.insetBy(dx: -12, dy: -12).contains(point) else { return nil }
    return nearestKey(at: CGPoint(x: min(max(0, point.x), bounds.maxX - 0.01), y: min(max(0, point.y), bounds.maxY - 0.01)))
  }

  // Choose the row before the key. A global distance search lets the wider
  // rows steal touches in the side margins of the inset letter row.
  private func nearestKey(at point: CGPoint) -> KeyButton? {
    guard bounds.contains(point) else { return nil }
    var rowKeys: [KeyButton] = []
    var rowDistance = CGFloat.greatestFiniteMagnitude
    for row in touchRows {
      // A disabled Return keeps its hit region instead of redirecting to Space.
      let available = row.keys.filter { ($0.isEnabled || $0.isReturn) && $0.isUserInteractionEnabled && !$0.isHidden && $0.alpha > 0.01 }
      guard !available.isEmpty else { continue }
      let rect = row.view.convert(row.view.bounds, to: self)
      let distance = max(rect.minY - point.y, 0, point.y - rect.maxY)
      if distance < rowDistance { rowDistance = distance; rowKeys = available }
    }
    var result: KeyButton?
    var shortest = CGFloat.greatestFiniteMagnitude
    for key in rowKeys {
      let rect = key.convert(key.bounds, to: self)
      let distance = max(rect.minX - point.x, 0, point.x - rect.maxX)
      if distance < shortest { shortest = distance; result = key }
    }
    return result?.isEnabled == true ? result : nil
  }
  override func hitTest(_ point: CGPoint, with event: UIEvent?) -> UIView? {
    if !isHidden, isUserInteractionEnabled, alpha > 0.01, let bar = accentBar,
       bar.frame.contains(point), let hit = bar.hitTest(bar.convert(point, from: self), with: event) {
      return hit
    }
    // Avoid walking every button and repeating the full grid search in
    // point(inside:) for each candidate on every touch.
    guard !isHidden, isUserInteractionEnabled, alpha > 0.01, bounds.contains(point) else { return nil }
    if accentBar == nil, let key = nearestKey(at: point) { return key }
    return super.hitTest(point, with: event)
  }

  override convenience init(frame: CGRect) {
    self.init(frame: frame, sizing: .standard)
  }
  init(frame: CGRect, sizing: KeyboardKeySizing) {
    super.init(frame: frame)
    isMultipleTouchEnabled = true
    let modern = usesModernKeyAppearance
    // Keep the row gap and toolbar area while using the selected key height.
    stack.axis = .vertical; stack.spacing = modern ? 11 : 10; stack.distribution = .fillEqually
    addSubview(stack); stack.translatesAutoresizingMaskIntoConstraints = false
    NSLayoutConstraint.activate([
      stack.topAnchor.constraint(equalTo: topAnchor, constant: 4),
      stack.bottomAnchor.constraint(equalTo: bottomAnchor, constant: modern ? -sizing.bottomInset : -6),
      stack.leadingAnchor.constraint(equalTo: leadingAnchor, constant: modern ? 6.5 : 6),
      stack.trailingAnchor.constraint(equalTo: trailingAnchor, constant: modern ? -6.5 : -6)
    ])
    rebuild()
  }
  required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }
  override func didMoveToWindow() {
    super.didMoveToWindow()
    if window == nil { cancelAllPresses(); stopDelete(); preview.removeFromSuperview() }
  }
  override var isHidden: Bool { didSet { if isHidden { cancelAllPresses() } } }
  deinit { repeatTimer?.invalidate(); spaceTimer?.invalidate(); overlapTimer?.invalidate() }

  func rebuild() {
    guard accentBar == nil, spacePress?.active != true else { rebuildPending = true; return }
    let signature = "\(model.page):\(needsGlobe):\(returnType.rawValue)"
    if layoutSignature == signature {
      if model.page == .letters, displayedShift != model.shift { refreshLetterCasing() }
      return
    }
    guard presses.isEmpty else { rebuildPending = true; return }
    layoutSignature = signature
    displayedShift = model.shift
    preview.removeFromSuperview()
    stopDelete()
    // UIKit must keep the view that received touchesBegan attached while the
    // finger slides onto the new page. Rebuild the rows around its bottom row.
    stack.arrangedSubviews.filter { $0 !== numberSlide?.row }.forEach { $0.removeFromSuperview() }
    let rows = model.rows
    for (index, letters) in rows.enumerated() {
      let row = UIStackView(); row.axis = .horizontal; row.spacing = 6
      row.distribution = .fillEqually
      if index == 2 {
        let title = model.page == .letters ? "" : (model.page == .numbers ? "#+=" : "123")
        let mode = key(title, special: true) { [weak self] in self?.changeShiftOrSymbols() }
        if model.page == .letters {
          mode.isShift = true
          mode.setImage(UIImage(systemName: model.shift == .caps ? "capslock.fill" : (model.shift == .once ? "shift.fill" : "shift")), for: .normal)
          mode.accessibilityLabel = model.shift == .caps ? L("Desativar maiúsculas") : L("Maiúsculas")
          mode.accessibilityTraits = model.shift == .off ? .keyboardKey : [.keyboardKey, .selected]
        }
        row.addArrangedSubview(mode)
      }
      for text in letters {
        let button = key(text) { [weak self] in
          guard let self = self else { return }
          if self.suppressKey { self.suppressKey = false; return }
          let value = text.allSatisfy(\.isLetter) ?
            (self.model.shift == .off && self.shiftSlide == nil ? text.lowercased() : text.uppercased()) : text
          self.insert(value)
        }
        button.isCharacter = true
        if !KeyboardState.accents(for: text).isEmpty {
          let long = UILongPressGestureRecognizer(target: self, action: #selector(accent(_:)))
          long.minimumPressDuration = 0.35; long.delaysTouchesEnded = false
          button.addGestureRecognizer(long)
          // VoiceOver exposes accents without requiring a drag.
          configureAccentActions(button, title: text)
        }
        row.addArrangedSubview(button)
      }
      if index == 2 {
        let delete = key("", special: true) {}
        delete.setImage(UIImage(systemName: "delete.left"), for: .normal); delete.accessibilityLabel = L("Apagar")
        delete.accessibleAction = { [weak self] in
          guard let self, self.spacePress?.active != true else { return }; self.onDelete?()
        }
        delete.isDelete = true
        row.addArrangedSubview(delete)
      }
      if index == 2, model.page == .letters || usesModernKeyAppearance {
        row.distribution = .fill
        let buttons = row.arrangedSubviews
        // Keep wider gaps beside the side controls on every iOS 26 page.
        let middle = UIStackView(); middle.axis = .horizontal; middle.spacing = 6
        for button in buttons.dropFirst().dropLast() {
          row.removeArrangedSubview(button); button.removeFromSuperview(); middle.addArrangedSubview(button)
        }
        row.insertArrangedSubview(middle, at: 1); row.spacing = 14
        if model.page == .letters {
          // The middle seven letters keep the first row's key width.
          for button in middle.arrangedSubviews {
            button.widthAnchor.constraint(equalTo: row.widthAnchor, multiplier: 0.1, constant: -5.4).isActive = true
          }
        } else {
          // Add one display pixel to each side control without moving punctuation.
          let edgePixel = 1 / max(traitCollection.displayScale, 1)
          row.spacing -= edgePixel
          middle.distribution = .fillEqually
          buttons.first!.widthAnchor.constraint(equalTo: row.widthAnchor, multiplier: 0.15, constant: -13.1 + edgePixel).isActive = true
        }
        buttons.first!.widthAnchor.constraint(equalTo: buttons.last!.widthAnchor).isActive = true
      }
      let container = UIView(); container.addSubview(row); row.translatesAutoresizingMaskIntoConstraints = false
      NSLayoutConstraint.activate([
        row.topAnchor.constraint(equalTo: container.topAnchor), row.bottomAnchor.constraint(equalTo: container.bottomAnchor),
        row.centerXAnchor.constraint(equalTo: container.centerXAnchor),
        // Nine letters use the same key width and spacing as the ten-key row.
        // Their centered inset is half a key pitch at every supported width.
        row.widthAnchor.constraint(equalTo: container.widthAnchor,
          multiplier: model.page == .letters && index == 1 ? 0.9 : 1,
          constant: model.page == .letters && index == 1 ? -0.6 : 0)
      ])
      stack.insertArrangedSubview(container, at: index)
    }
    if let slide = numberSlide {
      let title = model.page == .letters ? "123" : "ABC"
      slide.key.setTitle(title, for: .normal); slide.key.accessibilityLabel = title
      slide.key.startsNumberSlide = model.page == .letters
    } else {
      let bottom = UIStackView(); bottom.axis = .horizontal; bottom.spacing = 6
      // Attach the row before activating constraints against the outer stack.
      stack.addArrangedSubview(bottom)
      let mode = key(model.page == .letters ? "123" : "ABC", special: true) { [weak self] in
        guard let self = self else { return }
        self.model.page = self.model.page == .letters ? .numbers : .letters; self.rebuild()
      }
      mode.startsNumberSlide = model.page == .letters
      if usesModernKeyAppearance {
        mode.titleLabel?.font = .systemFont(ofSize: 18)
        mode.titleLabel?.adjustsFontSizeToFitWidth = true
      }
      bottom.addArrangedSubview(mode)
      let wideBottomControls = usesModernKeyAppearance && !needsGlobe
      // With the system globe below the grid, the side controls each occupy a
      // quarter of the row's key pitch; subtract their visible inter-key gaps.
      mode.widthAnchor.constraint(equalTo: stack.widthAnchor, multiplier: wideBottomControls ? 0.25 : 0.113,
        constant: wideBottomControls ? -4.5 : 0).isActive = true
      if needsGlobe {
        let globe = key("", special: true) {}; globe.setImage(UIImage(systemName: "globe"), for: .normal)
        globe.isGlobe = true
        globe.accessibilityLabel = L("Próximo teclado")
        globe.accessibleAction = { [weak self, weak globe] in
          guard let self, self.spacePress?.active != true, let globe else { return }
          self.onNextKeyboard?(globe, nil)
        }
        globe.addTarget(self, action: #selector(nextKeyboard(_:event:)), for: .allTouchEvents)
        bottom.addArrangedSubview(globe); globe.widthAnchor.constraint(equalTo: mode.widthAnchor).isActive = true
      }
      let space = key(L("espaço")) { [weak self] in self?.insert(" ") }
      space.isSpace = true
      if usesModernKeyAppearance { space.setTitle("", for: .normal) }
      bottom.addArrangedSubview(space)
      let returns: [UIReturnKeyType: String] = [.go: L("ir"), .search: L("buscar"), .send: L("enviar"), .next: L("próximo"), .done: "OK", .join: L("entrar"), .route: L("rota"), .continue: L("Continuar").lowercased(), .google: "Google", .yahoo: "Yahoo"]
      let enter = key(returns[returnType] ?? L("retorno"), special: true) { [weak self] in
        guard let self, self.returnEnabled else { return }; self.insert("\n")
      }
      enter.isReturn = true
      if usesModernKeyAppearance && returnType == .default {
        enter.setTitle("", for: .normal)
        enter.setImage(UIImage(systemName: "return"), for: .normal)
      }
      if returnType != .default {
        enter.restingColor = .systemBlue; enter.backgroundColor = .systemBlue; enter.setTitleColor(.white, for: .normal)
      }
      returnKey = enter; updateReturnAvailability()
      bottom.addArrangedSubview(enter)
      enter.widthAnchor.constraint(equalTo: stack.widthAnchor, multiplier: wideBottomControls ? 0.25 : 0.23,
        constant: wideBottomControls ? -4.5 : 0).isActive = true
    }
    func buttons(in view: UIView) -> [KeyButton] {
      view.subviews.flatMap { child in
        if let key = child as? KeyButton { return [key] }
        return buttons(in: child)
      }
    }
    touchRows = stack.arrangedSubviews.map { (view: $0, keys: buttons(in: $0)) }
    // A second tap can arrive before the next display frame. Publish the new
    // hit regions now, rather than leaving freshly created keys at zero size.
    if bounds.width > 0, bounds.height > 0 {
      setNeedsLayout(); layoutIfNeeded(); stack.setNeedsLayout(); stack.layoutIfNeeded()
    }
  }
  private func updateReturnAvailability() {
    returnKey?.isEnabled = returnEnabled
    returnKey?.alpha = returnEnabled ? 1 : 0.4
    if !returnEnabled { returnKey?.isHighlighted = false }
  }
  private func key(_ title: String, special: Bool = false, action: @escaping () -> Void) -> KeyButton {
    let button = KeyButton(type: .custom)
    let modern = usesModernKeyAppearance
    button.grid = self; button.isMultipleTouchEnabled = true
    if modern && special {
      button.setPreferredSymbolConfiguration(UIImage.SymbolConfiguration(pointSize: 19, weight: .regular), forImageIn: .normal)
    }
    button.restingColor = UIColor { traits in
      // Lift the system material below each dark key instead of covering it
      // with a fixed gray that can match the host application's background.
      if traits.userInterfaceStyle == .dark {
        let stronger = traits.accessibilityContrast == .high
        // The iOS 26 gray tint was measured over both black and blue materials.
        return UIAccessibility.isReduceTransparencyEnabled
          ? UIColor(white: stronger ? 0.6 : 0.47, alpha: 1)
          : UIColor(white: modern && !stronger ? 0.71 : 1, alpha: stronger ? 0.36 : 0.24)
      }
      return special && !modern ? UIColor(white: 0.68, alpha: 1) : .white
    }
    button.backgroundColor = button.restingColor; button.layer.cornerRadius = modern ? 8 : 10
    button.layer.cornerCurve = modern ? .circular : .continuous
    button.layer.shadowColor = UIColor.black.cgColor; button.layer.shadowOpacity = modern ? 0 : 0.12
    button.layer.shadowOffset = CGSize(width: 0, height: 1); button.layer.shadowRadius = 0
    configureTitle(button, title: title)
    button.setTitleColor(.label, for: .normal); button.tintColor = .label
    button.accessibilityTraits = .keyboardKey
    button.acceptsPoint = { [weak self, weak button] point in
      guard let self = self, let button = button else { return false }
      guard self.accentBar == nil, button.isDescendant(of: self.stack) else {
        return button.bounds.contains(point)
      }
      // UIButton uses point(inside:) again while tracking and on release.
      return self.nearestKey(at: button.convert(point, to: self)) === button
    }
    button.onHighlight = { [weak self] key, highlighted in
      guard let self = self else { return }
      if highlighted {
        let currentTitle = key.title(for: .normal) ?? title
        if currentTitle.count == 1, self.showsPressPreview(for: key), self.accentBar == nil, let container = self.previewContainer {
          self.previewKey = key
          self.preview.show(currentTitle, key: key.convert(key.bounds, to: container), in: container, color: key.restingColor)
        }
      } else if self.previewKey === key {
        self.previewKey = nil; self.preview.removeFromSuperview()
      }
    }
    button.addAction(UIAction { [weak self] _ in
      guard let self, self.spacePress?.active != true else { return }; action()
    }, for: .touchUpInside)
    return button
  }
  private func showsPressPreview(for key: KeyButton) -> Bool {
    // A Shift slide changes casing without the popup used by a direct tap.
    guard usesModernKeyAppearance, let slide = shiftSlide else { return true }
    return presses[slide.id]?.key !== key
  }
  private func configureTitle(_ button: KeyButton, title: String) {
    button.setTitle(title, for: .normal); button.accessibilityLabel = title
    let modern = usesModernKeyAppearance
    let uppercaseLetter = title.count == 1 && title.allSatisfy(\.isUppercase)
    let compactGlyph = uppercaseLetter || (title.count == 1 && "0123456789".contains(title))
    let bracketGlyph = title.count == 1 && "()[]{}".contains(title)
    let sentenceMark = title == "?" || title == "!"
    let strokeGlyph = title == "/" || title == "\\" || title == "|"
    let asteriskGlyph = title == "*"
    let singleGlyphSize: CGFloat = modern && strokeGlyph ? 20 :
      (modern && compactGlyph ? 21 : (modern && (bracketGlyph || sentenceMark) ? 22.5 : 25))
    if #available(iOS 27.0, *), uppercaseLetter {
      // The iOS 27 reference has taller capitals and narrower round glyphs.
      let width: UIFont.Width = "CGOQ".contains(title) ? .init(rawValue: -0.1) : .standard
      button.titleLabel?.font = .systemFont(ofSize: 21.75, weight: .init(rawValue: 0.08), width: width)
    } else {
      button.titleLabel?.font = .systemFont(ofSize: modern && asteriskGlyph ? 34 :
        (title.count > 1 ? 16 : singleGlyphSize))
    }
    button.titleVerticalOffset = 0
    // The iOS 26 references use distinct glyph sizes and positions in these groups.
    // Offset titles only; keep key bounds and touch ownership unchanged.
    if modern, title.count == 1 {
      if title.allSatisfy(\.isLowercase) { button.titleVerticalOffset = -7.0 / 3.0 }
      else if compactGlyph { button.titleVerticalOffset = -4.0 / 3.0 }
      else if bracketGlyph || strokeGlyph || title == "-" { button.titleVerticalOffset = -3 }
      else if sentenceMark { button.titleVerticalOffset = -1 }
      else if asteriskGlyph { button.titleVerticalOffset = 5 }
      else if title == "#" { button.titleVerticalOffset = -5.0 / 3.0 }
    }
  }
  fileprivate func canActivateKey(_ button: UIButton) -> Bool {
    window != nil && !isHidden && isUserInteractionEnabled && alpha > 0.01 &&
      button.isEnabled && button.isUserInteractionEnabled && !button.isHidden && button.alpha > 0.01 &&
      button.isDescendant(of: stack) && accentBar == nil && spacePress?.active != true
  }
  private func configureAccentActions(_ button: KeyButton, title: String) {
    button.accessibilityCustomActions = KeyboardState.accents(for: title).dropFirst().map { value in
      UIAccessibilityCustomAction(name: value) { [weak self, weak button] _ in
        guard let self, let button, self.canActivateKey(button),
              button.title(for: .normal) == title else { return false }
        self.insert(value); return true
      }
    }
  }
  private func refreshLetterCasing() {
    // Keep UIKit's touch receivers attached while Shift changes their titles.
    displayedShift = model.shift
    let upper = shiftSlide != nil || model.shift != .off
    for button in touchRows.flatMap({ $0.keys }) {
      if button.isShift {
        button.setImage(UIImage(systemName: model.shift == .caps ? "capslock.fill" : (upper ? "shift.fill" : "shift")), for: .normal)
        button.accessibilityLabel = model.shift == .caps ? L("Desativar maiúsculas") : L("Maiúsculas")
        button.accessibilityTraits = upper ? [.keyboardKey, .selected] : .keyboardKey
      } else if let title = button.title(for: .normal), title.count == 1, title.allSatisfy(\.isLetter) {
        let next = upper ? title.uppercased() : title.lowercased()
        if next != title {
          configureTitle(button, title: next); configureAccentActions(button, title: next)
          if button === previewKey, button.isHighlighted, showsPressPreview(for: button), accentBar == nil, let container = previewContainer {
            preview.show(next, key: button.convert(button.bounds, to: container), in: container, color: button.restingColor)
          }
        }
      }
    }
  }
  private func insert(_ text: String) {
    guard spacePress?.active != true else { return }
    if text.contains(where: \.isLetter) { shiftSlide?.used = true }
    model.didInsert(text); onInsert?(text); rebuild()
  }
  private func changeShiftOrSymbols() {
    if model.page == .letters {
      let now = Date(); model.toggleShift(caps: now.timeIntervalSince(lastShift) < 0.3); lastShift = now
    } else { model.page = model.page == .numbers ? .symbols : .numbers }
    rebuild()
  }
  @objc private func nextKeyboard(_ button: UIButton, event: UIEvent?) { onNextKeyboard?(button, event) }
  private func beginDelete() {
    guard spacePress?.active != true else { return }
    stopDelete()
    let delay = Timer(timeInterval: 0.4, repeats: false) { [weak self] fired in
      guard let self, self.repeatTimer === fired else { return }
      let repeating = Timer(timeInterval: 0.08, repeats: true) { [weak self] fired in
        guard let self, self.repeatTimer === fired else { return }; self.onDelete?()
      }
      // Claim the next timer before calling out: deletion can cancel this press.
      self.repeatTimer = repeating; RunLoop.main.add(repeating, forMode: .common)
      self.onDelete?()
    }
    repeatTimer = delay; RunLoop.main.add(delay, forMode: .common)
    onDelete?()
  }
  private func stopDelete() { repeatTimer?.invalidate(); repeatTimer = nil }
  private func clearAccentPicker() {
    accentBar?.removeFromSuperview(); accentBar = nil; accentKeys = []
    activeAccentGesture = nil; selectedAccent = nil; suppressKey = false
  }
  @objc private func accent(_ gesture: UILongPressGestureRecognizer) {
    guard let button = gesture.view as? UIButton, let title = button.title(for: .normal) else { return }
    if gesture.state == .began {
      guard accentBar == nil, spacePress?.active != true else { return }
      preview.removeFromSuperview()
      suppressKey = true
      var choices = KeyboardState.accents(for: title)
      let bar = UIStackView(); bar.axis = .horizontal; bar.distribution = .fillEqually
      let modern = usesModernKeyAppearance
      let center = button.convert(CGPoint(x: button.bounds.midX, y: 0), to: self)
      // Keep the entire picker inside the keyboard above the first row.
      let room = KeyboardKeySizing.toolbarHeight + center.y
      let lift = min(modern ? 73 : 52, room)
      let height = min(modern ? 68 : 46, lift - 2)
      bar.spacing = modern ? 0 : 2
      let padding: CGFloat = modern ? 11 : 0
      if modern {
        bar.isLayoutMarginsRelativeArrangement = true
        let inset = max(0, (height - 48) / 2)
        bar.layoutMargins = UIEdgeInsets(top: inset, left: padding, bottom: inset, right: padding)
      }
      // Keep extended rows at their existing pitch so a drag toward R still selects é.
      let cellWidth: CGFloat = modern ? (choices.count > 7 ? 37 : 40) : 42
      // Extended rows need room to keep the held key over its base choice.
      let fittedCellWidth = choices.count > 7 ? min(cellWidth, (bounds.width - 2 * padding) / CGFloat(choices.count + 2)) : cellWidth
      let preferredWidth = CGFloat(choices.count) * fittedCellWidth + (modern ? CGFloat(choices.count - 1) * bar.spacing + 2 * padding : 0)
      let width = min(bounds.width - 12, preferredWidth)
      let cell = (width - 2 * padding - CGFloat(choices.count - 1) * bar.spacing) / CGFloat(choices.count)
      var baseIndex = 0, origin: CGFloat = 6, distance = CGFloat.greatestFiniteMagnitude
      // Keep the base aligned; prefer the rightmost equally aligned slot for right-half keys.
      for offset in choices.indices {
        let index = center.x > bounds.midX ? choices.count - 1 - offset : offset
        let relativeCenter = padding + cell / 2 + CGFloat(index) * (cell + bar.spacing)
        let proposed = center.x - relativeCenter
        let candidate = min(max(6, proposed), bounds.width - width - 6)
        let gap = abs(candidate - proposed)
        if gap < distance { baseIndex = index; origin = candidate; distance = gap }
      }
      let base = choices.removeFirst(); choices.insert(base, at: baseIndex)
      bar.frame = CGRect(x: origin, y: center.y - lift, width: width, height: height)
      bar.backgroundColor = modern ? UIColor { traits in
        // Keep the measured gray opaque so toolbar buttons cannot show through.
        if traits.userInterfaceStyle == .dark {
          return traits.accessibilityContrast == .high ? UIColor(white: 0.36, alpha: 1) :
            UIColor(red: 68.0 / 255, green: 73.0 / 255, blue: 78.0 / 255, alpha: 1)
        }
        return .white
      } : .secondarySystemBackground
      bar.layer.cornerRadius = modern ? 10 : 8
      accentKeys = choices.map { value in
        let key = key(value) {}
        if modern {
          key.titleLabel?.font = .systemFont(ofSize: 22)
          key.titleVerticalOffset = 0
          key.layer.cornerRadius = 10
        }
        bar.addArrangedSubview(key); return key
      }
      accentBar = bar; activeAccentGesture = gesture; addSubview(bar); selectedAccent = title
      // The picker extends above the grid into the controller's toolbar area.
      superview?.bringSubviewToFront(self)
    }
    guard activeAccentGesture === gesture, let bar = accentBar else { return }
    if gesture.state == .began || gesture.state == .changed {
      let point = gesture.location(in: bar)
      bar.layoutIfNeeded()
      let index = gesture.state == .began ? (accentKeys.firstIndex { $0.title(for: .normal) == title } ?? 0) :
        (accentKeys.indices.min { abs(accentKeys[$0].frame.midX - point.x) < abs(accentKeys[$1].frame.midX - point.x) } ?? 0)
      for (i, key) in accentKeys.enumerated() {
        key.backgroundColor = i == index ? .systemBlue : .clear; key.setTitleColor(i == index ? .white : .label, for: .normal)
        key.accessibilityTraits = i == index ? [.keyboardKey, .selected] : .keyboardKey
      }
      selectedAccent = accentKeys[index].title(for: .normal)
    }
    if [.ended, .cancelled, .failed].contains(gesture.state) {
      let selection = selectedAccent
      // Finish this press before insertion calls back into the grid.
      clearAccentPicker()
      if gesture.state == .ended, let selection = selection { insert(selection) }
      finishPresses()
    }
  }
}
