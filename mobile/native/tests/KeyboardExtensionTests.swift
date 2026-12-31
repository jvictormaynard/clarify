import UIKit
import XCTest

final class KeyboardExtensionTests: XCTestCase {
  private var fixtureRoot: URL {
    URL(fileURLWithPath: Bundle(for: Self.self).object(forInfoDictionaryKey: "ClarifyFixtureDirectory") as! String)
  }
  private func acceptSystemOpenPrompt() {
    let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
    let open = springboard.alerts.buttons["Open"]
    if open.waitForExistence(timeout: 5) { open.tap() }
  }
  func testActivationContainerReceivesOpenURL() throws {
    continueAfterFailure = false
    let app = XCUIApplication(); app.launch()
    app.buttons["Open activation fixture"].tap()
    acceptSystemOpenPrompt()
    let receipt = fixtureRoot.appendingPathComponent("return-trace.json")
    let delivered = expectation(for: NSPredicate { _, _ in FileManager.default.fileExists(atPath: receipt.path) }, evaluatedWith: nil)
    wait(for: [delivered], timeout: 10)
    try FileManager.default.copyItem(at: receipt, to: fixtureRoot.appendingPathComponent("container-preflight.json"))
    try FileManager.default.removeItem(at: receipt)
    app.activate()
  }
  private func open(_ title: String, in app: XCUIApplication) {
    // Keep a live query. Binding the row's snapshot identity can fail when
    // Settings rebuilds its SwiftUI list between finding a row and tapping it.
    // The keyboard settings page and its first row can both be titled
    // "Keyboards". Restrict the query to actionable rows, excluding headers.
    let row = app.cells.matching(NSPredicate(format: "label BEGINSWITH %@", title)).firstMatch
    let button = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@ OR identifier == %@", title, title)).firstMatch
    // Settings can finish its tap event before publishing the next list.
    // Wait for its rows before scrolling; an early swipe can dismiss the sheet.
    if !row.waitForExistence(timeout: 3) { _ = button.waitForExistence(timeout: 3) }
    for _ in 0..<8 {
      let item = row.exists ? row : button
      if item.exists && item.isHittable {
        item.tap()
        if ["General", "Keyboard", "Keyboards"].contains(title) {
          let titles = title == "Keyboard" ? ["Keyboard", "Keyboards"] : [title]
          let header = app.navigationBars.matching(NSPredicate(format: "identifier IN %@ OR label IN %@", titles, titles)).firstMatch
          XCTAssertTrue(header.waitForExistence(timeout: 10), "Settings navigation did not complete: \(title)")
        }
        return
      }
      app.swipeUp()
    }
    XCTFail("Settings item unavailable: \(title). \(app.debugDescription)")
  }
  private func checkTrace(in app: XCUIApplication, opening: String, strict: Bool = true, monotonic: Bool = false) throws {
    let raw = try XCTUnwrap(app.staticTexts["keyboard-frames"].value as? String)
    let values = try JSONDecoder().decode([String: [Double]].self, from: Data(raw.utf8))
    let heights = values.values.flatMap { $0 }
    XCTAssertFalse(heights.isEmpty)
    let trace = XCTAttachment(string: "\(opening): \(raw)"); trace.name = opening
    trace.lifetime = .keepAlways; add(trace)
    continueAfterFailure = true
    defer { continueAfterFailure = false }
    if strict {
      XCTAssertTrue(heights.allSatisfy { $0 < 400 }, "\(opening): \(values)")
      if monotonic {
        let visible = values["visibleFrames"] ?? []
        XCTAssertFalse(visible.isEmpty, "Opening must include presentation samples")
        var peak = -Double.infinity, retreat = 0.0
        for height in visible {
          peak = max(peak, height); retreat = max(retreat, peak - height)
        }
        XCTAssertLessThanOrEqual(retreat, 3, "The opening must not reverse during its animation: \(values)")
      }
    }
    // Publication may defer the known transient overshoot, but must still
    // reject a keyboard that stays oversized or covers the bottom row.
    XCTAssertLessThan(values["displayFrames"]?.last ?? .infinity, 400, "The keyboard must settle at its usable height")
    let minimumHeight: Double
    if #available(iOS 26.0, *) { minimumHeight = 266 } else { minimumHeight = 274 }
    XCTAssertGreaterThanOrEqual(values["displayFrames"]?.last ?? 0, minimumHeight, "The keyboard must remain fully visible")
  }
  private func expectText(_ text: String, in app: XCUIApplication) {
    if app.textFields["composer"].value as? String == text { return }
    let inserted = expectation(for: NSPredicate { _, _ in
      app.textFields["composer"].value as? String == text
    }, evaluatedWith: nil)
    wait(for: [inserted], timeout: 3)
  }
  // iOS 27 can detach the entire remote accessibility subtree while leaving
  // the keyboard on screen. Only a pixel-identical, responsive keyboard can
  // prove that opening. Never tap Start using a remembered coordinate.
  private func verifyDetachedKeyboard(in app: XCUIApplication, previous: XCUIScreenshot,
                                      current: XCUIScreenshot, q: CGRect, text: String) throws {
    let input = app.otherElements["inputView"].firstMatch
    guard !app.keys.firstMatch.exists, !app.buttons["clarify.keyboard.start"].exists,
          app.staticTexts["input-language"].value as? String == "pt-BR", input.exists else {
      XCTFail("The keyboard controls are missing or incomplete")
      return
    }
    let bounds = app.frame, region = input.frame
    guard !q.isEmpty, region.contains(q), bounds.contains(region), region.width == bounds.width else {
      XCTFail("Cannot locate the previous keyboard in the current input view")
      return
    }
    func pixels(_ shot: XCUIScreenshot) throws -> Data {
      let image = shot.image
      let rect = region.offsetBy(dx: -bounds.minX, dy: -bounds.minY)
        .applying(CGAffineTransform(scaleX: image.scale, y: image.scale))
      let crop = try XCTUnwrap(image.cgImage?.cropping(to: rect))
      return try XCTUnwrap(UIImage(cgImage: crop).pngData())
    }
    guard try pixels(previous) == pixels(current) else {
      XCTFail("The detached keyboard differs from the last accessible opening")
      return
    }
    expectText(text, in: app)
    app.coordinate(withNormalizedOffset: .zero)
      .withOffset(CGVector(dx: q.midX - bounds.minX, dy: q.midY - bounds.minY)).tap()
    expectText(text + "q", in: app)
  }
  private func captureKeyboardReference(_ name: String, uppercase: Bool, in app: XCUIApplication) throws {
    let expected = uppercase ? "Q" : "q"
    let firstLetter = app.keys[expected]
    XCTAssertTrue(firstLetter.waitForExistence(timeout: 5), "Reference case did not settle: \(name)")
    captureKeyboardAppearance(name, in: app)
    // Measure one layout. Querying the live hierarchy for every attribute
    // took minutes on CI and could match a suggestion with the same label.
    var pending = [try app.snapshot()]
    var letters: [String: any XCUIElementSnapshot] = [:]
    while let element = pending.popLast() {
      if element.elementType == .key {
        letters[element.label] = element
      }
      pending.append(contentsOf: element.children)
    }
    // A remote extension reports local frames in a snapshot. Anchor the
    // layout to the live Q key and verify the opposite corner in screen points.
    let anchor = try XCTUnwrap(letters[expected], "Missing anchor: \(name)").frame
    let screen = firstLetter.frame
    XCTAssertFalse(screen.isEmpty || anchor.isEmpty, "Invalid reference anchor: \(name)")
    let dx = screen.minX - anchor.minX, dy = screen.minY - anchor.minY
    var keys: [[String: Any]] = []
    for letter in "qwertyuiopasdfghjklzxcvbnm" {
      let lower = String(letter), upper = lower.uppercased()
      let key = try XCTUnwrap(letters[lower] ?? letters[upper], "Missing reference letter \(lower): \(name)")
      let frame = key.frame.offsetBy(dx: dx, dy: dy)
      if lower == "m" {
        let last = app.keys[key.label].frame
        XCTAssertEqual(frame.midX, last.midX, accuracy: 0.5, "Reference X mismatch: \(name)")
        XCTAssertEqual(frame.midY, last.midY, accuracy: 0.5, "Reference Y mismatch: \(name)")
      }
      keys.append(["letter": lower, "label": key.label, "x": frame.minX, "y": frame.minY, "width": frame.width, "height": frame.height])
    }
    let data = try JSONSerialization.data(withJSONObject: ["name": name, "uppercase": uppercase, "keys": keys,
      "inputLanguage": app.staticTexts["input-language"].value as? String ?? "unavailable",
      "os": ProcessInfo.processInfo.operatingSystemVersionString,
      "coordinateMeaning": "Accessibility frames in screen points; not visible bounds or adaptive touch targets"], options: [.sortedKeys])
    let geometry = XCTAttachment(data: data, uniformTypeIdentifier: "public.json")
    geometry.name = "\(name)-geometry"; geometry.lifetime = .keepAlways; add(geometry)
  }
  private func captureKeyboardAppearance(_ name: String, in app: XCUIApplication) {
    let language = app.staticTexts["input-language"].value as? String ?? "unavailable"
    let inputMode = XCTAttachment(string: language)
    inputMode.name = "\(name)-input-language"; inputMode.lifetime = .keepAlways; add(inputMode)
    let screen = XCTAttachment(screenshot: app.screenshot())
    screen.name = name; screen.lifetime = .keepAlways; add(screen)
    // AX frames are reference coordinates, not visible shapes or adaptive targets.
    let tree = XCTAttachment(string: app.debugDescription)
    tree.name = "\(name)-accessibility"; tree.lifetime = .keepAlways; add(tree)
  }
  private func selectClarifyKeyboard(in app: XCUIApplication) {
    let keyboard = app.buttons["clarify.keyboard.record"]
    let globe = app.buttons.matching(NSPredicate(format: "label CONTAINS[c] %@", "next keyboard")).firstMatch
    // The first keyboard can still be loading after Settings changes its list.
    // Wait for either input view before deciding whether a switch is needed.
    let inputReady = expectation(for: NSPredicate { _, _ in keyboard.exists || globe.exists }, evaluatedWith: nil)
    wait(for: [inputReady], timeout: 30)
    let clarify = app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", "Clarify")).firstMatch
    // On a cold CI simulator the system menu once highlighted Clarify, stayed
    // open, then closed on the Apple keyboard. Choose Clarify again in that case.
    for attempt in 0..<2 where !keyboard.exists {
      if !clarify.exists {
        XCTAssertTrue(globe.exists, app.debugDescription)
        globe.press(forDuration: 1)
      }
      XCTAssertTrue(clarify.waitForExistence(timeout: 5), app.debugDescription); clarify.tap()
      if keyboard.waitForExistence(timeout: 20) { return }
      captureKeyboardAppearance("keyboard-switch-missed-\(attempt)", in: app)
    }
    XCTAssertTrue(keyboard.waitForExistence(timeout: 10), app.debugDescription)
  }
  private func performKeySlide(_ name: String, from sourceElement: XCUIElement, to destinationElement: XCUIElement, in app: XCUIApplication) throws {
    let field = app.textFields["composer"]
    let source = sourceElement.frame, destination = destinationElement.frame
    let window = app.windows.firstMatch, windowFrame = window.frame
    XCTAssertTrue(!source.isEmpty && !destination.isEmpty && windowFrame.contains(source) && windowFrame.contains(destination))
    let origin = window.coordinate(withNormalizedOffset: .zero)
    let start = origin.withOffset(CGVector(dx: source.midX - windowFrame.minX, dy: source.midY - windowFrame.minY))
    let finish = origin.withOffset(CGVector(dx: destination.midX - windowFrame.minX, dy: destination.midY - windowFrame.minY))
    captureKeyboardAppearance("\(name)-before", in: app)
    let started = Date().timeIntervalSince1970, startedUptime = ProcessInfo.processInfo.systemUptime
    // Anchor both coordinates to the window: page/case changes replace keys.
    start.press(forDuration: 0.1, thenDragTo: finish)
    let ended = Date().timeIntervalSince1970, endedUptime = ProcessInfo.processInfo.systemUptime
    captureKeyboardAppearance("\(name)-after", in: app)
    func rect(_ value: CGRect) -> [String: CGFloat] {
      ["x": value.minX, "y": value.minY, "width": value.width, "height": value.height]
    }
    let data = try JSONSerialization.data(withJSONObject: ["name": name, "startedUTC": started, "endedUTC": ended,
      "startedUptime": startedUptime, "endedUptime": endedUptime, "sourceAXFrame": rect(source), "destinationAXFrame": rect(destination),
      "syntheticResult": field.value as? String ?? "", "timingScope": "XCTest action API bounds, not actual touch delivery or physical latency"], options: [.sortedKeys])
    let trace = XCTAttachment(data: data, uniformTypeIdentifier: "public.json")
    trace.name = "\(name)-action-trace"; trace.lifetime = .keepAlways; add(trace)
  }
  private func checkNumberSlide(_ name: String, in app: XCUIApplication) throws {
    let field = app.textFields["composer"]
    XCTAssertTrue(["", "Type here"].contains(field.value as? String ?? ""), "The gesture needs a fresh draft")
    let numbers = app.descendants(matching: .any).matching(NSPredicate(format: "identifier == %@ OR label == %@", "more", "123")).firstMatch
    let letter = app.keys.matching(NSPredicate(format: "label IN %@", ["q", "Q"])).firstMatch
    XCTAssertTrue(numbers.waitForExistence(timeout: 5), app.debugDescription)
    XCTAssertTrue(letter.waitForExistence(timeout: 5), app.debugDescription)
    // Q and 1 share the measured first-row position while the page changes.
    try performKeySlide(name, from: numbers, to: letter, in: app)
    expectText("1", in: app)
    XCTAssertTrue(app.keys.matching(NSPredicate(format: "label IN %@", ["q", "Q"])).firstMatch.waitForExistence(timeout: 5),
                  "Releasing the number slide must return to letters")
    XCTAssertTrue(app.keys["Q"].waitForExistence(timeout: 5),
                  "An initial numeric prefix must preserve sentence capitalization")
  }
  private func checkTemporaryShiftSlide(_ name: String, in app: XCUIApplication) throws {
    expectText("1", in: app)
    let upper = app.keys["Q"]
    XCTAssertTrue(upper.waitForExistence(timeout: 5), app.debugDescription); upper.tap()
    expectText("1Q", in: app)
    let lower = app.keys["q"]
    XCTAssertTrue(lower.waitForExistence(timeout: 5), "The setup must consume sentence capitalization")
    let shift = app.descendants(matching: .any).matching(NSPredicate(format: "identifier == %@ OR label IN %@", "shift",
      ["Caps lock", "Shift", "shift", "Maiúsculas", "maiúsculas"])).firstMatch
    XCTAssertTrue(shift.waitForExistence(timeout: 5), app.debugDescription)
    try performKeySlide(name, from: shift, to: lower, in: app)
    expectText("1QQ", in: app)
    XCTAssertTrue(app.keys["q"].waitForExistence(timeout: 5),
                  "Temporary Shift must insert a capital and return to lowercase")
  }
  private func checkCapsLock(_ name: String, in app: XCUIApplication, appleLanguage: String? = nil) throws {
    expectText("1QQ", in: app)
    XCTAssertTrue(app.keys["q"].waitForExistence(timeout: 5), "Caps Lock must start from lowercase")
    let shift = app.descendants(matching: .any).matching(NSPredicate(format: "identifier == %@ OR label IN %@", "shift",
      ["Caps lock", "Shift", "shift", "Maiúsculas", "maiúsculas"])).firstMatch
    XCTAssertTrue(shift.waitForExistence(timeout: 5), app.debugDescription)
    let frame = shift.frame, window = app.windows.firstMatch, windowFrame = window.frame
    XCTAssertTrue(!frame.isEmpty && windowFrame.contains(frame))
    let coordinate = window.coordinate(withNormalizedOffset: .zero).withOffset(
      CGVector(dx: frame.midX - windowFrame.minX, dy: frame.midY - windowFrame.minY))
    captureKeyboardAppearance("\(name)-before", in: app)
    func perform(_ phase: String, source: CGRect, action: () -> Void) throws {
      let started = Date().timeIntervalSince1970, startedUptime = ProcessInfo.processInfo.systemUptime
      action()
      let ended = Date().timeIntervalSince1970, endedUptime = ProcessInfo.processInfo.systemUptime
      captureKeyboardAppearance("\(name)-\(phase)", in: app)
      let data = try JSONSerialization.data(withJSONObject: ["name": name, "phase": phase,
        "startedUTC": started, "endedUTC": ended, "startedUptime": startedUptime, "endedUptime": endedUptime,
        "sourceAXFrame": ["x": source.minX, "y": source.minY, "width": source.width, "height": source.height],
        "syntheticResult": app.textFields["composer"].value as? String ?? "",
        "timingScope": "XCTest action API bounds, not actual touch delivery or physical latency"], options: [.sortedKeys])
      let trace = XCTAttachment(data: data, uniformTypeIdentifier: "public.json")
      trace.name = "\(name)-\(phase)-action-trace"; trace.lifetime = .keepAlways; add(trace)
    }
    // Keep both Shift taps anchored to the host window while its key changes.
    try perform("enabled", source: frame) { coordinate.doubleTap() }
    let upper = app.keys["Q"]
    var enabled = upper.waitForExistence(timeout: 5)
    // On a busy simulator Apple's keyboard can receive two separate Shift taps.
    // Keep both traces and retry only the Apple control in its original state.
    if !enabled, let appleLanguage,
       app.staticTexts["input-language"].value as? String == appleLanguage,
       app.textFields["composer"].value as? String == "1QQ",
       !app.buttons["clarify.keyboard.record"].exists, app.keys["q"].exists, shift.isHittable {
      try perform("enabled-retry", source: shift.frame) { shift.doubleTap() }
      enabled = upper.waitForExistence(timeout: 5)
    }
    XCTAssertTrue(enabled, "Double-tap Shift must enable capitals")
    try perform("first", source: upper.frame) { upper.tap() }
    expectText("1QQQ", in: app)
    XCTAssertTrue(upper.waitForExistence(timeout: 5), "Caps Lock must survive the first letter")
    try perform("second", source: upper.frame) { upper.tap() }
    expectText("1QQQQ", in: app)
    XCTAssertTrue(upper.waitForExistence(timeout: 5), "Caps Lock must survive the second letter")
    try perform("after", source: frame) { coordinate.tap() }
    expectText("1QQQQ", in: app)
    XCTAssertTrue(app.keys["q"].waitForExistence(timeout: 5), "A Shift tap must turn Caps Lock off")
  }
  private func checkAccentHold(_ name: String, accentColumn: String = "r", in app: XCUIApplication) throws {
    expectText("1QQQQ", in: app)
    let letter = app.keys["e"]
    XCTAssertTrue(letter.waitForExistence(timeout: 5), "The accent hold must start from lowercase")
    let window = app.windows.firstMatch, windowFrame = window.frame, source = letter.frame
    XCTAssertTrue(!source.isEmpty && windowFrame.contains(source))
    let coordinate = window.coordinate(withNormalizedOffset: .zero).withOffset(
      CGVector(dx: source.midX - windowFrame.minX, dy: source.midY - windowFrame.minY))
    captureKeyboardAppearance("\(name)-before", in: app)
    func perform(_ phase: String, frame: CGRect, target: CGPoint? = nil, action: () -> Void) throws {
      let started = Date().timeIntervalSince1970, startedUptime = ProcessInfo.processInfo.systemUptime
      action()
      let ended = Date().timeIntervalSince1970, endedUptime = ProcessInfo.processInfo.systemUptime
      captureKeyboardAppearance("\(name)-\(phase)", in: app)
      var values: [String: Any] = ["name": name, "phase": phase,
        "startedUTC": started, "endedUTC": ended, "startedUptime": startedUptime, "endedUptime": endedUptime,
        "sourceAXFrame": ["x": frame.minX, "y": frame.minY, "width": frame.width, "height": frame.height],
        "syntheticResult": app.textFields["composer"].value as? String ?? "",
        "hostCaret": app.staticTexts["input-caret"].value as? String ?? "unavailable",
        "timingScope": "XCTest action API bounds, not actual touch delivery or physical latency"]
      if let target { values["targetPoint"] = ["x": target.x, "y": target.y] }
      let data = try JSONSerialization.data(withJSONObject: values, options: [.sortedKeys])
      let trace = XCTAttachment(data: data, uniformTypeIdentifier: "public.json")
      trace.name = "\(name)-\(phase)-action-trace"; trace.lifetime = .keepAlways; add(trace)
    }
    try perform("released", frame: source) { coordinate.press(forDuration: 0.8) }
    expectText("1QQQQe", in: app)
    let next = app.keys["q"]
    XCTAssertTrue(next.waitForExistence(timeout: 5), "Releasing the accent hold must restore the letter keys")
    try perform("next", frame: next.frame) { next.tap() }
    expectText("1QQQQeq", in: app)
    let space = app.keys.matching(NSPredicate(format: "identifier == %@ OR label IN %@", "space",
      ["space", "espaço", "espacio"])).firstMatch
    XCTAssertTrue(space.waitForExistence(timeout: 5), "The space shortcut needs the visible space key")
    let spaceFrame = space.frame
    XCTAssertTrue(!spaceFrame.isEmpty && windowFrame.contains(spaceFrame))
    let spaceCoordinate = window.coordinate(withNormalizedOffset: .zero).withOffset(
      CGVector(dx: spaceFrame.midX - windowFrame.minX, dy: spaceFrame.midY - windowFrame.minY))
    try perform("double-space", frame: spaceFrame) { spaceCoordinate.doubleTap() }
    expectText("1QQQQeq. ", in: app)
    let capital = app.keys["Q"]
    XCTAssertTrue(capital.waitForExistence(timeout: 5), "The space shortcut must restore sentence capitals")
    try perform("after-double-space", frame: capital.frame) { capital.tap() }
    expectText("1QQQQeq. Q", in: app)
    func caret() throws -> Int {
      let raw = try XCTUnwrap(app.staticTexts["input-caret"].value as? String)
      let offsets = try JSONDecoder().decode([String: Int].self, from: Data(raw.utf8))
      let start = try XCTUnwrap(offsets["start"])
      XCTAssertEqual(start, offsets["end"], "Cursor movement must leave a collapsed insertion point")
      return start
    }
    let original = "1QQQQeq. Q"
    XCTAssertEqual(try caret(), original.utf16.count)
    try perform("space-held", frame: spaceFrame) { spaceCoordinate.press(forDuration: 0.6) }
    expectText(original, in: app)
    XCTAssertEqual(try caret(), original.utf16.count, "Holding without dragging must not move the cursor")
    try perform("cursor-left", frame: spaceFrame) {
      spaceCoordinate.press(forDuration: 0.6, thenDragTo: spaceCoordinate.withOffset(CGVector(dx: -80, dy: 0)))
    }
    expectText(original, in: app)
    let left = try caret()
    XCTAssertGreaterThanOrEqual(left, 0); XCTAssertLessThan(left, original.utf16.count)
    let firstMarker = app.keys.matching(NSPredicate(format: "label IN %@", ["x", "X"])).firstMatch
    XCTAssertTrue(firstMarker.waitForExistence(timeout: 5) && firstMarker.isHittable)
    let firstValue = firstMarker.label
    // This fixture string is ASCII, so public UTF-16 offsets are also String offsets.
    let firstExpected = String(original.prefix(left)) + firstValue + String(original.dropFirst(left))
    try perform("cursor-left-insert", frame: firstMarker.frame) { firstMarker.tap() }
    expectText(firstExpected, in: app)
    XCTAssertEqual(try caret(), left + 1)
    try perform("cursor-right", frame: spaceFrame) {
      spaceCoordinate.press(forDuration: 0.6, thenDragTo: spaceCoordinate.withOffset(CGVector(dx: 80, dy: 0)))
    }
    expectText(firstExpected, in: app)
    let right = try caret()
    XCTAssertGreaterThan(right, left + 1); XCTAssertLessThanOrEqual(right, firstExpected.utf16.count)
    let nextMarker = app.keys.matching(NSPredicate(format: "label IN %@", ["v", "V"])).firstMatch
    XCTAssertTrue(nextMarker.waitForExistence(timeout: 5) && nextMarker.isHittable)
    let nextExpected = String(firstExpected.prefix(right)) + nextMarker.label + String(firstExpected.dropFirst(right))
    try perform("cursor-right-insert", frame: nextMarker.frame) { nextMarker.tap() }
    expectText(nextExpected, in: app)
    XCTAssertEqual(try caret(), right + 1)
    let accentSource = app.keys["e"], column = app.keys[accentColumn]
    XCTAssertTrue(accentSource.waitForExistence(timeout: 5) && accentSource.isHittable)
    XCTAssertTrue(column.waitForExistence(timeout: 5) && column.isHittable)
    let accentFrame = accentSource.frame, columnFrame = column.frame
    XCTAssertTrue(!accentFrame.isEmpty && windowFrame.contains(accentFrame) && windowFrame.contains(columnFrame))
    // The captured menus place é above R in Clarify/pt-BR and above W in en-US.
    let targetPoint = CGPoint(x: columnFrame.midX, y: accentFrame.minY - accentFrame.height)
    XCTAssertTrue(windowFrame.contains(targetPoint), "The accent drag must end inside the host window")
    let dragStart = window.coordinate(withNormalizedOffset: .zero).withOffset(
      CGVector(dx: accentFrame.midX - windowFrame.minX, dy: accentFrame.midY - windowFrame.minY))
    let dragEnd = window.coordinate(withNormalizedOffset: .zero).withOffset(
      CGVector(dx: targetPoint.x - windowFrame.minX, dy: targetPoint.y - windowFrame.minY))
    try perform("accent-slide", frame: accentFrame, target: targetPoint) {
      dragStart.press(forDuration: 0.8, thenDragTo: dragEnd)
    }
    let accentExpected = String(nextExpected.prefix(right + 1)) + "é" + String(nextExpected.dropFirst(right + 1))
    expectText(accentExpected, in: app)
    XCTAssertEqual(try caret(), right + 2, "A drag must insert one selected accent")
    let afterSlide = app.keys["q"]
    XCTAssertTrue(afterSlide.waitForExistence(timeout: 5) && afterSlide.isHittable)
    try perform("after-accent-slide", frame: afterSlide.frame) { afterSlide.tap() }
    expectText(String(accentExpected.prefix(right + 2)) + "q" + String(accentExpected.dropFirst(right + 2)), in: app)
    XCTAssertEqual(try caret(), right + 3, "The next tap must work after the accent drag")
  }
  private func captureNativeLanguage(_ language: String, names: [String], group: String) throws {
    let app = XCUIApplication(); app.terminate()
    let settings = XCUIApplication(bundleIdentifier: "com.apple.Preferences")
    settings.terminate(); settings.launch()
    open("General", in: settings); open("Keyboard", in: settings); open("Keyboards", in: settings)
    func row(_ names: [String], exact: Bool = false) -> XCUIElement {
      let predicates = names.map { NSPredicate(format: exact ? "label == %@" : "label BEGINSWITH %@", $0) }
      return settings.cells.matching(NSCompoundPredicate(orPredicateWithSubpredicates: predicates)).firstMatch
    }
    if !row(names).exists {
      let add = settings.cells["AddNewKeyboard"]
      XCTAssertTrue(add.waitForExistence(timeout: 5), settings.debugDescription); add.tap()
      // The regional row can be far below the initial viewport in this list.
      let search = settings.searchFields["Search"]
      XCTAssertTrue(search.waitForExistence(timeout: 5), settings.debugDescription)
      search.tap(); search.typeText(group)
      // iOS can list regional choices directly or group them under a language.
      let choices = row(names), grouped = row([group], exact: true)
      var selected = false
      for _ in 0..<8 {
        if choices.exists && choices.isEnabled {
          let frame = choices.frame
          // Settings can expose a valid regional row without an AX activation point.
          if !frame.isNull && !frame.isInfinite && !frame.isEmpty && settings.frame.contains(frame) {
            choices.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
            selected = true; break
          }
        }
        if grouped.exists && grouped.isHittable {
          grouped.tap()
          XCTAssertTrue(choices.waitForExistence(timeout: 5), settings.debugDescription)
          choices.tap(); selected = true; break
        }
        settings.swipeUp()
      }
      XCTAssertTrue(selected, "Exact native keyboard unavailable: \(language). \(settings.debugDescription)")
      // iOS can default to adding this language to an existing bilingual keyboard.
      let regionalSetup = settings.navigationBars.matching(NSPredicate(format: "identifier IN %@ OR label IN %@", names, names)).firstMatch
      let separate = settings.cells.matching(NSPredicate(format: "label == %@", "Add New Keyboard")).firstMatch
      if regionalSetup.exists && separate.waitForExistence(timeout: 2) {
        separate.tap()
        let layout = settings.cells.matching(NSPredicate(format: "label == %@", "QWERTY")).firstMatch
        XCTAssertTrue(layout.waitForExistence(timeout: 5), settings.debugDescription); layout.tap()
      }
      let done = settings.navigationBars.buttons["Done"]
      if done.waitForExistence(timeout: 2) {
        let ready = expectation(for: NSPredicate { _, _ in done.isEnabled && done.isHittable }, evaluatedWith: nil)
        wait(for: [ready], timeout: 5)
        done.tap()
      }
      XCTAssertTrue(row(names).waitForExistence(timeout: 5), "Keyboard was not added: \(language). \(settings.debugDescription)")
    }
    app.launchArguments = ["--native-keyboard-reference"]; app.launch()
    app.textFields["composer"].tap()
    XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 10), app.debugDescription)
    let observed = app.staticTexts["input-language"]
    if observed.value as? String != language {
      let globe = app.buttons.matching(NSPredicate(format: "label CONTAINS[c] %@", "next keyboard")).firstMatch
      XCTAssertTrue(globe.waitForExistence(timeout: 5), app.debugDescription); globe.press(forDuration: 1)
      let choices = app.descendants(matching: .any).matching(NSPredicate(format: "label IN %@", names)).firstMatch
      XCTAssertTrue(choices.waitForExistence(timeout: 5), app.debugDescription); choices.tap()
    }
    let exactLanguage = expectation(for: NSPredicate(format: "value == %@", language), evaluatedWith: observed)
    wait(for: [exactLanguage], timeout: 10)
    XCTAssertFalse(app.buttons["clarify.keyboard.record"].exists, "The language reference must use Apple's keyboard")
    try captureKeyboardReference("apple-\(language)-uppercase", uppercase: true, in: app)
    app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", "Q")).firstMatch.tap()
    expectText("Q", in: app)
    try captureKeyboardReference("apple-\(language)-lowercase", uppercase: false, in: app)
    try capturePagesAndDarkAppearance("apple-\(language)", in: app)
    XCTAssertEqual(observed.value as? String, language, "The language must remain selected through all pages")
    app.terminate()
    app.launch(); app.textFields["composer"].tap()
    let sameLanguage = expectation(for: NSPredicate(format: "value == %@", language), evaluatedWith: app.staticTexts["input-language"])
    wait(for: [sameLanguage], timeout: 10)
    try checkNumberSlide("apple-\(language)-number-slide", in: app)
    try checkTemporaryShiftSlide("apple-\(language)-shift-slide", in: app)
    try checkCapsLock("apple-\(language)-caps-lock", in: app, appleLanguage: language)
    try checkAccentHold("apple-\(language)-accent-hold", accentColumn: language == "en-US" ? "w" : "r", in: app)
    app.terminate()
  }
  private func capturePagesAndDarkAppearance(_ prefix: String, in app: XCUIApplication) throws {
    func control(_ labels: [String], identifier: String = "") -> XCUIElement {
      app.descendants(matching: .any).matching(NSPredicate(format: "label IN %@ OR (identifier != '' AND identifier == %@)", labels, identifier)).firstMatch
    }
    func pages(_ suffix: String) {
      let numbers = control(["numbers", "123"], identifier: "more")
      XCTAssertTrue(numbers.waitForExistence(timeout: 5), app.debugDescription); numbers.tap()
      XCTAssertTrue(control(["1"]).waitForExistence(timeout: 5), app.debugDescription)
      captureKeyboardAppearance("\(prefix)-\(suffix)-numbers", in: app)
      let symbols = control(["symbols", "#+="], identifier: "shift")
      XCTAssertTrue(symbols.waitForExistence(timeout: 5), app.debugDescription); symbols.tap()
      XCTAssertTrue(control(["["]).waitForExistence(timeout: 5), app.debugDescription)
      captureKeyboardAppearance("\(prefix)-\(suffix)-symbols", in: app)
      let letters = control(["letters", "ABC"], identifier: "more")
      XCTAssertTrue(letters.waitForExistence(timeout: 5), app.debugDescription); letters.tap()
      XCTAssertTrue(control(["q"]).waitForExistence(timeout: 5), app.debugDescription)
    }
    pages("default")
    app.buttons["Toggle appearance"].tap()
    try captureKeyboardReference("\(prefix)-dark-lowercase", uppercase: false, in: app)
    pages("dark")
    app.buttons["Toggle backdrop"].tap()
    try captureKeyboardReference("\(prefix)-dark-blue-lowercase", uppercase: false, in: app)
    app.buttons["Toggle backdrop"].tap()
    app.buttons["Toggle appearance"].tap()
    XCTAssertTrue(control(["q"]).waitForExistence(timeout: 5), app.debugDescription)
  }
  private func activateHost(_ app: XCUIApplication) {
    app.activate()
    // Settings can return before SpringBoard finishes scaling the host window.
    // A tap computed from that transient frame misses the final composer frame.
    // Observe two stable snapshots before calculating the first input event.
    var previousWindow: CGRect?
    var previousField: CGRect?
    let settled = expectation(for: NSPredicate { _, _ in
      let window = app.windows.firstMatch
      let field = app.textFields["composer"]
      guard app.state == .runningForeground, window.exists, field.exists, field.isHittable else {
        previousWindow = nil; previousField = nil
        return false
      }
      let windowFrame = window.frame, fieldFrame = field.frame
      let stable = previousWindow == windowFrame && previousField == fieldFrame
      previousWindow = windowFrame; previousField = fieldFrame
      return stable && !windowFrame.isEmpty && windowFrame.contains(fieldFrame)
    }, evaluatedWith: nil)
    wait(for: [settled], timeout: 10)
  }
  private func enableFullAccess(in settings: XCUIApplication) {
    open("Clarify", in: settings)
    let access = settings.switches["Allow Full Access"].firstMatch
    let ready = XCTNSPredicateExpectation(
      predicate: NSPredicate(format: "exists == true AND hittable == true AND enabled == true"), object: access)
    guard XCTWaiter.wait(for: [ready], timeout: 10) == .completed else {
      captureKeyboardAppearance("full-access-switch-unavailable", in: settings)
      XCTFail("Settings did not show a usable Allow Full Access switch")
      return
    }

    if access.value as? String == "1" { return }
    let confirmation = settings.alerts.firstMatch
    let allow = confirmation.buttons["Allow"].firstMatch
    access.tap()
    var confirmationReady = allow.waitForExistence(timeout: 5)
    if !confirmationReady && !confirmation.exists && access.value as? String == "0" {
      // Settings can expose the whole row as a switch. Try its trailing
      // control once if the first tap left the switch off and showed no alert.
      access.coordinate(withNormalizedOffset: CGVector(dx: 0.92, dy: 0.5)).tap()
      confirmationReady = allow.waitForExistence(timeout: 5)
    }
    guard confirmationReady else {
      captureKeyboardAppearance("full-access-confirmation-missing", in: settings)
      XCTFail("Settings did not ask to allow Full Access for the installed Clarify keyboard")
      return
    }
    allow.tap()

    let dismissed = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: confirmation)
    guard XCTWaiter.wait(for: [dismissed], timeout: 10) == .completed else {
      captureKeyboardAppearance("full-access-confirmation-stayed-open", in: settings)
      XCTFail("Settings stayed on the Full Access confirmation")
      return
    }
    // Settings can report a stale switch value. The installed extension checks
    // the actual permission through its Start action.
  }
  // Run the measured native control before selecting the installed extension.
  // This initializes the system keyboard without warming the Clarify process
  // or discarding any measured Clarify opening.
  func test00NativeSystemKeyboardDoesNotReserveAnOversizedFrame() throws {
    continueAfterFailure = false
    let app = XCUIApplication(); app.launchArguments = ["--system-keyboard"]; app.launch()
    app.secureTextFields["composer"].tap()
    XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5), app.debugDescription)
    try checkTrace(in: app, opening: "Native keyboard initial opening")
    for index in 0..<4 {
      app.buttons["Dismiss"].tap(); app.buttons["Reset trace"].tap()
      app.secureTextFields["composer"].tap()
      XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5), app.debugDescription)
      try checkTrace(in: app, opening: "Native keyboard opening \(index)", monotonic: true)
    }
    app.terminate()
    app.launchArguments = ["--native-keyboard-reference"]; app.launch()
    app.textFields["composer"].tap()
    XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5), app.debugDescription)
    XCTAssertFalse(app.buttons["clarify.keyboard.record"].exists, "The reference must use Apple's keyboard")
    try captureKeyboardReference("apple-default-uppercase", uppercase: true, in: app)
    app.descendants(matching: .any).matching(NSPredicate(format: "label == %@ OR label == %@", "q", "Q")).firstMatch.tap()
    expectText("Q", in: app)
    try captureKeyboardReference("apple-default-lowercase", uppercase: false, in: app)
    try capturePagesAndDarkAppearance("apple", in: app)
  }
  func testInstalledKeyboardTypingAndActivation() throws {
    continueAfterFailure = false
    executionTimeAllowance = 600
    let strictHeight = Bundle(for: Self.self).object(forInfoDictionaryKey: "ClarifyStrictOpeningHeight") as? Bool ?? true
    let app = XCUIApplication(); app.launch()
    let settings = XCUIApplication(bundleIdentifier: "com.apple.Preferences")
    settings.launch()
    open("General", in: settings)
    open("Keyboard", in: settings)
    open("Keyboards", in: settings)
    if !settings.cells.matching(NSPredicate(format: "label BEGINSWITH %@", "Clarify")).firstMatch.exists {
      let addKeyboard = settings.cells["AddNewKeyboard"]
      XCTAssertTrue(addKeyboard.waitForExistence(timeout: 5), settings.debugDescription); addKeyboard.tap()
      open("Clarify", in: settings)
    }
    enableFullAccess(in: settings)
    activateHost(app)
    app.textFields["composer"].tap()
    let keyboard = app.buttons["clarify.keyboard.record"]
    selectClarifyKeyboard(in: app)
    guard app.buttons["clarify.keyboard.start"].waitForExistence(timeout: 5) else {
      captureKeyboardAppearance("full-access-start-missing", in: app)
      XCTFail("The installed Clarify keyboard did not show Start after Full Access setup")
      return
    }
    try checkTrace(in: app, opening: "Switching to the extension", strict: strictHeight)
    try captureKeyboardReference("clarify-default-uppercase", uppercase: true, in: app)
    let letter = app.descendants(matching: .any).matching(NSPredicate(format: "label == %@ OR label == %@", "q", "Q")).firstMatch
    XCTAssertTrue(letter.waitForExistence(timeout: 5), app.debugDescription); letter.tap()
    expectText("Q", in: app)
    try captureKeyboardReference("clarify-default-lowercase", uppercase: false, in: app)
    try capturePagesAndDarkAppearance("clarify", in: app)
    let space = app.descendants(matching: .any).matching(NSPredicate(format: "label IN %@", ["space", "espaço", "espacio"])).firstMatch
    XCTAssertTrue(space.isHittable, "The bottom keyboard row must be usable")
    space.tap()
    expectText("Q ", in: app)
    let w = app.descendants(matching: .any).matching(NSPredicate(format: "label == %@ OR label == %@", "w", "W")).firstMatch
    letter.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).press(forDuration: 0.03,
      thenDragTo: w.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)))
    expectText("Q w", in: app)
    var sentence = "Q w"
    for punctuation in [".", "?", "!"] {
      // Letter and number controls expose keyboardKey, not the button trait.
      app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", "123")).firstMatch.tap()
      let mark = app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", punctuation)).firstMatch
      let ready = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == true AND hittable == true"), object: mark)
      // One accessibility snapshot took almost 4 s on a CI simulator while the
      // page was already visible. Allow more than one query of the element.
      guard XCTWaiter.wait(for: [ready], timeout: 15) == .completed else {
        captureKeyboardAppearance("numeric-page-missing-\(punctuation)", in: app)
        XCTFail("The numeric page must show a usable \(punctuation) key")
        return
      }
      mark.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
      sentence += punctuation
      expectText(sentence, in: app)
      app.descendants(matching: .any).matching(NSPredicate(format: "label IN %@", ["space", "espaço", "espacio"])).firstMatch.tap()
      sentence += " "
      expectText(sentence, in: app)
      let capital = app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", "A")).firstMatch
      XCTAssertTrue(capital.waitForExistence(timeout: 5), "Sentence shift must activate after \(punctuation)")
      capital.tap()
      sentence += "A"
      expectText(sentence, in: app)
    }
    var previous: (screen: XCUIScreenshot, q: CGRect)?
    for index in 0..<4 {
      app.buttons["Dismiss"].tap()
      XCTAssertTrue(keyboard.waitForNonExistence(timeout: 5), "The previous keyboard must close before a new trace")
      app.buttons["Reset trace"].tap()
      app.textFields["composer"].tap()
      let accessible = keyboard.waitForExistence(timeout: 15)
      // Retain every measured opening, including a detached accessibility tree.
      try checkTrace(in: app, opening: "Opening \(index)", strict: strictHeight, monotonic: true)
      let screen = app.screenshot()
      let capture = XCTAttachment(screenshot: screen); capture.name = "extension-opening-\(index)"
      capture.lifetime = .keepAlways; add(capture)
      if accessible {
        previous = (screen, app.keys["q"].frame)
        continue
      }
      captureKeyboardAppearance("extension-opening-\(index)-missing-controls", in: app)
      guard index == 3, let previous else {
        XCTFail("Opening \(index) did not expose the Clarify keyboard controls")
        return
      }
      try verifyDetachedKeyboard(in: app, previous: previous.screen, current: screen, q: previous.q, text: sentence)
      // Reconnect XCTest only after proving the fourth opening itself. Both
      // activation handoffs must still use live controls and fresh receipts.
      app.terminate(); app.launch(); app.textFields["composer"].tap()
      XCTAssertTrue(keyboard.waitForExistence(timeout: 15), "Clarify controls did not reconnect")
    }
    let start = app.buttons["clarify.keyboard.start"]
    // The helper consumes the actual keyboard nonce and calls the production
    // bridge. A success return value alone cannot prove that the app opened.
    let container = XCUIApplication(bundleIdentifier: "com.clarify.fixture.container")
    let root = try XCTUnwrap(Bundle(for: Self.self).object(forInfoDictionaryKey: "ClarifyFixtureDirectory") as? String)
    XCTAssertTrue(FileManager.default.fileExists(atPath: URL(fileURLWithPath: root).appendingPathComponent("container-ready.json").path),
                  "The isolated containing app must initialize before testing its activation URL")
    let receipt = URL(fileURLWithPath: root).appendingPathComponent("return-trace.json")
    let manualReturn = Bundle(for: Self.self).object(forInfoDictionaryKey: "ClarifyInternalManualReturn") as? Bool == true
    for attempt in 0..<2 {
      if FileManager.default.fileExists(atPath: receipt.path) { try FileManager.default.removeItem(at: receipt) }
      XCTAssertTrue(start.waitForExistence(timeout: 5), app.debugDescription)
      start.tap(); acceptSystemOpenPrompt()
      let activated = expectation(for: NSPredicate { _, _ in FileManager.default.fileExists(atPath: receipt.path) }, evaluatedWith: nil)
      // On a cold CI simulator, SpringBoard accepted the URL 16 seconds after
      // the tap and relaunched the containing app. Keep this bounded, but do
      // not time out before that system handoff can publish its receipt.
      wait(for: [activated], timeout: 30)
      let diagnostic = XCTAttachment(string: (try? String(contentsOf: receipt, encoding: .utf8)) ?? container.debugDescription)
      diagnostic.name = "activation-return-\(attempt)"; diagnostic.lifetime = .keepAlways; add(diagnostic)
      let values = try JSONDecoder().decode([String: String].self, from: Data(contentsOf: receipt))
      XCTAssertEqual(values["nonceConsumed"], "true", "The real activation request must be consumed")
      if manualReturn && values["source"] == "unknown" {
        XCTAssertEqual(values["opened"], "false", "Only the known unavailable automatic return is deferred")
        XCTAssertEqual(values["navigationAction"], "nil")
        let visible = expectation(for: NSPredicate { _, _ in container.state == .runningForeground }, evaluatedWith: nil)
        wait(for: [visible], timeout: 5)
        let screen = XCTAttachment(screenshot: container.screenshot())
        screen.name = "internal-manual-return-\(attempt)"; screen.lifetime = .keepAlways; add(screen)
        app.activate()
      } else {
      XCTAssertEqual(values["source"], "com.clarify.fixture.host", "Resolve the current origin, not an old app")
      XCTAssertEqual(values["opened"], "true", "The production return bridge must accept the source")
      }
      let back = expectation(for: NSPredicate { _, _ in
        app.state == .runningForeground && container.state != .runningForeground
      }, evaluatedWith: nil)
      wait(for: [back], timeout: 30)
    }
    // Test this interaction only after the original typing and activation gates.
    app.terminate(); app.launch(); app.textFields["composer"].tap()
    selectClarifyKeyboard(in: app)
    try checkNumberSlide("clarify-number-slide", in: app)
    try checkTemporaryShiftSlide("clarify-shift-slide", in: app)
    try checkCapsLock("clarify-caps-lock", in: app)
    try checkAccentHold("clarify-accent-hold", in: app)
  }
  // Keep the original installed acceptance first, before changing enabled languages.
  func testZ1NativeEnglishUSReference() throws {
    continueAfterFailure = false; executionTimeAllowance = 600
    try captureNativeLanguage("en-US", names: ["English (US)", "English (United States)"], group: "English")
  }
  func testZ2NativePortugueseBrazilReference() throws {
    continueAfterFailure = false; executionTimeAllowance = 600
    try captureNativeLanguage("pt-BR", names: ["Portuguese (Brazil)", "Português (Brasil)"], group: "Portuguese")
  }
}
