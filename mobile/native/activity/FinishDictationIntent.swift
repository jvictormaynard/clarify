import AppIntents
#if !CLARIFY_ACTIVITY_EXTENSION
internal import ClarifyCore
#endif

// Both targets need the intent's metadata. LiveActivityIntent runs in the app,
// so the extension never needs microphone access or shared storage.
@available(iOS 17.0, *)
struct FinishDictationIntent: LiveActivityIntent {
  static var title: LocalizedStringResource = "Finish dictation"
  static var isDiscoverable: Bool { false }

  @Parameter(title: "Recording") var operationID: String

  init() {}
  init(operationID: String) { self.operationID = operationID }

  @MainActor
  func perform() async throws -> some IntentResult {
    #if !CLARIFY_ACTIVITY_EXTENSION
    ClarifyActivityControl.finish(operationID: operationID)
    #endif
    return .result()
  }
}
