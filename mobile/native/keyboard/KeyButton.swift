import UIKit

// One key cap: its look and its accessibility. The grid owns the touches,
// because a finger can land on one key and lift on another.
final class KeyButton: UIButton {
  enum Kind { case character, space, enter, delete, shift, page, globe }
  let kind: Kind
  weak var grid: KeyGridView?
  // The text that this key types. Its casing changes together with the title.
  private(set) var text = ""
  // The page that a 123, ABC or #+= key opens.
  var target = KeyboardState.Page.letters
  private var titleOffset: CGFloat = 0
  private var resting: UIColor
  private var pressed: UIColor
  private var disabled: UIColor
  private var blank = KeyButton.blankColor
  private var symbolColors = (resting: UIColor.label, pressed: UIColor.label)

  static let modern: Bool = {
    if #available(iOS 26.0, *) { return true }
    return false
  }()

  init(kind: Kind) {
    self.kind = kind
    let special = kind != .character && kind != .space
    resting = special ? Self.specialColor : Self.characterColor
    pressed = kind == .character ? Self.pressedCharacterColor : Self.pressedSpecialColor
    disabled = resting
    super.init(frame: .zero)
    backgroundColor = resting
    layer.cornerRadius = Self.modern ? 8 : 10
    layer.cornerCurve = Self.modern ? .circular : .continuous
    layer.shadowColor = UIColor.black.cgColor; layer.shadowOpacity = Self.modern ? 0 : 0.12
    layer.shadowOffset = CGSize(width: 0, height: 1); layer.shadowRadius = 0
    setTitleColor(.label, for: .normal); setTitleColor(Self.disabledLabelColor, for: .disabled); tintColor = .label
    accessibilityTraits = .keyboardKey
    sizeGlyph()
    // VoiceOver and other assistive input activate a key without a touch.
    addAction(UIAction { [weak self] _ in
      guard let self else { return }; self.grid?.activate(self)
    }, for: .touchUpInside)
  }
  required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }

  override var isHighlighted: Bool {
    didSet {
      guard oldValue != isHighlighted else { return }
      updateColors()
      grid?.highlightDidChange(self)
    }
  }
  override var isEnabled: Bool { didSet { if oldValue != isEnabled { updateColors() } } }
  // While Space moves the cursor, the caps are blank and fade into the material.
  var isBlank = false {
    didSet {
      guard oldValue != isBlank else { return }
      titleLabel?.alpha = isBlank ? 0 : 1; imageView?.alpha = isBlank ? 0 : 1
      updateColors()
    }
  }
  override func titleRect(forContentRect contentRect: CGRect) -> CGRect {
    super.titleRect(forContentRect: contentRect).offsetBy(dx: 0, dy: titleOffset)
  }
  override func imageRect(forContentRect contentRect: CGRect) -> CGRect {
    super.imageRect(forContentRect: contentRect)
      .offsetBy(dx: 0, dy: Self.modern && (kind == .shift || kind == .delete) ? 2.0 / 3.0 : 0)
  }
  override func accessibilityActivate() -> Bool {
    guard let grid, grid.canActivate(self) else { return false }
    sendActions(for: .touchUpInside); return true
  }
  // VoiceOver offers the accents without a drag. Build them only on request.
  override var accessibilityCustomActions: [UIAccessibilityCustomAction]? {
    get { kind == .character ? grid?.accentActions(for: self) : nil }
    set {}
  }

  // MARK: Look

  private static let characterColor = restingColor(special: false)
  private static let specialColor = restingColor(special: true)
  private static func restingColor(special: Bool) -> UIColor {
    UIColor { traits in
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
  }
  // Measured on the iOS 27 system keyboard. A letter turns a light gray below
  // its preview. The other keys have no preview, so they turn darker.
  private static let pressedCharacterColor = shade(light: UIColor(white: 0.9, alpha: 1), lift: 0.33)
  private static let pressedSpecialColor = modern ? shade(light: UIColor(white: 0, alpha: 0.13), lift: 0.44) : .systemGray2
  // A Return key that cannot act keeps its color, but a blue one turns gray.
  private static let disabledActionColor = shade(light: UIColor(white: 0, alpha: 0.15), lift: 0.4)
  private static let disabledLabelColor = UIColor.label.withAlphaComponent(0.1)
  private static func shade(light: UIColor, lift: CGFloat) -> UIColor {
    UIColor { traits in
      guard traits.userInterfaceStyle == .dark else { return light }
      let stronger = traits.accessibilityContrast == .high
      return UIAccessibility.isReduceTransparencyEnabled ? UIColor(white: stronger ? 0.75 : 0.62, alpha: 1)
        : UIColor(white: 1, alpha: stronger ? lift + 0.16 : lift)
    }
  }
  private static let blankColor = UIColor { traits in
    traits.userInterfaceStyle == .dark ? UIColor(white: 1, alpha: 0.1) : .systemGray6.resolvedColor(with: traits)
  }

  private func updateColors() {
    backgroundColor = isBlank ? blank : !isEnabled ? disabled : isHighlighted ? pressed : resting
    tintColor = !isEnabled ? Self.disabledLabelColor : isHighlighted ? symbolColors.pressed : symbolColors.resting
  }
  // A prominent Return key is blue. iOS 27 shows a symbol, and the key looks
  // like a letter key while it is pressed.
  func setAction(symbol: String?, title: String, prominent: Bool) {
    let inverts = prominent && symbol != nil
    resting = !prominent ? Self.specialColor : inverts ? UIColor(red: 0, green: 122.0 / 255, blue: 1, alpha: 1) : .systemBlue
    pressed = inverts ? Self.characterColor : Self.pressedSpecialColor
    disabled = prominent ? Self.disabledActionColor : resting
    blank = prominent ? .clear : Self.blankColor
    symbolColors = (prominent ? .white : .label, prominent && !inverts ? .white : .label)
    setTitle(symbol == nil ? title : "")
    accessibilityLabel = title
    setTitleColor(prominent ? .white : .label, for: .normal)
    setSymbol(symbol)
    updateColors()
  }
  // The explicit images also keep UIButton from dimming the symbol.
  func setSymbol(_ name: String?, pressed: String? = nil) {
    let image = name.flatMap { UIImage(systemName: $0) }
    setImage(image, for: .normal); setImage(image, for: .disabled)
    setImage(pressed.flatMap { UIImage(systemName: $0) } ?? image, for: .highlighted)
  }
  // The system key caps show slanted quotation marks for the straight ones.
  private static let slanted = modern ? ["\"": "\u{2033}", "'": "\u{2032}"] : [:]
  // Some caps do not show the character that they type.
  func setText(_ value: String, title: String? = nil) {
    text = value; setTitle(title ?? Self.slanted[value] ?? value); accessibilityLabel = value
  }
  func setTitle(_ title: String) {
    setTitle(title, for: .normal); accessibilityLabel = title
    sizeGlyph()
  }
  // The size of a title such as 123.
  var wordSize: CGFloat = 16 { didSet { sizeGlyph() } }
  // The landscape keys are lower and have smaller glyphs.
  var isCompact = false { didSet { if oldValue != isCompact { sizeGlyph() } } }
  private func sizeGlyph() {
    let title = title(for: .normal) ?? ""
    if title.count > 1 {
      let signs = Self.modern && title == "#+="
      titleOffset = signs ? -0.7 : 0
      titleLabel?.font = .systemFont(ofSize: signs ? 13.5 : isCompact ? min(wordSize, title == "ABC" ? 17 : 15) : wordSize)
    } else {
      let glyph = Self.glyph(title, scale: isCompact ? 0.87 : 1)
      titleLabel?.font = glyph.font
      // Capitals and signs are closer to the middle of a low key.
      titleOffset = glyph.offset + (isCompact && Self.modern && !title.allSatisfy(\.isLowercase) ? 1.25 : 0)
    }
    if Self.modern, kind != .character, kind != .space {
      setPreferredSymbolConfiguration(UIImage.SymbolConfiguration(pointSize: isCompact ? 18 : 19, weight: .regular), forImageIn: .normal)
    }
  }
  // The preview enlarges the cap. Small letters and low signs grow less.
  static func previewGlyph(_ title: String) -> (font: UIFont, offset: CGFloat) {
    switch title {
    case ".", ",": return (.systemFont(ofSize: 38), 0.3)
    case ":": return (.systemFont(ofSize: 36), -3)
    case "_": return (.systemFont(ofSize: 33), 2.5)
    case "#": return (.systemFont(ofSize: 29), 1)
    case _ where title.allSatisfy(\.isLowercase): return (.systemFont(ofSize: 38), 0.2)
    default:
      let glyph = glyph(title, scale: 1.65)
      return (glyph.font, glyph.offset + 3.25)
    }
  }
  private static func glyph(_ title: String, scale: CGFloat) -> (font: UIFont, offset: CGFloat) {
    let cap = cap(title)
    if #available(iOS 27.0, *), title.contains(where: { $0.isUppercase || $0.isNumber }) {
      // The iOS 27 reference has taller capitals and narrower round glyphs.
      let width: UIFont.Width = "CGOQ".contains(title) ? .init(rawValue: -0.1) : .standard
      return (.systemFont(ofSize: 21.75 * scale, weight: .init(rawValue: 0.08), width: width), cap.offset * scale)
    }
    return (.systemFont(ofSize: cap.size * scale), cap.offset * scale)
  }
  // The key caps of the system keyboard, measured glyph by glyph. Most symbols
  // have the size of the digits, and signs and brackets align with the capitals.
  private static func cap(_ title: String) -> (size: CGFloat, offset: CGFloat) {
    guard modern else { return (25, 0) }
    switch title {
    case "/", "\\", "|": return (20, -3)
    case "(", ")", "[", "]", "{", "}": return (22.5, -3)
    case "?", "!": return (22.5, -1)
    case "-", "+", "<", ">": return (22.5, -2.7)
    case "~": return (24, -2.7)
    case "=": return (19, -2.7)
    case "@": return (21.5, -1.8)
    case "$", "&", "%", "€", "£", "¥", ";", "\u{2032}", "\u{2033}": return (22, -1)
    case ":", "#": return (25, -1.3)
    case ".", ",": return (25, 1)
    case "_": return (22, 2)
    case "^": return (19, -1.8)
    case "*": return (34, 5)
    case "•": return (36, -3.5)
    default: return title.allSatisfy(\.isLowercase) ? (25, -7.0 / 3.0) : (21, -4.0 / 3.0)
    }
  }
}
