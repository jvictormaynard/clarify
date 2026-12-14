#if canImport(WebKit)
import CoreFoundation
import Foundation
import OSLog
import WebKit

/// App-only data channels. Audio capture remains with AudioSession.
@MainActor final class ComputerWebRTCEngine: NSObject, ComputerWebRTCTransport, WKNavigationDelegate, WKScriptMessageHandlerWithReply, URLSessionTaskDelegate {
  private enum ConnectStage: String {
    case loadWebKit, createTicket, requestTURN, gatherICE, sendOffer, waitForAnswer, openChannel
  }

  private static let connectionLog = Logger(subsystem: "com.jvictormaynard.clarify", category: "ComputerInternet")
  private var connectionStage = ConnectStage.loadWebKit
  private var connectionFailure = "unclassified"

  let computerID: UUID
  private let binding: ComputerWebRTCBinding
  private let identity: TextAccountIdentity
  private var view: WKWebView?
  private var loaded: CheckedContinuation<Void, Error>?
  private var evaluations: [UUID: CheckedContinuation<Any?, Error>] = [:]
  private var closed = false
  private var ticket: String?
  private var connectedAt: Date?
  // TURN credentials last 15 minutes. Renew before a new operation once this
  // connection is five minutes old, leaving room for capture and finalization.
  var canStartOperation: Bool { !closed && connectedAt.map { Date().timeIntervalSince($0) < 300 } == true }
  private let onClose: () -> Void
  private var tasks: [UUID: Task<Any, Error>] = [:]
  private var session: URLSession!
  private static var resources: Bundle {
    #if SWIFT_PACKAGE
    return Bundle.module
    #else
    let owner = Bundle(for: ComputerWebRTCEngine.self)
    if let url = owner.url(forResource: "ClarifyWebRTC", withExtension: "bundle"), let bundle = Bundle(url: url) { return bundle }
    return owner
    #endif
  }
  init(computerID: UUID, binding: ComputerWebRTCBinding, onClose: @escaping () -> Void = {}) throws {
    try binding.validate()
    self.computerID = computerID; self.binding = binding; self.onClose = onClose
    identity = CloudAccount.shared.captureTextIdentity()
    guard CloudAccount.shared.acceptsTextIdentity(identity), identity.credential != nil else {
      Self.connectionLog.error("Computer internet connection failed at account authorization")
      throw ComputerFailure.authentication
    }
    super.init()
    let config = Self.webConfiguration()
    config.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "signal")
    let view = WKWebView(frame: .zero, configuration: config)
    view.navigationDelegate = self; self.view = view
    let network = URLSessionConfiguration.ephemeral
    network.httpCookieStorage = nil; network.urlCache = nil; network.timeoutIntervalForRequest = 10
    session = URLSession(configuration: network, delegate: self, delegateQueue: .main)
  }
  static func webConfiguration() -> WKWebViewConfiguration {
    let config = WKWebViewConfiguration()
    config.websiteDataStore = .nonPersistent()
    config.mediaTypesRequiringUserActionForPlayback = .all
    // This view is never in a window. By default WebKit suspends such a page
    // after a few idle seconds. The peer then stops answering ICE checks and the
    // computer drops it, while this side still reports an open channel.
    if #available(iOS 17.0, macOS 14.0, *) { config.preferences.inactiveSchedulingPolicy = .none }
    return config
  }
  func connect(forceRelay: Bool) async throws {
    let start = DispatchTime.now()
    let deadline = Task { @MainActor [weak self] in
      do { try await Task.sleep(nanoseconds: 30_000_000_000) } catch { return }
      guard let self else { return }
      self.connectionFailure = "native_deadline"
      self.close()
    }
    defer { deadline.cancel() }
    do {
      try await withTaskCancellationHandler {
        try Task.checkCancellation()
        try await loadAndConnect(forceRelay: forceRelay)
        try Task.checkCancellation()
      } onCancel: {
        Task { @MainActor in self.close() }
      }
      let elapsed = (DispatchTime.now().uptimeNanoseconds - start.uptimeNanoseconds) / 1_000_000
      Self.connectionLog.notice("Computer internet channel opened relay=\(forceRelay, privacy: .public) elapsed_ms=\(elapsed, privacy: .public)")
    } catch {
      if !Task.isCancelled {
        let elapsed = (DispatchTime.now().uptimeNanoseconds - start.uptimeNanoseconds) / 1_000_000
        Self.connectionLog.error("Computer internet connection failed stage=\(self.connectionStage.rawValue, privacy: .public) reason=\(self.connectionFailure, privacy: .public) relay=\(forceRelay, privacy: .public) elapsed_ms=\(elapsed, privacy: .public)")
      }
      throw error
    }
  }

  private func loadAndConnect(forceRelay: Bool) async throws {
    guard !closed, let view, let url = Self.resources.url(forResource: "computer-webrtc", withExtension: "html", subdirectory: "ComputerWebRTC") ?? Self.resources.url(forResource: "computer-webrtc", withExtension: "html") else { throw ComputerFailure.offline }
    // The first page load starts a WebKit process. Open the ticket during it.
    let setup = startSignal { [weak self] in
      guard let self else { throw ComputerFailure.offline }
      let opened = try await self.signal(["action": "create", "relay": forceRelay, "turn": true])
      let ticket = opened["ticket"] as? String ?? ""
      let grant = opened["iceServers"] != nil ? opened : try await self.signal(["action": "turn", "ticket": ticket])
      if self.loaded != nil { self.connectionStage = .loadWebKit }
      return ["ticket": ticket, "iceServers": grant["iceServers"] ?? []] as [String: Any]
    }
    try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
      loaded = continuation; view.loadFileURL(url, allowingReadAccessTo: url.deletingLastPathComponent())
    }
    guard !closed else { throw ComputerFailure.offline }
    let args: [String: Any] = ["host": computerID.uuidString.lowercased(), "key": binding.public_key,
      "relay": forceRelay, "setup": try await setup.value]
    guard !closed else { throw ComputerFailure.offline }
    connectionStage = .gatherICE
    let result = try await evaluate("""
      try { await window.clarifyRTC.connect(host, key, relay, setup); return true; }
      catch (error) { return error?.message; }
      """, arguments: args)
    guard (result as? Bool) == true else {
      // Only fixed codes may cross from WebKit into the public diagnostic log.
      switch result as? String {
      case "ice_timeout": connectionFailure = "ice_timeout"
      case "signaling_timeout": connectionFailure = "signaling_timeout"
      case "connect_timeout": connectionFailure = "connect_timeout"
      case "host_key_mismatch": connectionFailure = "host_key_mismatch"
      default: break
      }
      throw ComputerFailure.offline
    }
    guard !closed, CloudAccount.shared.acceptsTextIdentity(identity) else { close(); throw ComputerFailure.authentication }
    connectedAt = Date()
  }
  private func evaluate(_ script: String, arguments: [String: Any]) async throws -> Any? {
    guard !closed, let view else { throw ComputerFailure.offline }
    let id = UUID()
    return try await withCheckedThrowingContinuation { continuation in
      evaluations[id] = continuation
      view.callAsyncJavaScript(script, arguments: arguments, in: nil, in: .page) { [weak self] result in
        self?.evaluations.removeValue(forKey: id)?.resume(with: result.map { Optional($0) })
      }
    }
  }
  private func invoke(_ value: [String: Any], timeout: Int) async throws -> Any? {
    // JavaScript timers can pause while WebKit is suspended during a network
    // change. The native deadline retires the peer and settles pending calls.
    let deadline = Task { @MainActor [weak self] in
      do { try await Task.sleep(nanoseconds: UInt64(timeout + 2_000) * 1_000_000) } catch { return }
      self?.close()
    }
    defer { deadline.cancel() }
    do {
      return try await evaluate("return await window.clarifyRTC.send(value, timeout)",
        arguments: ["value": value, "timeout": timeout])
    } catch {
      // End this uncertain connection. A later explicit preparation may connect
      // again, but this request is never replayed.
      close(); throw error
    }
  }
  static func responseStatus(_ value: Any?) -> Int? {
    // WebKit can bridge a JavaScript integer as a double-backed NSNumber.
    guard let number = value as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID(),
      let code = Int(exactly: number.doubleValue), (200...599).contains(code) else { return nil }
    return code
  }

  func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
    guard !closed, view != nil, let url = request.url, url.path.hasPrefix("/v1/computer/"),
      !["/v1/computer/pair", "/v1/computer/remote"].contains(url.path),
      let token = request.value(forHTTPHeaderField: "Authorization"), token.hasPrefix("Bearer "),
      (request.httpBody?.count ?? 0) <= ComputerProtocolLimits.maximumRequestBytes,
      CloudAccount.shared.acceptsTextIdentity(identity) else { throw ComputerFailure.authentication }
    var value: [String: Any] = ["method": request.httpMethod ?? "GET", "path": url.path, "authorization": token]
    if let body = request.httpBody { value["body"] = try ComputerJSON.object(body, maximum: ComputerProtocolLimits.maximumRequestBytes) }
    let checkingStatus = request.httpMethod == "GET" && url.path == "/v1/computer/status"
    var statusCode: Int?
    defer {
      if checkingStatus, !Task.isCancelled {
        if let statusCode {
          Self.connectionLog.notice("Computer internet status HTTP=\(statusCode, privacy: .public)")
        } else {
          Self.connectionLog.error("Computer internet status request failed")
        }
      }
    }
    // A transport error retires the connection; it never replays this request.
    let timeout = Int(max(1, min(120000, request.timeoutInterval * 1000)))
    let raw = try await invoke(value, timeout: timeout)
    guard !closed, let reply = raw as? [String: Any], let code = Self.responseStatus(reply["status"]),
      let body = reply["body"],
      let data = try? JSONSerialization.data(withJSONObject: body), data.count <= ComputerProtocolLimits.maximumResponseBytes,
      let response = HTTPURLResponse(url: url, statusCode: code, httpVersion: "HTTP/1.1", headerFields: [:]) else { throw ComputerFailure.invalidResponse }
    statusCode = code
    return (data, response)
  }
  func recognition(_ action: String, operationID: UUID, token: String, body: [String: Any]) async throws -> (Data, Int) {
    guard !closed, view != nil, CloudAccount.shared.acceptsTextIdentity(identity),
      ComputerCredential.validToken(token), ["start", "feed", "partial", "finish", "cancel"].contains(action) else { throw ComputerFailure.authentication }
    let value: [String: Any] = ["recognition": action, "operation_id": operationID.uuidString,
      "authorization": "Bearer " + token, "body": body]
    guard try JSONSerialization.data(withJSONObject: value).count <= (action == "feed" ? 32768 : 8192) else { throw ComputerFailure.invalidResponse }
    let raw = try await invoke(value, timeout: action == "finish" ? 100000 : 15000)
    guard !closed, let reply = raw as? [String: Any], let code = Self.responseStatus(reply["status"]),
      let body = reply["body"] else { throw ComputerFailure.invalidResponse }
    let data = try JSONSerialization.data(withJSONObject: body)
    _ = try ComputerJSON.object(data, maximum: ComputerProtocolLimits.maximumResponseBytes)
    return (data, code)
  }
  func close() {
    guard !closed else { return }; closed = true
    onClose()
    loaded?.resume(throwing: ComputerFailure.offline); loaded = nil
    for evaluation in evaluations.values { evaluation.resume(throwing: ComputerFailure.offline) }
    evaluations.removeAll()
    for task in tasks.values { task.cancel() }; tasks.removeAll()
    closeTicket()
    view?.evaluateJavaScript("window.clarifyRTC?.close()", completionHandler: nil)
    view?.configuration.userContentController.removeScriptMessageHandler(forName: "signal")
    view?.stopLoading(); view?.navigationDelegate = nil; view = nil
  }
  private func signalRequest(_ fields: [String: Any], token: String) throws -> URLRequest {
    var body = fields; body["host"] = computerID.uuidString.lowercased()
    let data = try JSONSerialization.data(withJSONObject: body)
    guard data.count <= 131072 else { throw ComputerFailure.invalidResponse }
    var request = URLRequest(url: URL(string: binding.signal_url)!)
    request.httpMethod = "POST"; request.httpBody = data
    request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
    request.setValue("application/json", forHTTPHeaderField: "Content-Type")
    return request
  }
  private func closeTicket() {
    guard let ticket, CloudAccount.shared.acceptsTextIdentity(identity), let token = identity.credential,
      var request = try? signalRequest(["action": "close", "ticket": ticket], token: token) else {
      session?.invalidateAndCancel()
      return
    }
    self.ticket = nil
    request.timeoutInterval = 3
    session.dataTask(with: request) { _, _, _ in }.resume()
    session.finishTasksAndInvalidate()
  }
  func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) { loaded?.resume(); loaded = nil }
  func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { close() }
  func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { close() }
  func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { close() }
  func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
    let url = navigationAction.request.url
    decisionHandler(navigationAction.targetFrame?.isMainFrame == true && url?.isFileURL == true && url?.lastPathComponent == "computer-webrtc.html" ? .allow : .cancel)
  }
  nonisolated func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) { completionHandler(nil) }
  func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage, replyHandler: @escaping (Any?, String?) -> Void) {
    guard !closed, message.frameInfo.isMainFrame, message.webView === view,
      let value = message.body as? [String: Any] else { replyHandler(nil, "unauthorized"); return }
    if value.count == 1, value["event"] as? String == "closed" {
      if connectionFailure == "unclassified" { connectionFailure = "peer_closed" }
      replyHandler(true, nil); close(); return
    }
    // Native code opened the ticket. The page can only continue that session.
    guard tasks.count < 8, let action = value["action"] as? String, ["offer", "poll", "close"].contains(action) else {
      replyHandler(nil, "unauthorized"); return
    }
    _ = startSignal { [weak self] in
      do {
        guard let self else { throw ComputerFailure.offline }
        let object = try await self.signal(value)
        replyHandler(object, nil); return object
      } catch { replyHandler(nil, "signaling_unavailable"); throw error }
    }
  }
  /// `close()` cancels every signaling task that has not finished.
  private func startSignal(_ work: @escaping @MainActor () async throws -> Any) -> Task<Any, Error> {
    let id = UUID()
    let task = Task<Any, Error> {
      defer { tasks.removeValue(forKey: id) }
      return try await work()
    }
    tasks[id] = task
    return task
  }
  private func signal(_ value: [String: Any]) async throws -> [String: Any] {
    guard !closed, let action = value["action"] as? String, CloudAccount.shared.acceptsTextIdentity(identity),
      let token = identity.credential else { throw ComputerFailure.authentication }
    if connectedAt == nil {
      switch action {
      case "create": connectionStage = .createTicket
      case "turn": connectionStage = .requestTURN
      case "offer": connectionStage = .sendOffer
      case "poll": connectionStage = .waitForAnswer
      default: break
      }
    }
    do {
      let request = try signalRequest(value, token: token)
      let (stream, response) = try await session.bytes(for: request)
      var bytes = Data()
      for try await byte in stream {
        guard bytes.count < 131072 else { throw ComputerFailure.invalidResponse }
        bytes.append(byte)
      }
      guard !closed, CloudAccount.shared.acceptsTextIdentity(identity) else { throw ComputerFailure.authentication }
      let status = (response as? HTTPURLResponse)?.statusCode ?? 0
      guard status == 200 else {
        if connectedAt == nil { connectionFailure = "signal_http_\(status)" }
        throw ComputerFailure.authentication
      }
      let object = try ComputerJSON.object(bytes, maximum: 131072)
      if action == "create" {
        guard let ticket = object["ticket"] as? String, ComputerInvitation.base64URL(ticket, bytes: 32) != nil else {
          throw ComputerFailure.invalidResponse
        }
        self.ticket = ticket
      }
      if connectedAt == nil, action == "poll", let answer = object["answer"], !(answer is NSNull) { connectionStage = .openChannel }
      return object
    } catch {
      if connectedAt == nil, !closed, let networkError = error as? URLError {
        connectionFailure = "signal_network_\(networkError.errorCode)"
      }
      throw error
    }
  }
}
#endif
