// swift-tools-version: 5.9
import PackageDescription
let package = Package(
  name: "ClarifyContracts", platforms: [.macOS(.v13)],
  products: [.library(name: "ClarifyContracts", targets: ["ClarifyContracts"])],
  targets: [
    .target(name: "ClarifyContracts", path: "ios",
      exclude: ["HistoryContextMenu.swift", "ComputerScanner.swift", "AudioSession.swift", "MicrophoneFailure.swift", "ClarifyCoreModule.swift", "ClarifyCore.podspec", "HapticFeedback.swift", "LiveActivity.swift", "ClarifyActivityAttributes.swift", "ClarifyMark.swift", "ClarifyReturnBridge.h", "ClarifyReturnBridge.m", "KeyboardOpeningDiagnostic.swift"],
      sources: ["AccountTextActions.swift", "ProcessingContractData.swift", "ProcessingContract.swift", "ComputerProtocol.swift", "ComputerCredential.swift", "ComputerTransport.swift", "ComputerSealedTransport.swift", "ComputerWAV.swift", "ComputerAudio.swift", "ComputerConnection.swift", "ComputerLibrary.swift", "ComputerLiveCapture.swift", "ComputerLivePCMConverter.swift", "ComputerWebRTCTransport.swift", "ComputerWebRTCBinding.swift", "ComputerWebRTCEngine.swift", "LocalSpeechAnalyzer.swift", "LocalSpeechPolicy.swift", "ProcessingDestination.swift", "SharedState.swift", "ClarifyError.swift", "SessionDeadline.swift", "KeyboardVocabulary.swift", "KeyboardState.swift", "TypingCorrection.swift", "LexiconRanker.swift", "LocalLibrary.swift", "Snippets.swift", "ActivationRequest.swift", "CloudAccount.swift", "UsageMetrics.swift", "SocialAuthentication.swift", "AccountCredential.swift", "Onboarding.swift", "Localization.swift", "AudioClipWriter.swift", "AudioRecoveryStore.swift"], resources: [.copy("ComputerWebRTC")], linkerSettings: [.linkedLibrary("sqlite3")]),
    .testTarget(name: "ClarifyContractsTests", dependencies: ["ClarifyContracts"], path: "tests")
  ]
)
