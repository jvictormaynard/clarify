import Foundation

// Only the containing app counts accepted dictations. The keyboard and paired
// computer never send another report for the same operation.
@MainActor
final class UsageMetrics {
  static let shared = UsageMetrics()
  // The old relay preference predates Railway's IP logging disclosure.
  private static let consentKey = "clarify.usageMetrics.directEnabled"
  private let defaults: UserDefaults
  private let send: (URLRequest) async throws -> Int
  private(set) var pending: Task<Void, Never>?

  init(defaults: UserDefaults = .standard, send: ((URLRequest) async throws -> Int)? = nil) {
    self.defaults = defaults
    self.send = send ?? { request in
      let config = URLSessionConfiguration.ephemeral
      config.httpShouldSetCookies = false
      config.httpCookieStorage = nil
      config.urlCredentialStorage = nil
      config.urlCache = nil
      config.timeoutIntervalForResource = 3
      let session = URLSession(configuration: config, delegate: CloudTransport(), delegateQueue: nil)
      defer { session.invalidateAndCancel() }
      let (_, response) = try await session.data(for: request)
      return (response as? HTTPURLResponse)?.statusCode ?? 0
    }
  }

  struct Batch: Codable {
    let platform: String
    let model: String
    let activity: String
    let counts: [String: Int]
  }

  enum Outcome {
    case completed(seconds: TimeInterval)
    case failed, cancelled

    var bucket: String {
      switch self {
      case .completed(let seconds):
        if seconds < 1 { return "lt1" }
        if seconds < 3 { return "lt3" }
        return seconds < 10 ? "lt10" : "ge10"
      case .failed: return "failed"
      case .cancelled: return "cancelled"
      }
    }
  }

  private var counts: [String: [String: Int]] = [:]
  private var timer: Task<Void, Never>?
  private(set) var generation = 0

  var enabled: Bool {
    get {
      guard let flag = defaults.object(forKey: Self.consentKey) as? NSNumber,
        CFGetTypeID(flag) == CFBooleanGetTypeID() else { return false }
      return flag.boolValue
    }
    set {
      defaults.set(newValue, forKey: Self.consentKey)
      if !newValue {
        generation &+= 1
        counts.removeAll()
        timer?.cancel()
        timer = nil
        pending?.cancel()
      }
    }
  }

  func record(_ outcome: Outcome, computer: Bool) {
    guard enabled else { return }
    let model = computer ? "computer" : "remote"
    let total = counts[model, default: [:]].values.reduce(0, +)
    if total < 64 { counts[model, default: [:]][outcome.bucket, default: 0] += 1 }
    if total >= 63 { flush() }
    else { schedule() }
  }

  private func schedule() {
    guard timer == nil, !counts.isEmpty else { return }
    timer = Task { [weak self] in
      do { try await Task.sleep(nanoseconds: 60_000_000_000) } catch { return }
      self?.timer = nil
      self?.flush()
    }
  }

  func flush(now: Date = Date()) {
    guard enabled, pending == nil, !counts.isEmpty,
      let url = URL(string: "https://clarify-api.victormaynard.com/v1/metrics/dictation") else { return }
    timer?.cancel()
    timer = nil
    let batches = counts
    counts = [:]
    let today = String(now.ISO8601Format().prefix(10))
    pending = Task {
      defer { pending = nil; schedule() }
      for (model, values) in batches {
        guard !Task.isCancelled, enabled else { return }
        let completed = values.keys.contains { $0 != "failed" && $0 != "cancelled" }
        let last = defaults.string(forKey: "clarify.usageMetrics.day") ?? ""
        let first = completed && last != today
        let activity = first ? (last.prefix(7) == today.prefix(7) ? "day" : "month") : "repeat"
        var request = URLRequest(url: url, timeoutInterval: 3)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("Clarify", forHTTPHeaderField: "User-Agent")
        request.setValue("*", forHTTPHeaderField: "Accept-Language")
        request.httpBody = try? JSONEncoder().encode(Batch(platform: "ios", model: model,
          activity: activity, counts: values))
        if (try? await send(request)) == 204, first, !Task.isCancelled, enabled {
          defaults.set(today, forKey: "clarify.usageMetrics.day")
        }
      }
    }
  }
}
