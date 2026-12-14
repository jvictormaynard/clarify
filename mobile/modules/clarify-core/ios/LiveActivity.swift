import ActivityKit
import UIKit

// One local activity for the active microphone session. No push tokens or text.
final class ClarifyLiveActivity {
  private var activity: Activity<ClarifyActivityAttributes>?
  private var lastContent: ClarifyActivityAttributes.ContentState?
  private var readyUntil: Date?
  private var lastUpdate = Date.distantPast
  private var pending: Task<Void, Never>?
  private var attempted = false

  init() {
    let abandoned = Activity<ClarifyActivityAttributes>.activities
    Task { for item in abandoned { await item.end(nil, dismissalPolicy: .immediate) } }
  }
  func update(_ state: DictationSnapshot) {
    guard state.sessionActive else {
      attempted = false; lastContent = nil; readyUntil = nil
      if let current = activity {
        activity = nil
        let previous = pending
        pending = Task { await previous?.value; await current.end(nil, dismissalPolicy: .immediate) }
      }
      return
    }
    let now = Date()
    // The session heartbeat continues after insertion. Acknowledge completion
    // briefly, then show that the microphone is available again.
    if state.phase != .ready { readyUntil = nil }
    else if readyUntil == nil { readyUntil = now.addingTimeInterval(4) }
    let complete = readyUntil.map { now >= $0 } ?? false
    let recording = state.phase == .recording || state.phase == .locked
    let presentation = ClarifyActivityAttributes.ContentState(
      phase: complete ? "idle" : state.phase.rawValue,
      startedAt: recording ? state.recordingStartedAt.map(Date.init(timeIntervalSince1970:)) : nil,
      operationID: recording ? state.operationID : nil)
    // A native timer advances between updates. Expire an abandoned session
    // soon after a missed refresh, without sending per-second activity updates.
    let content = ActivityContent(state: presentation, staleDate: now.addingTimeInterval(75))
    if activity == nil, !attempted, UIApplication.shared.applicationState == .active {
      attempted = true
      guard ActivityAuthorizationInfo().areActivitiesEnabled else { return }
      activity = try? Activity.request(attributes: ClarifyActivityAttributes(), content: content, pushType: nil)
      lastContent = activity == nil ? nil : presentation
      lastUpdate = now
    } else if let current = activity, lastContent != presentation || now.timeIntervalSince(lastUpdate) >= 60 {
      lastContent = presentation
      lastUpdate = now
      let previous = pending
      pending = Task { await previous?.value; await current.update(content) }
    }
  }
}

public enum ClarifyActivityControl {
  @MainActor public static func finish(operationID: String) {
    let session = ClarifyAudioSession.shared
    // A delayed tap must never finish a later recording or start the mic.
    guard session.state.sessionActive, session.state.operationID == operationID,
          [.recording, .locked].contains(session.state.phase) else { return }
    session.handle("finish", id: operationID, haptics: false)
  }
}
