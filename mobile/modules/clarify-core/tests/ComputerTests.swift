import AVFoundation
import Security
import CryptoKit
import XCTest
@testable import ClarifyContracts

final class ComputerTests: XCTestCase {
  @MainActor private final class RTCPeer: ComputerWebRTCTransport {
    let computerID = ComputerTests.computer
    var canStartOperation = true
    var closed = false
    var statusOffline = false
    /// A dead channel without a close event: status waits until `close()`.
    var silent = false
    private var waiting: [CheckedContinuation<Void, Never>] = []
    var live = false
    var recognitionCalls: [(String, UUID, String, [String: Any])] = []
    var requests: [URLRequest] = []
    var onClose: (() -> Void)?
    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
      guard !closed else { throw ComputerFailure.offline }
      requests.append(request)
      if silent { await withCheckedContinuation { waiting.append($0) }; throw ComputerFailure.offline }
      if statusOffline && request.url?.path == "/v1/computer/status" { throw ComputerFailure.offline }
      var object: [String: Any] = request.url?.path.hasSuffix("/status") == true
        ? ["schema_version": 1, "computer_id": computerID.uuidString, "computer_name": "Fixture PC", "ready": true, "live_recognition": live] : [:]
      if request.url?.path == "/v1/computer/pair" {
        XCTAssertNil(request.value(forHTTPHeaderField: "Authorization"))
        object = ["schema_version": 1, "computer_id": computerID.uuidString, "computer_name": "Fixture PC",
          "device_id": ComputerTests.device.uuidString, "session_token": ComputerTests.token]
      }
      if request.url?.path == "/v1/computer/dictations" {
        let body = try JSONSerialization.jsonObject(with: request.httpBody!) as! [String: Any]
        object = ["operation_id": body["operation_id"]!, "transcript": "Original", "text": "Revised", "rewritten": true, "successful": true]
      }
      return (try JSONSerialization.data(withJSONObject: object),
        HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!)
    }
    func recognition(_ action: String, operationID: UUID, token: String, body: [String: Any]) async throws -> (Data, Int) {
      recognitionCalls.append((action, operationID, token, body))
      let reply: [String: Any]
      switch action {
      case "start": reply = ["started": true, "format": "pcm16_mono_16000", "max_frame_bytes": 2560]
      case "feed":
        let frames = body["frames"] as! [[String: Any]]
        var feedReply: [String: Any] = ["accepted": frames.last!["sequence"]!]
        if recognitionCalls.filter({ $0.0 == "feed" }).count == 1 { feedReply["partial"] = "hello" }
        reply = feedReply
      case "finish": reply = ["operation_id": operationID.uuidString, "transcript": "hello", "text": "hello", "rewritten": false, "successful": true]
      default: throw ComputerFailure.invalidResponse
      }
      return (try JSONSerialization.data(withJSONObject: reply), 200)
    }
    func close() { guard !closed else { return }; closed = true; waiting.forEach { $0.resume() }; waiting = []; onClose?() }
  }
  @MainActor func testDisconnectRevokesThroughRetainedPeerBeforeClosingIt() async throws {
    let f = Fixture(paired: true), peer = RTCPeer()
    let closed = expectation(description: "old peer drained and closed")
    peer.onClose = { closed.fulfill() }
    try f.connection.configureWebRTC(peer)
    try await f.connection.refresh()
    XCTAssertEqual(f.connection.snapshot()["remoteStatus"] as? String, "connected")
    f.connection.disconnect()
    XCTAssertFalse(f.connection.configured)
    XCTAssertEqual(f.connection.snapshot()["remoteStatus"] as? String, "unavailable")
    await fulfillment(of: [closed], timeout: 2)
    XCTAssertEqual(peer.requests.map { $0.url!.path }, ["/v1/computer/status", "/v1/computer/session"])
    XCTAssertEqual(peer.requests.last?.httpMethod, "DELETE")
    XCTAssertTrue(f.requests.isEmpty)
  }
  @MainActor func testStatusReplacesAgingPeerBeforeNewWorkWithoutReplayingProcessing() async throws {
    let f = Fixture(paired: true), peer = RTCPeer()
    try f.connection.configureWebRTC(peer)
    try await f.connection.refresh()
    peer.canStartOperation = false
    try await f.connection.refresh()
    XCTAssertTrue(peer.closed)
    XCTAssertEqual(f.requests.map { $0.url!.path }, ["/v1/computer/status"])
    XCTAssertEqual(peer.requests.map { $0.httpMethod }, ["GET"])
  }
  @MainActor func testFailedPeerStatusTriesTheOnlyPinnedLANRoute() async throws {
    let f = Fixture(paired: true), peer = RTCPeer()
    try f.connection.configureWebRTC(peer)
    peer.statusOffline = true

    try await f.connection.refresh()

    XCTAssertTrue(peer.closed)
    XCTAssertTrue(f.connection.ready)
    XCTAssertEqual(peer.requests.map { $0.httpMethod }, ["GET"])
    XCTAssertEqual(f.requests.map { $0.httpMethod }, ["GET"])
    XCTAssertEqual(f.requests.first?.url?.absoluteString, Self.route.url + "/v1/computer/status")
  }
  @MainActor func testWebKitNumericResponseStatus() {
    // WKWebView bridges JavaScript numbers as double-backed NSNumbers.
    XCTAssertEqual(ComputerWebRTCEngine.responseStatus(NSNumber(value: 200.0)), 200)
    XCTAssertEqual(ComputerWebRTCEngine.responseStatus(NSNumber(value: 502.0)), 502)
    for invalid: Any in [199.0, 600.0, 200.5, Double.infinity, true, "200"] {
      XCTAssertNil(ComputerWebRTCEngine.responseStatus(invalid), "\(invalid)")
    }
  }

  @MainActor func testLiveUsesOneClaimAndFinalWithoutWAVUpload() async throws {
    let f = Fixture(paired: true), peer = RTCPeer()
    peer.live = true
    try f.connection.configureWebRTC(peer); try await f.connection.refresh()
    let id = UUID().uuidString
    var partial = ""
    let capture = try XCTUnwrap(f.connection.prepareLive(id, preferences: OutputPreferences(), policy: .legacy) { partial = $0 })
    for _ in 0..<9 { try capture.append(Data(repeating: 0, count: 2560)) }; capture.end()
    let result = try await capture.result()
    XCTAssertEqual(result.transcript, "hello"); XCTAssertEqual(partial, "hello")
    XCTAssertEqual(peer.recognitionCalls.map { $0.0 }, ["start", "feed", "feed", "finish"])
    XCTAssertEqual(Set(peer.recognitionCalls.map { $0.1 }).count, 1)
    XCTAssertTrue(peer.recognitionCalls.allSatisfy { $0.2 == Self.token })
    XCTAssertEqual(peer.requests.map { $0.url!.path }, ["/v1/computer/status"])
    XCTAssertTrue(f.requests.isEmpty)
    XCTAssertThrowsError(try f.connection.prepareLive(id, preferences: OutputPreferences(), policy: .legacy) { _ in })
  }
  @MainActor func testLiveRequiresReadyRTCAndRetiresCaptureOnSuspend() async throws {
    let f = Fixture(paired: true)
    try await f.connection.refresh()
    XCTAssertNil(try f.connection.prepareLive(UUID().uuidString, preferences: OutputPreferences(), policy: .legacy) { _ in })
    let peer = RTCPeer(); peer.live = true
    try f.connection.configureWebRTC(peer); try await f.connection.refresh()
    let capture = try XCTUnwrap(f.connection.prepareLive(UUID().uuidString, preferences: OutputPreferences(), policy: .legacy) { _ in })
    f.connection.suspend()
    XCTAssertThrowsError(try capture.append(Data(repeating: 0, count: 2)))
    do { _ = try await capture.result(); XCTFail("Expected cancellation") } catch {}
    XCTAssertTrue(peer.recognitionCalls.isEmpty)
  }
  private func temporaryDefaults() -> UserDefaults {
    let suite = "ClarifyTests.\(UUID().uuidString)"
    let defaults = UserDefaults(suiteName: suite)!
    addTeardownBlock { defaults.removePersistentDomain(forName: suite) }
    return defaults
  }
  private static let now = Date(timeIntervalSince1970: 1_800_000_000)
  private static let computer = UUID(uuidString: "4BE646DB-0E41-41BE-8BD9-D72885FC1AAD")!
  private static let device = UUID(uuidString: "E9C7D24E-9E4F-416B-98AC-F065B69B79E3")!
  private static let token = String(repeating: "x", count: 43)
  private static let route = ComputerRoute(url: "https://192.168.1.12:47653", certificateSHA256: String(repeating: "a", count: 64))
  private static let dnsRoute = ComputerRoute(url: "https://pc.example.com:47653", certificateSHA256: String(repeating: "a", count: 64))
  private static var invitation: [String: Any] {
    ["schema_version": 1, "computer_id": computer.uuidString, "computer_name": "Fixture PC",
      "routes": [["url": route.url, "certificate_sha256": route.certificateSHA256!]],
      "pairing_token": Data(repeating: 7, count: 32).base64EncodedString().replacingOccurrences(of: "=", with: ""),
      "expires_at": ISO8601DateFormatter().string(from: now.addingTimeInterval(60))]
  }
  private static func qr(_ json: [String: Any]) throws -> String {
    "clarify://computer?data=" + (try JSONSerialization.data(withJSONObject: json)).base64EncodedString()
      .replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
  }
  private static var credential: ComputerCredential {
    ComputerCredential(computerID: computer, computerName: "Fixture PC", deviceID: device, sessionToken: token, routes: [route])
  }
  func testInvitationAcceptsExactVersionOneAndRejectsUntrustedQRForms() throws {
    let valid = try Self.qr(Self.invitation)
    let result = try ComputerInvitation.parse(valid, now: Self.now)
    XCTAssertEqual(result.computerID, Self.computer); XCTAssertEqual(result.routes, [Self.route])
    for value in [valid + "&data=x", valid + "=", valid.replacingOccurrences(of: "clarify://computer", with: "https://computer"),
      valid.replacingOccurrences(of: "clarify://computer", with: "clarify://computer/"), "clarify://computer?data=" + String(repeating: "a", count: 12_000)] {
      XCTAssertThrowsError(try ComputerInvitation.parse(value, now: Self.now))
    }
    for (key, value) in [("schema_version", 2 as Any), ("schema_version", true as Any), ("computer_id", "not-a-uuid" as Any),
      ("computer_name", "\nPC" as Any), ("pairing_token", "short" as Any), ("expires_at", "2027-01-15T08:00:00+00:00" as Any),
      ("unexpected", "field" as Any), ("routes", [] as Any)] {
      var json = Self.invitation; json[key] = value
      XCTAssertThrowsError(try ComputerInvitation.parse(Self.qr(json), now: Self.now), key)
    }
    for seconds in [-1.0, 0, 301] {
      var json = Self.invitation; json["expires_at"] = ISO8601DateFormatter().string(from: Self.now.addingTimeInterval(seconds))
      XCTAssertThrowsError(try ComputerInvitation.parse(Self.qr(json), now: Self.now))
    }
    let json = String(data: try JSONSerialization.data(withJSONObject: Self.invitation), encoding: .utf8)!
    for key in ["schema_version", #"schema_\u0076ersion"#] {
      let duplicate = "{\"" + key + "\":1," + json.dropFirst()
      let encoded = Data(duplicate.utf8).base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
      XCTAssertThrowsError(try ComputerInvitation.parse("clarify://computer?data=" + encoded, now: Self.now))
    }
  }
  func testRoutePolicyRejectsLoopbackCredentialsPathsAndUnpinnedLAN() throws {
    for url in ["http://192.168.1.12:47653", "https://127.0.0.1:47653", "https://[::1]:47653", "https://localhost:47653",
      "https://192.168.1.12:47653/", "https://user@192.168.1.12:47653", "https://192.168.1.12:47653?x=1",
      "https://192.168.1.12:47653#fragment", "https://8.8.8.8:47653", "https://192.168.001.12:47653"] {
      XCTAssertThrowsError(try ComputerRoute(url: url, certificateSHA256: Self.route.certificateSHA256).validated(), url)
    }
    XCTAssertThrowsError(try ComputerRoute(url: Self.route.url, certificateSHA256: nil).validated())
    XCTAssertThrowsError(try ComputerRoute(url: Self.route.url, certificateSHA256: "short").validated())
    XCTAssertNoThrow(try ComputerRoute(url: "https://computer.example.com", certificateSHA256: nil).validated())
    XCTAssertThrowsError(try ComputerRoute(url: "https://computer.local", certificateSHA256: nil).validated())
    // The invitation has no subnet mask. These can both be interface addresses
    // on a /16 LAN; the last octet alone cannot identify network/broadcast IPs.
    for address in ["10.0.1.0", "10.0.0.255"] {
      let route = ComputerRoute(url: "https://\(address):47653", certificateSHA256: Self.route.certificateSHA256)
      XCTAssertNoThrow(try route.validated())
      var invitation = Self.invitation
      invitation["routes"] = [["url": route.url, "certificate_sha256": route.certificateSHA256!]]
      XCTAssertEqual(try ComputerInvitation.parse(Self.qr(invitation), now: Self.now).routes, [route])
    }
  }
  func testPinMatchesOnlyExactDERAndRedirectsNeverForwardCredentials() throws {
    let der = Data("abc".utf8)
    let knownHash = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    XCTAssertTrue(ComputerHTTPS.matchesCertificate(der, pin: knownHash))
    XCTAssertTrue(ComputerHTTPS.matchesCertificate(der, pin: knownHash.uppercased()))
    XCTAssertFalse(ComputerHTTPS.matchesCertificate(Data("abd".utf8), pin: knownHash))
    XCTAssertFalse(ComputerHTTPS.matchesCertificate(der, pin: String(repeating: "0", count: 64)))
    let url = URL(string: Self.route.url + "/v1/computer/status")!
    let delegate = ComputerHTTPS(route: Self.route, url: url)
    let session = URLSession(configuration: .ephemeral)
    defer { session.invalidateAndCancel() }
    let task = session.dataTask(with: url)
    let response = HTTPURLResponse(url: url, statusCode: 307, httpVersion: nil, headerFields: ["Location": "https://unrelated.example.com"])!
    var request = URLRequest(url: URL(string: "https://unrelated.example.com")!)
    request.setValue("Bearer fixture", forHTTPHeaderField: "Authorization")
    var callbacks = 0
    delegate.urlSession(session, task: task, willPerformHTTPRedirection: response, newRequest: request) { forwarded in
      callbacks += 1; XCTAssertNil(forwarded)
    }
    XCTAssertEqual(callbacks, 1)
  }

  func testPinnedDNSPreservesExactRouteAndRejectsNoncanonicalAuthorities() throws {
    XCTAssertEqual(try Self.dnsRoute.validated(), Self.dnsRoute)
    for pin in [Self.dnsRoute.certificateSHA256, nil] {
      for url in ["http://pc.example.com:443", "https://PC.example.com:443", "https://pc.example.com.",
        "https://pc.example.com:", "https://pc.example.com:0", "https://pc.example.com:65536", "https://pc.example.com:+443",
        "https://user:pass@pc.example.com", "https://pc.example.com/", "https://pc.example.com?", "https://pc.example.com#",
        "https://pc%2eexample.com", "https://pc.local", "https://pc.localhost", "https://pc.internal", "https://pc.test",
        "https://pc.invalid", "https://pc.123", "https://2130706433", "https://0x7f000001", "https://[2001:db8::1]"] {
        XCTAssertThrowsError(try ComputerRoute(url: url, certificateSHA256: pin).validated(), url)
      }
      let padded = ComputerRoute(url: "https://pc.example.com:00443", certificateSHA256: pin)
      XCTAssertEqual(try padded.validated(), padded)
    }
    for pin in ["", String(repeating: "g", count: 64), String(repeating: "0", count: 63), String(repeating: "0", count: 65)] {
      XCTAssertThrowsError(try ComputerRoute(url: Self.dnsRoute.url, certificateSHA256: pin).validated())
    }
    // Persisted schema and history scope remain unchanged when a route is added.
    let credential = ComputerCredential(computerID: Self.computer, computerName: "Fixture PC", deviceID: Self.device,
      sessionToken: Self.token, routes: [Self.route, Self.dnsRoute])
    try credential.validate()
    XCTAssertEqual(try JSONDecoder().decode(ComputerCredential.self, from: JSONEncoder().encode(credential)), credential)
    XCTAssertEqual(credential.scope, Self.credential.scope)
    var invitation = Self.invitation
    invitation["routes"] = credential.routes.map { ["url": $0.url, "certificate_sha256": $0.certificateSHA256!] }
    XCTAssertEqual(try ComputerInvitation.parse(Self.qr(invitation), now: Self.now).routes, credential.routes)
    invitation["routes"] = Array(repeating: ["url": Self.dnsRoute.url, "certificate_sha256": Self.dnsRoute.certificateSHA256!], count: 2)
    XCTAssertThrowsError(try ComputerInvitation.parse(Self.qr(invitation), now: Self.now))
    invitation["routes"] = (1...5).map { ["url": "https://pc\($0).example.com", "certificate_sha256": Self.dnsRoute.certificateSHA256!] }
    XCTAssertThrowsError(try ComputerInvitation.parse(Self.qr(invitation), now: Self.now))
  }

  func testConfiguredRelayRequiresOneExactBase32CertificateNamespaceAndNeverCATrust() throws {
    let root = "relay.example.com"
    // Independent RFC 4648 vector: base32 of SHA256("abc"), not a second hash.
    let pin = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    let namespace = "xj4bnp4pahh6uqkbidpf3lrceoyagyndsylxvhfucd7wd4qacwwq"
    let valid = ComputerRoute(url: "https://\(namespace).\(root):443", certificateSHA256: pin)
    XCTAssertEqual(try valid.validated(relayHost: root), valid)
    XCTAssertNoThrow(try ComputerRoute(url: valid.url, certificateSHA256: pin.uppercased()).validated(relayHost: root))
    for name in [root, "pc." + root, namespace.uppercased() + "." + root, "a." + namespace + "." + root,
      String(namespace.dropLast()) + "." + root, namespace + "a." + root,
      String(repeating: "0", count: 52) + "." + root, String(repeating: "a", count: 52) + "." + root] {
      XCTAssertThrowsError(try ComputerRoute(url: "https://" + name, certificateSHA256: pin).validated(relayHost: root), name)
    }
    for wrongPin in [nil, String(repeating: "0", count: 64)] {
      XCTAssertThrowsError(try ComputerRoute(url: valid.url, certificateSHA256: wrongPin).validated(relayHost: root))
    }
    XCTAssertNoThrow(try ComputerRoute(url: "https://other.example.com", certificateSHA256: nil).validated(relayHost: root))
    XCTAssertNoThrow(try ComputerRoute(url: "https://pc.notrelay.example.com", certificateSHA256: nil).validated(relayHost: root))
    XCTAssertNoThrow(try Self.route.validated(relayHost: root))
    XCTAssertNoThrow(try Self.dnsRoute.validated(relayHost: nil))
    XCTAssertEqual(try ComputerRelayConfiguration.validate(nil), nil)
    XCTAssertEqual(try ComputerRelayConfiguration.validate(root), root)
    for raw in [true, 42, "", "relay.example.com.", "RELAY.example.com", "*.example.com", "https://relay.example.com", "relay.example.com:443",
      "10.0.0.1", "localhost", "relay.local", "relay.123", " relay.example.com", String(repeating: "a", count: 201)] as [Any] {
      XCTAssertThrowsError(try ComputerRelayConfiguration.validate(raw))
    }
    XCTAssertThrowsError(try Self.dnsRoute.validated(relayHost: "*.example.com"))
    let maximum = [String(repeating: "a", count: 63), String(repeating: "b", count: 63),
      String(repeating: "c", count: 60), String(repeating: "d", count: 11)].joined(separator: ".")
    XCTAssertEqual(maximum.utf8.count, 200)
    XCTAssertEqual(try ComputerRelayConfiguration.validate(maximum), maximum)
    XCTAssertThrowsError(try ComputerRelayConfiguration.validate(maximum + "d"))
    XCTAssertNoThrow(try ComputerRoute(url: "https://\(namespace).\(maximum)", certificateSHA256: pin).validated(relayHost: maximum))
    // Full zero/one digest vectors cover Base32's final four padding bits.
    for (digest, label) in [(String(repeating: "0", count: 64), String(repeating: "a", count: 52)),
      (String(repeating: "f", count: 64), String(repeating: "7", count: 51) + "q")] {
      XCTAssertNoThrow(try ComputerRoute(url: "https://\(label).\(root)", certificateSHA256: digest).validated(relayHost: root))
    }
  }

  func testNativeRequestBoundaryAndEphemeralPolicyKeepExactHTTPSIdentity() throws {
    let url = URL(string: Self.dnsRoute.url + "/v1/computer/status")!
    var request = URLRequest(url: url); request.timeoutInterval = 1.5
    XCTAssertEqual(try ComputerHTTPS.validatedURL(request, route: Self.dnsRoute), url)
    for value in ["http://pc.example.com:47653/v1/computer/status", "https://pc.example.com:443/v1/computer/status",
      "https://other.example.com:47653/v1/computer/status", "https://user@pc.example.com:47653/v1/computer/status",
      url.absoluteString + "?token=fixture", url.absoluteString + "#fragment", Self.dnsRoute.url + "/other"] {
      XCTAssertThrowsError(try ComputerHTTPS.validatedURL(URLRequest(url: URL(string: value)!), route: Self.dnsRoute), value)
    }
    let config = ComputerHTTPS.configuration(for: request)
    XCTAssertNil(config.httpCookieStorage); XCTAssertFalse(config.httpShouldSetCookies)
    XCTAssertNil(config.urlCache); XCTAssertNil(config.urlCredentialStorage)
    XCTAssertEqual(config.requestCachePolicy, .reloadIgnoringLocalCacheData)
    XCTAssertEqual(config.tlsMinimumSupportedProtocolVersion, .TLSv12)
    XCTAssertEqual(config.timeoutIntervalForResource, 1.5)
  }

  private final class ChallengeSender: NSObject, URLAuthenticationChallengeSender {
    func use(_ credential: URLCredential, for challenge: URLAuthenticationChallenge) {}
    func continueWithoutCredential(for challenge: URLAuthenticationChallenge) {}
    func cancel(_ challenge: URLAuthenticationChallenge) {}
    func performDefaultHandling(for challenge: URLAuthenticationChallenge) {}
    func rejectProtectionSpaceAndContinue(with challenge: URLAuthenticationChallenge) {}
  }
  private final class TrustSpace: URLProtectionSpace, @unchecked Sendable {
    let fixtureTrust: SecTrust
    override var serverTrust: SecTrust? { fixtureTrust }
    init(host: String, port: Int, trust: SecTrust) {
      fixtureTrust = trust
      super.init(host: host, port: port, protocol: "https", realm: nil, authenticationMethod: NSURLAuthenticationMethodServerTrust)
    }
    required init?(coder: NSCoder) { fatalError("Not used by isolated fixture") }
  }
  func testNativeChallengesRequireExactLeafHostPortAndRejectAllHTTPAuthentication() throws {
    // Public self-signed fixture only. Its temporary private key was discarded.
    let der = try XCTUnwrap(Data(base64Encoded: "MIIBpjCCAU2gAwIBAgIUNnUlOfpvqxCn5GTE5rXFOBSwbGwwCgYIKoZIzj0EAwIwKTEnMCUGA1UEAwweQ2xhcmlmeSBpc29sYXRlZCByZWxheSBmaXh0dXJlMB4XDTI2MTAyNzAxMTAyMFoXDTM2MTAyNDAxMTAyMFowKTEnMCUGA1UEAwweQ2xhcmlmeSBpc29sYXRlZCByZWxheSBmaXh0dXJlMFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE2baBadL4JcGIdwsJdxg6Zf5Cq5I1RqNpnIxsgpDqwvsqTHTWjCOihMy+Aj6khy85lt4xGuHcZZ8Qk5QOg/JGfaNTMFEwHQYDVR0OBBYEFLObek76psC+HiI0zhsaphu710PcMB8GA1UdIwQYMBaAFLObek76psC+HiI0zhsaphu710PcMA8GA1UdEwEB/wQFMAMBAf8wCgYIKoZIzj0EAwIDRwAwRAIgTA9vZClB+IvAXBpQP/GhlWxtRxlv4uTP0dKs1uc6EjYCIBD1F+AJqY0qm96dNmqgnkWQXUXyTexrhaTEa3X9qPcN"))
    let cert = try XCTUnwrap(SecCertificateCreateWithData(nil, der as CFData))
    var trust: SecTrust?
    XCTAssertEqual(SecTrustCreateWithCertificates(cert, SecPolicyCreateBasicX509(), &trust), errSecSuccess)
    let serverTrust = try XCTUnwrap(trust)
    let pin = "75daad16d537407888a500bfc21e681b333720aca1b346756d0bdb12425ede04"
    let route = ComputerRoute(url: Self.dnsRoute.url, certificateSHA256: pin)
    let url = URL(string: route.url + "/v1/computer/status")!
    let session = URLSession(configuration: .ephemeral)
    defer { session.invalidateAndCancel() }
    let task = session.dataTask(with: url)
    let sender = ChallengeSender()
    let exact = TrustSpace(host: "pc.example.com", port: 47653, trust: serverTrust)
    for (candidate, space, expected) in [
      (route, exact, URLSession.AuthChallengeDisposition.useCredential),
      (Self.dnsRoute, exact, .cancelAuthenticationChallenge),
      (route, TrustSpace(host: "other.example.com", port: 47653, trust: serverTrust), .cancelAuthenticationChallenge),
      (route, TrustSpace(host: "pc.example.com", port: 443, trust: serverTrust), .cancelAuthenticationChallenge),
      (ComputerRoute(url: route.url, certificateSHA256: nil), exact, .performDefaultHandling),
    ] {
      let delegate = ComputerHTTPS(route: candidate, url: url)
      let challenge = URLAuthenticationChallenge(protectionSpace: space, proposedCredential: nil, previousFailureCount: 0,
        failureResponse: nil, error: nil, sender: sender)
      var callbacks = 0
      delegate.urlSession(session, didReceive: challenge) { disposition, credential in
        callbacks += 1
        XCTAssertEqual(disposition, expected)
        XCTAssertEqual(credential != nil, expected == .useCredential)
      }
      XCTAssertEqual(callbacks, 1)
    }
    let delegate = ComputerHTTPS(route: route, url: url)
    for method in [NSURLAuthenticationMethodHTTPBasic, NSURLAuthenticationMethodHTTPDigest, NSURLAuthenticationMethodClientCertificate] {
      let spaces = [URLProtectionSpace(host: "pc.example.com", port: 47653, protocol: "https", realm: nil, authenticationMethod: method),
        URLProtectionSpace(proxyHost: "pc.example.com", port: 47653, type: NSURLProtectionSpaceHTTPSProxy, realm: nil, authenticationMethod: method)]
      for space in spaces {
        let challenge = URLAuthenticationChallenge(protectionSpace: space, proposedCredential: URLCredential(user: "fixture", password: "unused", persistence: .none),
          previousFailureCount: 0, failureResponse: nil, error: nil, sender: sender)
        delegate.urlSession(session, didReceive: challenge) { disposition, credential in
          XCTAssertEqual(disposition, .cancelAuthenticationChallenge); XCTAssertNil(credential)
        }
        delegate.urlSession(session, task: task, didReceive: challenge) { disposition, credential in
          XCTAssertEqual(disposition, .cancelAuthenticationChallenge); XCTAssertNil(credential)
        }
      }
    }
  }

  @MainActor private final class Fixture {
    var saved: ComputerCredential?
    var requests: [URLRequest] = []
    var status = 200
    var replyComputer = ComputerTests.computer
    var suspended: CheckedContinuation<Void, Never>?
    var onProcessing: (() -> Void)?
    var invalidations = 0
    var failure: Error?
    var pairingData: Data?
    var pairingFailure: Error?
    var pausePair = false
    var onPair: (() -> Void)?
    var processingData: Data?
    var processingError: String?
    var resultOperationID: String?
    var idsCreated = 0
    var dictationReady = true
    var statusName = "Fixture PC"
    var statusWebRTC: [String: Any]?
    var actionReadiness: [String: Any]? = ["dictate": true, "rewrite": true, "translate": true]
    var pauseStatus = false
    var onStatus: (() -> Void)?
    var offlineHosts = Set<String>()
    /// Saved addresses that never answer, until the caller cancels the probe.
    var silentHosts = Set<String>()
    var cancelledProbes = 0
    var failureAfterStatusPause: Error?
    var remoteRegistration: Any?
    var statusRemoteRegistration: Any?
    var statusRemoteRoute: Any?
    var cloudflare: ComputerCloudflareConfiguration?
    var grantsRequested = 0
    var grantFailure: Error?
    var grantCurrent = true
    var pauseGrant = false
    var pauseRemote = false
    var onRemote: (() -> Void)?
    var remoteData: Data?
    var remoteFailure: Error?
    var failRemoteSave = false
    var library: ((URLRequest) -> (Int, [String: Any]))?
    lazy var connection = ComputerConnection(read: { self.saved }, save: {
      if self.failRemoteSave, $0?.routes.contains(where: { $0.hpkePublicKey != nil }) == true { throw ComputerFailure.authentication }
      self.saved = $0
    }, transport: { request, route in
      XCTAssertEqual(request.url?.host, URL(string: route.url)?.host)
      self.requests.append(request)
      if self.offlineHosts.contains(request.url!.host!) { throw ComputerFailure.offline }
      if self.silentHosts.contains(request.url!.host!) {
        do { try await Task.sleep(nanoseconds: UInt64(request.timeoutInterval * 1_000_000_000)) }
        catch { self.cancelledProbes += 1; throw error }
        throw ComputerFailure.offline
      }
      if let failure = self.failure { throw failure }
      let path = request.url!.path
      var json: [String: Any] = [:]
      if path.hasSuffix("/pair") {
        XCTAssertNil(request.value(forHTTPHeaderField: "Authorization"))
        if self.pausePair { await withCheckedContinuation { self.suspended = $0; self.onPair?() } }
        if let failure = self.pairingFailure { throw failure }
        if let data = self.pairingData {
          return (data, HTTPURLResponse(url: request.url!, statusCode: self.status, httpVersion: nil, headerFields: nil)!)
        }
        json = ["schema_version": 1, "computer_id": self.replyComputer.uuidString, "computer_name": "Fixture PC",
          "device_id": ComputerTests.device.uuidString, "session_token": ComputerTests.token]
        if let registration = self.remoteRegistration { json["remote_registration"] = registration }
      } else {
        if path.hasSuffix("/status"), request.value(forHTTPHeaderField: "Authorization") == nil {
          return (Data(#"{"error":"unauthorized"}"#.utf8), HTTPURLResponse(url: request.url!, statusCode: 401, httpVersion: nil, headerFields: nil)!)
        }
        XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer " + ComputerTests.token)
        if path.hasSuffix("/status") {
          if self.pauseStatus { await withCheckedContinuation { self.suspended = $0; self.onStatus?() } }
          if let failure = self.failureAfterStatusPause { throw failure }
          json = ["schema_version": 1, "computer_id": self.replyComputer.uuidString, "computer_name": self.statusName, "ready": self.dictationReady]
          if let actions = self.actionReadiness { json["action_readiness"] = actions }
          if let webrtc = self.statusWebRTC { json["webrtc"] = webrtc }
          if let registration = self.statusRemoteRegistration { json["remote_registration"] = registration }
          if let route = self.statusRemoteRoute { json["remote_route"] = route }
        } else if path.hasPrefix("/v1/computer/library"), let library = self.library {
          let (code, reply) = library(request)
          return (try JSONSerialization.data(withJSONObject: reply), HTTPURLResponse(url: request.url!, statusCode: code, httpVersion: nil, headerFields: nil)!)
        } else if path.hasSuffix("/remote") {
          if self.pauseRemote { await withCheckedContinuation { self.suspended = $0; self.onRemote?() } }
          if let failure = self.remoteFailure { throw failure }
          if let data = self.remoteData {
            return (data, HTTPURLResponse(url: request.url!, statusCode: self.status, httpVersion: nil, headerFields: nil)!)
          }
          json = ["schema_version": 1, "route": ComputerTests.sealedRouteJSON]
        } else if request.httpMethod == "POST" {
          let body = try JSONSerialization.jsonObject(with: request.httpBody!) as! [String: Any]
          await withCheckedContinuation { self.suspended = $0; self.onProcessing?() }
          json = ["operation_id": self.resultOperationID ?? (body["operation_id"] as! String), "transcript": "Original", "text": "Revised", "rewritten": true, "successful": true]
          if let code = self.processingError { json = ["error": code] }
          if let data = self.processingData {
            return (data, HTTPURLResponse(url: request.url!, statusCode: self.status, httpVersion: nil, headerFields: nil)!)
          }
        }
      }
      return (try JSONSerialization.data(withJSONObject: json), HTTPURLResponse(url: request.url!, statusCode: self.status, httpVersion: nil, headerFields: nil)!)
    }, newOperationID: {
      self.idsCreated += 1
      return try ComputerOperationID.make(now: ComputerTests.now)
    }, cloudflareConfiguration: { self.cloudflare }, requestGrant: { registration, computer in
      self.grantsRequested += 1
      XCTAssertEqual(computer, ComputerTests.computer)
      XCTAssertEqual(self.saved?.sessionToken, ComputerTests.token, "LAN authority is saved before requesting a grant")
      if self.pauseGrant { await withCheckedContinuation { self.suspended = $0; self.onRemote?() } }
      if let failure = self.grantFailure { throw failure }
      return ComputerConnectGrant(grant: ComputerJSON.base64URL(Data(repeating: 4, count: 32)),
        expiresAt: Int(ComputerTests.now.timeIntervalSince1970) + 200,
        controlURL: registration.controlURL, hostname: ComputerTests.sealedHostname, accountIsCurrent: { self.grantCurrent })
    }, openPeer: { computerID, binding, forceRelay, onClose in
      XCTAssertEqual(computerID, ComputerTests.computer)
      self.peerBindings.append(binding)
      self.forcedRelay.append(forceRelay)
      if let failure = self.peerFailure { throw failure }
      let peer = RTCPeer(); peer.onClose = onClose; self.openedPeers.append(peer); return peer
    }, accountConfigured: { self.accountSignedIn }, isCellular: { self.cellular }, clock: { ComputerTests.now })
    var peerBindings: [ComputerWebRTCBinding] = []
    var forcedRelay: [Bool] = []
    var openedPeers: [RTCPeer] = []
    var peerFailure: Error?
    var accountSignedIn = true
    var cellular = false
    init(paired: Bool = true, routes: [ComputerRoute]? = nil) {
      saved = paired ? ComputerCredential(computerID: ComputerTests.computer, computerName: "Fixture PC", deviceID: ComputerTests.device,
        sessionToken: ComputerTests.token, routes: routes ?? [ComputerTests.route]) : nil
    }
    func resume() { suspended?.resume(); suspended = nil }
    func postedIDs() throws -> [String] {
      try requests.filter { $0.httpMethod == "POST" }.map {
        let json = try JSONSerialization.jsonObject(with: $0.httpBody!) as! [String: Any]
        return json["operation_id"] as! String
      }
    }
  }
  @MainActor func testLibrarySaveReplacesOnlyTheReadRevisionAndReloadsAfterConflict() async throws {
    let f = Fixture(paired: true)
    let context = String(repeating: "c", count: 64)
    var rows: [[String: Any]] = [["term": "Clarify", "pronunciation": "", "aliases": [], "enabled": true]]
    var revision = 1
    var puts: [[String: Any]] = []
    f.library = { request in
      if request.httpMethod == "PUT" {
        let body = try! JSONSerialization.jsonObject(with: request.httpBody!) as! [String: Any]
        puts.append(body)
        guard body["base_revision"] as? String == String(format: "%064d", revision) else { return (409, ["error": "library_changed"]) }
        rows = body["entries"] as! [[String: Any]]; revision += 1
      }
      return (200, ["schema_version": 1, "section": "dictionary", "context": context,
        "revision": String(format: "%064d", revision), "entries": rows])
    }
    let library = ComputerLibrary(connection: f.connection)
    let first = try await library.load("dictionary", as: VocabularyEntry.self)
    XCTAssertEqual(f.requests.map(\.url!.path), ["/v1/computer/status", "/v1/computer/library/dictionary"])
    let added = first + [VocabularyEntry(term: "iPhone")]
    let saved = try await library.save("dictionary", entries: added, base: first)
    XCTAssertEqual(saved, added)
    XCTAssertEqual(puts.last?["context"] as? String, context)
    XCTAssertEqual(f.requests.last?.httpMethod, "PUT")
    // A stale base never reaches the computer.
    await XCTAssertThrowsAsync(try await library.save("dictionary", entries: [], base: first), ComputerLibraryFailure.changed)
    XCTAssertEqual(puts.count, 1)
    revision += 1  // Another device saved after this read.
    await XCTAssertThrowsAsync(try await library.save("dictionary", entries: [], base: saved), ComputerLibraryFailure.changed)
    XCTAssertEqual(puts.count, 2)
    XCTAssertEqual(rows.count, 2)
    let reloaded = try await library.load("dictionary", as: VocabularyEntry.self)
    _ = try await library.save("dictionary", entries: [], base: reloaded)
    XCTAssertEqual(rows.count, 0)
    f.library = { _ in (404, ["error": "not_found"]) }
    await XCTAssertThrowsAsync(try await library.load("dictionary", as: VocabularyEntry.self), ComputerLibraryFailure.unsupported)
    f.failure = ComputerFailure.offline
    await XCTAssertThrowsAsync(try await library.load("dictionary", as: VocabularyEntry.self), ComputerFailure.offline)
    XCTAssertEqual(f.connection.snapshot()["status"] as? String, "offline")
  }
  @MainActor private func XCTAssertThrowsAsync<E: Error & Equatable>(_ expression: @autoclosure () async throws -> some Any, _ expected: E,
    file: StaticString = #filePath, line: UInt = #line) async {
    do { _ = try await expression(); XCTFail("No error", file: file, line: line) }
    catch { XCTAssertEqual(error as? E, expected, file: file, line: line) }
  }
  @MainActor func testPairStoresOnlyDeviceCredentialAndVerifiesComputerIdentity() async throws {
    let f = Fixture(paired: false)
    try await f.connection.pair(Self.qr(Self.invitation), deviceName: "Fixture iPhone", now: Self.now)
    XCTAssertEqual(f.saved, Self.credential)
    let persisted = String(data: try JSONEncoder().encode(f.saved), encoding: .utf8)!
    XCTAssertFalse(persisted.contains("pairing_token")); XCTAssertFalse(persisted.contains("expires_at"))
    let safe = String(data: try JSONSerialization.data(withJSONObject: f.connection.snapshot()), encoding: .utf8)!
    XCTAssertFalse(safe.contains(Self.token)); XCTAssertFalse(safe.contains(Self.route.url)); XCTAssertFalse(safe.contains("certificate"))
    let other = Fixture(paired: false); other.replyComputer = UUID()
    do { try await other.connection.pair(Self.qr(Self.invitation), deviceName: "Fixture", now: Self.now); XCTFail("Wrong computer accepted") }
    catch { XCTAssertNil(other.saved) }
  }
  @MainActor func testLANOnlyHostWithoutWebRTCConfigurationKeepsPairingAndReportsRemoteBlocker() async throws {
    let f = Fixture(paired: false)
    // The build can include Cloudflare settings even when the host offers only LAN.
    f.cloudflare = Self.cloudflare
    try await f.connection.pair(Self.qr(Self.invitation), deviceName: "Fixture", now: Self.now)
    try await f.connection.refresh()
    XCTAssertTrue(f.connection.ready)
    XCTAssertEqual(f.saved, Self.credential)
    XCTAssertEqual(f.connection.snapshot()["remoteStatus"] as? String, "webrtc_unconfigured")
    XCTAssertEqual(f.connection.snapshot()["remoteAvailable"] as? Bool, false)
    XCTAssertEqual(f.grantsRequested, 0)

    // A legacy host can still advertise registration over the paired LAN route.
    f.statusRemoteRegistration = Self.registration
    try await f.connection.refresh()
    XCTAssertEqual(f.connection.snapshot()["remoteStatus"] as? String, "authorization_required")
  }
  @MainActor func testPairDiscoversDNSWithoutBootstrapAndNeverRepeatsAnUncertainPairPOST() async throws {
    var invitation = Self.invitation
    invitation["routes"] = [Self.route, Self.dnsRoute].map { ["url": $0.url, "certificate_sha256": $0.certificateSHA256!] }
    for uncertain in [false, true] {
      let f = Fixture(paired: false); f.offlineHosts = [URL(string: Self.route.url)!.host!]
      if uncertain { f.pairingFailure = ComputerFailure.offline }
      do {
        try await f.connection.pair(Self.qr(invitation), deviceName: "Fixture iPhone", now: Self.now)
        XCTAssertFalse(uncertain)
      } catch { XCTAssertTrue(uncertain); XCTAssertEqual(error as? ComputerFailure, .offline) }
      XCTAssertEqual(f.requests.map { $0.httpMethod }, ["GET", "GET", "POST"])
      XCTAssertEqual(f.requests.map { $0.url!.absoluteString }, [Self.route.url + "/v1/computer/status", Self.dnsRoute.url + "/v1/computer/status", Self.dnsRoute.url + "/v1/computer/pair"])
      XCTAssertTrue(f.requests.prefix(2).allSatisfy { $0.httpBody == nil && $0.value(forHTTPHeaderField: "Authorization") == nil })
      XCTAssertEqual(f.requests.prefix(2).map(\.timeoutInterval), [1.5, 5])
      XCTAssertEqual(f.connection.configured, !uncertain); XCTAssertFalse(f.connection.ready)
      XCTAssertEqual(f.idsCreated, 0)
    }
  }
  @MainActor func testLatePairSuccessOrFailureCannotRestoreAnInvalidatedConnection() async throws {
    for fails in [true, false] {
      let f = Fixture(paired: false); f.pausePair = true
      if fails { f.pairingFailure = ComputerFailure.offline }
      let waiting = expectation(description: "pair POST suspended")
      f.onPair = { waiting.fulfill() }
      let task = Task { try await f.connection.pair(Self.qr(Self.invitation), deviceName: "Fixture iPhone", now: Self.now) }
      await fulfillment(of: [waiting], timeout: 2)
      f.connection.suspend(); f.resume()
      do { try await task.value; XCTFail("Late pair response escaped") }
      catch is CancellationError {} catch { XCTFail("Unexpected error: \(error)") }
      XCTAssertNil(f.saved); XCTAssertFalse(f.connection.configured); XCTAssertFalse(f.connection.busy)
      XCTAssertEqual(f.requests.map { $0.httpMethod }, ["GET", "POST"])
    }
  }
  private static let signalURL = "https://signal.example/signal"
  private static var webRTCInvitation: [String: Any] {
    let key = P256.Signing.PrivateKey().publicKey.x963Representation
    func encode(_ data: Data) -> String {
      data.base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
    }
    var value = invitation
    value["webrtc"] = ["signal_url": signalURL,
      "public_key": ["kty": "EC", "crv": "P-256", "x": encode(key[1..<33]), "y": encode(key[33..<65])]]
    return value
  }
  @MainActor func testPairingAwayFromTheComputerNetworkUsesTheQRPinnedPeer() async throws {
    ComputerWebRTCBinding.configuredURLOverride = Self.signalURL
    defer { ComputerWebRTCBinding.configuredURLOverride = nil }
    let f = Fixture(paired: false)
    f.offlineHosts = [URL(string: Self.route.url)!.host!]
    let qr = try Self.qr(Self.webRTCInvitation)
    try await f.connection.pair(qr, deviceName: "Fixture", now: Self.now)
    // Only the LAN probe used the local transport; the pairing POST used the peer.
    XCTAssertEqual(f.requests.map { $0.url!.path }, ["/v1/computer/status"])
    let peer = try XCTUnwrap(f.openedPeers.first)
    XCTAssertEqual(peer.requests.map { $0.url!.path }, ["/v1/computer/pair"])
    XCTAssertEqual(f.peerBindings.first?.signal_url, Self.signalURL)
    XCTAssertEqual(f.saved?.sessionToken, Self.token)
    XCTAssertNotNil(f.saved?.webrtc)
    XCTAssertFalse(peer.closed, "The pairing peer stays open for the first status check")
    try await f.connection.refresh()
    XCTAssertTrue(f.connection.ready)
    XCTAssertEqual(peer.requests.last?.url?.path, "/v1/computer/status")
    XCTAssertEqual(f.connection.snapshot(accountConfigured: true)["remoteStatus"] as? String, "connected")
  }
  @MainActor func testLANStatusAddsTheInternetKeyOnceAndNeverReplacesIt() async throws {
    ComputerWebRTCBinding.configuredURLOverride = Self.signalURL
    defer { ComputerWebRTCBinding.configuredURLOverride = nil }
    // Paired while the computer had no internet access: no key in the QR.
    let f = Fixture(paired: true)
    XCTAssertNil(f.saved?.webrtc)
    let first = Self.webRTCInvitation["webrtc"] as! [String: Any]
    f.statusWebRTC = first
    try await f.connection.refresh()
    let saved = try XCTUnwrap(f.saved?.webrtc)
    XCTAssertEqual(saved.public_key, first["public_key"] as? [String: String])
    // A later status reply cannot swap the pinned key.
    f.statusWebRTC = Self.webRTCInvitation["webrtc"] as? [String: Any]
    try await f.connection.refresh()
    XCTAssertEqual(f.saved?.webrtc, saved)
    // An unconfigured signal URL is ignored.
    let other = Fixture(paired: true)
    other.statusWebRTC = ["signal_url": "https://other.example/signal", "public_key": first["public_key"]!]
    try await other.connection.refresh()
    XCTAssertNil(other.saved?.webrtc)
  }
  @MainActor func testCellularRefreshChecksTheInternetBeforeLAN() async throws {
    ComputerWebRTCBinding.configuredURLOverride = Self.signalURL
    defer { ComputerWebRTCBinding.configuredURLOverride = nil }
    let f = Fixture(paired: false)
    try await f.connection.pair(Self.qr(Self.webRTCInvitation), deviceName: "Fixture", now: Self.now)
    f.requests.removeAll()
    try await f.connection.refresh()
    XCTAssertEqual(f.requests.map { $0.url?.path }, ["/v1/computer/status"])
    XCTAssertTrue(f.openedPeers.isEmpty)
    f.requests.removeAll()

    f.cellular = true
    try await f.connection.refresh()

    XCTAssertTrue(f.requests.isEmpty, "A successful cellular connection should skip the LAN probes")
    XCTAssertEqual(f.forcedRelay, [false])
    let peer = try XCTUnwrap(f.openedPeers.first)
    XCTAssertEqual(peer.requests.map { $0.url?.path }, ["/v1/computer/status"])
    XCTAssertTrue(f.connection.ready)
  }

  @MainActor private func cellularFixture() async throws -> Fixture {
    let f = Fixture(paired: false)
    try await f.connection.pair(Self.qr(Self.webRTCInvitation), deviceName: "Fixture", now: Self.now)
    f.cellular = true
    f.offlineHosts = [URL(string: Self.route.url)!.host!]
    try await f.connection.refresh()
    f.requests.removeAll()
    return f
  }
  @MainActor func testDetachedPeerPageIsNotSuspendedWhenIdle() throws {
    guard #available(macOS 14.0, iOS 17.0, *) else { throw XCTSkip("The scheduling policy needs a newer system") }
    XCTAssertEqual(ComputerWebRTCEngine.webConfiguration().preferences.inactiveSchedulingPolicy, .none)
  }
  @MainActor func testCellularCheckReplacesADeadPeerAndAllowsForRelayLatency() async throws {
    ComputerWebRTCBinding.configuredURLOverride = Self.signalURL
    defer { ComputerWebRTCBinding.configuredURLOverride = nil }
    let f = try await cellularFixture()
    let dead = try XCTUnwrap(f.openedPeers.first)
    XCTAssertEqual(dead.requests.map(\.timeoutInterval), [5], "The 1.5-second LAN deadline closes a slow relay connection")
    dead.statusOffline = true

    try await f.connection.refresh()

    XCTAssertTrue(dead.closed); XCTAssertEqual(f.openedPeers.count, 2)
    XCTAssertTrue(f.requests.isEmpty); XCTAssertTrue(f.connection.ready)
    XCTAssertEqual(f.connection.status, "ready")
  }
  @MainActor func testASilentPathDoesNotDelayTheNextOne() async throws {
    ComputerWebRTCBinding.configuredURLOverride = Self.signalURL
    defer { ComputerWebRTCBinding.configuredURLOverride = nil }
    let host = URL(string: Self.route.url)!.host!
    // The saved LAN address is stale, so the internet path answers first.
    let away = try await cellularFixture()
    away.cellular = false; away.offlineHosts = []; away.silentHosts = [host]
    let first = try XCTUnwrap(away.openedPeers.first)
    first.silent = true
    var start = Date()
    try await away.connection.refresh()
    XCTAssertLessThan(Date().timeIntervalSince(start), 2, "The check waited for a silent path")
    XCTAssertTrue(away.connection.ready)
    XCTAssertTrue(first.closed); XCTAssertEqual(away.openedPeers.count, 2)
    XCTAssertEqual(away.openedPeers.last?.closed, false)
    XCTAssertEqual(away.cancelledProbes, 1, "A losing probe must end with the check")
    XCTAssertEqual(away.connection.snapshot(accountConfigured: true)["remoteStatus"] as? String, "connected")
    // Back on the computer's network, LAN replaces the silent peer.
    away.silentHosts = []; away.requests.removeAll()
    let second = try XCTUnwrap(away.openedPeers.last)
    second.silent = true
    start = Date()
    try await away.connection.refresh()
    XCTAssertLessThan(Date().timeIntervalSince(start), 2)
    XCTAssertTrue(away.connection.ready); XCTAssertTrue(second.closed)
    XCTAssertEqual(away.openedPeers.count, 2, "LAN answered inside its head start")
    XCTAssertEqual((away.requests + away.openedPeers.flatMap(\.requests)).compactMap(\.httpMethod).filter { $0 != "GET" }, [])
  }
  @MainActor func testDictationReopensALostConnectionBeforeItsOnlyUpload() async throws {
    ComputerWebRTCBinding.configuredURLOverride = Self.signalURL
    defer { ComputerWebRTCBinding.configuredURLOverride = nil }
    let defaults = temporaryDefaults(), root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: root) }
    let audio = root.appendingPathComponent("generated.wav")
    try ComputerWAV.wrapPCM16(Data(repeating: 0, count: 32_000)).write(to: audio)
    let library = try LocalLibrary(root: root.appendingPathComponent("library"))
    // The channel closes with an event, or stays open without a working peer.
    for silent in [false, true] {
      let f = try await cellularFixture()
      let account = CloudAccount(defaults: defaults, transport: { _ in throw ComputerFailure.offline }, readCredential: { nil }, saveCredential: { _ in })
      let destination = ProcessingDestination(defaults: defaults, computer: f.connection, account: account)
      let lost = try XCTUnwrap(f.openedPeers.first)
      if silent { lost.statusOffline = true } else { lost.close() }
      XCTAssertTrue(f.connection.isReady(for: "dictate"), "A lost idle peer must not block a recording")

      let result = try await destination.dictate(audio, operationID: UUID().uuidString, library: library)

      XCTAssertEqual(result.text, "Revised")
      XCTAssertEqual(f.openedPeers.count, 2)
      XCTAssertEqual(f.openedPeers.flatMap(\.requests).filter { $0.httpMethod == "POST" }.count, 1)
      XCTAssertEqual(f.openedPeers.last?.requests.last?.url?.path, "/v1/computer/dictations")
    }
  }
  @MainActor func testBackgroundCheckKeepsReadinessAndOfflineRecoveryBacksOff() async throws {
    let defaults = temporaryDefaults(), f = Fixture()
    let account = CloudAccount(defaults: defaults, transport: { _ in throw ComputerFailure.offline }, readCredential: { nil }, saveCredential: { _ in })
    let destination = ProcessingDestination(defaults: defaults, computer: f.connection, account: account)
    try await f.connection.refresh()
    f.pauseStatus = true
    let held = expectation(description: "status held"); f.onStatus = { held.fulfill() }
    let check = Task { await destination.checkConnection() }
    await fulfillment(of: [held], timeout: 2)
    XCTAssertTrue(f.connection.busy); XCTAssertFalse(destination.dictationStartBlocked)
    XCTAssertTrue(f.connection.isReady(for: "dictate")); XCTAssertEqual(f.connection.status, "ready")
    f.pauseStatus = false; f.failure = ComputerFailure.offline; f.failureAfterStatusPause = ComputerFailure.offline
    f.resume(); await check.value
    XCTAssertFalse(f.connection.ready); XCTAssertEqual(f.connection.status, "offline")
    f.requests.removeAll()
    for (now, total) in [(100.0, 1), (104, 1), (105, 2), (114, 2), (115, 3)] {
      await destination.recoverConnection(now: now)
      XCTAssertEqual(f.requests.count, total, "at \(now)")
    }
    f.failure = nil; f.failureAfterStatusPause = nil
    await destination.recoverConnection(now: 200)
    XCTAssertTrue(f.connection.ready)
    await destination.recoverConnection(now: 400)
    XCTAssertEqual(f.requests.count, 4, "A ready computer needs no recovery")
  }
  @MainActor func testATapDuringAnAutomaticCheckUsesItsResult() async throws {
    let defaults = temporaryDefaults()
    let account = CloudAccount(defaults: defaults, transport: { _ in throw ComputerFailure.offline }, readCredential: { nil }, saveCredential: { _ in })
    for offline in [false, true] {
      let f = Fixture()
      let destination = ProcessingDestination(defaults: defaults, computer: f.connection, account: account)
      f.pauseStatus = true
      let held = expectation(description: "status held"); f.onStatus = { held.fulfill() }
      let automatic = Task { await destination.checkConnection() }
      await fulfillment(of: [held], timeout: 2)
      XCTAssertFalse(destination.connectionCommandBlocked)
      let tap = Task { try await destination.refreshConnection() }
      await Task.yield()
      f.pauseStatus = false
      if offline { f.failure = ComputerFailure.offline; f.failureAfterStatusPause = ComputerFailure.offline }
      f.resume(); await automatic.value
      do { try await tap.value; XCTAssertFalse(offline) }
      catch { XCTAssertTrue(offline); XCTAssertEqual(error as? ComputerFailure, .offline) }
      XCTAssertEqual(f.requests.count, 1, "The tap must not start a second check")
      XCTAssertEqual(f.connection.status, offline ? "offline" : "ready")
    }
  }
  @MainActor func testCellularRefreshFallsBackToLANWhenThePeerFails() async throws {
    ComputerWebRTCBinding.configuredURLOverride = Self.signalURL
    defer { ComputerWebRTCBinding.configuredURLOverride = nil }
    let f = Fixture(paired: false)
    try await f.connection.pair(Self.qr(Self.webRTCInvitation), deviceName: "Fixture", now: Self.now)
    f.requests.removeAll()
    f.cellular = true
    f.peerFailure = ComputerFailure.offline

    try await f.connection.refresh()

    XCTAssertEqual(f.peerBindings.count, 1)
    XCTAssertEqual(f.requests.map { $0.url?.path }, ["/v1/computer/status"])
    XCTAssertTrue(f.connection.ready)
  }
  @MainActor func testPairingAwayFromTheNetworkNeedsAnAccountAndAnInternetQR() async throws {
    ComputerWebRTCBinding.configuredURLOverride = Self.signalURL
    defer { ComputerWebRTCBinding.configuredURLOverride = nil }
    let signedOut = Fixture(paired: false)
    signedOut.offlineHosts = [URL(string: Self.route.url)!.host!]
    signedOut.accountSignedIn = false
    do { try await signedOut.connection.pair(Self.qr(Self.webRTCInvitation), deviceName: "Fixture", now: Self.now); XCTFail("Paired without an account") }
    catch { XCTAssertEqual(error as? ComputerFailure, .accountRequired) }
    XCTAssertTrue(signedOut.openedPeers.isEmpty); XCTAssertNil(signedOut.saved)
    // A computer without internet access offers only its local routes.
    let local = Fixture(paired: false)
    local.offlineHosts = [URL(string: Self.route.url)!.host!]
    do { try await local.connection.pair(Self.qr(Self.invitation), deviceName: "Fixture", now: Self.now); XCTFail("Paired while offline") }
    catch { XCTAssertEqual(error as? ComputerFailure, .offline) }
    // A peer that cannot connect is offline and sends no pairing token.
    let failed = Fixture(paired: false)
    failed.offlineHosts = [URL(string: Self.route.url)!.host!]
    failed.peerFailure = ComputerFailure.authentication
    do { try await failed.connection.pair(Self.qr(Self.webRTCInvitation), deviceName: "Fixture", now: Self.now); XCTFail("Paired through a failed peer") }
    catch { XCTAssertEqual(error as? ComputerFailure, .offline) }
    XCTAssertNil(failed.saved)
    // On the computer's network, the QR's internet binding is not used for pairing.
    let nearby = Fixture(paired: false)
    try await nearby.connection.pair(Self.qr(Self.webRTCInvitation), deviceName: "Fixture", now: Self.now)
    XCTAssertTrue(nearby.openedPeers.isEmpty)
    XCTAssertEqual(nearby.requests.map { $0.url!.path }, ["/v1/computer/status", "/v1/computer/pair"])
  }
  @MainActor func testStatusAdoptsARenamedComputerWithoutChangingIdentity() async throws {
    let f = Fixture()
    f.statusName = "  João's MacBook Pro "
    try await f.connection.refresh()
    XCTAssertEqual(f.saved?.computerName, "João's MacBook Pro")
    XCTAssertEqual(f.saved?.computerID, Self.computer)
    XCTAssertEqual(f.saved?.sessionToken, Self.token)
    XCTAssertEqual(f.connection.snapshot()["computerName"] as? String, "João's MacBook Pro")
    // An invalid label fails the check and keeps the saved name.
    f.statusName = "Bad\nName"
    do { try await f.connection.refresh(); XCTFail("Invalid name accepted") } catch {}
    XCTAssertEqual(f.saved?.computerName, "João's MacBook Pro")
  }
  @MainActor func testStatusExpiryInvalidatesWithoutHostedFallbackAndWrongIdentityIsRejected() async throws {
    let f = Fixture()
    f.connection.setInvalidationHandler { f.invalidations += 1 }
    try await f.connection.refresh(); XCTAssertTrue(f.connection.ready)
    f.status = 401
    do { try await f.connection.refresh(); XCTFail("Expired session accepted") } catch {}
    XCTAssertNil(f.saved); XCTAssertFalse(f.connection.configured); XCTAssertFalse(f.connection.ready)
    XCTAssertEqual(f.connection.status, "revoked"); XCTAssertEqual(f.invalidations, 1)
    XCTAssertTrue(f.requests.allSatisfy { $0.url?.path == "/v1/computer/status" })
    let other = Fixture(); other.replyComputer = UUID()
    do { try await other.connection.refresh(); XCTFail("Wrong identity accepted") } catch {}
    XCTAssertFalse(other.connection.ready)
  }
  @MainActor func testStatusDiscoveryBoundsThreeLANProbesAndSelectsOnlyTrustedDNS() async throws {
    let routes = [Self.route,
      ComputerRoute(url: "https://10.0.0.255:47653", certificateSHA256: Self.route.certificateSHA256),
      ComputerRoute(url: "https://172.16.1.0:47653", certificateSHA256: Self.route.certificateSHA256), Self.dnsRoute]
    let f = Fixture(routes: routes)
    f.offlineHosts = Set(routes.dropLast().map { URL(string: $0.url)!.host! })
    f.dictationReady = false; f.actionReadiness = ["dictate": false, "rewrite": true, "translate": false]
    try await f.connection.refresh()
    // The LAN probes run together. DNS is the last path.
    XCTAssertEqual(Set(f.requests.map { $0.url!.absoluteString }), Set(routes.map { $0.url + "/v1/computer/status" }))
    XCTAssertEqual(f.requests.last?.url?.absoluteString, Self.dnsRoute.url + "/v1/computer/status")
    XCTAssertEqual(f.requests.map(\.timeoutInterval), [1.5, 1.5, 1.5, 5])
    XCTAssertTrue(f.requests.allSatisfy { $0.httpMethod == "GET" && $0.httpBody == nil })
    XCTAssertEqual(f.connection.scope, Self.credential.scope); XCTAssertFalse(f.connection.ready)
    XCTAssertTrue(f.connection.isReady(for: "rewrite")); XCTAssertFalse(f.connection.isReady(for: "translate"))
    f.onProcessing = { f.resume() }
    _ = try await f.connection.process(UUID().uuidString, action: "rewrite", text: "Original")
    XCTAssertEqual(f.requests.last?.url?.absoluteString, Self.dnsRoute.url + "/v1/computer/text")
    XCTAssertEqual(f.idsCreated, 1)
  }

  @MainActor func testRevocationOrWrongComputerOnAlternateRouteStopsDiscovery() async throws {
    for revoked in [true, false] {
      let routes = [Self.route, Self.dnsRoute, ComputerRoute(url: "https://managed.example.com", certificateSHA256: nil)]
      let f = Fixture(routes: routes); f.offlineHosts = [URL(string: Self.route.url)!.host!]
      f.connection.setInvalidationHandler { f.invalidations += 1 }
      if revoked { f.status = 403 } else { f.replyComputer = UUID() }
      do { try await f.connection.refresh(); XCTFail("Untrusted status accepted") }
      catch { XCTAssertEqual(error as? ComputerFailure, revoked ? .authentication : .invalidResponse) }
      XCTAssertEqual(f.requests.filter { $0.httpMethod == "GET" }.count, 2)
      XCTAssertFalse(f.connection.ready); XCTAssertEqual(f.idsCreated, 0)
      XCTAssertEqual(f.invalidations, revoked ? 1 : 0)
      XCTAssertEqual(f.connection.configured, !revoked)
      if revoked { XCTAssertNil(f.saved); XCTAssertEqual(f.connection.status, "revoked") }
    }
  }

  @MainActor func testCancelledOrInvalidatedFailedLANProbeCannotContactAnotherRoute() async throws {
    for change in ["cancel", "suspend", "disconnect"] {
      let f = Fixture(routes: [Self.route, Self.dnsRoute])
      f.pauseStatus = true; f.failureAfterStatusPause = ComputerFailure.offline
      let waiting = expectation(description: "LAN status suspended")
      f.onStatus = { waiting.fulfill() }
      let task = Task { try await f.connection.refresh() }
      await fulfillment(of: [waiting], timeout: 2)
      switch change {
      case "cancel": task.cancel()
      case "suspend": f.connection.suspend()
      default: f.connection.disconnect()
      }
      f.resume()
      do { try await task.value; XCTFail("Old discovery continued") }
      catch is CancellationError {} catch { XCTFail("Unexpected error: \(error)") }
      XCTAssertEqual(f.requests.filter { $0.httpMethod == "GET" }.map { $0.url!.host! }, [URL(string: Self.route.url)!.host!])
      XCTAssertFalse(f.connection.ready); XCTAssertEqual(f.connection.actionReadiness, .unavailable)
      XCTAssertFalse(f.connection.busy); XCTAssertEqual(f.idsCreated, 0)
    }
  }

  @MainActor func testInvalidatedRedirectResponseCannotPublishAnOldFailureOrProbeDNS() async throws {
    let f = Fixture(routes: [Self.route, Self.dnsRoute]); f.pauseStatus = true; f.status = 307
    let waiting = expectation(description: "status redirect suspended")
    f.onStatus = { waiting.fulfill() }
    let task = Task { try await f.connection.refresh() }
    await fulfillment(of: [waiting], timeout: 2)
    f.connection.suspend(); f.resume()
    do { try await task.value; XCTFail("Old response escaped") }
    catch is CancellationError {} catch { XCTFail("Unexpected error: \(error)") }
    XCTAssertEqual(f.requests.count, 1); XCTAssertFalse(f.connection.ready)
    XCTAssertEqual(f.connection.actionReadiness, .unavailable)
  }

  @MainActor func testRemoteProcessingUncertaintyCannotRetryOrMintAnotherOperationAfterRouteRefresh() async throws {
    let f = Fixture(routes: [Self.route, Self.dnsRoute])
    f.offlineHosts = [URL(string: Self.route.url)!.host!]
    try await f.connection.refresh()
    let id = UUID().uuidString
    f.failure = ComputerFailure.offline
    do { _ = try await f.connection.process(id, action: "rewrite", text: "Original"); XCTFail("Uncertain processing succeeded") }
    catch { XCTAssertEqual(error as? ComputerFailure, .offline) }
    f.failure = nil; f.offlineHosts = []
    try await f.connection.refresh()
    do { _ = try await f.connection.process(id, action: "rewrite", text: "Original"); XCTFail("Route refresh retried processing") }
    catch is CancellationError {} catch { XCTFail("Unexpected error: \(error)") }
    XCTAssertEqual(f.idsCreated, 1)
    XCTAssertEqual(f.requests.filter { $0.httpMethod == "POST" }.map { $0.url!.absoluteString }, [Self.dnsRoute.url + "/v1/computer/text"])
    XCTAssertEqual(f.connection.scope, Self.credential.scope)
  }

  @MainActor func testCancelAfterRouteRefreshKeepsOriginalRemoteOperationAndRoute() async throws {
    let f = Fixture(routes: [Self.route, Self.dnsRoute])
    f.offlineHosts = [URL(string: Self.route.url)!.host!]
    try await f.connection.refresh()
    let started = expectation(description: "remote processing started")
    f.onProcessing = { started.fulfill() }
    let id = UUID().uuidString
    let task = Task { try await f.connection.process(id, action: "rewrite", text: "Original") }
    await fulfillment(of: [started], timeout: 2)
    let wireID = try XCTUnwrap(f.postedIDs().first)
    f.offlineHosts = []; try await f.connection.refresh()
    f.connection.cancelOperation(id); f.resume()
    do { _ = try await task.value; XCTFail("Cancelled result escaped") }
    catch is CancellationError {} catch { XCTFail("Unexpected error: \(error)") }
    await Task.yield()
    XCTAssertEqual(f.requests.filter { $0.httpMethod == "DELETE" }.map { $0.url!.absoluteString },
      [Self.dnsRoute.url + "/v1/computer/operations/" + wireID])
    XCTAssertEqual(f.idsCreated, 1); XCTAssertEqual(try f.postedIDs(), [wireID])
  }
  @MainActor func testIndependentTextCapabilitiesAdmitOnlyRequestedActionWithDictationUnavailable() async throws {
    for action in ["rewrite", "translate"] {
      let f = Fixture(); f.dictationReady = false
      f.actionReadiness = ["dictate": false, "rewrite": action == "rewrite", "translate": action == "translate"]
      try await f.connection.refresh()
      XCTAssertFalse(f.connection.ready); XCTAssertTrue(f.connection.isReady(for: action))
      XCTAssertEqual(f.connection.status, "ready")
      XCTAssertFalse(f.connection.isReady(for: "unknown"))
      f.onProcessing = { f.resume() }
      let result = try await f.connection.process(UUID().uuidString, action: action, text: "Original")
      XCTAssertEqual(result.text, "Revised")
      for rejected in ["dictate", action == "rewrite" ? "translate" : "rewrite", "unknown"] {
        do {
          _ = try await f.connection.process(UUID().uuidString, action: rejected, text: "Original")
          XCTFail("Unready action uploaded")
        } catch { XCTAssertEqual(error as? ComputerFailure, .notReady) }
      }
      XCTAssertEqual(f.idsCreated, 1); XCTAssertEqual(try f.postedIDs().count, 1)
      f.connection.suspend()
      XCTAssertFalse(f.connection.isReady(for: action))
    }
  }
  @MainActor func testLegacyStatusKeepsDictationAndDoesNotInferTextCapabilities() async throws {
    let f = Fixture(); f.actionReadiness = nil
    try await f.connection.refresh()
    XCTAssertTrue(f.connection.ready); XCTAssertTrue(f.connection.isReady(for: "dictate"))
    for action in ["rewrite", "translate", "unknown"] {
      XCTAssertFalse(f.connection.isReady(for: action))
      do { _ = try await f.connection.process(UUID().uuidString, action: action, text: "Original"); XCTFail("Unadvertised text uploaded") }
      catch { XCTAssertEqual(error as? ComputerFailure, .notReady) }
    }
    XCTAssertEqual(f.idsCreated, 0)
    f.onProcessing = { f.resume() }
    _ = try await f.connection.process(UUID().uuidString, wav: ComputerWAV.wrapPCM16(Data(repeating: 0, count: 320)))
    XCTAssertEqual(f.requests.filter { $0.httpMethod == "POST" }.map { $0.url!.path }, ["/v1/computer/dictations"])
    f.dictationReady = false; try await f.connection.refresh()
    XCTAssertFalse(f.connection.isReady(for: "dictate"))
    XCTAssertEqual(f.connection.status, "not_ready")
  }
  @MainActor func testInvalidOrPartialCapabilitiesClearPriorReadiness() async throws {
    let cases: [[String: Any]] = [
      ["dictate": true, "rewrite": true],
      ["dictate": true, "rewrite": "true", "translate": true],
      ["dictate": false, "rewrite": true, "translate": true],
    ]
    for actions in cases {
      let f = Fixture(); try await f.connection.refresh()
      f.actionReadiness = actions
      do { try await f.connection.refresh(); XCTFail("Invalid capabilities accepted") }
      catch { XCTAssertEqual(error as? ComputerFailure, .invalidResponse) }
      XCTAssertFalse(f.connection.ready); XCTAssertEqual(f.connection.actionReadiness, .unavailable)
    }
  }
  @MainActor func testComputerDictationDetectsSpokenLanguageAndTextTranslationKeepsTarget() async throws {
    let defaults = temporaryDefaults()
    let f = Fixture()
    let account = CloudAccount(defaults: defaults, transport: { _ in XCTFail("Hosted fallback"); throw ComputerFailure.offline }, readCredential: { nil }, saveCredential: { _ in })
    let destination = ProcessingDestination(defaults: defaults, computer: f.connection, account: account)
    try destination.select("computer")
    try await f.connection.refresh()
    let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: root) }
    let audio = root.appendingPathComponent("generated.wav")
    try ComputerWAV.wrapPCM16(Data(repeating: 0, count: 32_000)).write(to: audio)
    let library = try LocalLibrary(root: root.appendingPathComponent("library"))
    f.onProcessing = { f.resume() }
    let result = try await destination.dictate(audio, operationID: UUID().uuidString, library: library)
    XCTAssertTrue(result.successful)
    let dictation = try XCTUnwrap(f.requests.last { $0.httpMethod == "POST" })
    let body = try XCTUnwrap(JSONSerialization.jsonObject(with: try XCTUnwrap(dictation.httpBody)) as? [String: Any])
    XCTAssertEqual(dictation.url?.path, "/v1/computer/dictations")
    XCTAssertEqual(body["language"] as? String, "auto")
    XCTAssertNotNil(body["audio_wav"])
    XCTAssertNil(body["action"])
    _ = try await destination.processText(UUID().uuidString, prepared: PreparedTextOperation(owner: destination.captureHistory(), action: "translate", language: "en", savedAction: nil, preferences: OutputPreferences()), text: "Oi")
    let translation = try XCTUnwrap(f.requests.last { $0.httpMethod == "POST" })
    let translatedBody = try XCTUnwrap(JSONSerialization.jsonObject(with: try XCTUnwrap(translation.httpBody)) as? [String: Any])
    XCTAssertEqual(translation.url?.path, "/v1/computer/text")
    XCTAssertEqual(translatedBody["language"] as? String, "en")
    XCTAssertEqual(translatedBody["action"] as? String, "translate")
    XCTAssertEqual(f.requests.filter { $0.httpMethod == "POST" }.count, 2)
  }

  @MainActor func testTextStartRefreshesRequestedActionAndRejectsLostReadinessOrStaleOwner() async throws {
    let defaults = temporaryDefaults()
    let f = Fixture()
    let account = CloudAccount(defaults: defaults, transport: { _ in XCTFail("Hosted fallback"); throw ComputerFailure.offline }, readCredential: { nil }, saveCredential: { _ in })
    let destination = ProcessingDestination(defaults: defaults, computer: f.connection, account: account)
    try destination.select("computer")
    f.dictationReady = false; f.actionReadiness = ["dictate": false, "rewrite": true, "translate": false]
    var started = 0
    _ = try await destination.prepareText("rewrite", language: "auto", context: destination.historyContext, preferences: OutputPreferences()); started += 1
    XCTAssertEqual(started, 1); XCTAssertFalse(f.connection.ready)
    f.actionReadiness = ["dictate": false, "rewrite": false, "translate": true]
    do { _ = try await destination.prepareText("rewrite", language: "auto", context: destination.historyContext, preferences: OutputPreferences()); started += 1; XCTFail("Stale readiness accepted") }
    catch { XCTAssertEqual(error as? ComputerFailure, .notReady) }
    let context = destination.historyContext
    try destination.select("computer")
    let count = f.requests.count
    do { _ = try await destination.prepareText("translate", language: "auto", context: context, preferences: OutputPreferences()); started += 1; XCTFail("Stale context accepted") } catch {}
    XCTAssertEqual(f.requests.count, count)
    f.pauseStatus = true
    let waiting = expectation(description: "refresh suspended")
    f.onStatus = { waiting.fulfill() }
    let currentContext = destination.historyContext
    let task = Task { _ = try await destination.prepareText("translate", language: "auto", context: currentContext, preferences: OutputPreferences()); started += 1 }
    await fulfillment(of: [waiting], timeout: 2)
    f.connection.suspend(); f.resume()
    do { try await task.value; XCTFail("Stale refresh started text") } catch is CancellationError {} catch { XCTFail("Unexpected error: \(error)") }
    XCTAssertEqual(started, 1)
    XCTAssertTrue(f.requests.allSatisfy { $0.httpMethod == "GET" })
  }
  @MainActor func testCancelledTextRefreshNeverStartsProcessing() async throws {
    let defaults = temporaryDefaults()
    let f = Fixture()
    let account = CloudAccount(defaults: defaults, transport: { _ in XCTFail("Hosted fallback"); throw ComputerFailure.offline }, readCredential: { nil }, saveCredential: { _ in })
    let destination = ProcessingDestination(defaults: defaults, computer: f.connection, account: account)
    try destination.select("computer")
    f.pauseStatus = true
    let waiting = expectation(description: "refresh suspended")
    f.onStatus = { waiting.fulfill() }
    var started = false
    let context = destination.historyContext
    let task = Task { _ = try await destination.prepareText("rewrite", language: "auto", context: context, preferences: OutputPreferences()); started = true }
    await fulfillment(of: [waiting], timeout: 2)
    task.cancel(); f.resume()
    do { try await task.value; XCTFail("Cancelled refresh started text") } catch is CancellationError {} catch { XCTFail("Unexpected error: \(error)") }
    XCTAssertFalse(started); XCTAssertEqual(f.idsCreated, 0)
    XCTAssertTrue(f.requests.allSatisfy { $0.httpMethod == "GET" })
  }
  @MainActor func testTextPreparationWaitsOnlyForOwnedAutomaticStatus() async throws {
    for change in ["none", "cancel", "suspend", "account", "manual"] {
      let defaults = temporaryDefaults()
      let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
      defer { try? FileManager.default.removeItem(at: root) }
      let library = try LocalLibrary(root: root), f = Fixture()
      var token: String?
      let account = CloudAccount(defaults: defaults, transport: { _ in
        XCTFail("Hosted fallback"); throw ComputerFailure.offline
      }, readCredential: { token }, saveCredential: { token = $0 })
      let destination = ProcessingDestination(defaults: defaults, computer: f.connection, account: account)
      let context = destination.historyContext
      f.pauseStatus = true
      let status = expectation(description: "status held")
      f.onStatus = { status.fulfill() }
      let automatic = Task { @MainActor in
        if change == "manual" { try await f.connection.refresh() }
        else { _ = try await destination.automaticRefresh(library) }
      }
      await fulfillment(of: [status], timeout: 2)
      XCTAssertEqual(destination.textStartBlocked, change == "manual")
      let entered = expectation(description: "text preparation entered")
      var finished = false
      let operationID = UUID().uuidString
      let text = Task { @MainActor in
        entered.fulfill()
        defer { finished = true }
        let prepared = try await destination.prepareText("rewrite", language: "auto", context: context,
          preferences: OutputPreferences())
        return try await destination.processText(operationID, prepared: prepared, text: "Original")
      }
      await fulfillment(of: [entered], timeout: 2)
      if change == "manual" {
        do { _ = try await text.value; XCTFail("Manual refresh admitted text") }
        catch { XCTAssertEqual(error as? ComputerFailure, .busy) }
      } else {
        XCTAssertFalse(finished, "Text must wait for the owned status response")
      }
      switch change {
      case "cancel": text.cancel()
      case "suspend": f.connection.suspend()
      case "account": token = "another-session"
      default: break
      }
      if ["cancel", "suspend", "account"].contains(change) {
        do { _ = try await text.value; XCTFail("Stale or cancelled preparation continued") }
        catch is CancellationError {} catch { XCTFail("Unexpected error: \(error)") }
        XCTAssertTrue(finished, "Text owner must finish before the timer is released")
      }
      XCTAssertTrue(f.connection.busy, "Text must leave the timer's request and cleanup active")
      XCTAssertEqual(f.requests.count, 1); XCTAssertEqual(f.idsCreated, 0)
      XCTAssertTrue(f.requests.allSatisfy { $0.httpMethod == "GET" })
      f.pauseStatus = false; f.onProcessing = { f.resume() }; f.resume()
      if change == "suspend" { _ = try? await automatic.value }
      else { try await automatic.value }
      if change == "none" {
        let result = try await text.value
        XCTAssertTrue(result.successful)
        XCTAssertEqual(f.requests.map { $0.url!.path },
          ["/v1/computer/status", "/v1/computer/status", "/v1/computer/text"])
        XCTAssertEqual(try f.postedIDs().count, 1); XCTAssertEqual(f.idsCreated, 1)
        XCTAssertEqual(destination.historyContext, context)
      } else {
        XCTAssertEqual(f.requests.count, 1)
        XCTAssertTrue(f.requests.allSatisfy { $0.httpMethod == "GET" })
      }
      XCTAssertFalse(f.connection.busy)
    }
  }
  @MainActor func testPairDeviceLimitPreservesExistingTrustWithoutRetryOrRevocation() async throws {
    let f = Fixture(); try await f.connection.refresh()
    f.connection.setInvalidationHandler { f.invalidations += 1 }
    let generation = f.connection.generation
    var invitation = Self.invitation
    invitation["routes"] = [
      ["url": Self.route.url, "certificate_sha256": Self.route.certificateSHA256!],
      ["url": "https://computer.example.com", "certificate_sha256": NSNull()]] as [[String: Any]]
    f.status = 429; f.pairingData = Data(#"{"error":"device_limit"}"#.utf8)
    do { try await f.connection.pair(Self.qr(invitation), deviceName: "Fixture iPhone", now: Self.now); XCTFail("Capacity error accepted") }
    catch {
      XCTAssertEqual(error as? ComputerFailure, .deviceLimit)
      XCTAssertEqual(error.localizedDescription, L("O computador atingiu o limite de celulares. No computador, revogue o acesso de um celular pareado antes de gerar um novo QR."))
    }
    await Task.yield()
    XCTAssertEqual(f.saved, Self.credential); XCTAssertEqual(f.connection.credential, Self.credential)
    XCTAssertEqual(f.connection.generation, generation); XCTAssertEqual(f.invalidations, 0)
    XCTAssertTrue(f.connection.configured); XCTAssertTrue(f.connection.ready); XCTAssertFalse(f.connection.busy)
    XCTAssertEqual(f.requests.map { $0.httpMethod }, ["GET", "GET", "POST"])
    XCTAssertEqual(f.requests.map { $0.url?.path }, ["/v1/computer/status", "/v1/computer/status", "/v1/computer/pair"])
    let request = try XCTUnwrap(f.requests.last)
    let body = try XCTUnwrap(JSONSerialization.jsonObject(with: XCTUnwrap(request.httpBody)) as? [String: String])
    XCTAssertEqual(body, ["pairing_token": Self.invitation["pairing_token"] as! String, "device_name": "Fixture iPhone"])
  }
  @MainActor func testPairRequiresExactDeviceLimitStatusAndValidErrorBody() async throws {
    let replies = [
      (409, #"{"error":"device_limit"}"#),
      (429, #"{"error":"busy"}"#),
      (429, #"{"message":"device_limit"}"#),
      (429, #"{"error":429}"#),
      (429, #"{"error":["device_limit"]}"#),
      (429, #"[{"error":"device_limit"}]"#),
      (429, #"{"error":"device_limit""#)]
    for (status, body) in replies {
      let f = Fixture(); try await f.connection.refresh()
      let generation = f.connection.generation
      f.status = status; f.pairingData = Data(body.utf8)
      do { try await f.connection.pair(Self.qr(Self.invitation), deviceName: "Fixture iPhone", now: Self.now); XCTFail("Invalid capacity reply accepted") }
      catch { XCTAssertEqual(error as? ComputerFailure, .invalidResponse, body) }
      await Task.yield()
      XCTAssertEqual(f.saved, Self.credential); XCTAssertEqual(f.connection.credential, Self.credential)
      XCTAssertEqual(f.connection.generation, generation); XCTAssertTrue(f.connection.ready)
      XCTAssertFalse(f.connection.busy)
      XCTAssertEqual(f.requests.map { $0.httpMethod }, ["GET", "GET", "POST"])
    }
  }
  @MainActor func testSwitchRejectsLateResultAndCancelsOriginalOperation() async throws {
    let f = Fixture(); try await f.connection.refresh()
    let started = expectation(description: "processing started")
    f.onProcessing = { started.fulfill() }
    let id = UUID().uuidString
    let task = Task { try await f.connection.process(id, action: "rewrite", text: "Original") }
    await fulfillment(of: [started], timeout: 2)
    f.connection.suspend(); f.resume()
    do { _ = try await task.value; XCTFail("Late result escaped") } catch is CancellationError {} catch { XCTFail("Unexpected error") }
    await Task.yield()
    XCTAssertEqual(f.requests.filter { $0.httpMethod == "POST" }.count, 1)
    let wireID = try XCTUnwrap(f.postedIDs().first)
    XCTAssertNotEqual(wireID, id)
    XCTAssertTrue(f.requests.contains { $0.httpMethod == "DELETE" && $0.url?.path == "/v1/computer/operations/" + wireID })
  }
  @MainActor func testCancellationSendsBoundedDeleteAndDoesNotRepeatExpensiveRequest() async throws {
    let f = Fixture(); try await f.connection.refresh()
    let started = expectation(description: "processing started")
    f.onProcessing = { started.fulfill() }
    let task = Task { try await f.connection.process(UUID().uuidString, action: "translate", text: "Original", language: "es") }
    await fulfillment(of: [started], timeout: 2)
    task.cancel(); f.resume()
    do { _ = try await task.value; XCTFail("Cancelled result escaped") } catch is CancellationError {} catch { XCTFail("Unexpected error") }
    await Task.yield()
    XCTAssertEqual(f.requests.filter { $0.httpMethod == "POST" }.count, 1)
    XCTAssertTrue(f.requests.contains { $0.httpMethod == "DELETE" && $0.timeoutInterval == 2 })
  }
  func testWireUUIDUsesRFC9562TimestampVersionVariantAndRemainingRandomBits() throws {
    let random = UUID(uuidString: "FFFFFFFF-FFFF-4CC3-D8C4-DC0C0C07398F")!
    let id = try ComputerOperationID.make(now: Date(timeIntervalSince1970: 1_645_557_742), random: random)
    XCTAssertEqual(id.uuidString, "017F22E2-79B0-7CC3-98C4-DC0C0C07398F")
    let zero = UUID(uuidString: "00000000-0000-0000-0000-000000000000")!
    XCTAssertEqual(try ComputerOperationID.make(now: Date(timeIntervalSince1970: 0), random: zero).uuidString,
      "00000000-0000-7000-8000-000000000000")
    XCTAssertThrowsError(try ComputerOperationID.make(now: Date(timeIntervalSince1970: -1), random: random))
    XCTAssertThrowsError(try ComputerOperationID.make(now: Date(timeIntervalSince1970: .infinity), random: random))
    XCTAssertThrowsError(try ComputerOperationID.make(now: Date(timeIntervalSince1970: 281_474_976_711), random: random))
  }
  @MainActor func testWireReplyKeepsLocalOwnerAndPollingCannotGenerateAnotherRemoteAction() async throws {
    let f = Fixture(); try await f.connection.refresh()
    f.onProcessing = { f.resume() }
    let localID = UUID().uuidString
    let result = try await f.connection.process(localID, action: "rewrite", text: "Original")
    XCTAssertEqual(result.operationID, UUID(uuidString: localID))
    let wireID = try XCTUnwrap(f.postedIDs().first)
    XCTAssertNotEqual(wireID, localID)
    XCTAssertEqual(wireID.split(separator: "-")[2].first, "7")
    try await f.connection.refresh()
    do { _ = try await f.connection.process(localID, action: "rewrite", text: "Original"); XCTFail("A poll restarted work") } catch {}
    do { _ = try await f.connection.process(localID.lowercased(), action: "rewrite", text: "Original"); XCTFail("UUID casing restarted work") } catch {}
    XCTAssertEqual(f.idsCreated, 1); XCTAssertEqual(try f.postedIDs(), [wireID])
    let otherLocalID = UUID().uuidString
    let other = try await f.connection.process(otherLocalID, action: "rewrite", text: "Original")
    XCTAssertEqual(other.operationID, UUID(uuidString: otherLocalID))
    XCTAssertEqual(f.idsCreated, 2); XCTAssertEqual(Set(try f.postedIDs()).count, 2)
  }
  @MainActor func testCancellationBeforeUploadCannotBeRegeneratedByStaleCommand() async throws {
    let f = Fixture(); try await f.connection.refresh()
    let id = UUID().uuidString
    f.connection.cancelOperation(id.lowercased())
    for _ in 0..<2 {
      do { _ = try await f.connection.process(id, action: "rewrite", text: "Original"); XCTFail("Cancelled action uploaded") }
      catch is CancellationError {} catch { XCTFail("Unexpected error: \(error)") }
      try await f.connection.refresh()
    }
    XCTAssertEqual(f.idsCreated, 0); XCTAssertTrue(try f.postedIDs().isEmpty)
    XCTAssertFalse(f.requests.contains { $0.httpMethod == "DELETE" })
  }
  @MainActor func testCancelKeepsOriginalWireAndRejectsReplyEvenWithoutTaskCancellation() async throws {
    let f = Fixture(); try await f.connection.refresh()
    let started = expectation(description: "processing started")
    f.onProcessing = { started.fulfill() }
    let id = UUID().uuidString
    let task = Task { try await f.connection.process(id, action: "rewrite", text: "Original") }
    await fulfillment(of: [started], timeout: 2)
    let wireID = try XCTUnwrap(f.postedIDs().first)
    f.connection.cancelOperation(id); f.connection.cancelOperation(id)
    f.resume()
    do { _ = try await task.value; XCTFail("Cancelled reply escaped") } catch is CancellationError {} catch { XCTFail("Unexpected error") }
    await Task.yield()
    let deletes = f.requests.filter { $0.httpMethod == "DELETE" }
    XCTAssertEqual(deletes.map { $0.url!.path }, ["/v1/computer/operations/" + wireID])
    XCTAssertEqual(deletes.first?.timeoutInterval, 2)
    try await f.connection.refresh()
    do { _ = try await f.connection.process(id, action: "rewrite", text: "Original"); XCTFail("Stale action regenerated") } catch {}
    XCTAssertEqual(f.idsCreated, 1); XCTAssertEqual(try f.postedIDs(), [wireID])
  }
  @MainActor func testLocalUUIDInWireReplyIsRejectedAndUncertainSendIsNotRetried() async throws {
    let f = Fixture(); try await f.connection.refresh()
    let id = UUID().uuidString
    f.resultOperationID = id; f.onProcessing = { f.resume() }
    do { _ = try await f.connection.process(id, action: "rewrite", text: "Original"); XCTFail("Local ID accepted from remote") }
    catch { XCTAssertEqual(error as? ComputerFailure, .invalidResponse) }
    do { _ = try await f.connection.process(id, action: "rewrite", text: "Original"); XCTFail("Invalid response retried") } catch {}
    XCTAssertEqual(f.idsCreated, 1); XCTAssertEqual(try f.postedIDs().count, 1)
    let uncertain = Fixture(); try await uncertain.connection.refresh()
    uncertain.failure = ComputerFailure.offline
    do { _ = try await uncertain.connection.process(id, action: "rewrite", text: "Original"); XCTFail("Uncertain send succeeded") } catch {}
    uncertain.failure = nil; try await uncertain.connection.refresh()
    do { _ = try await uncertain.connection.process(id, action: "rewrite", text: "Original"); XCTFail("Uncertain action regenerated") } catch {}
    XCTAssertEqual(uncertain.idsCreated, 1); XCTAssertEqual(try uncertain.postedIDs().count, 1)
  }
  @MainActor func testExpiredResultAndDistinctCapacityErrorsRequireExplicitRecovery() async throws {
    let errors = [
      ("operation_expired", 409, "Esta solicitação não pode ser repetida. Inicie uma nova ação."),
      ("operation_in_future", 400, "Verifique a data e a hora do iPhone e do computador. Depois, inicie uma nova ação."),
      ("result_unavailable", 409, "Esta solicitação não pode ser repetida. Inicie uma nova ação."),
      ("operation_limit", 429, "O computador atingiu o limite temporário de solicitações. Aguarde e inicie uma nova ação."),
      ("operation_history_full", 409, "Limite atingido. Revogue no computador o acesso de um celular ou deste iPhone. Leia outro QR.")]
    for (code, status, message) in errors {
      let f = Fixture(); try await f.connection.refresh()
      f.processingError = code; f.status = status
      f.onProcessing = { f.resume() }
      let id = UUID().uuidString
      do { _ = try await f.connection.process(id, action: "rewrite", text: "Original"); XCTFail("Error accepted") }
      catch let error as ClarifyError {
        XCTAssertEqual(error.localizedDescription, L(message))
        XCTAssertEqual(error.operationID, id)
        XCTAssertEqual(error.status, status)
      }
      do { _ = try await f.connection.process(id, action: "rewrite", text: "Original"); XCTFail("Error silently retried") } catch {}
      XCTAssertEqual(f.idsCreated, 1); XCTAssertEqual(try f.postedIDs().count, 1)
      XCTAssertEqual(f.saved, Self.credential); XCTAssertTrue(f.connection.configured)
      XCTAssertFalse(f.requests.contains { $0.httpMethod == "DELETE" })
    }
  }
  func testTransportAccepts512KiBAndRejectsLargerAdvertisedResponse() throws {
    let url = URL(string: Self.route.url + "/v1/computer/status")!
    let delegate = ComputerHTTPS(route: Self.route, url: url)
    let session = URLSession(configuration: .ephemeral)
    defer { session.invalidateAndCancel() }
    let task = session.dataTask(with: url)
    for (size, allowed) in [(512 * 1024, true), (512 * 1024 + 1, false)] {
      let response = HTTPURLResponse(url: url, statusCode: 200, httpVersion: nil, headerFields: ["Content-Length": String(size)])!
      delegate.urlSession(session, dataTask: task, didReceive: response) { disposition in
        XCTAssertEqual(disposition == .allow, allowed)
      }
    }
  }
  @MainActor func testEscapedMaximumFieldsFitResponseBoundAndOversizedBodyIsRejected() async throws {
    let f = Fixture(); try await f.connection.refresh()
    for (escaped, decoded) in [("\\\"", "\""), ("\\u0000", "\u{0000}")] {
      let field = String(repeating: escaped, count: 32_768)
      let expected = String(repeating: decoded, count: 32_768)
      f.onProcessing = {
        let wireID = try! XCTUnwrap(f.postedIDs().last)
        // Independent wire fixtures: six ASCII bytes per escaped NUL and two
        // per quote. Do not rely on the production JSON encoder's escaping.
        var body = Data(("{\"operation_id\":\"" + wireID + "\",\"transcript\":\"" + field
          + "\",\"text\":\"" + field + "\",\"rewritten\":true,\"successful\":true}").utf8)
        XCTAssertGreaterThan(body.count, 128 * 1024)
        if escaped == "\\u0000" { XCTAssertGreaterThan(body.count, 393_216) }
        body.append(Data(repeating: 32, count: 512 * 1024 - body.count))
        f.processingData = body; f.resume()
      }
      let result = try await f.connection.process(UUID().uuidString, action: "rewrite", text: "Original")
      XCTAssertEqual(result.transcript, expected); XCTAssertEqual(result.text, expected)
      XCTAssertEqual(result.text.utf8.count, 32_768)
    }
    f.onProcessing = { f.processingData = Data(repeating: 32, count: 512 * 1024 + 1); f.resume() }
    do { _ = try await f.connection.process(UUID().uuidString, action: "rewrite", text: "Original"); XCTFail("Oversized response accepted") }
    catch { XCTAssertEqual(error as? ComputerFailure, .invalidResponse) }
  }
  @MainActor func testHistoryOwnerIsIsolatedFromGuestAndHostedAccounts() async throws {
    let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: root) }
    let library = try LocalLibrary(root: root)
    let guest = HistoryEntry(id: UUID().uuidString, createdAt: 1, transcript: "Guest", text: "Guest", rewritten: false)
    let computer = HistoryEntry(id: UUID().uuidString, createdAt: 2, transcript: "Computer", text: "Computer", rewritten: false)
    let scope = Self.credential.scope
    let other = ComputerCredential(computerID: UUID(), computerName: "Other", deviceID: Self.device, sessionToken: Self.token, routes: [Self.route]).scope
    try library.record(guest); try library.record(computer, scope: scope)
    XCTAssertEqual(try library.history(scope: scope, includeLocal: false).entries, [computer])
    XCTAssertTrue(try library.history(scope: other, includeLocal: false).entries.isEmpty)
    XCTAssertEqual(try library.history(scope: "https://account.example.com|" + UUID().uuidString).entries, [guest])
    XCTAssertTrue(try library.historyBatch(scope: "https://account.example.com|" + UUID().uuidString).upserts.isEmpty)
    try library.clearHistory(scope: scope, includeLocal: false)
    XCTAssertEqual(try library.history().entries, [guest])
  }
  @MainActor func testAccountLoginWaitsOnlyForOwnedAutomaticComputerStatus() async throws {
    for change in ["none", "offline", "cancel", "social-cancel", "suspend", "account", "manual"] {
      let defaults = temporaryDefaults()
      let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
      defer { try? FileManager.default.removeItem(at: root) }
      let library = try LocalLibrary(root: root), f = Fixture()
      var state = CloudAccountState(); state.endpoint = "https://account.example.com"
      defaults.set(try JSONEncoder().encode(state), forKey: "clarify.account.metadata")
      var requests: [URLRequest] = [], token: String?
      let account = CloudAccount(defaults: defaults, transport: { request in
        requests.append(request)
        return (Data("{}".utf8), HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!)
      }, readCredential: { token }, saveCredential: { token = $0 })
      let destination = ProcessingDestination(defaults: defaults, computer: f.connection, account: account)
      let owner = destination.captureHistory()
      f.pauseStatus = true
      let status = expectation(description: "status held")
      f.onStatus = { status.fulfill() }
      let automatic = Task { @MainActor in
        if change == "manual" { try await f.connection.refresh() }
        else { _ = try await destination.automaticRefresh(library) }
      }
      await fulfillment(of: [status], timeout: 2)
      let started = expectation(description: "login entered")
      var finished = false
      let login = Task { @MainActor in
        started.fulfill()
        defer { finished = true }
        try await destination.authorizeComputerConnection(change == "social-cancel" ? "social" : "login",
          value: change == "social-cancel" ? "google" : "fixture@example.com", library: library)
      }
      await fulfillment(of: [started], timeout: 2)
      XCTAssertTrue(requests.isEmpty)
      if change == "manual" {
        do { try await login.value; XCTFail("Manual busy accepted") }
        catch { XCTAssertEqual(error as? ComputerFailure, .busy) }
      } else {
        XCTAssertFalse(finished, "Login must wait for the owned status response")
        XCTAssertTrue(destination.textStartBlocked, "Explicit reservation must exclude text during automatic status")
        do {
          _ = try await destination.prepareText("rewrite", language: "auto", context: destination.historyContext,
            preferences: OutputPreferences())
          XCTFail("Explicit account reservation admitted text")
        } catch { XCTAssertEqual(error as? ComputerFailure, .busy) }
        do {
          try await destination.authorizeComputerConnection("login", value: "duplicate@example.com", library: library)
          XCTFail("Duplicate login accepted")
        } catch { XCTAssertEqual(error as? ComputerFailure, .busy) }
      }
      switch change {
      case "offline": f.failureAfterStatusPause = ComputerFailure.offline
      case "cancel":
        login.cancel()
        do { try await login.value; XCTFail("Cancelled waiter submitted login") }
        catch is CancellationError {} catch { XCTFail("Unexpected error: \(error)") }
      case "social-cancel":
        try await destination.authorizeComputerConnection("cancel-social", value: "", library: library)
        do { try await login.value; XCTFail("Social cancellation waited for the unrelated status response") }
        catch is CancellationError {} catch { XCTFail("Unexpected error: \(error)") }
      case "suspend": f.connection.suspend()
      case "account": token = "another-session"
      default: break
      }
      XCTAssertTrue(f.connection.busy, "Waiting login must not take status cleanup ownership")
      f.resume()
      _ = try? await automatic.value
      if ["none", "offline"].contains(change) {
        try await login.value
        XCTAssertEqual(requests.map { $0.url!.path }, ["/_allauth/app/v1/auth/continue"])
        XCTAssertEqual(destination.captureHistory(), owner)
        XCTAssertTrue(f.connection.configured)
      } else if change != "manual" {
        do { try await login.value; XCTFail("Stale or cancelled login submitted") }
        catch is CancellationError {} catch { XCTFail("Unexpected error: \(error)") }
        XCTAssertTrue(requests.isEmpty)
      }
      XCTAssertFalse(f.connection.busy)
    }
  }

  @MainActor func testAccountConfirmationExcludesAutomaticRefreshThroughRemoteRegistration() async throws {
    guard #available(iOS 17.0, macOS 14.0, *) else { throw XCTSkip("HPKE unavailable") }
    let defaults = temporaryDefaults()
    let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: root) }
    let library = try LocalLibrary(root: root), f = Fixture()
    f.cloudflare = Self.cloudflare; f.statusRemoteRegistration = Self.registration
    try await f.connection.refresh()
    XCTAssertEqual(f.connection.remoteStatus, "authorization_required")
    let owner = f.connection.generation
    var state = CloudAccountState(); state.endpoint = "https://account.example.com"; state.pending = "login"
    defaults.set(try JSONEncoder().encode(state), forKey: "clarify.account.metadata")
    let user = UUID().uuidString
    var token: String? = "pending-fixture", requests: [String] = []
    var confirmation: CheckedContinuation<Void, Never>?
    let confirming = expectation(description: "confirmation held")
    let account = CloudAccount(defaults: defaults, transport: { request in
      let path = request.url!.path; requests.append(path)
      let json: [String: Any]
      if path == "/_allauth/app/v1/auth/code/confirm" {
        await withCheckedContinuation { confirmation = $0; confirming.fulfill() }
        json = ["meta": ["is_authenticated": true, "session_token": "authenticated-fixture"]]
      } else {
        XCTAssertEqual(path, "/v1/account")
        json = ["id": user, "email": "fixture@example.com"]
      }
      return (try JSONSerialization.data(withJSONObject: json),
        HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!)
    }, readCredential: { token }, saveCredential: { token = $0 })
    let destination = ProcessingDestination(defaults: defaults, computer: f.connection, account: account)
    let command = Task { try await destination.authorizeComputerConnection("confirm", value: "123456", library: library) }
    await fulfillment(of: [confirming], timeout: 2)
    _ = try await destination.automaticRefresh(library)
    XCTAssertEqual(f.requests.count, 1, "Timer cannot start status during confirmation")
    let registering = expectation(description: "remote grant held after account confirmation")
    f.pauseGrant = true; f.onRemote = { registering.fulfill() }
    confirmation?.resume(); confirmation = nil
    await fulfillment(of: [registering], timeout: 2)
    XCTAssertFalse(account.isBusy)
    _ = try await destination.automaticRefresh(library)
    XCTAssertEqual(requests, ["/_allauth/app/v1/auth/code/confirm", "/v1/account"])
    f.resume(); try await command.value
    XCTAssertEqual(f.connection.remoteStatus, "registered"); XCTAssertEqual(f.grantsRequested, 1)
    XCTAssertEqual(f.connection.generation, owner)
    XCTAssertEqual(f.requests.map { $0.url!.path }, ["/v1/computer/status", "/v1/computer/status", "/v1/computer/remote"])
    XCTAssertEqual(f.saved?.deviceID, Self.device); XCTAssertEqual(f.saved?.sessionToken, Self.token)
  }

  @MainActor func testComputerKeyboardActivationAllowsTextWithoutEnablingDictation() async throws {
    let defaults = temporaryDefaults()
    let f = Fixture(); f.dictationReady = false
    f.actionReadiness = ["dictate": false, "rewrite": true, "translate": false]
    let account = CloudAccount(defaults: defaults, transport: { _ in XCTFail("Hosted fallback"); throw ComputerFailure.offline }, readCredential: { nil }, saveCredential: { _ in })
    let destination = ProcessingDestination(defaults: defaults, computer: f.connection, account: account)
    try destination.select("computer")
    var prepared = 0, activated = 0
    try await destination.withActivation(prepare: { prepared += 1 }, activate: { activated += 1 })
    XCTAssertEqual(prepared, 1); XCTAssertEqual(activated, 1)
    XCTAssertTrue(f.connection.isReady(for: "rewrite")); XCTAssertFalse(f.connection.isReady(for: "dictate"))
    f.actionReadiness = ["dictate": false, "rewrite": false, "translate": false]
    do {
      try await destination.withActivation(prepare: { prepared += 1 }, activate: { activated += 1 })
      XCTFail("Unavailable actions activated the session")
    } catch { XCTAssertEqual(error as? ComputerFailure, .notReady) }
    XCTAssertEqual(prepared, 1); XCTAssertEqual(activated, 1)
    XCTAssertTrue(f.requests.allSatisfy { $0.httpMethod == "GET" })
  }
  @MainActor func testComputerActivationRejectsReselectionDuringPermissionWait() async throws {
    let defaults = temporaryDefaults()
    let f = Fixture()
    let account = CloudAccount(defaults: defaults, transport: { _ in throw ComputerFailure.invalidResponse }, readCredential: { nil }, saveCredential: { _ in })
    let destination = ProcessingDestination(defaults: defaults, computer: f.connection, account: account)
    try destination.select("computer")
    var activated = false
    do {
      try await destination.withActivation(prepare: { try destination.select("computer") }, activate: { activated = true })
      XCTFail("Activation used a stale destination")
    } catch is CancellationError {}
    XCTAssertFalse(activated)
    XCTAssertTrue(f.requests.allSatisfy { $0.url?.path == "/v1/computer/status" })
  }
  @MainActor func testComputerSelectionWithSignedInAccountNeverUsesHostedProcessingOrSync() async throws {
    let suite = "ClarifyTests.\(UUID().uuidString)", root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    let defaults = UserDefaults(suiteName: suite)!
    defer { defaults.removePersistentDomain(forName: suite); try? FileManager.default.removeItem(at: root) }
    let user = UUID().uuidString
    var metadata = CloudAccountState(); metadata.endpoint = "https://account.example.com"; metadata.userID = user; metadata.hosted = true; metadata.sync = true
    defaults.set(try JSONEncoder().encode(metadata), forKey: "clarify.account.metadata")
    var hostedRequests: [URLRequest] = []
    let account = CloudAccount(defaults: defaults, transport: { request in hostedRequests.append(request); throw ComputerFailure.offline }, readCredential: { "hosted-fixture-session" }, saveCredential: { _ in })
    XCTAssertTrue(account.configured)
    let f = Fixture(), library = try LocalLibrary(root: root)
    try library.saveDictionary([VocabularyEntry(term: "Hosted word")], scope: user)
    let destination = ProcessingDestination(defaults: defaults, computer: f.connection, account: account)
    try destination.select("computer")
    let signedIn = destination.snapshot()["signedIn"] as? Bool
    XCTAssertEqual(signedIn, true); XCTAssertEqual(destination.snapshot()["syncEnabled"] as? Bool, true)
    XCTAssertEqual(destination.historyScope, Self.credential.scope)
    let capture = destination.captureHistory()
    try library.record(HistoryEntry(id: UUID().uuidString, createdAt: 1, transcript: "PC only", text: "PC only", rewritten: false), scope: capture.scope)
    _ = try await destination.automaticRefresh(library)
    let synchronized = await destination.syncHistory(library, force: true)
    XCTAssertFalse(synchronized); XCTAssertFalse(hostedRequests.contains { ["/v1/text", "/v1/text-actions/execute", "/v1/dictations"].contains($0.url!.path) })
    XCTAssertEqual(try library.dictionary(scope: user).map(\.term), ["Hosted word"])
    XCTAssertTrue(try library.historyBatch(scope: account.historyScope!).upserts.isEmpty)
    f.failure = ComputerFailure.offline
    do { _ = try await destination.automaticRefresh(library); XCTFail("Offline computer accepted") } catch {}
    XCTAssertFalse(hostedRequests.contains { ["/v1/text", "/v1/text-actions/execute", "/v1/dictations"].contains($0.url!.path) }); XCTAssertTrue(destination.computerMode)
    XCTAssertFalse(f.connection.ready)
    try destination.select("computer")
    XCTAssertFalse(destination.acceptsHistory(capture)); XCTAssertTrue(account.configured)
  }
  func testWAVEnforcesPCM16Mono16kHzAndDurationBeforeUpload() throws {
    let valid = try ComputerWAV.wrapPCM16(Data(repeating: 0, count: 32_000))
    XCTAssertNoThrow(try ComputerWAV.validate(valid))
    var stereo = valid; stereo[22] = 2
    XCTAssertThrowsError(try ComputerWAV.validate(stereo))
    var aac = valid; aac[20] = 255
    XCTAssertThrowsError(try ComputerWAV.validate(aac))
    XCTAssertThrowsError(try ComputerWAV.wrapPCM16(Data(repeating: 0, count: ComputerWAV.maximumSamples * 2 + 2)))
    XCTAssertThrowsError(try ComputerWAV.wrapPCM16(Data([0])))
  }
  func testResultRejectsAnotherOperationAndBoundsComputerText() throws {
    let id = UUID().uuidString
    var json: [String: Any] = ["operation_id": UUID().uuidString, "transcript": "Original", "text": "Revised", "rewritten": true, "successful": true]
    XCTAssertThrowsError(try ComputerResult.decode(JSONSerialization.data(withJSONObject: json), operationID: id))
    json["operation_id"] = id
    let valid = try ComputerResult.decode(JSONSerialization.data(withJSONObject: json), operationID: id)
    XCTAssertEqual(valid.text, "Revised")
    json["text"] = String(repeating: "x", count: 32_769)
    XCTAssertThrowsError(try ComputerResult.decode(JSONSerialization.data(withJSONObject: json), operationID: id))
    json["text"] = "Revised"; json["transcript"] = String(repeating: "é", count: 16_385)
    XCTAssertThrowsError(try ComputerResult.decode(JSONSerialization.data(withJSONObject: json), operationID: id))
    json["transcript"] = "Original"; json["text"] = " \n\t"
    XCTAssertThrowsError(try ComputerResult.decode(JSONSerialization.data(withJSONObject: json), operationID: id))
  }
  func testAACConversionProducesValidatedWAVWithoutReadingMicrophone() async throws {
    let url = FileManager.default.temporaryDirectory.appendingPathComponent("\(UUID().uuidString).m4a")
    defer { try? FileManager.default.removeItem(at: url) }
    let format = try XCTUnwrap(AVAudioFormat(standardFormatWithSampleRate: 48_000, channels: 2))
    let writer = try AudioClipWriter(url: url, inputFormat: format)
    let input = try XCTUnwrap(AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 4_800)); input.frameLength = 4_800
    for channel in 0..<2 { for index in 0..<4_800 { input.floatChannelData![channel][index] = Float(sin(Double(index) * 0.05)) * 0.2 } }
    for _ in 0..<10 { try writer.write(input) }; try writer.finish()
    let result = try await ComputerAudio.convert(url)
    XCTAssertNoThrow(try ComputerWAV.validate(result))
    XCTAssertGreaterThan(result.count, 30_000); XCTAssertLessThan(result.count, 34_000)
  }
}

extension ComputerTests {
  private static let cloudflare = ComputerCloudflareConfiguration(controlURL: "https://clarify-connect.victormaynard.com", domain: "victormaynard.com")
  private static let hpkeKey = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"
  // Independent Python hashlib + RFC4648 vector for bytes 0...31.
  private static let sealedHostname = "c-mmg42klgyqzwneiskrelxms3j72bfje4omw3fsflyg4fqg6xcdoq.victormaynard.com"
  private static var sealedRouteJSON: [String: Any] {
    ["url": "https://" + sealedHostname, "certificate_sha256": NSNull(), "hpke_public_key": hpkeKey]
  }
  private static var registration: [String: Any] {
    ["control_url": cloudflare.controlURL, "origin_port": 47654,
      "certificate_sha256": route.certificateSHA256!, "hpke_public_key": hpkeKey]
  }
  func testCloudflareConfigurationAndRouteBindOneSystemTLSHostnameToHPKE() throws {
    XCTAssertNil(try ComputerCloudflareConfiguration.validate(controlURL: nil, domain: nil))
    XCTAssertEqual(try ComputerCloudflareConfiguration.validate(controlURL: Self.cloudflare.controlURL, domain: Self.cloudflare.domain), Self.cloudflare)
    XCTAssertEqual(try Self.cloudflare.hostname(publicKey: Self.hpkeKey), Self.sealedHostname)
    for (control, domain) in [(Self.cloudflare.controlURL as Any?, nil), (nil, Self.cloudflare.domain as Any?),
      ("http://clarify-connect.victormaynard.com", Self.cloudflare.domain),
      (Self.cloudflare.controlURL + "/", Self.cloudflare.domain),
      (Self.cloudflare.controlURL + ":443", Self.cloudflare.domain), ("https://elsewhere.example.com", Self.cloudflare.domain),
      (true, Self.cloudflare.domain), (Self.cloudflare.controlURL, "*.victormaynard.com")] {
      XCTAssertThrowsError(try ComputerCloudflareConfiguration.validate(controlURL: control, domain: domain))
    }
    let route = try ComputerRoute.parse(Self.sealedRouteJSON, cloudflare: Self.cloudflare)
    XCTAssertNil(route.certificateSHA256); XCTAssertFalse(route.isLAN)
    XCTAssertEqual(try JSONDecoder().decode(ComputerRoute.self, from: JSONEncoder().encode(route)), route)
    XCTAssertEqual(try ComputerRoute(url: route.url + ":443", certificateSHA256: nil, hpkePublicKey: Self.hpkeKey)
      .validated(relayHost: nil, cloudflare: Self.cloudflare).hpkePublicKey, Self.hpkeKey)
    for url in ["https://pc.victormaynard.com", "https://" + Self.sealedHostname + ":0443",
      "https://" + Self.sealedHostname + ":444", "https://a." + Self.sealedHostname,
      "https://" + Self.sealedHostname.replacingOccurrences(of: "c-", with: ""), "https://elsewhere.example.com"] {
      XCTAssertThrowsError(try ComputerRoute(url: url, certificateSHA256: nil, hpkePublicKey: Self.hpkeKey)
        .validated(relayHost: nil, cloudflare: Self.cloudflare))
    }
    for pin in [nil, Self.route.certificateSHA256] {
      XCTAssertThrowsError(try ComputerRoute(url: route.url, certificateSHA256: pin).validated(relayHost: nil, cloudflare: Self.cloudflare))
    }
    XCTAssertThrowsError(try route.validated(relayHost: nil, cloudflare: nil), "Disabled config rejects sealed routes")
    var malformed = Self.sealedRouteJSON; malformed["hpke_public_key"] = Self.hpkeKey + "="
    XCTAssertThrowsError(try ComputerRoute.parse(malformed, cloudflare: Self.cloudflare))
    malformed = Self.sealedRouteJSON; malformed["hpke_public_key"] = NSNull()
    XCTAssertThrowsError(try ComputerRoute.parse(malformed, cloudflare: Self.cloudflare))
  }
  func testInvitationSchemaTwoIsRequiredOnlyForSealedRoutesAndSchemaOneStillWorks() throws {
    XCTAssertNoThrow(try ComputerInvitation.parse(Self.qr(Self.invitation), now: Self.now, cloudflare: Self.cloudflare))
    var invitation = Self.invitation
    invitation["routes"] = [["url": Self.route.url, "certificate_sha256": Self.route.certificateSHA256!] as [String: Any], Self.sealedRouteJSON]
    XCTAssertThrowsError(try ComputerInvitation.parse(Self.qr(invitation), now: Self.now, cloudflare: Self.cloudflare))
    invitation["schema_version"] = 2
    let parsed = try ComputerInvitation.parse(Self.qr(invitation), now: Self.now, cloudflare: Self.cloudflare)
    XCTAssertEqual(parsed.routes.count, 2); XCTAssertEqual(parsed.routes.last?.hpkePublicKey, Self.hpkeKey)
    invitation["schema_version"] = true
    XCTAssertThrowsError(try ComputerInvitation.parse(Self.qr(invitation), now: Self.now, cloudflare: Self.cloudflare))
  }
  func testRegistrationRequiresPairedLANPinFixedControlAndStrictIntegerPort() throws {
    XCTAssertNoThrow(try ComputerRemoteRegistration.parse(Self.registration, route: Self.route, configuration: Self.cloudflare))
    for (key, value) in [("control_url", "https://attacker.example.com" as Any), ("origin_port", true as Any),
      ("origin_port", 0 as Any), ("origin_port", 65536 as Any), ("origin_port", 47654.5 as Any),
      ("certificate_sha256", String(repeating: "b", count: 64) as Any), ("hpke_public_key", Self.hpkeKey + "=" as Any), ("extra", 1 as Any)] {
      var raw = Self.registration; raw[key] = value
      XCTAssertThrowsError(try ComputerRemoteRegistration.parse(raw, route: Self.route, configuration: Self.cloudflare), key)
    }
    XCTAssertThrowsError(try ComputerRemoteRegistration.parse(Self.registration, route: Self.dnsRoute, configuration: Self.cloudflare))
    XCTAssertThrowsError(try ComputerJSON.object(Data(#"{"grant":1,"gr\u0061nt":2}"#.utf8), maximum: 4096))
  }
  func testFixedControlTransportRejectsCookiesAuthAndWrongOriginsBeforeNetwork() throws {
    let url = URL(string: "https://control.example.com/v1/connect/grants")!
    for invalid in ["cookie", "authorization", "origin", "timeout", "size"] {
      var request = URLRequest(url: url); request.httpMethod = "POST"; request.timeoutInterval = 15
      switch invalid {
      case "cookie": request.setValue("fixture=1", forHTTPHeaderField: "Cookie")
      case "authorization": request.setValue("Basic fixture", forHTTPHeaderField: "Authorization")
      case "origin": request.url = URL(string: "https://attacker.example.com/v1/connect/grants")
      case "timeout": request.timeoutInterval = 16
      default: request.httpBody = Data(repeating: 32, count: 4097)
      }
      XCTAssertThrowsError(try ComputerHTTPS.validatedFixedURL(request, expectedURL: url, maximumResponseBytes: 4096))
    }
  }
  func testHPKEInteroperatesWithPinnedPythonCryptographyVector() throws {
    guard #available(iOS 17.0, macOS 14.0, *) else { throw XCTSkip("CryptoKit HPKE requires iOS 17 or macOS 14") }
    // Public fixture only: Python cryptography 50.0.2, RFC9180 X25519/SHA256/ChaCha20Poly1305.
    let key = try Curve25519.KeyAgreement.PrivateKey(rawRepresentation: Data((0..<32).map(UInt8.init)))
    let encoded = "0JK4RtbDCOkK3Q8BjAjTFrX7cOgZtQ-BYD_lKHtdYmNOoCoaE20PzQZyydpwmg3RzQxSaDq6hU27flSwM38zjdN28BpPYFhMRBMJm0FdjFby3ay0LToVuJl32IuHlIHbzpq-PcbXwmZbKClk_MF2fQFeg2KeV8SA17WY7phgJ5Nr-t0gFhyTS1TJW-xWEqirhn88W9RGAw8aZa8MDDynxx9CHFr0QbAmGvel2nttfkFVBAZosySDmHK7_e843rDZmmsI9Ai4tUK2ktL93rIziYhqpNWm8PwiIIYfLYbsrNX7D3oiTgWUieQd3lUGdt43wnbqfzvUqmXjCAhWJR7OxlI5JA"
    let wire = try XCTUnwrap(ComputerInvitation.base64URL(encoded))
    var recipient = try HPKE.Recipient(privateKey: key, ciphersuite: .Curve25519_SHA256_ChachaPoly,
      info: ComputerSealedTransport.info, encapsulatedKey: Data(wire.prefix(32)))
    let clear = try recipient.open(Data(wire.dropFirst(32)))
    XCTAssertEqual(ComputerJSON.base64URL(clear), "eyJzY2hlbWFfdmVyc2lvbiI6MSwibWV0aG9kIjoiR0VUIiwicGF0aCI6Ii92MS9jb21wdXRlci9zdGF0dXMiLCJhdXRob3JpemF0aW9uIjpudWxsLCJib2R5IjpudWxsLCJyZXBseV9rZXkiOiJBQUVDQXdRRkJnY0lDUW9MREEwT0R4QVJFaE1VRlJZWEdCa2FHeHdkSGg4IiwicmVxdWVzdF9pZCI6IkFBRUNBd1FGQmdjSUNRb0xEQTBPRHciLCJleHBpcmVzX2F0IjoxMTIwfQ")
    let request = try ComputerJSON.object(clear, maximum: 4096)
    XCTAssertEqual(request["method"] as? String, "GET")
    XCTAssertEqual(request["path"] as? String, "/v1/computer/status")
  }
  func testSealedResponseAcceptsIndependentChaCha20Poly1305Vector() throws {
    // Node's standard ChaCha20-Poly1305, key 0...31, nonce 0...11. Fixture only.
    let ciphertext = "AAECAwQFBgcICQoL8tl7Y0FyyCHo9VqB63RhDetKg8tzBsjIk_JcsSqpwh7Wom2yo13w72Z0NL8G3cxyEcjtNc1n_OwwlPt05C7qowpahvnXLQDLpnkpxTpGp9O_rDVdHUjKHGwig3f6AH8gOz98twueAOFgfRG_HQM2"
    let outerURL = URL(string: "https://pc.example.com/v1/computer/sealed")!
    let originalURL = URL(string: "https://pc.example.com/v1/computer/text")!
    let prepared = ComputerSealedTransport.Prepared(request: URLRequest(url: outerURL), originalURL: originalURL,
      requestID: "AAECAwQFBgcICQoLDA0ODw", replyKey: SymmetricKey(data: Data((0..<32).map(UInt8.init))),
      associatedData: Data("clarify-computer-response-v1".utf8) + Data(SHA256.hash(data: Data("fixture request enc||ct".utf8))))
    let envelope = try JSONSerialization.data(withJSONObject: ["schema_version": 1, "ciphertext": ciphertext])
    let response = HTTPURLResponse(url: outerURL, statusCode: 200, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!
    let (body, recovered) = try ComputerSealedTransport.open(envelope, response: response, prepared: prepared)
    XCTAssertEqual(recovered.statusCode, 429); XCTAssertEqual(recovered.url, originalURL)
    XCTAssertEqual((try ComputerJSON.object(body, maximum: 4096))["error"] as? String, "busy")
    let redirect = HTTPURLResponse(url: outerURL, statusCode: 307, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!
    XCTAssertThrowsError(try ComputerSealedTransport.open(envelope, response: redirect, prepared: prepared))
  }
  func testSealedEnvelopeUsesHPKEAndAuthenticatesReplyToExactRequest() throws {
    guard #available(iOS 17.0, macOS 14.0, *) else { throw XCTSkip("CryptoKit HPKE requires iOS 17 or macOS 14") }
    let privateKey = try Curve25519.KeyAgreement.PrivateKey(rawRepresentation: Data(repeating: 8, count: 32))
    let publicKey = ComputerJSON.base64URL(privateKey.publicKey.rawRepresentation)
    let host = try Self.cloudflare.hostname(publicKey: publicKey)
    let route = ComputerRoute(url: "https://" + host, certificateSHA256: nil, hpkePublicKey: publicKey)
    var request = URLRequest(url: URL(string: route.url + "/v1/computer/text")!)
    request.httpMethod = "POST"; request.timeoutInterval = 100
    request.setValue("Bearer " + Self.token, forHTTPHeaderField: "Authorization")
    request.httpBody = Data(#"{"text":"Fixture text","action":"rewrite"}"#.utf8)
    let prepared = try ComputerSealedTransport.prepare(request, route: route, now: Self.now, cloudflare: Self.cloudflare)
    let second = try ComputerSealedTransport.prepare(request, route: route, now: Self.now, cloudflare: Self.cloudflare)
    XCTAssertNotEqual(prepared.requestID, second.requestID)
    XCTAssertNil(prepared.request.value(forHTTPHeaderField: "Authorization"))
    XCTAssertNil(prepared.request.value(forHTTPHeaderField: "X-Session-Token")); XCTAssertNil(prepared.request.value(forHTTPHeaderField: "Cookie"))
    XCTAssertEqual(prepared.request.url?.path, "/v1/computer/sealed"); XCTAssertEqual(prepared.request.httpMethod, "POST")
    let envelope = try ComputerJSON.object(try XCTUnwrap(prepared.request.httpBody), maximum: ComputerProtocolLimits.maximumSealedRequestBytes,
      keys: ["schema_version", "ciphertext"])
    let encrypted = try XCTUnwrap(ComputerInvitation.base64URL(try XCTUnwrap(envelope["ciphertext"] as? String)))
    var recipient = try HPKE.Recipient(privateKey: privateKey, ciphersuite: .Curve25519_SHA256_ChachaPoly,
      info: Data("clarify-computer-http-v1".utf8), encapsulatedKey: Data(encrypted.prefix(32)))
    let clear = try recipient.open(Data(encrypted.dropFirst(32)))
    let inner = try ComputerJSON.object(clear, maximum: ComputerProtocolLimits.maximumRequestBytes,
      keys: ["schema_version", "method", "path", "authorization", "body", "reply_key", "request_id", "expires_at"])
    XCTAssertEqual(inner["method"] as? String, "POST"); XCTAssertEqual(inner["path"] as? String, request.url?.path)
    XCTAssertEqual(inner["authorization"] as? String, "Bearer " + Self.token)
    XCTAssertEqual(inner["request_id"] as? String, prepared.requestID)
    XCTAssertEqual(ComputerJSON.integer(inner["expires_at"]), Int(Self.now.timeIntervalSince1970) + 240)
    let replyKey = SymmetricKey(data: try XCTUnwrap(ComputerInvitation.base64URL(try XCTUnwrap(inner["reply_key"] as? String), bytes: 32)))
    let aad = Data("clarify-computer-response-v1".utf8) + Data(SHA256.hash(data: encrypted))
    let response = HTTPURLResponse(url: prepared.request.url!, statusCode: 200, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!
    func reply(_ inner: [String: Any], aad overrideAAD: Data? = nil) throws -> Data {
      let box = try ChaChaPoly.seal(JSONSerialization.data(withJSONObject: inner), using: replyKey, authenticating: overrideAAD ?? aad)
      return try JSONSerialization.data(withJSONObject: ["schema_version": 1, "ciphertext": ComputerJSON.base64URL(box.combined)])
    }
    let expected: [String: Any] = ["schema_version": 1, "request_id": prepared.requestID, "status": 429, "body": ["error": "busy"]]
    let data = try reply(expected)
    let (body, recovered) = try ComputerSealedTransport.open(data, response: response, prepared: prepared)
    XCTAssertEqual(recovered.url, request.url); XCTAssertEqual(recovered.statusCode, 429)
    XCTAssertEqual((try ComputerJSON.object(body, maximum: 4096))["error"] as? String, "busy")
    XCTAssertThrowsError(try ComputerSealedTransport.open(data, response: response, prepared: second))
    XCTAssertThrowsError(try ComputerSealedTransport.open(reply(expected, aad: Data()), response: response, prepared: prepared))
    for (key, value) in [("request_id", second.requestID as Any), ("status", true as Any), ("status", 600 as Any), ("body", [] as Any), ("extra", 1 as Any)] {
      var invalid = expected; invalid[key] = value
      XCTAssertThrowsError(try ComputerSealedTransport.open(reply(invalid), response: response, prepared: prepared), key)
    }
    XCTAssertThrowsError(try ComputerSealedTransport.open(Data(repeating: 32, count: 704 * 1024 + 1), response: response, prepared: prepared))
    for path in ["/v1/computer/sealed", "/v1/computer/../account", "/v1/computer/status?x=1", "/v1/account"] {
      var invalid = request; invalid.url = URL(string: route.url + path)
      XCTAssertThrowsError(try ComputerSealedTransport.prepare(invalid, route: route, cloudflare: Self.cloudflare))
    }
    var oversized = request
    oversized.httpBody = Data(repeating: 32, count: ComputerProtocolLimits.maximumRequestBytes + 1)
    XCTAssertThrowsError(try ComputerSealedTransport.prepare(oversized, route: route, cloudflare: Self.cloudflare))
  }
  @MainActor func testAutomaticRemoteRegistrationPersistsRouteAndSendsOnlyGrantOverPairedLAN() async throws {
    guard #available(iOS 17.0, macOS 14.0, *) else { throw XCTSkip("CryptoKit HPKE requires iOS 17 or macOS 14") }
    let f = Fixture(paired: false); f.cloudflare = Self.cloudflare; f.remoteRegistration = Self.registration
    try await f.connection.pair(Self.qr(Self.invitation), deviceName: "Fixture", now: Self.now)
    XCTAssertEqual(f.grantsRequested, 1)
    XCTAssertEqual(f.requests.map { $0.url!.path }, ["/v1/computer/status", "/v1/computer/pair", "/v1/computer/remote"])
    let remote = try XCTUnwrap(f.requests.last)
    XCTAssertEqual(remote.url?.host, "192.168.1.12"); XCTAssertEqual(remote.value(forHTTPHeaderField: "Authorization"), "Bearer " + Self.token)
    XCTAssertNil(remote.value(forHTTPHeaderField: "X-Session-Token"))
    let body = try ComputerJSON.object(try XCTUnwrap(remote.httpBody), maximum: 4096, keys: ["control_url", "grant"])
    XCTAssertEqual(body["control_url"] as? String, Self.cloudflare.controlURL)
    XCTAssertEqual(f.saved?.routes.first, Self.route); XCTAssertEqual(f.saved?.routes.last?.hpkePublicKey, Self.hpkeKey)
    XCTAssertEqual(f.connection.scope, Self.credential.scope); XCTAssertEqual(f.connection.generation, 1)
    XCTAssertEqual(f.connection.snapshot()["remoteStatus"] as? String, "registered")
    XCTAssertFalse(f.connection.ready); XCTAssertFalse(f.connection.busy)
  }
  @MainActor func testRemoteFailuresRetainLANWithoutPairOrProcessingRetry() async throws {
    guard #available(iOS 17.0, macOS 14.0, *) else { throw XCTSkip("CryptoKit HPKE requires iOS 17 or macOS 14") }
    for failure in ["disabled", "account", "grant", "remote", "malformed", "wrong_key", "save"] {
      let f = Fixture(paired: false); f.cloudflare = Self.cloudflare; f.remoteRegistration = Self.registration
      switch failure {
      case "disabled": f.cloudflare = nil
      case "account": f.grantFailure = ComputerFailure.authentication
      case "grant": f.grantFailure = ComputerFailure.offline
      case "remote": f.remoteFailure = ComputerFailure.offline
      case "malformed": f.remoteData = Data(#"{"schema_version":true,"route":{}}"#.utf8)
      case "wrong_key":
        var route = Self.sealedRouteJSON; route["hpke_public_key"] = ComputerJSON.base64URL(Data(repeating: 9, count: 32))
        f.remoteData = try JSONSerialization.data(withJSONObject: ["schema_version": 1, "route": route])
      default: f.failRemoteSave = true
      }
      try await f.connection.pair(Self.qr(Self.invitation), deviceName: "Fixture", now: Self.now)
      XCTAssertEqual(f.saved, Self.credential, failure); XCTAssertTrue(f.connection.configured)
      XCTAssertFalse(f.connection.snapshot()["remoteAvailable"] as! Bool)
      XCTAssertEqual(f.requests.filter { $0.url?.path == "/v1/computer/pair" }.count, 1)
      XCTAssertLessThanOrEqual(f.requests.filter { $0.url?.path == "/v1/computer/remote" }.count, 1)
      XCTAssertFalse(f.requests.contains { $0.url?.path == "/v1/computer/dictations" })
      try await f.connection.refresh(); XCTAssertTrue(f.connection.ready, "LAN still works after \(failure)")
    }
  }
  @MainActor func testRemoteRouteRetainsThreeLANRoutesAndPersistsOptionalHPKEField() async throws {
    guard #available(iOS 17.0, macOS 14.0, *) else { throw XCTSkip("CryptoKit HPKE requires iOS 17 or macOS 14") }
    let f = Fixture(paired: false); f.cloudflare = Self.cloudflare; f.remoteRegistration = Self.registration
    var invitation = Self.invitation
    let routes = [Self.route] + (13...15).map { ComputerRoute(url: "https://192.168.1.\($0):47653", certificateSHA256: Self.route.certificateSHA256) }
    invitation["routes"] = routes.map { ["url": $0.url, "certificate_sha256": $0.certificateSHA256!] }
    try await f.connection.pair(Self.qr(invitation), deviceName: "Fixture", now: Self.now)
    XCTAssertEqual(f.saved?.routes.count, 4); XCTAssertEqual(Array(f.saved!.routes.prefix(3)), Array(routes.prefix(3)))
    let persisted = try JSONEncoder().encode(try XCTUnwrap(f.saved))
    let decoded = try JSONDecoder().decode(ComputerCredential.self, from: persisted)
    XCTAssertEqual(decoded, f.saved); XCTAssertEqual(decoded.routes.last?.hpkePublicKey, Self.hpkeKey)
    XCTAssertEqual(decoded.deviceID, Self.device); XCTAssertEqual(decoded.sessionToken, Self.token)
  }
  @MainActor func testLostRemoteReplyRecoversByAuthenticatedReadWithoutAnotherClaimOrQR() async throws {
    guard #available(iOS 17.0, macOS 14.0, *) else { throw XCTSkip("HPKE unavailable") }
    let f = Fixture(paired: false); f.cloudflare = Self.cloudflare; f.remoteRegistration = Self.registration
    f.remoteFailure = ComputerFailure.offline
    try await f.connection.pair(Self.qr(Self.invitation), deviceName: "Fixture", now: Self.now)
    XCTAssertEqual(f.connection.remoteStatus, "failed"); XCTAssertEqual(f.grantsRequested, 1)
    f.statusRemoteRoute = Self.sealedRouteJSON
    try await f.connection.refresh()
    XCTAssertEqual(f.connection.remoteStatus, "registered")
    XCTAssertEqual(f.saved?.routes.last?.hpkePublicKey, Self.hpkeKey)
    XCTAssertEqual(f.grantsRequested, 1)
    XCTAssertEqual(f.requests.filter { $0.url?.path == "/v1/computer/pair" }.count, 1)
    XCTAssertEqual(f.requests.filter { $0.url?.path == "/v1/computer/remote" }.count, 1)
  }
  @MainActor func testAccountAuthorizationResumesTheExistingLANPairWithoutAnotherQR() async throws {
    guard #available(iOS 17.0, macOS 14.0, *) else { throw XCTSkip("HPKE unavailable") }
    let f = Fixture(paired: false); f.cloudflare = Self.cloudflare; f.remoteRegistration = Self.registration
    f.grantFailure = ComputerFailure.authentication
    try await f.connection.pair(Self.qr(Self.invitation), deviceName: "Fixture", now: Self.now)
    XCTAssertEqual(f.connection.remoteStatus, "account_required")
    f.statusRemoteRegistration = Self.registration
    try await f.connection.refresh()
    XCTAssertEqual(f.grantsRequested, 1, "Read-only refresh cannot retry a grant")
    f.grantFailure = nil
    try await f.connection.resumeRemoteRegistration()
    XCTAssertEqual(f.connection.remoteStatus, "registered")
    XCTAssertEqual(f.grantsRequested, 2, "Only completed explicit account authorization resumes registration")
    XCTAssertEqual(f.requests.filter { $0.url?.path == "/v1/computer/pair" }.count, 1)
    XCTAssertEqual(f.requests.filter { $0.url?.path == "/v1/computer/remote" }.count, 1)
    XCTAssertEqual(f.saved?.deviceID, Self.device); XCTAssertEqual(f.saved?.sessionToken, Self.token)
  }
  @MainActor func testRemoteRegistrationRejectsLateGrantAndLateRouteAfterCancellationOrSessionChange() async throws {
    guard #available(iOS 17.0, macOS 14.0, *) else { throw XCTSkip("CryptoKit HPKE requires iOS 17 or macOS 14") }
    for phase in ["grant", "remote"] {
      for change in ["cancel", "suspend", "account"] {
        let f = Fixture(paired: false); f.cloudflare = Self.cloudflare; f.remoteRegistration = Self.registration
        f.pauseGrant = phase == "grant"; f.pauseRemote = phase == "remote"
        let entered = expectation(description: "registration suspended"); f.onRemote = { entered.fulfill() }
        let task = Task { try await f.connection.pair(Self.qr(Self.invitation), deviceName: "Fixture", now: Self.now) }
        await fulfillment(of: [entered], timeout: 2)
        if change == "cancel" { task.cancel() }
        else if change == "suspend" { f.connection.suspend() }
        else { f.grantCurrent = false }
        f.resume()
        do { try await task.value; XCTFail("Stale remote registration accepted") } catch is CancellationError {}
        XCTAssertEqual(f.saved, Self.credential); XCTAssertEqual(f.connection.generation, change == "suspend" ? 2 : 1)
        XCTAssertFalse(f.connection.busy)
        XCTAssertEqual(f.requests.filter { $0.url?.path == "/v1/computer/remote" }.count, phase == "grant" ? 0 : 1)
      }
    }
  }
}
