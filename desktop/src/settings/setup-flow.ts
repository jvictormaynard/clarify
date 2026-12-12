export type SetupPurpose = "dictation" | "meetings" | "both";
export type SetupDevice = "computer" | "iphone";
export type SetupPhase = "language" | "purpose" | "devices" | "account" | "speech" | "welcome" | "text" | "install";

export function previousPhase(phase: SetupPhase, editing: boolean, device: SetupDevice): SetupPhase {
  switch (phase) {
    case "purpose": return "language";
    case "speech": return device === "iphone" ? "account" : "devices";
    case "account": return "devices";
    case "install": return editing ? "text" : "speech";
    case "text": return "welcome";
    case "welcome": return "speech";
    default: return "purpose";
  }
}

export function setupDestination(purpose: SetupPurpose, needsService: boolean) {
  if (purpose === "meetings") return "meetings";
  return needsService ? "transcription" : "practice";
}

export type PracticeStep = "permissions" | "setup" | "microphone" | "language" | "shortcut" | "practice";

export function practiceStart(options: {
  guided: boolean;
  permissionsPending: boolean;
  firstRun: boolean;
  shortcutReady: boolean;
}): PracticeStep {
  if (options.guided && options.permissionsPending) return "permissions";
  // A Mac must confirm the shortcut before the engine accepts recording.
  if (options.firstRun && options.shortcutReady) return options.guided ? "shortcut" : "practice";
  return options.guided ? "microphone" : "setup";
}

export function setupAction(phase: SetupPhase, options: {
  needsService: boolean;
  editing: boolean;
  installed: boolean;
  connected: boolean;
  textReady: boolean;
}) {
  switch (phase) {
    case "language": return "purpose";
    case "purpose": return "devices";
    case "devices": return "choose";
    case "account": return "start";
    case "speech":
      if (options.needsService) return "connectSpeech";
      return options.editing ? "selectService" : "prepare";
    case "welcome": return options.editing ? "selectService" : "prepare";
    case "text": return !options.connected ? "connectText" : options.textReady ? "prepare" : "chooseModel";
    case "install": return options.installed ? "verify" : "download";
  }
}
