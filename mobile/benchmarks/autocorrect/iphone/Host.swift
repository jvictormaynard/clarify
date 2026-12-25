import SwiftUI
import UIKit

private final class BenchmarkDelegate: NSObject, UIApplicationDelegate {
  func application(_ application: UIApplication, shouldAllowExtensionPointIdentifier identifier: UIApplication.ExtensionPointIdentifier) -> Bool {
    identifier != .keyboard
  }
}

private final class BenchmarkTextView: UITextView {
  override var textInputMode: UITextInputMode? {
    let language = ProcessInfo.processInfo.environment["BENCH_LANGUAGE"]
    return UITextInputMode.activeInputModes.first { $0.primaryLanguage == language } ?? super.textInputMode
  }
}

@main
struct ComparisonHost: App {
  @UIApplicationDelegateAdaptor(BenchmarkDelegate.self) private var delegate
  var body: some Scene {
    WindowGroup { Probe() }
  }
}

struct Probe: UIViewRepresentable {
  func makeUIView(context: Context) -> UIStackView {
    struct Item: Decodable {
      let id: String
      let context: String
      let typed: String
    }
    let input = ProcessInfo.processInfo.environment["BENCH_ITEMS"] ?? "[]"
    let items = (try? JSONDecoder().decode([Item].self, from: Data(input.utf8))) ?? []
    var index = 0

    func makeField(_ prefix: String) -> UITextView {
      let field = BenchmarkTextView()
      field.accessibilityIdentifier = "entry"
      field.font = .preferredFont(forTextStyle: .body)
      field.autocorrectionType = .yes
      field.autocapitalizationType = .none
      field.inlinePredictionType = .no
      field.text = prefix
      field.selectedRange = NSRange(location: prefix.utf16.count, length: 0)
      return field
    }

    var field = makeField(items.first?.context ?? "")
    let button = UIButton(type: .system)
    button.accessibilityIdentifier = "probe"
    button.setTitle("Start / Read result", for: .normal)
    let result = UILabel()
    result.accessibilityIdentifier = "result"
    result.text = "Waiting"
    let stack = UIStackView(arrangedSubviews: [button, result, field])
    stack.axis = .vertical
    button.addAction(UIAction { [weak stack, weak result] _ in
      guard let stack, let result, index < items.count else { return }
      let prefix = items[index].context
      let word = items[index].typed
      if !field.isFirstResponder {
        field.becomeFirstResponder()
        field.selectedRange = NSRange(location: prefix.utf16.count, length: 0)
        return
      }
      let text = field.text ?? ""
      guard text.hasPrefix(prefix), text.hasSuffix(" "), text.count > prefix.count + 1,
            let mode = field.textInputMode?.primaryLanguage else {
        result.text = "Invalid context, language or separator"
        return
      }
      do {
        let lists = mode.hasPrefix("pt") ? ["pt_BR", "en"] : ["en", "pt_BR"]
        let assistant = TypingAssistant()
        try assistant.useLexicons(lists.map { key in
          let name = key == "en" ? "en_50k" : "pt_br_50k"
          guard let url = Bundle.main.url(forResource: name, withExtension: "txt") else {
            throw CocoaError(.fileNoSuchFile)
          }
          let table = { try String(contentsOf: Bundle.main.bundleURL.appendingPathComponent($0), encoding: .utf8) }
          let text = try String(contentsOf: url, encoding: .utf8)
          return key == "pt_BR"
            ? FrequencyLexicon(language: key, text: text, context: try table("PortugueseContext.tsv"),
                               predictions: try table("NextWords-pt.tsv"), accents: try table("AccentWeights-pt.tsv"))
            : FrequencyLexicon(language: key, text: text, predictions: try table("NextWords-en.tsv"), accents: try table("AccentWeights-en.tsv"))
        })
        let proxy = BenchmarkField()
        proxy.before = prefix + word
        _ = assistant.suggestions(proxy)
        assistant.insert(" ", into: proxy)
        guard proxy.before.hasPrefix(prefix), proxy.before.hasSuffix(" ") else {
          result.text = "Invalid Clarify edit"
          return
        }
        let pair = ["id": items[index].id, "mode": mode, "locale": ClarifyLocale.language,
                    "apple": String(text.dropFirst(prefix.count).dropLast()),
                    "clarify": String(proxy.before.dropFirst(prefix.count).dropLast())]
        result.text = String(decoding: try JSONEncoder().encode(pair), as: UTF8.self)
        index += 1
        if index < items.count {
          let next = makeField(items[index].context)
          stack.addArrangedSubview(next)
          next.becomeFirstResponder()
          field.removeFromSuperview()
          field = next
        }
      } catch {
        result.text = error.localizedDescription
      }
    }, for: .touchUpInside)
    return stack
  }

  func updateUIView(_ uiView: UIStackView, context: Context) {}
}
