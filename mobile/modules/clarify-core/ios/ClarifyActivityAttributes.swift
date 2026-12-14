import ActivityKit
import Foundation

struct ClarifyActivityAttributes: ActivityAttributes {
  struct ContentState: Codable, Hashable {
    var phase: String
    var startedAt: Date?
    var operationID: String?
  }
}
