import UIKit

// One profile is selected before the host measures or attaches the keyboard.
@MainActor
struct KeyboardKeySizing {
  var isLandscape = false
  var toolbarTop: CGFloat = 7
  var gridHeight: CGFloat = 212
  var bottomInset: CGFloat = 3
  var margin: CGFloat = 6.5
  var gap: CGFloat = 11
  // The 44-point controls have equal margins. The grid supplies the last four
  // points of the lower one.
  var toolbarHeight: CGFloat { 2 * toolbarTop + 40 }
  var contentHeight: CGFloat { toolbarHeight + gridHeight }
  static let standard = KeyButton.modern ? KeyboardKeySizing()
    : KeyboardKeySizing(gridHeight: 220, bottomInset: 6, margin: 6, gap: 10)
  // Every landscape reference uses 32-point keys on a 40-point pitch.
  static let landscape = KeyboardKeySizing(isLandscape: true, toolbarTop: 3, gridHeight: 158, bottomInset: 2, margin: 4, gap: 8)
  static func portrait(width: CGFloat) -> KeyboardKeySizing {
    // Both large portrait references use 45-point keys on a 56-point pitch.
    if KeyButton.modern, abs(width - 430) < 0.5 || abs(width - 440) < 0.5 {
      return KeyboardKeySizing(gridHeight: 222, bottomInset: 5)
    }
    return .standard
  }
  // The process can start in landscape and open the next keyboard in portrait.
  static let portrait = portrait(width: min(UIScreen.main.bounds.width, UIScreen.main.bounds.height))
  static var current: KeyboardKeySizing { screenIsLandscape ? .landscape : .portrait }
  static var screenIsLandscape: Bool { UIScreen.main.traitCollection.verticalSizeClass == .compact }
}

// UIKit keys styled like the system keyboard. No private Apple keyboard engine.
//
// The grid owns every touch and the keys only draw. Each point belongs to the
// nearest key, so no gap or margin loses a tap. A key types when its finger
// lifts or when the next finger lands, so the text keeps the touch order. The
// distances and times below were measured on the iOS 27 system keyboard.
final class KeyGridView: UIView {
  var onInsert: ((String) -> Void)?
  var onDelete: (() -> Void)?
  var onDeleteWord: (() -> Void)?
  var onNextKeyboard: ((UIButton, UIEvent?) -> Void)?
  var onKeyPress: (() -> Void)?
  var onPrepareCursor: (() -> Void)?
  var onMoveCursor: ((Int) -> Bool)?
  var onEndCursor: (() -> Void)?
  var onNextLetters: (() -> [Character: Float])?
  var uptime: () -> TimeInterval = { ProcessInfo.processInfo.systemUptime }
  weak var previewContainer: UIView?
  var model = KeyboardState()
  var needsGlobe = false
  var returnType: UIReturnKeyType = .default
  var returnEnabled = true { didSet { if oldValue != returnEnabled { updateReturnAvailability() } } }
  // The other letters that the tap of the last `onInsert` can mean.
  private(set) var doubts: TapDoubts = [:]

  // MARK: Presses

  private struct Press {
    let id: AnyHashable
    let started: TimeInterval
    let start: CGPoint
    // A slide changes the key, but Shift still capitalizes and 123 still returns.
    let origin: KeyButton
    var key: KeyButton
    var anchor: CGPoint
    var point: CGPoint
    // The key already acted, but its finger is still down.
    var spent = false
    // Another key typed while this Shift or page key was held.
    var chorded = false
    var locksCaps = false
    var borrowed: (page: KeyboardState.Page, from: KeyboardState.Page, shift: KeyboardState.Shift)?
  }
  // In touch-down order.
  private var presses: [Press] = []
  private var lastPress = -TimeInterval.infinity
  private var lastInsert = -TimeInterval.infinity
  private var lastShift = -TimeInterval.infinity
  private var hold: (id: AnyHashable, since: TimeInterval, delay: TimeInterval)?
  private var holdTimer: Timer?
  private var deleteTimer: Timer?
  private var deletions = 0
  // The last key was Delete.
  private var erasing = false
  private var picker: (id: AnyHashable, view: AccentPicker)?
  private struct Cursor {
    let id: AnyHashable
    let since: TimeInterval
    let delay: TimeInterval
    var x: CGFloat
    var time: TimeInterval
    var remainder: CGFloat = 0
    var movable = true
  }
  private var cursor: Cursor?
  private let preview = KeyPreview()
  private weak var previewedKey: KeyButton?
  private var lingering: (key: KeyButton, timer: Timer)?

  // How far the top row reaches above this view. A fast tap can land high, and nobody
  // chooses a suggestion so soon after a key. The system keyboard types its letters up
  // to 34 points above the keys in the first 0.2 s after a touch, and 8 points after 0.35 s.
  func reach(at time: TimeInterval) -> CGFloat { min(29.5, max(4, 29.5 - 170 * (time - lastPress - 0.2))) }

  override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent?) { track(touches, phase: .began, event: event) }
  override func touchesMoved(_ touches: Set<UITouch>, with event: UIEvent?) { track(touches, phase: .moved, event: event) }
  override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent?) { track(touches, phase: .ended, event: event) }
  override func touchesCancelled(_ touches: Set<UITouch>, with event: UIEvent?) { track(touches, phase: .cancelled, event: event) }
  private func track(_ touches: Set<UITouch>, phase: UITouch.Phase, event: UIEvent?) {
    for touch in touches.sorted(by: { $0.timestamp < $1.timestamp }) {
      let id = AnyHashable(ObjectIdentifier(touch)), point = touch.location(in: self)
      switch phase {
      case .began: cancelPress(id); begin(id, at: point, time: touch.timestamp)
      case .moved: movePress(id, to: point, time: touch.timestamp)
      case .ended: end(id, at: point, time: touch.timestamp)
      default: cancelPress(id)
      }
    }
  }
  func beginPress(_ id: AnyHashable, at point: CGPoint) { begin(id, at: point, time: uptime()) }
  func movePress(_ id: AnyHashable, to point: CGPoint) { movePress(id, to: point, time: uptime()) }
  func endPress(_ id: AnyHashable, at point: CGPoint) { end(id, at: point, time: uptime()) }

  private func begin(_ id: AnyHashable, at point: CGPoint, time: TimeInterval) {
    guard !presses.contains(where: { $0.id == id }) else { return }
    endLinger()
    // A second finger does nothing while Space moves the cursor.
    if let cursor, time - cursor.since >= cursor.delay { return }
    commitHeldKeys(at: time)
    guard let key = intendedKey(at: point), key.isEnabled else { return }
    erasing = key.kind == .delete
    var press = Press(id: id, started: time, start: point, origin: key, key: key, anchor: point, point: point)
    if key.kind == .page { press.borrowed = (key.target, model.page, model.shift) }
    press.locksCaps = key.kind == .shift && time - lastShift <= 0.32
    presses.append(press)
    // The tap after a caps lock starts again, so it unlocks.
    lastPress = time; lastShift = key.kind == .shift && !press.locksCaps ? time : -.infinity
    // The system never shades a page key, and it shades Shift only when it is
    // held. The new arrow and capitals already answer a tap on Shift.
    if key.kind == .shift {
      _ = schedule(after: 0.1) { grid in
        if grid.presses.contains(where: { $0.id == id && $0.started == time && $0.key === key && !$0.locksCaps }) { key.isHighlighted = true }
      }
    } else if key.kind != .page { key.isHighlighted = true }
    onKeyPress?()
    guard presses.contains(where: { $0.id == id }) else { return }
    switch key.kind {
    case .character, .space: startHold(id, since: time)
    case .shift:
      // The second tap locks while its finger is down.
      if press.locksCaps { model.toggleShift(caps: true) }
      refreshCasing()
    case .page:
      model.page = key.target; rebuild()
      // The key that switches back is now below the finger. A slide starts there.
      if let index = presses.firstIndex(where: { $0.id == id }) { presses[index].key = self.key(at: point) ?? key }
    case .delete: startDelete()
    case .enter, .globe: break
    }
  }
  private func movePress(_ id: AnyHashable, to point: CGPoint, time: TimeInterval) {
    guard let index = presses.firstIndex(where: { $0.id == id }), !presses[index].spent,
          point.x.isFinite, point.y.isFinite else { return }
    presses[index].point = point
    if cursor?.id == id { moveCursor(to: point.x, at: time); return }
    if let picker, picker.id == id { picker.view.select(at: point.x); return }
    guard let next = slide(presses[index], to: point) else { return }
    let previous = presses[index].key
    if previous.kind == .delete {
      // Delete already acted. Leaving it stops the repeat and types nothing.
      presses[index].spent = true; release(previous); stopDelete(); return
    }
    // A slide can correct a character. It never erases, sends or switches.
    guard next.kind == .character || next.kind == .space else { return }
    presses[index].key = next; presses[index].anchor = point
    release(previous); next.isHighlighted = true
    startHold(id, since: uptime())
  }
  private func end(_ id: AnyHashable, at point: CGPoint, time: TimeInterval) {
    movePress(id, to: point, time: time)
    guard let index = presses.firstIndex(where: { $0.id == id }) else { return }
    let press = presses.remove(at: index)
    guard !press.spent else { return }
    // A finger that leaves the keyboard types nothing. But a fast tap can land high, and lift a little higher.
    let stays = hypot(point.x - press.start.x, point.y - press.start.y) < 16
    let reached = picker?.id == id ? point.y < press.key.frame.maxY + 60 : stays || point.y >= -31 && point.y <= bounds.maxY + 40
    release(press.key, lingers: reached && picker?.id != id)
    finish(press, acts: reached, at: time)
  }
  func cancelPress(_ id: AnyHashable) {
    guard let index = presses.firstIndex(where: { $0.id == id }) else { return }
    let press = presses.remove(at: index)
    guard !press.spent else { return }
    release(press.key)
    finish(press, acts: false, at: uptime())
  }
  func cancelAllPresses() {
    endLinger()
    for press in presses { cancelPress(press.id) }
  }
  // The focus moved. The keys that are down belong to the old field and type
  // nothing. But a code field moves the focus after each character, and the next
  // finger can be down before that news arrives. That tap is for the new field.
  func fieldDidChange() {
    model.didChangeText()
    let follows = uptime() - lastInsert < 0.3
    for press in presses {
      let tap = [.character, .space, .enter].contains(press.key.kind) && picker?.id != press.id && cursor?.id != press.id
      if !follows || !tap { cancelPress(press.id) }
    }
  }
  // The next touch proves that each earlier one was a complete tap. Type it
  // now, so the lift order or a late cancellation cannot lose or move it.
  func commitHeldKeys() { commitHeldKeys(at: uptime()) }
  private func commitHeldKeys(at time: TimeInterval) {
    for id in presses.map(\.id) {
      guard let index = presses.firstIndex(where: { $0.id == id }), !presses[index].spent else { continue }
      let press = presses[index]
      // Shift and page keys stay held, because the next key can use them.
      guard press.key.kind != .shift, press.key.kind != .page else { continue }
      presses[index].spent = true
      release(press.key)
      finish(press, acts: true, at: time)
    }
  }
  // The press is already spent or removed here, because typing calls back into the grid.
  private func finish(_ press: Press, acts: Bool, at time: TimeInterval) {
    if hold?.id == press.id { stopHold() }
    var accent: String?, moved = false
    if let picker, picker.id == press.id { accent = picker.view.value; closePicker() }
    if let cursor, cursor.id == press.id {
      // A busy main thread can start the cursor before it reads a quick lift.
      moved = time - cursor.since >= cursor.delay
      endCursor()
    }
    // Only a complete tap on Shift can be the first one of a caps lock.
    if press.origin.kind == .shift, !acts || press.chorded || press.key.kind != .shift { lastShift = -.infinity }
    switch press.key.kind {
    case .character, .space, .enter:
      if acts, !moved, press.key.isEnabled { insert(accent ?? press.key.text, doubts: accent == nil ? doubts(about: press) : [:]) }
    case .delete: stopDelete()
    case .shift: if acts, !press.chorded, !press.locksCaps, model.page == .letters { model.toggleShift() }
    case .page, .globe: break
    }
    // A tap on 123 stays on its page. A slide or a chord only borrows the page.
    if let borrowed = press.borrowed, press.chorded || !acts || press.key.kind != .page, model.page == borrowed.page {
      model.page = borrowed.from; model.keepShift(borrowed.shift)
    }
    rebuild()
  }
  private func insert(_ text: String, doubts: TapDoubts = [:]) {
    lastInsert = uptime(); self.doubts = doubts
    let letter = text.contains(where: \.isLetter)
    for index in presses.indices where presses[index].key.kind == .page || (letter && presses[index].key.kind == .shift) {
      presses[index].chorded = true
    }
    model.didInsert(text); onInsert?(text); rebuild()
  }

  // MARK: Highlight and preview

  private func release(_ key: KeyButton, lingers: Bool = false) {
    endLinger()
    guard !presses.contains(where: { $0.key === key && !$0.spent }) else { return }
    guard lingers, key.kind != .shift else { key.isHighlighted = false; return }
    // A very short tap must still show its key. On screen this is the 0.05 s of
    // the system keyboard.
    lingering = (key, schedule(after: 0.045) { $0.endLinger() })
  }
  private func endLinger() {
    guard let (key, timer) = lingering else { return }
    lingering = nil; timer.invalidate()
    if !presses.contains(where: { $0.key === key && !$0.spent }) { key.isHighlighted = false }
  }
  func highlightDidChange(_ key: KeyButton) {
    guard key.kind == .character else { return }
    if key.isHighlighted {
      previewedKey = key; showPreview()
    } else if previewedKey === key { hidePreview() }
  }
  private func showPreview() {
    // A Shift slide changes casing without the popup used by a direct tap.
    guard let key = previewedKey, picker == nil, let container = previewContainer,
          !presses.contains(where: { $0.key === key && $0.origin.kind == .shift }) else { return }
    preview.show(key.currentTitle ?? key.text, above: key.convert(key.bounds, to: container), in: container)
  }
  private func hidePreview() { previewedKey = nil; preview.isHidden = true }

  // MARK: Holds

  private func schedule(after delay: TimeInterval, _ action: @escaping (KeyGridView) -> Void) -> Timer {
    let timer = Timer(timeInterval: delay, repeats: false) { [weak self] _ in if let self { action(self) } }
    RunLoop.main.add(timer, forMode: .common)
    return timer
  }
  private func startHold(_ id: AnyHashable, since: TimeInterval) {
    stopHold()
    guard let press = presses.first(where: { $0.id == id }) else { return }
    // Space right after a letter is part of the typing, so it waits longer.
    if press.origin.kind == .space, press.key.kind == .space { hold = (id, since, since - lastInsert < 0.5 ? 0.55 : 0.4) }
    else if KeyboardState.accents(for: press.key.text).count > 1 { hold = (id, since, 0.4) }
    guard let hold else { return }
    holdTimer = schedule(after: max(0, hold.since + hold.delay - uptime())) { $0.updateHold() }
  }
  private func stopHold() { holdTimer?.invalidate(); holdTimer = nil; hold = nil }
  // Both the timer and controlled native tests use this elapsed-time boundary.
  func updateHold() {
    guard let hold, let press = presses.first(where: { $0.id == hold.id && !$0.spent }) else { return }
    let remaining = hold.since + hold.delay - uptime()
    guard remaining < 0.005 else {
      holdTimer?.invalidate(); holdTimer = schedule(after: remaining) { $0.updateHold() }
      return
    }
    stopHold()
    if press.key.kind == .space {
      cursor = Cursor(id: hold.id, since: hold.since, delay: hold.delay, x: press.point.x, time: uptime())
      release(press.key)
      setKeysBlank(true); onPrepareCursor?()
    } else { openPicker(press) }
  }
  private func openPicker(_ press: Press) {
    let view = AccentPicker(choices: KeyboardState.accents(for: press.key.text), key: press.key.frame,
                            start: press.point.x, ceiling: -sizing.toolbarHeight, width: bounds.width)
    preview.isHidden = true
    picker = (press.id, view); addSubview(view)
    // The picker extends above the grid into the controller's toolbar area.
    superview?.bringSubviewToFront(self)
  }
  private func closePicker() { picker?.view.removeFromSuperview(); picker = nil }

  private func moveCursor(to x: CGFloat, at time: TimeInterval) {
    guard var next = cursor else { return }
    // Like a trackpad, a quick drag moves the cursor farther than the finger. The
    // curve is the one of the system keyboard. An average letter is 7.7 points wide.
    let step = x - next.x, elapsed = min(time - next.time, 0.02), speed = elapsed > 0 ? abs(step) / elapsed : 0
    let letter: CGFloat = 7.7, distance = next.remainder + step * min(2.8, max(1, 0.85 + speed / 420))
    // Step over a letter just after its middle, so a finger that trembles there does not flicker.
    let offset = Int(distance / letter + (distance < 0 ? -0.4 : 0.4))
    next.x = x; next.time = time; next.remainder = distance - CGFloat(offset) * letter
    cursor = next
    if offset != 0, next.movable, onMoveCursor?(offset) != true, cursor?.id == next.id { cursor?.movable = false }
  }
  private func endCursor() { cursor = nil; setKeysBlank(false); onEndCursor?() }
  private func setKeysBlank(_ blank: Bool) {
    UIView.animate(withDuration: 0.2, delay: 0, options: [.beginFromCurrentState, .allowUserInteraction, .curveEaseOut]) {
      for key in self.rows.joined() { key.isBlank = blank }
    }
  }

  private func startDelete() {
    deletions = 0; repeatDelete(after: 0.5); onDelete?()
  }
  private func repeatDelete(after delay: TimeInterval) {
    deleteTimer?.invalidate()
    deleteTimer = schedule(after: delay) { grid in
      grid.deletions += 1
      let word = grid.deletions > 20 && grid.onDeleteWord != nil
      // Claim the next timer before calling out: deletion can cancel this press.
      grid.repeatDelete(after: word ? 0.175 : 0.1)
      grid.onKeyPress?()
      if word { grid.onDeleteWord?() } else { grid.onDelete?() }
    }
  }
  private func stopDelete() { deleteTimer?.invalidate(); deleteTimer = nil }

  // MARK: Geometry

  // Choose the row before the key, so each row owns its side margins.
  private func key(at point: CGPoint) -> KeyButton? {
    var index = 0
    while index + 1 < rows.count, point.y >= border(below: index) { index += 1 }
    let row = rows[index]
    for (key, next) in zip(row, row.dropFirst()) where point.x < (key.frame.maxX + next.frame.minX) / 2 { return key }
    return row.last
  }
  private func border(below index: Int) -> CGFloat {
    (rows[index][0].frame.maxY + rows[index + 1][0].frame.minY) / 2
  }
  private struct Miss { let key: KeyButton, x: CGFloat, y: CGFloat }
  private var pitch: CGSize {
    CGSize(width: rows[0][0].frame.width + 6, height: rows[1][0].frame.minY - rows[0][0].frame.minY)
  }
  private func misses(at point: CGPoint) -> [Miss] {
    let half = rows[0][0].frame.width / 2
    return rows.flatMap { row -> [Miss] in
      // A side margin belongs to the outer key. A wide key is as near as its
      // nearest part with the size of a letter key.
      let x = min(max(point.x, row[0].frame.minX + half), row[row.count - 1].frame.maxX - half)
      return row.filter { $0.kind != .globe }.map { key in
        Miss(key: key, x: max(0, key.frame.minX + half - x, x - key.frame.maxX + half), y: abs(point.y - key.frame.midY))
      }
    }
  }
  // Fingers miss a key by a normal distribution. This is its value in powers of ten.
  private func fit(_ miss: Miss) -> Float {
    -Float(pow(miss.x / (0.187 * pitch.width), 2) + pow(miss.y / 9, 2)) / 2 / log(10)
  }
  // Near a border the likely next letter wins, so the borders move up to 7 points
  // between the keys of a row and 12 points between two rows. The middle of a key
  // always acts as that key. The numbers here and in `fit` reproduce the borders
  // of the system keyboard.
  private func intendedKey(at point: CGPoint) -> KeyButton? {
    guard let literal = key(at: point), model.page == .letters else { return key(at: point) }
    let misses = misses(at: point), pitch = pitch
    guard let own = misses.first(where: { $0.key === literal }),
          [.shift, .page].contains(literal.kind) ? !literal.frame.contains(point) : own.x > pitch.width / 3 || own.y > pitch.height * 0.3,
          let odds = onNextLetters?(), !odds.isEmpty else { return literal }
    let scores = misses.map { miss -> (key: KeyButton, value: Float) in
      let chance: Float
      switch miss.key.kind {
      // The next tap after Delete is often Delete.
      case .delete: chance = erasing ? 1 : -2.5
      case .shift: chance = -2.5
      case .page, .globe: chance = -4.5
      // A wrong space cuts a word, so Space needs better odds than a letter. A wrong
      // return can also send the message, and it seldom comes inside a word.
      case .space: chance = odds[" "].map { $0 - 0.8 } ?? -2
      case .enter: chance = (odds[" "] ?? -3) - 3
      default: chance = miss.key.text.lowercased().first.flatMap { odds[$0] } ?? -3
      }
      return (miss.key, chance + fit(miss))
    }
    return scores.max { $0.value < $1.value }?.key
  }
  // The word shows later what a tap near a border was. A slide chooses its key.
  private func doubts(about press: Press) -> TapDoubts {
    guard press.key === press.origin, model.page == .letters else { return [:] }
    let misses = misses(at: press.anchor).filter { [.character, .space].contains($0.key.kind) }
    guard let own = misses.first(where: { $0.key === press.key }) else { return [:] }
    var doubts: TapDoubts = [:]
    for miss in misses where miss.key !== press.key {
      let cost = fit(own) - fit(miss)
      if cost < 3.8, let letter = miss.key.text.lowercased().first { doubts[letter] = cost }
    }
    return doubts
  }
  // A finger rolls when it lands and lifts. A press keeps its key until the
  // finger moves on purpose and clearly leaves the area of that key.
  private func slide(_ press: Press, to point: CGPoint) -> KeyButton? {
    guard hypot(point.x - press.anchor.x, point.y - press.anchor.y) >= 16 else { return nil }
    for (index, row) in rows.enumerated() {
      guard let column = row.firstIndex(where: { $0 === press.key }) else { continue }
      let frame = press.key.frame
      let left = column == 0 ? -CGFloat.infinity : (row[column - 1].frame.maxX + frame.minX) / 2 - 7
      let right = column == row.count - 1 ? CGFloat.infinity : (frame.maxX + row[column + 1].frame.minX) / 2 + 7
      let top = index == 0 ? -CGFloat.infinity : border(below: index - 1) - 14
      let bottom = index == rows.count - 1 ? CGFloat.infinity : border(below: index) + 6
      if point.x >= left, point.x <= right, point.y >= top, point.y <= bottom { return nil }
      return key(at: point)
    }
    // The page changed below this finger. Its key stays valid until it lifts.
    return nil
  }
  override func hitTest(_ point: CGPoint, with event: UIEvent?) -> UIView? {
    guard !isHidden, isUserInteractionEnabled, alpha > 0.01 else { return nil }
    if let picker { return picker.view.frame.contains(point) || bounds.contains(point) ? self : nil }
    guard bounds.contains(point) else { return nil }
    // The system input-mode menu needs the original touch on its button.
    if needsGlobe, let globe, key(at: point) === globe { return globe }
    return self
  }

  // MARK: Keys

  private final class Page: UIView {
    var rows: [[KeyButton]] = []
  }
  // Every page keeps its keys, so a page change never creates one below a finger.
  private var pages: [KeyboardState.Page: Page] = [:]
  private var page: Page?
  private var rows: [[KeyButton]] = []
  private let mode = KeyButton(kind: .page), space = KeyButton(kind: .space), enter = KeyButton(kind: .enter)
  private var globe: KeyButton?
  // The keys below a finger move when the phone rotates.
  var sizing: KeyboardKeySizing { didSet { cancelAllPresses(); setNeedsLayout() } }
  private var shown: (page: KeyboardState.Page, globe: Bool)?
  private var shownReturn: UIReturnKeyType?
  private var shownCasing: (shift: KeyboardState.Shift, upper: Bool)?

  override convenience init(frame: CGRect) { self.init(frame: frame, sizing: .standard) }
  init(frame: CGRect, sizing: KeyboardKeySizing) {
    self.sizing = sizing
    super.init(frame: frame)
    isMultipleTouchEnabled = true
    space.setText(" ", title: KeyButton.modern ? "" : L("espaço")); space.accessibilityLabel = L("espaço")
    enter.setText("\n", title: "")
    if KeyButton.modern { mode.wordSize = 18; mode.titleLabel?.adjustsFontSizeToFitWidth = true }
    for key in [mode, space, enter] { key.grid = self; addSubview(key) }
    rebuild()
  }
  required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }
  deinit { holdTimer?.invalidate(); deleteTimer?.invalidate(); lingering?.timer.invalidate() }
  override func didMoveToWindow() {
    super.didMoveToWindow()
    if window == nil { cancelAllPresses() }
  }
  override var isHidden: Bool { didSet { if isHidden { cancelAllPresses() } } }

  // Shows the current model. A finger that is down keeps its key.
  func rebuild() {
    if shown?.page != model.page || shown?.globe != needsGlobe {
      let next = pages[model.page] ?? makePage(model.page)
      pages[model.page] = next
      if page !== next {
        endLinger()
        page?.removeFromSuperview(); insertSubview(next, at: 0); page = next
      }
      showMode(); showGlobe()
      rows = next.rows + [[mode, needsGlobe ? globe : nil, space, enter].compactMap { $0 }]
      shown = (model.page, needsGlobe)
      // The next touch can arrive before the next frame, so place the keys now.
      setNeedsLayout(); layoutIfNeeded()
    }
    if shownReturn != returnType { showReturn() }
    refreshCasing()
  }
  private func makePage(_ name: KeyboardState.Page) -> Page {
    let page = Page()
    var state = KeyboardState(); state.page = name; state.shift = .off
    page.rows = state.rows.map { $0.map { text in let key = KeyButton(kind: .character); key.setText(text); return key } }
    let side: KeyButton
    if name == .letters { side = KeyButton(kind: .shift); shownCasing = nil }
    else {
      side = KeyButton(kind: .page)
      side.target = name == .numbers ? .symbols : .numbers
      if KeyButton.modern { side.wordSize = 15 }
      side.setTitle(name == .numbers ? "#+=" : "123")
    }
    let delete = KeyButton(kind: .delete)
    delete.setSymbol("delete.left", pressed: "delete.left.fill")
    delete.accessibilityLabel = L("Apagar")
    page.rows[2] = [side] + page.rows[2] + [delete]
    for key in page.rows.joined() { key.grid = self; page.addSubview(key) }
    return page
  }
  private func showMode() {
    mode.target = model.page == .letters ? .numbers : .letters
    mode.setTitle(model.page == .letters ? "123" : "ABC")
  }
  private func showGlobe() {
    guard needsGlobe != (globe != nil) else { return }
    globe?.removeFromSuperview(); globe = nil
    guard needsGlobe else { return }
    let key = KeyButton(kind: .globe)
    key.grid = self; key.setSymbol("globe"); key.accessibilityLabel = L("Próximo teclado")
    key.addTarget(self, action: #selector(pressGlobe), for: .touchDown)
    key.addTarget(self, action: #selector(nextKeyboard(_:event:)), for: .allTouchEvents)
    globe = key; addSubview(key)
  }
  @objc private func pressGlobe() { commitHeldKeys(); onKeyPress?() }
  @objc private func nextKeyboard(_ button: UIButton, event: UIEvent?) { onNextKeyboard?(button, event) }
  private func showReturn() {
    shownReturn = returnType
    let titles: [UIReturnKeyType: String] = [.go: L("ir"), .search: L("buscar"), .send: L("enviar"), .next: L("próximo"), .done: "OK", .join: L("entrar"), .route: L("rota"), .continue: L("Continuar").lowercased(), .google: "Google", .yahoo: "Yahoo"]
    var symbol = KeyButton.modern && returnType == .default ? "return" : nil
    var prominent = returnType != .default
    // iOS 27 draws every action as a symbol and leaves Next in the key color.
    if #available(iOS 27.0, *) {
      switch returnType {
      case .default: break
      case .next, .continue: symbol = "chevron.right"; prominent = false
      case .search, .google, .yahoo: symbol = "magnifyingglass"
      case .send: symbol = "arrow.up"
      case .done: symbol = "checkmark"
      case .emergencyCall: symbol = "phone"
      default: symbol = "arrow.right"
      }
    }
    enter.setAction(symbol: symbol, title: titles[returnType] ?? L("retorno"), prominent: prominent)
    updateReturnAvailability()
  }
  private func updateReturnAvailability() {
    enter.isEnabled = returnEnabled
    if !returnEnabled { enter.isHighlighted = false }
  }
  private func refreshCasing() {
    guard let letters = pages[.letters] else { return }
    let upper = model.shift != .off || presses.contains { $0.origin.kind == .shift && !$0.spent }
    if let shownCasing, shownCasing.shift == model.shift, shownCasing.upper == upper { return }
    let recased = shownCasing?.upper != upper
    shownCasing = (model.shift, upper)
    for key in letters.rows.joined() {
      if key.kind == .shift {
        key.setSymbol(model.shift == .caps ? "capslock.fill" : upper ? "shift.fill" : "shift")
        key.accessibilityLabel = model.shift == .caps ? L("Desativar maiúsculas") : L("Maiúsculas")
        key.accessibilityTraits = upper ? [.keyboardKey, .selected] : .keyboardKey
      } else if key.kind == .character, recased {
        key.setText(upper ? key.text.uppercased() : key.text.lowercased())
        // After the lift, the preview keeps the letter that was typed.
        if key === previewedKey, lingering == nil { showPreview() }
      }
    }
  }
  override func layoutSubviews() {
    super.layoutSubviews()
    guard let page, bounds.width > 0, bounds.height > 0 else { return }
    page.frame = bounds
    for key in rows.joined() { key.isCompact = sizing.isLandscape }
    let modern = KeyButton.modern, landscape = sizing.isLandscape, margin = sizing.margin, gap = sizing.gap
    let scale = max(traitCollection.displayScale, 1), width = bounds.width - 2 * margin
    let height = (bounds.height - 4 - sizing.bottomInset - 3 * gap) / 4
    func pixel(_ value: CGFloat) -> CGFloat { (value * scale).rounded() / scale }
    func place(_ keys: [KeyButton], row: Int, from start: CGFloat = 0, widths: [CGFloat], gaps: (sides: CGFloat, keys: CGFloat) = (6, 6)) {
      let top = pixel(4 + CGFloat(row) * (height + gap)), bottom = pixel(4 + CGFloat(row) * (height + gap) + height)
      var x = margin + start
      for (index, key) in keys.enumerated() {
        let left = pixel(x), right = pixel(x + widths[index])
        key.frame = CGRect(x: left, y: top, width: right - left, height: bottom - top)
        x += widths[index] + (index == 0 || index == keys.count - 2 ? gaps.sides : gaps.keys)
      }
    }
    // Every letter keeps the width of the ten-key row, and Z starts at the
    // second letter of the row above it.
    let letter = 0.1 * width - 5.4, side = landscape ? 0.13 * width - 5.2 : 0.15 * width - 13.1
    let apart = 0.15 * width + 0.9 - side
    for (index, row) in page.rows.enumerated() {
      let letters = model.page == .letters
      if index < 2 {
        place(row, row: index, from: row.count == 9 ? 0.05 * width + 0.3 : 0, widths: row.map { _ in letter })
      } else if letters {
        place(row, row: 2, widths: row.map { $0.kind == .character ? letter : side }, gaps: (apart, 6))
      } else if modern || landscape {
        // Add one display pixel to each side control without moving punctuation.
        let edge = landscape ? 0 : 1 / scale, middle = (0.7 * width - 25.8) / 5
        place(row, row: 2, widths: row.map { $0.kind == .character ? middle : side + edge }, gaps: (apart - edge, 6))
      } else {
        place(row, row: 2, widths: row.map { _ in (width - 36) / 7 })
      }
    }
    // With the system globe below the grid, the side controls each occupy a
    // quarter of the row's key pitch; subtract their visible inter-key gaps.
    // In landscape they each cover two letters.
    let first: CGFloat, last: CGFloat
    if landscape { last = 2 * letter + 6; first = needsGlobe ? letter : last }
    else if modern, !needsGlobe { first = 0.25 * width - 4.5; last = first }
    else { first = 0.113 * width; last = 0.23 * width }
    let globes: [CGFloat] = needsGlobe ? [first] : []
    let middle = width - first - last - globes.reduce(0, +) - 6 * CGFloat(rows[3].count - 1)
    place(rows[3], row: 3, widths: [first] + globes + [middle, last])
  }

  // MARK: Accessibility

  func canActivate(_ key: KeyButton) -> Bool {
    window != nil && !isHidden && isUserInteractionEnabled && alpha > 0.01 &&
      key.isEnabled && key.isUserInteractionEnabled && !key.isHidden && key.alpha > 0.01 &&
      key.isDescendant(of: self) && picker == nil && cursor == nil
  }
  // VoiceOver and other assistive input act on a key without a touch.
  func activate(_ key: KeyButton) {
    guard cursor == nil, key.isEnabled else { return }
    onKeyPress?()
    switch key.kind {
    case .character, .space, .enter: insert(key.text)
    case .delete: onDelete?()
    case .shift:
      let time = uptime(), locks = time - lastShift <= 0.32
      model.toggleShift(caps: locks); lastShift = locks ? -.infinity : time; rebuild()
    case .page: model.page = key.target; rebuild()
    // The globe reports its own control events.
    case .globe: break
    }
  }
  func accentActions(for key: KeyButton) -> [UIAccessibilityCustomAction] {
    let title = key.text
    return KeyboardState.accents(for: title).dropFirst().map { value in
      UIAccessibilityCustomAction(name: value) { [weak self, weak key] _ in
        guard let self, let key, self.canActivate(key), key.text == title else { return false }
        self.insert(value); return true
      }
    }
  }
}
