import XCTest

final class ComparisonTests: XCTestCase {
  struct Item: Codable {
    let id: String
    let context: String
    let typed: String
  }

  @MainActor
  private func tapKey(_ key: XCUIElement, in app: XCUIApplication) {
    #if targetEnvironment(simulator)
    // XCUITest can report visible keys as unhittable, or list a hidden
    // keyboard below the screen. Only tap a key fully inside the app.
    let frame = key.frame
    let screen = app.frame
    guard !frame.isEmpty, screen.contains(frame) else {
      XCTFail("Show the software keyboard in Simulator. Key \(frame), app \(screen).")
      return
    }
    let offset = CGVector(dx: frame.midX - screen.minX, dy: frame.midY - screen.minY)
    app.coordinate(withNormalizedOffset: .zero).withOffset(offset).tap()
    #else
    key.tap()
    #endif
  }

  @MainActor
  func testAppleKeyboard() throws {
    continueAfterFailure = false
    let url = try XCTUnwrap(Bundle(for: Self.self).url(forResource: "items", withExtension: "json"))
    let items = try JSONDecoder().decode([Item].self, from: Data(contentsOf: url))
    XCTAssertFalse(items.isEmpty)
    let app = XCUIApplication()
    app.launchArguments = ["-AppleLanguages", "(\(language))"]
    // Limit the launch environment and reset the host between batches.
    for start in stride(from: 0, to: items.count, by: 40) {
      let batch = items[start...].prefix(40)
      app.launchEnvironment = [
        "BENCH_ITEMS": String(decoding: try JSONEncoder().encode(Array(batch)), as: UTF8.self),
        "BENCH_LANGUAGE": language
      ]
      app.launch()
      let field = app.textViews["entry"]
      XCTAssertTrue(field.waitForExistence(timeout: 10))
      let probe = app.buttons["probe"]
      probe.tap()
      for item in batch {
        let keyboard = app.keyboards.firstMatch
        let keys = keyboard.keys
        let firstKey = keys["q"]
        guard firstKey.exists || firstKey.waitForExistence(timeout: 8) else {
          XCTFail("Select the lowercase Apple QWERTY keyboard.")
          return
        }
        for letter in item.typed {
          tapKey(keys[String(letter)], in: app)
        }
        XCTAssertEqual(field.value as? String, item.context + item.typed, item.id)
        let space = keys.matching(NSPredicate(format: "label IN %@ OR identifier == 'space'",
                                             ["space", "espaço", "Space", "Espaço"])).firstMatch
        XCTAssertTrue(space.exists, "The Apple space key is unavailable.")
        tapKey(space, in: app)
        probe.tap()
        let label = app.staticTexts["result"]
        let raw = label.label
        var pair = try JSONDecoder().decode([String: String].self, from: Data(raw.utf8))
        XCTAssertEqual(pair["id"], item.id)
        XCTAssertEqual(pair["mode"], language, "Select the requested Apple keyboard.")
        XCTAssertEqual(pair["locale"], String(language.prefix(2)))
        pair["ios"] = UIDevice.current.systemVersion
        print("BENCH_PAIR " + String(decoding: try JSONEncoder().encode(pair), as: UTF8.self))
      }
      app.terminate()
    }
  }
}
