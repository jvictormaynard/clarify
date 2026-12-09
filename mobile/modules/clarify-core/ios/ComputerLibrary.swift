import Foundation

enum ComputerLibraryFailure: Error, LocalizedError, Equatable {
  case changed, contextChanged, draftConflict, invalid, tooLarge, busy, unavailable, unsupported

  init?(wire: String?) {
    switch wire {
    case "library_changed": self = .changed
    case "library_context_changed": self = .contextChanged
    case "library_draft_conflict": self = .draftConflict
    case "invalid_library": self = .invalid
    case "library_too_large": self = .tooLarge
    case "library_busy": self = .busy
    case "library_unavailable", "host_stopped": self = .unavailable
    // Older computers do not have the library routes.
    case "not_found", "method_not_allowed": self = .unsupported
    default: return nil
    }
  }
  /// The rows on the computer differ from the rows this edit started from.
  var conflict: Bool { self == .changed || self == .contextChanged }
  var errorDescription: String? { L(message) }
  var message: String {
    switch self {
    case .changed: return "A lista mudou no computador. Revise a lista atualizada e salve novamente."
    case .contextChanged: return "A conta do computador mudou. Revise a lista atualizada e salve novamente."
    case .draftConflict: return "O computador tem alterações não salvas nesta lista. Salve ou descarte essas alterações no computador e tente novamente."
    case .invalid: return "O computador recusou estas entradas. Use itens únicos de até 256 caracteres e textos de até 4096 caracteres."
    case .tooLarge: return "Esta lista é grande demais para editar no iPhone. Edite no computador."
    case .busy: return "O computador está ocupado. Tente novamente em instantes."
    case .unavailable: return "Não foi possível acessar a biblioteca do computador. Tente novamente."
    case .unsupported: return "Atualize o Clarify no computador para editar a biblioteca pelo iPhone."
    }
  }
}

/// Reads and replaces the paired computer's dictionary and snippets. The
/// computer is the only copy. This keeps the last read revision per section so
/// a save replaces exactly the rows that the edit started from.
@MainActor final class ComputerLibrary {
  static let shared = ComputerLibrary(connection: .shared)
  private struct Read { let owner: UInt64; let context: String; let revision: String; let rows: Data }
  private var reads: [String: Read] = [:]
  private let connection: ComputerConnection

  init(connection: ComputerConnection) { self.connection = connection }

  func load<Entry: Codable>(_ section: String, as _: Entry.Type) async throws -> [Entry] {
    let owner = connection.generation
    return try accept(try await connection.library(section), section: section, owner: owner)
  }

  func save<Entry: Codable>(_ section: String, entries: [Entry], base: [Entry]) async throws -> [Entry] {
    let owner = connection.generation
    // An edit that started from other rows must reload before it can replace them.
    guard let read = reads[section], read.owner == owner, try Self.rows(base) == read.rows else {
      throw ComputerLibraryFailure.changed
    }
    let body: [String: Any] = ["context": read.context, "base_revision": read.revision,
      "entries": try JSONSerialization.jsonObject(with: JSONEncoder().encode(entries))]
    do {
      return try accept(try await connection.library(section, replacing: body), section: section, owner: owner)
    } catch let failure as ComputerLibraryFailure where failure.conflict {
      reads[section] = nil; throw failure
    }
  }

  func counts() async throws -> [String: Int] {
    let raw = try await connection.library(nil)
    guard ComputerJSON.integer(raw["schema_version"]) == 1 else { throw ComputerFailure.invalidResponse }
    var result: [String: Int] = [:]
    for section in ["dictionary", "snippets"] {
      guard let value = raw[section] as? [String: Any], let count = ComputerJSON.integer(value["count"]),
        (0...512).contains(count) else { throw ComputerFailure.invalidResponse }
      result[section] = count
    }
    return result
  }

  private func accept<Entry: Codable>(_ raw: [String: Any], section: String, owner: UInt64) throws -> [Entry] {
    guard connection.generation == owner else { throw CancellationError() }
    guard ComputerJSON.integer(raw["schema_version"]) == 1, raw["section"] as? String == section,
      let context = raw["context"] as? String, Self.digest(context),
      let revision = raw["revision"] as? String, Self.digest(revision),
      let rows = raw["entries"] as? [Any], rows.count <= 512,
      let entries = try? JSONDecoder().decode([Entry].self, from: JSONSerialization.data(withJSONObject: rows))
    else { throw ComputerFailure.invalidResponse }
    reads[section] = Read(owner: owner, context: context, revision: revision, rows: try Self.rows(entries))
    return entries
  }

  private static func rows<Entry: Encodable>(_ entries: [Entry]) throws -> Data {
    let encoder = JSONEncoder(); encoder.outputFormatting = .sortedKeys
    return try encoder.encode(entries)
  }
  private static func digest(_ value: String) -> Bool {
    value.utf8.count == 64 && value.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
  }
}
