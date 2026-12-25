import UIKit

// The preview stays inside the extension, including for the top row.
final class KeyPreview: UIView {
  private let shape = CAShapeLayer()
  private let label = UILabel()
  // iOS 27 shows a separate rounded square. Earlier versions join it to the key.
  static let floats: Bool = {
    if #available(iOS 27.0, *) { return true }
    return false
  }()
  override init(frame: CGRect) {
    super.init(frame: frame)
    isUserInteractionEnabled = false; isAccessibilityElement = false
    layer.addSublayer(shape); addSubview(label)
    label.textAlignment = .center; label.textColor = .label
    label.font = .systemFont(ofSize: 34)
    layer.shadowColor = UIColor.black.cgColor
    if Self.floats { liftFromKeys() }
    else { layer.shadowOpacity = 0.2; layer.shadowRadius = 3; layer.shadowOffset = CGSize(width: 0, height: 1) }
  }
  required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }
  override func traitCollectionDidChange(_ previousTraitCollection: UITraitCollection?) {
    super.traitCollectionDidChange(previousTraitCollection)
    if traitCollection.hasDifferentColorAppearance(comparedTo: previousTraitCollection) { updateFillColor() }
  }
  private func updateFillColor() {
    // A CGColor does not follow the view's dynamic appearance traits.
    shape.fillColor = UIColor.keyPopup.resolvedColor(with: traitCollection).cgColor
  }
  func show(_ text: String, above key: CGRect, in container: UIView) {
    label.text = text
    let path = Self.floats ? layoutSquare(above: key, width: container.bounds.width)
      : layoutBalloon(around: key, width: container.bounds.width)
    shape.path = path; layer.shadowPath = path
    isHidden = false
    // Other views can move to the front between two presses.
    if container.subviews.last !== self { container.addSubview(self) }
    updateFillColor()
  }
  private func layoutSquare(above key: CGRect, width: CGFloat) -> CGPath {
    // The square keeps its height for the lower keys of landscape too.
    let size = CGSize(width: key.width + 24, height: min(197.0 / 3.0, key.minY - 3))
    frame = CGRect(x: min(max(0, key.midX - size.width / 2), width - size.width), y: key.minY - 3 - size.height,
                   width: size.width, height: size.height)
    let glyph = KeyButton.previewGlyph(label.text ?? "")
    label.font = glyph.font; label.frame = bounds.offsetBy(dx: 0.5, dy: glyph.offset)
    return UIBezierPath(roundedRect: bounds, cornerRadius: 14).cgPath
  }
  private func layoutBalloon(around key: CGRect, width container: CGFloat) -> CGPath {
    let width = max(54, key.width + 22), cap = min(54, max(44, key.minY - 6))
    let centeredX = key.midX - width / 2
    var leadingInset: CGFloat = 2
    if #available(iOS 26.0, *), centeredX < leadingInset { leadingInset = key.minX }
    let x = min(max(leadingInset, centeredX), container - width - 2)
    let top = max(0, key.minY - cap - 9)
    frame = CGRect(x: x, y: top, width: width, height: key.maxY - top)
    let stemLeft = key.minX - x, stemRight = key.maxX - x
    let path = UIBezierPath()
    path.move(to: CGPoint(x: 12, y: 0))
    path.addLine(to: CGPoint(x: width - 12, y: 0))
    path.addQuadCurve(to: CGPoint(x: width, y: 12), controlPoint: CGPoint(x: width, y: 0))
    path.addLine(to: CGPoint(x: width, y: cap - 12))
    path.addCurve(to: CGPoint(x: stemRight, y: cap + 14),
      controlPoint1: CGPoint(x: width, y: cap + 2), controlPoint2: CGPoint(x: stemRight, y: cap + 1))
    path.addLine(to: CGPoint(x: stemRight, y: bounds.height - 8))
    path.addQuadCurve(to: CGPoint(x: stemRight - 8, y: bounds.height), controlPoint: CGPoint(x: stemRight, y: bounds.height))
    path.addLine(to: CGPoint(x: stemLeft + 8, y: bounds.height))
    path.addQuadCurve(to: CGPoint(x: stemLeft, y: bounds.height - 8), controlPoint: CGPoint(x: stemLeft, y: bounds.height))
    path.addLine(to: CGPoint(x: stemLeft, y: cap + 14))
    path.addCurve(to: CGPoint(x: 0, y: cap - 12),
      controlPoint1: CGPoint(x: stemLeft, y: cap + 1), controlPoint2: CGPoint(x: 0, y: cap + 2))
    path.addLine(to: CGPoint(x: 0, y: 12))
    path.addQuadCurve(to: CGPoint(x: 12, y: 0), controlPoint: .zero); path.close()
    var titleOffset: CGFloat = 0
    if #available(iOS 26.0, *) { titleOffset = 13.0 / 3.0 }
    label.frame = CGRect(x: 0, y: titleOffset, width: width, height: cap)
    return path.cgPath
  }
}

// The accents of a held key. The finger that opened the row also moves the
// selection, so this view only draws and the grid keeps the touch.
final class AccentPicker: UIView {
  let choices: [String]
  private(set) var selection: Int
  var value: String { choices[selection] }
  private let cells: [UILabel]
  private let start: CGFloat
  private var follows = false

  // `key` is the frame of the held key and `ceiling` the highest free point,
  // both in the coordinates of a superview with the given width.
  init(choices: [String], key: CGRect, start: CGFloat, ceiling: CGFloat, width: CGFloat) {
    let style = Style.current, count = CGFloat(choices.count)
    let bottom = key.minY - style.gap
    let height = min(style.height, bottom - ceiling)
    // The variants extend to the left of a key in the right half. These few
    // keep them on the right instead.
    let trailing = key.midX > width / 2 && !"123456789&%!".contains(choices[0])
    var base = trailing ? choices.count - 1 : 0, origin: CGFloat = 0
    var cell = style.cellWidth(key, choices.count), total = count * cell + 2 * style.padding
    if KeyPreview.floats {
      // At the edge of the screen the row moves inward, and the base takes the
      // cell above the key. The other variants then lie on both sides.
      origin = min(max(0, key.midX - style.padding - (CGFloat(base) + 0.5) * cell), width - total)
      base = min(choices.count - 1, max(0, Int((key.midX - origin - style.padding) / cell)))
    } else {
      // An extended row uses narrower cells to keep the held key over its base choice.
      if choices.count > 7 { cell = min(cell, (width - 2 * style.padding) / (count + 2)) }
      total = min(width - 12, count * cell + (count - 1) * style.spacing + 2 * style.padding)
      cell = (total - 2 * style.padding - (count - 1) * style.spacing) / count
      var distance = CGFloat.greatestFiniteMagnitude
      for index in trailing ? choices.indices.reversed() : Array(choices.indices) {
        let proposed = key.midX - (style.padding + cell / 2 + CGFloat(index) * (cell + style.spacing))
        let candidate = min(max(6, proposed), width - total - 6)
        if abs(candidate - proposed) < distance { base = index; origin = candidate; distance = abs(candidate - proposed) }
      }
    }
    var ordered = Array(choices.dropFirst()); ordered.insert(choices[0], at: base)
    self.choices = ordered; self.start = start; selection = base
    cells = ordered.map { value in
      let label = UILabel()
      label.text = value; label.textAlignment = .center
      label.font = .systemFont(ofSize: style.fontSize)
      label.layer.cornerRadius = min(style.radius, 10); label.layer.masksToBounds = true
      return label
    }
    super.init(frame: CGRect(x: origin, y: bottom - height, width: total, height: height))
    isUserInteractionEnabled = false
    backgroundColor = style.color; layer.cornerRadius = style.radius
    if KeyPreview.floats { layer.cornerCurve = .continuous; liftFromKeys() }
    // A row that the top of the keyboard cuts keeps a margin around its cells.
    let cellHeight = min(style.cellHeight, height - min(11, 2 * style.padding))
    for (index, label) in cells.enumerated() {
      label.frame = CGRect(x: style.padding + CGFloat(index) * (cell + style.spacing), y: (height - cellHeight) / 2,
                           width: cell, height: cellHeight)
      addSubview(label)
    }
    highlight()
  }
  required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }

  // A resting finger keeps the base letter, wherever it touched the key.
  func select(at x: CGFloat) {
    if abs(x - start) >= 14 { follows = true }
    guard follows else { return }
    let next = cells.indices.min { abs(cells[$0].frame.midX - (x - frame.minX)) < abs(cells[$1].frame.midX - (x - frame.minX)) } ?? 0
    if next != selection { selection = next; highlight() }
  }
  private func highlight() {
    for (index, label) in cells.enumerated() {
      let selected = index == selection
      label.backgroundColor = !selected ? .clear : KeyPreview.floats ? .accentSelection : .systemBlue
      label.textColor = selected && !KeyPreview.floats ? .white : .label
    }
  }

  private struct Style {
    var cellWidth: (CGRect, Int) -> CGFloat
    var cellHeight, height, spacing, padding, gap, radius, fontSize: CGFloat
    var color: UIColor
    static let current: Style = {
      if KeyPreview.floats {
        return Style(cellWidth: { key, _ in key.width + 4 }, cellHeight: 143.0 / 3.0, height: 203.0 / 3.0, spacing: 0, padding: 10,
                     gap: 3, radius: 20, fontSize: 22.5, color: .keyPopup)
      }
      if #available(iOS 26.0, *) {
        // Keep extended rows at their existing pitch so a drag toward R still selects é.
        return Style(cellWidth: { _, count in count > 7 ? 37 : 40 }, cellHeight: 48, height: 68, spacing: 0, padding: 11,
                     gap: 5, radius: 10, fontSize: 22, color: UIColor { traits in
          // Keep the measured gray opaque so toolbar buttons cannot show through.
          guard traits.userInterfaceStyle == .dark else { return .white }
          return traits.accessibilityContrast == .high ? UIColor(white: 0.36, alpha: 1) :
            UIColor(red: 68.0 / 255, green: 73.0 / 255, blue: 78.0 / 255, alpha: 1)
        })
      }
      return Style(cellWidth: { _, _ in 42 }, cellHeight: 46, height: 46, spacing: 2, padding: 0, gap: 6, radius: 8,
                   fontSize: 25, color: .secondarySystemBackground)
    }()
  }
}

private extension UIView {
  // The soft shadow of the iOS 27 key popups.
  func liftFromKeys() {
    layer.shadowColor = UIColor.black.cgColor; layer.shadowOpacity = 0.1
    layer.shadowRadius = 13; layer.shadowOffset = CGSize(width: 0, height: 5)
  }
}

private extension UIColor {
  static let keyPopup = UIColor { $0.userInterfaceStyle == .dark ? UIColor(white: 0.33, alpha: 1) : .white }
  static let accentSelection = UIColor { traits in
    traits.userInterfaceStyle == .dark ? UIColor(red: 98.0 / 255, green: 98.0 / 255, blue: 101.0 / 255, alpha: 1)
      : UIColor(red: 228.0 / 255, green: 228.0 / 255, blue: 230.0 / 255, alpha: 1)
  }
}
