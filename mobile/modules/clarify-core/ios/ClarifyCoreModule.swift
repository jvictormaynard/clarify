import ExpoModulesCore
import AVFoundation
import UIKit

private enum MicrophonePermissionError: Error { case denied }

public class ClarifyCoreModule: Module {
  private var computerScanning = false
  public func definition() -> ModuleDefinition {
    Name("ClarifyCore")
    View(HistoryContextMenu.self) {
      Events("onAction")
      Prop("menuID") { (view: HistoryContextMenu, value: String) in view.menuID = value }
      Prop("actions") { (view: HistoryContextMenu, value: [HistoryMenuAction]) in view.actions = value }
    }
    Constant("uiLanguage") { ClarifyLocale.language }
    Function("newOperationID") { UUID().uuidString }
    Constant("keyboardDiagnosticAvailable") { Bundle.main.object(forInfoDictionaryKey: "ClarifyKeyboardDiagnostic") as? Bool == true }
    AsyncFunction("openKeyboardDiagnostic") { (promise: Promise) in
      Task { @MainActor in
        guard Bundle.main.object(forInfoDictionaryKey: "ClarifyKeyboardDiagnostic") as? Bool == true,
              UIApplication.shared.applicationState == .active,
              !ClarifyAudioSession.shared.state.phase.busy,
              let presenter = self.appContext?.utilities?.currentViewController(),
              presenter.presentedViewController == nil else {
          promise.reject("KEYBOARD_TEST", L("Não foi possível abrir o teste do teclado. Tente novamente.")); return
        }
        let navigation = UINavigationController(rootViewController: KeyboardOpeningDiagnostic())
        navigation.modalPresentationStyle = .fullScreen
        presenter.present(navigation, animated: true) { promise.resolve(nil) }
      }
    }.runOnQueue(.main)
    AsyncFunction("onboardingRequired") { () -> Bool in
      return Onboarding().required(signedIn: ProcessingDestination.shared.configured)
    }.runOnQueue(.main)
    AsyncFunction("markOnboardingPresented") { Onboarding().presented() }.runOnQueue(.main)
    AsyncFunction("completeOnboarding") {
      try Onboarding().complete(configured: ProcessingDestination.shared.configured)
    }.runOnQueue(.main)
    AsyncFunction("getSnapshot") { () -> [String: Any] in
      let state = ClarifyAudioSession.shared.state
      let data = try JSONEncoder().encode(state)
      return try JSONSerialization.jsonObject(with: data) as? [String: Any] ?? [:]
    }.runOnQueue(.main)
    AsyncFunction("getAccount") { () -> [String: Any] in ProcessingDestination.shared.snapshot() }.runOnQueue(.main)
    AsyncFunction("computerCommand") { (action: String, promise: Promise) in
      Task { @MainActor in
        do {
          let destination = ProcessingDestination.shared
          switch action {
          case "scan":
            guard !self.computerScanning, !destination.connectionCommandBlocked,
              let presenter = self.appContext?.utilities?.currentViewController() else { throw ComputerFailure.busy }
            self.computerScanning = true
            defer { self.computerScanning = false }
            // Clear ownership before opening a camera sheet or changing trust.
            ClarifyAudioSession.shared.destinationChanged()
            let context = destination.historyContext
            let qr = try await ComputerScanner.scan(from: presenter)
            guard context == destination.historyContext else { throw ComputerFailure.cancelled }
            try await destination.waitForAutomaticRefresh()
            try destination.select("computer")
            try await ComputerConnection.shared.pair(qr, deviceName: UIDevice.current.name)
            try? await ComputerConnection.shared.refresh()
          case "computer", "hosted":
            guard !self.computerScanning else { throw ComputerFailure.busy }
            try destination.select(action)
            ClarifyAudioSession.shared.destinationChanged()
          case "disconnect":
            ComputerConnection.shared.disconnect()
            ClarifyAudioSession.shared.destinationChanged()
          case "refresh": try await destination.refreshConnection()
          case "refresh-internet": try await ComputerConnection.shared.refresh(preferInternet: true)
          default: throw ComputerFailure.invalidResponse
          }
          ClarifyAudioSession.shared.libraryChanged()
          promise.resolve(destination.snapshot())
        } catch {
          ClarifyAudioSession.shared.publish()
          promise.reject("COMPUTER_ERROR", (error as? ComputerFailure)?.localizedDescription ?? ComputerFailure.offline.localizedDescription)
        }
      }
    }.runOnQueue(.main)
    AsyncFunction("getKeyboardAutocorrectEnabled") { () -> Bool in
      SharedState()?.keyboardAutocorrectEnabled() ?? false
    }.runOnQueue(.main)
    AsyncFunction("setKeyboardAutocorrectEnabled") { (enabled: Bool) in
      guard let store = SharedState() else { throw ClarifyError(L("Não foi possível acessar os dados do teclado.")) }
      try store.setKeyboardAutocorrectEnabled(enabled)
    }.runOnQueue(.main)
    AsyncFunction("getUsageMetricsEnabled") { () async -> Bool in
      await UsageMetrics.shared.enabled
    }
    AsyncFunction("setUsageMetricsEnabled") { (enabled: Bool) async in
      await MainActor.run { UsageMetrics.shared.enabled = enabled }
    }
    AsyncFunction("getKeyboardLearningEnabled") { () -> Bool in
      SharedState()?.learningToken() != nil
    }
    AsyncFunction("resetKeyboardLearning") { (enabled: Bool) in
      guard let store = SharedState() else { throw ClarifyError(L("Não foi possível acessar os dados do teclado.")) }
      try store.resetLearning(enabled: enabled)
    }
    AsyncFunction("getOutputPreferences") { () -> [String: String] in
      (SharedState()?.outputPreferences() ?? OutputPreferences()).snapshot
    }.runOnQueue(.main)
    AsyncFunction("setOutputPreference") { (key: String, value: String) -> [String: String] in
      guard let store = SharedState() else { throw ClarifyError(L("Não foi possível acessar os dados do teclado.")) }
      return try store.setOutputPreference(key, value: value).snapshot
    }.runOnQueue(.main)
    AsyncFunction("getDictationPolicy") { () -> [String: String] in
      DictationPolicyStore().read(scope: ProcessingDestination.shared.historyScope ?? "").snapshot
    }.runOnQueue(.main)
    AsyncFunction("setDictationPolicy") { (mode: String, actionID: String, revision: String, language: String, context: String) -> [String: String] in
      let destination = ProcessingDestination.shared
      guard destination.configured, context == destination.historyContext, let scope = destination.historyScope,
        let selected = DictationMode(rawValue: mode),
        let target = OutputLanguage(rawValue: language) else { throw ComputerFailure.notReady }
      let policy = DictationPolicy(mode: selected, actionID: selected == .action ? actionID : "",
        actionRevision: selected == .action ? revision : "", language: target)
      _ = try destination.dictationFields(policy)
      try DictationPolicyStore().save(policy, scope: scope)
      ClarifyAudioSession.shared.publish()
      return policy.snapshot
    }.runOnQueue(.main)
    AsyncFunction("processText") { (action: String, text: String, language: String, context: String, promise: Promise) in
      Task { @MainActor in
        do {
          guard ["rewrite", "translate"].contains(action) else { throw ComputerFailure.invalidResponse }
          promise.resolve(try await ClarifyAudioSession.shared.startText(action, text: text, language: language, context: context))
        } catch { promise.reject("TEXT_ERROR", error.localizedDescription) }
      }
    }.runOnQueue(.main)
    AsyncFunction("getAccountTextActions") { (context: String, promise: Promise) in
      Task { @MainActor in
        do {
          let destination = ProcessingDestination.shared
          guard !destination.computerMode, !ClarifyAudioSession.shared.state.phase.busy, destination.historyContext == context else { throw ComputerFailure.notReady }
          let result = try await CloudAccount.shared.getAccountTextActions(context: context)
          guard !destination.computerMode, !ClarifyAudioSession.shared.state.phase.busy, destination.historyContext == context else { throw CancellationError() }
          promise.resolve(result)
        } catch { promise.reject("TEXT_ERROR", error.localizedDescription) }
      }
    }.runOnQueue(.main)
    AsyncFunction("saveAccountTextActions") { (rows: [[String: Any]], revision: String, lease: String, context: String, promise: Promise) in
      Task { @MainActor in
        do {
          let destination = ProcessingDestination.shared
          guard !destination.computerMode, !ClarifyAudioSession.shared.state.phase.busy, destination.historyContext == context else { throw ComputerFailure.notReady }
          let result = try await CloudAccount.shared.saveAccountTextActions(rows, revision: revision, lease: lease, context: context)
          guard !destination.computerMode, !ClarifyAudioSession.shared.state.phase.busy, destination.historyContext == context else { throw CancellationError() }
          ClarifyAudioSession.shared.libraryChanged()
          promise.resolve(result)
        } catch { promise.reject("TEXT_ERROR", error.localizedDescription) }
      }
    }.runOnQueue(.main)
    AsyncFunction("processTextAction") { (actionID: String, revision: String, text: String, language: String, context: String, promise: Promise) in
      Task { @MainActor in
        do {
          guard TextActionDescriptor.validID(actionID), TextActionDescriptor.wireRevision(revision) != nil else { throw ComputerFailure.invalidResponse }
          promise.resolve(try await ClarifyAudioSession.shared.startText("text_action", text: text, language: language,
            context: context, actionID: actionID, revision: revision))
        } catch { promise.reject("TEXT_ERROR", error.localizedDescription) }
      }
    }.runOnQueue(.main)
    AsyncFunction("accountCommand") { (action: String, value: String, promise: Promise) in
      Task { @MainActor in
        if self.computerScanning { promise.resolve(ProcessingDestination.shared.snapshot()); return }
        if ProcessingDestination.shared.computerMode {
          if action == "auto", !ComputerConnection.shared.busy, ComputerConnection.shared.configured,
             !ClarifyAudioSession.shared.state.phase.busy {
            _ = try? await ProcessingDestination.shared.automaticRefresh(ClarifyAudioSession.shared.library())
          } else if action != "auto" {
            guard !ClarifyAudioSession.shared.state.phase.busy else {
              promise.reject("ACCOUNT_BUSY", L("Finalize o ditado antes de alterar a conta.")); return
            }
            do {
              let previousScope = CloudAccount.shared.scope
              try await ProcessingDestination.shared.authorizeComputerConnection(action, value: value,
                library: ClarifyAudioSession.shared.library())
              if action == "delete", let previousScope { try SharedState()?.discardKeyboardAdditions(scope: previousScope) }
              ClarifyAudioSession.shared.libraryChanged()
            } catch is CancellationError where action == "social" {
              // The destination discarded this attempt. Return only the current
              // snapshot below, without reporting cancellation as a login error.
            } catch {
              promise.reject("ACCOUNT_ERROR", error.localizedDescription); return
            }
          }
          promise.resolve(ProcessingDestination.shared.snapshot()); return
        }
        guard !ClarifyAudioSession.shared.state.phase.busy else {
          if action == "auto" { promise.resolve(ProcessingDestination.shared.snapshot()); return }
          promise.reject("ACCOUNT_BUSY", L("Finalize o ditado antes de alterar a conta.")); return
        }
        do {
          let previousScope = CloudAccount.shared.scope
          let previousContext = ProcessingDestination.shared.historyContext
          // Pending keyboard edits stay durable if import fails. They must not
          // prevent signing out, deleting the account or freeing dictionary space.
          try? ClarifyAudioSession.shared.importKeyboardVocabulary()
          let changed: Bool
          if action == "auto" { changed = try await ProcessingDestination.shared.automaticRefresh(ClarifyAudioSession.shared.library()) }
          else { changed = try await CloudAccount.shared.command(action, value: value, library: ClarifyAudioSession.shared.library()) }
          if action == "delete", let previousScope { try SharedState()?.discardKeyboardAdditions(scope: previousScope) }
          if previousContext != ProcessingDestination.shared.historyContext { ClarifyAudioSession.shared.destinationChanged() }
          if changed {
            if !CloudAccount.shared.configured { ClarifyAudioSession.shared.deactivate() }
            ClarifyAudioSession.shared.libraryChanged()
          }
          ClarifyAudioSession.shared.syncHistory(force: action == "confirm" || action == "social")
          promise.resolve(ProcessingDestination.shared.snapshot())
        } catch {
          if !CloudAccount.shared.configured, ClarifyAudioSession.shared.state.sessionActive {
            ClarifyAudioSession.shared.accountSessionInvalidated()
          }
          ClarifyAudioSession.shared.libraryChanged()
          promise.reject("ACCOUNT_ERROR", error is ClarifyError ? error.localizedDescription : L("Não foi possível acessar o Clarify. Verifique a conexão."))
        }
      }
    }.runOnQueue(.main)
    AsyncFunction("activate") { (promise: Promise) in
      Task { @MainActor in
        do {
          try await ProcessingDestination.shared.withActivation(prepare: {
            let allowed = await withCheckedContinuation { continuation in
              AVAudioSession.sharedInstance().requestRecordPermission { continuation.resume(returning: $0) }
            }
            guard allowed else { throw MicrophonePermissionError.denied }
            // The permission sheet and keyboard handoff can leave the app inactive.
            // Start audio only after that transition, and never from the background.
            let deadline = Date().addingTimeInterval(2)
            while UIApplication.shared.applicationState == .inactive, Date() < deadline {
              try await Task.sleep(nanoseconds: 50_000_000)
            }
          }, activate: {
            // Account refresh can suspend after the permission sheet closes.
            guard UIApplication.shared.applicationState == .active else {
              throw ClarifyError(L("Mantenha o Clarify aberto e tente ativar o microfone novamente."))
            }
            try ClarifyAudioSession.shared.activate()
          })
          promise.resolve(["active": true])
        } catch MicrophonePermissionError.denied {
          promise.resolve(["active": false, "permissionDenied": true,
                           "message": L("Ative o microfone em Ajustes > Clarify.")] as [String: Any])
        } catch { promise.resolve(["active": false, "message": (error as? ComputerFailure)?.localizedDescription ?? MicrophoneFailure.message(for: error)] as [String: Any]) }
      }
    }.runOnQueue(.main)
    AsyncFunction("deactivate") { ClarifyAudioSession.shared.deactivate() }.runOnQueue(.main)
    AsyncFunction("returnToSource") { (token: String, promise: Promise) in
      Task { @MainActor in
        // Permission alerts temporarily make the app inactive. Wait for that
        // transition, but never launch another app while Clarify is backgrounded.
        let deadline = Date().addingTimeInterval(2)
        while UIApplication.shared.applicationState == .inactive, Date() < deadline {
          try? await Task.sleep(nanoseconds: 50_000_000)
        }
        guard UIApplication.shared.applicationState == .active,
              ClarifyAudioSession.shared.state.sessionActive, !ClarifyAudioSession.shared.state.phase.busy,
              let request = SharedState()?.consumeActivation(token) else { promise.resolve(false); return }
        promise.resolve(ClarifyReturnBridge.openSource(bundleID: request.sourceBundleID))
      }
    }.runOnQueue(.main)
    AsyncFunction("command") { (action: String, operationID: String, context: String) in
      guard context == ProcessingDestination.shared.historyContext else { return }
      ClarifyAudioSession.shared.handle(action, id: operationID)
    }.runOnQueue(.main)
    AsyncFunction("copyResult") {
      if let text = ClarifyAudioSession.shared.state.text { UIPasteboard.general.string = text }
    }.runOnQueue(.main)
    AsyncFunction("copyText") { (text: String) in UIPasteboard.general.string = text }.runOnQueue(.main)
    AsyncFunction("copyTextOperationResult") { (operationID: String, context: String) -> Bool in
      guard let text = ClarifyAudioSession.shared.state.textResult(for: operationID, context: context,
        currentContext: ProcessingDestination.shared.historyContext) else { return false }
      // Check ownership and write on the same queue without an await boundary.
      UIPasteboard.general.string = text
      return true
    }.runOnQueue(.main)
    AsyncFunction("playRecoveryRecording") { (id: String) -> Bool in
      try ClarifyAudioSession.shared.toggleRecoveryPlayback(id)
    }.runOnQueue(.main)
    AsyncFunction("undoRecoveryEdit") { (id: String, context: String) in
      try ClarifyAudioSession.shared.undoRecoveryEdit(id, context: context)
    }.runOnQueue(.main)
    AsyncFunction("exportRecoveryRecording") { (id: String, promise: Promise) in
      guard UIApplication.shared.applicationState == .active,
            let presenter = self.appContext?.utilities?.currentViewController(), presenter.presentedViewController == nil else {
        promise.reject("AUDIO_EXPORT", L("Não foi possível extrair o áudio.")); return
      }
      do {
        let owner = ClarifyAudioSession.shared
        let url = try owner.beginSharingRecording(id)
        let controller = UIActivityViewController(activityItems: [url], applicationActivities: nil)
        if let popover = controller.popoverPresentationController {
          popover.sourceView = presenter.view
          popover.sourceRect = CGRect(x: presenter.view.bounds.midX, y: presenter.view.bounds.midY, width: 1, height: 1)
        }
        controller.completionWithItemsHandler = { _, _, _, _ in
          DispatchQueue.main.async { owner.endSharingRecording(id); promise.resolve(nil) }
        }
        presenter.present(controller, animated: true)
      } catch { promise.reject("AUDIO_EXPORT", L("Não foi possível extrair o áudio.")) }
    }.runOnQueue(.main)
    AsyncFunction("getRecoveryRecordings") { () -> [[String: Any]] in
      try ClarifyAudioSession.shared.recoveryRecordings()
    }.runOnQueue(.main)
    AsyncFunction("reprocessRecording") { (id: String, context: String) -> String in
      try ClarifyAudioSession.shared.reprocessRecording(id, context: context)
    }.runOnQueue(.main)
    AsyncFunction("deleteRecoveryRecording") { (id: String) in
      try ClarifyAudioSession.shared.deleteRecoveryRecording(id)
    }.runOnQueue(.main)
    AsyncFunction("getHistory") { (before: String) -> [String: Any] in
      let page = try ClarifyAudioSession.shared.library().history(before: before, scope: ProcessingDestination.shared.historyScope, includeLocal: !ProcessingDestination.shared.computerMode)
      let recordings = (try? ClarifyAudioSession.shared.recoveryRecordings()) ?? []
      var result = try JSONSerialization.jsonObject(with: JSONEncoder().encode(page)) as? [String: Any] ?? [:]
      result["context"] = ProcessingDestination.shared.historyContext
      if var entries = result["entries"] as? [[String: Any]] {
        for index in entries.indices {
          entries[index]["localOnly"] = page.localEntries[index]
          entries[index]["context"] = ProcessingDestination.shared.historyContext
          if let recording = recordings.first(where: { ($0["historyId"] as? String) == page.entries[index].id }) {
            entries[index]["recording"] = recording
            if recording["useOriginal"] as? Bool == true {
              entries[index]["text"] = page.entries[index].transcript
              entries[index]["rewritten"] = false
            }
          }
        }
        result["entries"] = entries
      }
      result.removeValue(forKey: "localEntries")
      return result
    }.runOnQueue(.main)
    AsyncFunction("deleteHistory") { (id: String, localOnly: Bool, context: String) in
      guard context == ProcessingDestination.shared.historyContext else { throw ClarifyError(L("A conta mudou. Abra o histórico novamente.")) }
      let owner = ClarifyAudioSession.shared
      let recordingID = try owner.recoveryRecordings().first(where: { ($0["historyId"] as? String) == id })?["id"] as? String
      if let recordingID { try owner.assertRecordingCanBeDeleted(recordingID) }
      try ClarifyAudioSession.shared.library().deleteHistory(id, scope: (localOnly && !ProcessingDestination.shared.computerMode) ? nil : ProcessingDestination.shared.historyScope)
      if let recordingID { try owner.deleteRecoveryRecording(recordingID) }
      ClarifyAudioSession.shared.libraryChanged()
      ClarifyAudioSession.shared.syncHistory(force: true)
    }.runOnQueue(.main)
    AsyncFunction("clearHistory") { (context: String) in
      guard context == ProcessingDestination.shared.historyContext else { throw ClarifyError(L("A conta mudou. Abra o histórico novamente.")) }
      guard !ClarifyAudioSession.shared.state.phase.busy else { throw ClarifyError(L("Finalize a gravação antes de apagar o histórico.")) }
      try ClarifyAudioSession.shared.library().clearHistory(scope: ProcessingDestination.shared.historyScope, includeLocal: !ProcessingDestination.shared.computerMode)
      ClarifyAudioSession.shared.libraryChanged()
      ClarifyAudioSession.shared.syncHistory(force: true)
    }.runOnQueue(.main)
    AsyncFunction("getDictionary") { (promise: Promise) in
      Task { @MainActor in
        do {
          if ProcessingDestination.shared.computerMode {
            promise.resolve(try Self.json(try await ComputerLibrary.shared.load("dictionary", as: VocabularyEntry.self))); return
          }
          try? ClarifyAudioSession.shared.importKeyboardVocabulary()
          try CloudAccount.shared.prepareLibrary(ClarifyAudioSession.shared.library())
          promise.resolve(try Self.json(try ClarifyAudioSession.shared.library().dictionary(scope: CloudAccount.shared.scope)))
        } catch { Self.rejectLibrary(promise, error, fallback: "DICTIONARY_ERROR") }
      }
    }.runOnQueue(.main)
    AsyncFunction("getLibrarySummary") { (promise: Promise) in
      Task { @MainActor in
        guard ProcessingDestination.shared.computerMode else { promise.reject("COMPUTER_LIBRARY", L("Conecte seu computador")); return }
        do { promise.resolve(try await ComputerLibrary.shared.counts()) }
        catch { Self.rejectLibrary(promise, error, fallback: "COMPUTER_LIBRARY") }
      }
    }.runOnQueue(.main)
    AsyncFunction("saveDictionary") { (values: [[String: Any]], base: [[String: Any]], promise: Promise) in
      Task { @MainActor in
        guard !ClarifyAudioSession.shared.state.phase.busy, !CloudAccount.shared.isBusy else { promise.reject("ACCOUNT_BUSY", L("Finalize a operação antes de alterar o dicionário.")); return }
        if ProcessingDestination.shared.computerMode {
          do {
            let entries = try VocabularyEntry.validate(JSONDecoder().decode([VocabularyEntry].self, from: JSONSerialization.data(withJSONObject: values)))
            let original = try JSONDecoder().decode([VocabularyEntry].self, from: JSONSerialization.data(withJSONObject: base))
            _ = try await ComputerLibrary.shared.save("dictionary", entries: entries, base: original)
            ClarifyAudioSession.shared.libraryChanged()
            promise.resolve(nil)
          } catch { Self.rejectLibrary(promise, error, fallback: "DICTIONARY_ERROR") }
          return
        }
        do {
          let entries = try JSONDecoder().decode([VocabularyEntry].self, from: JSONSerialization.data(withJSONObject: values))
          let original = try JSONDecoder().decode([VocabularyEntry].self, from: JSONSerialization.data(withJSONObject: base))
          let library = try ClarifyAudioSession.shared.library()
          try? ClarifyAudioSession.shared.importKeyboardVocabulary()
          try CloudAccount.shared.saveDictionaryDraft(entries, base: original, library: library)
          if CloudAccount.shared.scope != nil { await CloudAccount.shared.syncAfterSave(library) }
          ClarifyAudioSession.shared.libraryChanged()
          promise.resolve(nil)
        } catch { promise.reject("DICTIONARY_ERROR", error.localizedDescription) }
      }
    }.runOnQueue(.main)
    AsyncFunction("getSnippets") { (promise: Promise) in
      Task { @MainActor in
        do {
          if ProcessingDestination.shared.computerMode {
            promise.resolve(try Self.json(try await ComputerLibrary.shared.load("snippets", as: Snippet.self))); return
          }
          guard !CloudAccount.shared.managed || CloudAccount.shared.snippetScope != nil else { throw ClarifyError(L("Entre na conta novamente.")) }
          promise.resolve(try Self.json(try ClarifyAudioSession.shared.library().snippets(scope: CloudAccount.shared.snippetScope)))
        } catch { Self.rejectLibrary(promise, error, fallback: "SNIPPET_ERROR") }
      }
    }.runOnQueue(.main)
    AsyncFunction("saveSnippets") { (values: [[String: Any]], base: [[String: Any]], context: String, promise: Promise) in
      Task { @MainActor in
        guard !ClarifyAudioSession.shared.state.phase.busy, !CloudAccount.shared.isBusy else { promise.reject("ACCOUNT_BUSY", L("Aguarde a operação da conta.")); return }
        if ProcessingDestination.shared.computerMode {
          do {
            guard context == ProcessingDestination.shared.historyContext else { throw CancellationError() }
            let entries = try Snippet.validate(JSONDecoder().decode([Snippet].self, from: JSONSerialization.data(withJSONObject: values)))
            let original = try JSONDecoder().decode([Snippet].self, from: JSONSerialization.data(withJSONObject: base))
            _ = try await ComputerLibrary.shared.save("snippets", entries: entries, base: original)
            ClarifyAudioSession.shared.libraryChanged()
            promise.resolve(nil)
          } catch { Self.rejectLibrary(promise, error, fallback: "SNIPPET_ERROR") }
          return
        }
        do {
          let entries = try JSONDecoder().decode([Snippet].self, from: JSONSerialization.data(withJSONObject: values))
          let original = try JSONDecoder().decode([Snippet].self, from: JSONSerialization.data(withJSONObject: base))
          let library = try ClarifyAudioSession.shared.library()
          guard context == ProcessingDestination.shared.historyContext else { throw CancellationError() }
          try CloudAccount.shared.saveSnippetDraft(entries, base: original, context: CloudAccount.shared.historyContext, library: library)
          if CloudAccount.shared.scope != nil { await CloudAccount.shared.syncAfterSave(library) }
          ClarifyAudioSession.shared.libraryChanged()
          promise.resolve(nil)
        } catch { promise.reject("SNIPPET_ERROR", error.localizedDescription) }
      }
    }.runOnQueue(.main)
  }

  private static func json<Entry: Encodable>(_ entries: [Entry]) throws -> [[String: Any]] {
    try JSONSerialization.jsonObject(with: JSONEncoder().encode(entries)) as? [[String: Any]] ?? []
  }
  // Stable codes let the library screens offer the matching recovery.
  private static func rejectLibrary(_ promise: Promise, _ error: Error, fallback: String) {
    let code: String
    switch error {
    case ComputerFailure.offline: code = "COMPUTER_OFFLINE"
    case let failure as ComputerLibraryFailure where failure.conflict: code = "COMPUTER_LIBRARY_CONFLICT"
    case ComputerLibraryFailure.unsupported: code = "COMPUTER_LIBRARY_UNSUPPORTED"
    case is ComputerLibraryFailure, is ComputerFailure: code = "COMPUTER_LIBRARY"
    default: code = fallback
    }
    promise.reject(code, error.localizedDescription)
  }
}
