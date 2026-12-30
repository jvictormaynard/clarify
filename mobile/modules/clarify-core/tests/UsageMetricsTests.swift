import XCTest
@testable import ClarifyContracts

final class UsageMetricsTests: XCTestCase {
  @MainActor
  func testBatchAndConsentRevocation() async throws {
    let suite = UUID().uuidString
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    defer { defaults.removePersistentDomain(forName: suite) }
    var sent: [URLRequest] = []
    let metrics = UsageMetrics(defaults: defaults) { sent.append($0); return 204 }
    metrics.enabled = true
    metrics.record(.failed, computer: true)
    metrics.enabled = false
    metrics.enabled = true
    metrics.record(.completed(seconds: 0.9), computer: true)
    metrics.record(.completed(seconds: 3), computer: true)
    metrics.record(.cancelled, computer: true)
    metrics.record(.failed, computer: false)
    XCTAssertTrue(sent.isEmpty)
    metrics.flush()
    await metrics.pending?.value
    XCTAssertEqual(sent.count, 2)
    let batches = try sent.map { try JSONDecoder().decode(UsageMetrics.Batch.self, from: XCTUnwrap($0.httpBody)) }
    XCTAssertEqual(batches.first { $0.model == "computer" }?.counts, ["lt1": 1, "lt10": 1, "cancelled": 1])
    XCTAssertEqual(batches.first { $0.model == "remote" }?.activity, "repeat")
    XCTAssertEqual(batches.first { $0.model == "remote" }?.counts, ["failed": 1])
  }

  @MainActor
  func testConsentAndFirstAcceptedDictationInUTC() async throws {
    let suite = UUID().uuidString
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    defer { defaults.removePersistentDomain(forName: suite) }
    var sent: [URLRequest] = []
    let metrics = UsageMetrics(defaults: defaults) { request in
      sent.append(request)
      return sent.count == 1 ? 307 : 204
    }
    XCTAssertFalse(metrics.enabled)
    defaults.set(true, forKey: "clarify.usageMetrics.enabled")
    XCTAssertFalse(metrics.enabled, "Relay consent must not enable direct reporting")
    metrics.record(.completed(seconds: 1), computer: true)
    metrics.flush()
    XCTAssertNil(metrics.pending)
    metrics.enabled = true
    let start = try XCTUnwrap(ISO8601DateFormatter().date(from: "2026-12-30T23:59:59Z"))
    for offset in [0, 0, 0, 1, 86401] {
      metrics.record(.completed(seconds: 1), computer: true)
      metrics.flush(now: start.addingTimeInterval(Double(offset)))
      await metrics.pending?.value
    }
    XCTAssertEqual(sent.count, 5)
    for (request, activity) in zip(sent, ["month", "month", "repeat", "day", "month"]) {
      XCTAssertEqual(request.url?.absoluteString, "https://clarify-api.victormaynard.com/v1/metrics/dictation")
      XCTAssertEqual(request.httpMethod, "POST")
      XCTAssertNil(request.value(forHTTPHeaderField: "Cookie"))
      XCTAssertNil(request.value(forHTTPHeaderField: "Authorization"))
      XCTAssertNil(request.value(forHTTPHeaderField: "X-Session-Token"))
      XCTAssertEqual(request.value(forHTTPHeaderField: "User-Agent"), "Clarify")
      XCTAssertEqual(request.value(forHTTPHeaderField: "Accept-Language"), "*")
      let payload = try JSONDecoder().decode(UsageMetrics.Batch.self, from: XCTUnwrap(request.httpBody))
      XCTAssertEqual(payload.platform, "ios")
      XCTAssertEqual(payload.model, "computer")
      XCTAssertEqual(payload.activity, activity)
      XCTAssertEqual(payload.counts, ["lt3": 1])
    }
    metrics.record(.completed(seconds: 1), computer: true)
    metrics.flush()
    metrics.enabled = false
    await metrics.pending?.value
    XCTAssertEqual(sent.count, 5)
  }
}
