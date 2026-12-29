import { electron } from "../platform";
function invoke<T>(request: {method: string; args: unknown[]}): Promise<T> {
  const desktop = electron();
  if (!desktop) return Promise.reject(new Error("The Clarify desktop connection is unavailable"));
  return desktop.call<T>("settings", request.method, request.args).catch((error: unknown) => {
    // Electron wraps rejected IPC calls; keep only the backend text so t() can translate it.
    const message = error instanceof Error ? error.message : String(error);
    throw new Error(message.replace(/^Error invoking remote method '[^']*': (?:Error: )?/, ""));
  });
}
import { t } from "../i18n";
import type { RecordingControls } from "./recording";

export type Option = { id: string; label: string; serviceTiers?: string[] };
export type DictationCleanupLevel = "preserve" | "light" | "clarity";
export type WritingStyle = "formal" | "casual" | "very_casual" | "natural" | "informal" | "organized";
export type HotkeyDefinition = { modifiers: string[]; key: string };
export type MeetingPromptSetting = { id: string; name: string; text: string; shortcut: HotkeyDefinition | null; includeScreen?: boolean; shortcutLabel?: string };
export type TextActionKind = "rewrite" | "translation" | "custom";
export type TextAction = {
  id: string; name: string; prompt: string; kind: TextActionKind; enabled: boolean; revision: number;
  processingProfileId: string; shortcut: HotkeyDefinition | null;
};
export type TextActionWrite = Omit<TextAction, "revision">;
export type TextActionProfile = {
  id: string; name: string; providerId: string; modelId: string;
  sourceScope?: "" | "refinement" | "rewrite" | "translation";
  customEndpoint: string; enabled: boolean; managed: boolean; available: boolean; serviceTier?: string;
};
export type TextActionProfileWrite = Pick<TextActionProfile, "id" | "providerId" | "modelId" | "customEndpoint" | "enabled" | "serviceTier">;
export type TextActionPreview = {
  generation?: number;
  busy?: boolean; text?: string; error?: string;
};
export type TextActionMutation = {
  generation: number; busy: boolean; status: "idle" | "pending" | "restoring" | "succeeded" | "failed";
  error: string; errorCode: string; restoreRequired: boolean;
};
export type TextActionProfileModels = {
  generation: number; requestId: string; requestKey: string; busy: boolean;
  status: "idle" | "loading" | "ready" | "empty" | "error" | "not_configured" | "account_mismatch" | "refresh_required" | "stale" | "cancelled";
  models: Option[]; error: string;
  profileId?: string; providerId?: string; customEndpoint?: string; context?: string; revision?: string;
};
export type DictionaryEntry = {
  term: string;
  pronunciation: string;
  aliases: string[];
  enabled: boolean;
};
export type HistoryEntry = { id: string; timestamp: number; text: string; truncated: boolean; hasOriginal: boolean; originalDiffers: boolean; owner: "local" | "account"; sourceDevice: "desktop" | "mobile"; recording?: RecoveryRecording };
export type HistoryScope = Readonly<{ context: string; revision: string }>;
export type HistoryTextField = "text" | "transcript";
type HistoryPageResult = { context: string; revision: string; entries: HistoryEntry[]; cursor: string; hasMore: boolean };
type HistoryTextPart = HistoryScope & { id: string; owner: "local" | "account"; text: string; nextOffset: number; hasMore: boolean };
export type Snippet = { trigger: string; replacement: string; enabled: boolean; case_sensitive: boolean };
export type ChatGPTAction = "sign_in" | "add_account" | "select_account" | "sign_out" | "cancel" | "manage_usage" | "dismiss_notice";
export type ChatGPTState = {
  connected: boolean; planEnabled: boolean; email: string; accountId: string;
  accounts: Option[]; generation: number; planNoticeSeen: boolean;
  busy: boolean; error: string;
};
export type ComputerState = {
  enabled: boolean; running: boolean; durable: boolean; busy: boolean; blocked: boolean;
  relayConfigured?: boolean; relayConnected?: boolean;
  /** How phones reach this computer: ready (anywhere), connecting, sign_in (local network only), failed or disabled. */
  internet?: string;
  error: string; devices: { id: string; name: string }[];
  pairingReady: boolean; pairingExpiresAt: number;
  /** The name paired phones show, the user's custom name, and the device name. */
  computerName?: string; customComputerName?: string; systemComputerName?: string;
};
export type PersonalSetupState = {
  language: string; busy: boolean; error: string; cloudSpeechSetup?: boolean;
  recommendation: { priority?: string; providerId: string; modelId: string; label: string; reason: string; reasonValues?: Record<string, string | number>; recognitionLanguage?: string; executionDevice: string; downloadBytes: number; installed: boolean; requirementsList?: string[]; description?: string; lowMemory?: boolean; availableRamMiB?: number; lowDisk?: boolean };
  textOptions: { id: string; label: string; available: boolean; runtimeInstalled?: boolean; connected: boolean; modelId: string; modelLabel: string; rewriteModelId?: string; access: string; models?: Option[] }[];
};
export interface Settings {
  personalSetupState?: PersonalSetupState;
  textActions?: TextAction[];
  textActionProfiles?: TextActionProfile[];
  textActionProviders?: (Option & { defaultModel: string; supportsCustomEndpoint: boolean })[];
  textActionContext?: string;
  /** Saved meeting prompts. A default prompt has an empty name and shows a translated one. */
  meetingPrompts?: MeetingPromptSetting[];
  textActionsRevision?: string;
  textActionsBusy?: boolean;
  textActionsError?: string;
  afterDictationActionPaused?: boolean;
  afterDictationTextActionId?: string;
  afterDictationTextActionLanguage?: string;
  textActionDictationContext?: "cloud" | "local_asr";
  textActionPreview?: TextActionPreview;
  textActionMutation?: TextActionMutation;
  textActionRefresh?: Pick<TextActionMutation, "generation" | "busy" | "status" | "error">;
  textActionProfileModels?: TextActionProfileModels;
  chatgptState?: ChatGPTState;
  computerState?: ComputerState;
  snippets: Snippet[];
  snippetContext: string;
  historyState?: { context: string; revision: string };
  recordingRevision?: string;
  audioPlaybackStopRequest?: string;
  uiLanguage?: string;
  onboardingRequired: boolean;
  onboardingPracticePending?: boolean;
  modelOverview?: Record<string, { needsConnection: boolean; provider: string; providerId: string; model: string; enabled: boolean }>;
  practiceState?: {
    open: boolean; phase?: string; text?: string; source?: string; status?: string; blocked?: string;
    holding?: boolean;
    shortcutTest?: "idle" | "listening" | "passed" | "complete";
  };
  accountState?: {
    socialPending?: boolean;
    socialProvidersReady?: boolean;
    socialProviders?: string[];
    endpoint: string; managed?: boolean; signedIn: boolean; email: string; pending: string;
    hosted: boolean; syncEnabled: boolean; busy: boolean; error: string;
    dictionaryConflict?: boolean; syncError?: string;
    // Validate at the display boundary: older servers can return a legacy shape.
    usage: unknown;
  };
  dictionaryEntries: DictionaryEntry[];
  dirty: boolean;
  lastError: string;
  language: string;
  languages: string[];
  mode: string;
  modes: string[];
  autostart: boolean;
  applicationVersion?: string;
  automaticUpdates?: boolean;
  updateStatus?: string;
  updateSupported?: boolean;
  updateBusy?: boolean;
  updateAvailable?: boolean;
  updateVersion?: string;
  historyEnabled: boolean;
  usageMetricsEnabled: boolean;
  historyRetentionDays: number | null;
  microphoneDevices: Option[];
  microphoneInventoryBusy: boolean;
  selectedMicrophoneId: string | null;
  microphoneStatus: string;
  microphoneStatusKind?: "ok" | "info" | "warning" | "error";
  microphoneTestBusy: boolean;
  microphoneTestLevel: number;
  microphoneTestStatus: string;
  recordingControls: RecordingControls;
  dictationCleanupLevel?: DictationCleanupLevel | "";
  dictationWritingStyle?: WritingStyle | "";
  writingStyleRefinementAllowed?: boolean;
  dictationCleanupRefinementAllowed?: boolean;
  dictationReviewStatus?: "disabled" | "missing_model" | "not_configured" | "unavailable" | "ready";
  selectedScope: string;
  routeProviderId: string;
  routeModelId: string;
  routeServiceTier?: string;
  routeModelOptions: Option[];
  routeModelStatus: string;
  routePrompt: string;
  routeEnabled: boolean;
  routeCustomEndpoint: string;
  providers: Option[];
  routeProviders: Option[];
  selectedProviderId: string;
  providerDisplayName: string;
  providerHasApiKey: boolean;
  providerBaseUrl: string;
  providerDirty: boolean;
  providerBusy: boolean;
  providerStatus: string;
  providerError: string;
  providerSupportsCustomEndpoint: boolean;
  localProfiles: string[];
  localModelIds?: string[];
  supportedSpeechModels?: string[];
  localModelDescription?: string;
  localSupportsGpu?: boolean;
  localProfileIndex: number;
  localDevices: string[];
  localDeviceIndex: number;
  localAsrStatus: string;
  localAsrDetail: string;
  localAsrProgress: number;
  localAsrBusy: boolean;
  localAsrCanInstall: boolean;
  localAsrRequirementsList: string[];
  localStreaming: boolean;
  localAsrCloudRefinement: boolean;
  localBenchmarkBusy: boolean;
  localBenchmarkDetail: string;
  localSpeed?: { modelId?: string; elapsedMs?: number; sampleSeconds?: number; count?: number; incomplete?: boolean; alternative?: string; gainPercent?: number; error?: boolean };
  hotkeyCaptureAction: string;
  dictationPermissions?: { accessibility?: "allowed" | "settings" | "request"; microphone?: "allowed" | "settings" | "request" | "pending" };
  inputMonitoringStatus?: "" | "request" | "settings" | "allowed";
  nativeHotkeyCapture?: { active?: boolean; serial?: number; shortcut?: HotkeyDefinition };
  hotkeyUnavailable?: string[];
  /** The dictation blocker that the pill shows, as a message key and a Settings page. */
  recordingSetup?: { message?: string; page?: string };
  hotkeyActions: {
    id: string;
    label: string;
    display: string;
    key?: string;
    definition: { display: string };
  }[];
}

// Argument tuples keep every frontend call checked without changing the pipe protocol.
export type SettingsArguments = {
  saveTextAction: [action: TextActionWrite, context: string, expectedRevision: string];
  deleteTextAction: [actionId: string, context: string, expectedRevision: string];
  saveTextActionProfile: [profile: TextActionProfileWrite, context: string, expectedRevision: string, catalogRequestKey?: string];
  duplicateTextAction: [actionId: string, context: string, expectedRevision: string];
  loadTextActionProfileModels: [profileId: string, providerId: string, customEndpoint: string, context: string, expectedRevision: string, requestId: string];
  refreshTextActionProfileModels: [profileId: string, providerId: string, customEndpoint: string, context: string, expectedRevision: string, requestId: string];
  cancelTextActionProfileModels: [];
  setAfterDictationTextAction: [actionId: string, language: string, context: string, expectedRevision: string];
  previewTextAction: [actionId: string, sampleText: string, context: string, actionRevision: number, language: string];
  beginTextActionHotkeyCapture: [context: string];
  endTextActionHotkeyCapture: [];
  cancelTextActionPreview: [];
  refreshTextActions: [];
  practiceCommand: [action: "open" | "close" | "done" | "start" | "stop" | "cancel" | "test-shortcut" | "leave-shortcut" | "finish-shortcut"];
  computerCommand: [action: "enable" | "pair" | "stop" | "revoke" | "durable" | "name" | "close", value: string];
  personalSetupCommand: [action: "interface_language" | "recommend" | "prepare_speech" | "configure" | "connect_opencode" | "complete" | "cancel" | "reset_text_choice" | "cuda_license", value: string];
  completeOnboarding: [mode: "account" | "byok" | "local" | "meetings" | "cloud-settings" | "cloud-practice", key: string];
  accountCommand: [action: string, value: string];
  chatgptCommand: [action: ChatGPTAction, value: string];
  deleteHistoryEntry: [id: string, context: string];
  clearHistory: [context: string];
  snapshot: [];
  refreshLibrary: [context: string];
  setLanguage: [value: string];
  setSnippets: [entries: Snippet[], context: string, expectedEntries?: Snippet[]];
  setDictionaryEntries: [entries: DictionaryEntry[], context?: string, expectedEntries?: DictionaryEntry[]];
  setMode: [value: string];
  setDictationCleanupLevel: [value: DictationCleanupLevel | ""];
  setDictationWritingStyle: [value: WritingStyle | ""];
  setDictationPostProcessing: [mode: string, actionId: string, language: string, context: string, revision: string];
  setAutostart: [value: boolean];
  setAutomaticUpdates: [value: boolean];
  checkForUpdates: [];
  installUpdate: [];
  setHistoryEnabled: [value: boolean];
  setUsageMetricsEnabled: [value: boolean];
  setHistoryRetentionDays: [value: number | null];
  selectMicrophone: [id: string];
  refreshMicrophones: [];
  testMicrophone: [];
  stopMicrophoneTest: [];
  setRecordingControls: [value: RecordingControls];
  setRecordingVadEnabled: [value: boolean];
  selectWorkflow: [scope: string];
  setRouteProviderId: [id: string];
  setRouteModelId: [id: string];
  loadRouteModels: [];
  refreshRouteModels: [];
  setRoutePrompt: [value: string];
  setRouteEnabled: [value: boolean];
  setRouteCustomEndpoint: [value: string];
  selectProvider: [id: string];
  setProviderApiKey: [value: string];
  setProviderBaseUrl: [value: string];
  validateProvider: [];
  selectLocalProfile: [index: number];
  selectLocalDevice: [index: number];
  installLocalAsr: [];
  cancelLocalAsr: [];
  refreshLocalAsr: [];
  setLocalStreaming: [value: boolean];
  setLocalAsrCloudRefinement: [value: boolean];
  setHotkey: [action: string, definition: { modifiers: string[]; key: string }];
  dictationPermissionCommand: [action: "check" | "accessibility" | "microphone"];
  openRecordingSetup: [];
  inputMonitoringCommand: [action: "check" | "request" | "open"];
  beginHotkeyCapture: [action: string];
  cancelHotkeyCapture: [];
  resetHotkey: [action: string];
  resetAllHotkeys: [];
  clearProvider: [];
  removeLocalAsr: [];
  useLocalAsr: [];
  cancelLocalMeasurement: [];
  compareLocalModels: [];
  save: [context?: string];
  load: [];
  savePreference: [method: PreferenceMethod, args: unknown[]];
  setMeetingPrompts: [prompts: MeetingPromptSetting[]];
  saveLibraryPreference: [library: "dictionary" | "snippets", identity: DictionaryEntry | Snippet, field: "enabled" | "case_sensitive", value: boolean, context: string];
};
export type SettingsMethod = keyof SettingsArguments;

export const preferenceMethods = [
  "setDictationWritingStyle",
  "setDictationCleanupLevel",
  "setMode", "setLanguage", "setAutostart", "setHistoryEnabled", "setAutomaticUpdates",
  "setUsageMetricsEnabled",
  "selectMicrophone", "setRouteProviderId", "setRouteModelId", "setRouteEnabled",
  "setOpenCodeRouteModel",
  "setLocalStreaming", "setLocalAsrCloudRefinement", "setHotkey",
  "resetHotkey", "resetAllHotkeys", "useLocalAsr", "setRecordingVadEnabled",
  "setMeetingPrompts",
] as const;
export type PreferenceMethod = typeof preferenceMethods[number] | "setRouteServiceTier";
export type SettingsCall = <M extends SettingsMethod>(method: M, ...args: SettingsArguments[M]) => Promise<Settings>;

export class SettingsOperationError extends Error {
  readonly snapshot: Settings;
  constructor(message: string, snapshot: Settings) { super(message); this.snapshot = snapshot; }
}

const textActionWrites = new Set<SettingsMethod>([
  "setDictationPostProcessing",
  "saveTextAction", "deleteTextAction", "duplicateTextAction", "saveTextActionProfile", "setAfterDictationTextAction",
]);
async function invokeSettings<M extends SettingsMethod>(method: M, args: SettingsArguments[M]): Promise<Settings> {
  const patches: Partial<Settings>[] = [];
  let wake: (() => void) | undefined;
  const unsubscribe = electron()?.subscribe(message => {
    if (message.event === "settings") { patches.push(message.state as Partial<Settings>); wake?.(); }
  });
  let snapshot: Settings | undefined;
  try {
    snapshot = await invoke<Settings>({ method, args });
    const key = method === "refreshTextActions" ? "textActionRefresh" : textActionWrites.has(method) ? "textActionMutation" : null;
    if (!key || !snapshot[key]) return snapshot;
    const generation = snapshot[key].generation;
    while (snapshot[key]?.busy) {
      let delta: Partial<Settings>;
      if (!patches.length) await new Promise<void>((resolve, reject) => {
        const timer = setTimeout(() => { wake = undefined; reject(new Error("Clarify did not respond")); }, 15000);
        wake = () => { clearTimeout(timer); wake = undefined; resolve(); };
      });
      delta = Object.assign({}, ...patches.splice(0));
      snapshot = { ...snapshot, ...delta };
      if (snapshot[key]?.generation !== generation) throw new Error(t("A operação de ações mudou. Atualize e tente novamente."));
    }
    if (snapshot[key]?.status !== "succeeded") throw new Error(snapshot[key]?.error || t("Não foi possível concluir a alteração das ações."));
    return snapshot;
  } catch (error) {
    if (snapshot) throw new SettingsOperationError(error instanceof Error ? error.message : String(error), snapshot);
    throw error;
  } finally { unsubscribe?.(); }
}

let queue: Promise<unknown> = Promise.resolve();
function enqueue<T>(operation: () => Promise<T>): Promise<T> {
  const next = queue.then(operation);
  queue = next.catch(() => undefined);
  return next;
}
function queuedCall<T>(method: string, args: unknown[]): Promise<T> {
  return enqueue(() => invoke<T>({ method, args }));
}
// Reserve the connection for the complete operation. A poll or another action
// cannot change workflow/account scope between staging and persistence.
export function settingsTransaction<T>(operation: (call: SettingsCall) => Promise<T>): Promise<T> {
  return enqueue(() => operation((method, ...args) => invokeSettings(method, args)));
}
export const getHistoryPage = (context: string, cursor = "", query = "") => queuedCall<HistoryPageResult>("getHistoryPage", [context, cursor, query]);
export const getHistoryTextPart = (context: string, id: string, offset: number, field: HistoryTextField = "text") => queuedCall<HistoryTextPart>("getHistoryTextPart", [context, id, offset, field]);
export type HistoryCorrectionReply = {
  status?: "preview" | "already_exists" | "saved" | "saved_without_undo" | "undone" | "undo_unavailable" | "cancelled";
  token?: string; heard?: string; entry?: DictionaryEntry; receipt?: string; canUndo?: boolean; error?: string;
};
export const historyCorrection = (action: "preview" | "confirm" | "undo" | "status" | "cancel", payload: Record<string, string>, isCurrent: () => boolean = () => true) => enqueue(async () => {
  if (!isCurrent()) return null;
  return invoke<HistoryCorrectionReply>({ method: "historyCorrection", args: [action, payload] });
});
export const copyHistoryText = (scope: HistoryScope, id: string, field: HistoryTextField, isCurrent: () => boolean) => enqueue(async () => {
  // Navigation/search cancellation can happen while waiting for the pipe.
  if (!isCurrent()) return null;
  return invoke<HistoryScope & { id: string }>({ method: "copyHistoryText", args: [scope.context, id, field, scope.revision] });
});
export const copyTextActionPreview = (context: string, generation: number, isCurrent: () => boolean) => enqueue(async () => {
  if (!isCurrent()) return null;
  return invoke<Settings>({ method: "copyTextActionPreview", args: [context, generation] });
});
export const getDiagnostics = () => queuedCall<string>("getDiagnostics", []);
// Wait for pending saves but keep the queue available for playback while the dialog is open.
export const exportHistory = (scope: HistoryScope, format: "txt" | "md" | "json") =>
  queue.then(() => invoke<boolean>({ method: "exportHistory", args: [scope.context, scope.revision, format] }));
// Pairing images contain a bootstrap credential. Keep them out of Settings state.
export const getComputerPairing = () => queuedCall<{ image?: string; expiresAt?: number }>("getComputerPairing", []);
export function call<M extends SettingsMethod>(
  method: M,
  ...args: SettingsArguments[M]
): Promise<Settings> {
  return enqueue(() => invokeSettings(method, args));
}

export type RecoveryRecording = { id: string; timestamp: number; bytes: number; duration?: number; status?: "saved" | "processing" | "failed" | "complete"; history_id?: string; use_original?: boolean };
export const recordingRecovery = (action: "list" | "delete" | "reprocess" | "undo", token = "") =>
  queuedCall<{ entries?: RecoveryRecording[]; started?: boolean }>("recordingRecovery", [action, token]);

export async function getRecordingAudio(id: string, signal: AbortSignal): Promise<Blob> {
  const parts: Uint8Array<ArrayBuffer>[] = [];
  let offset = 0, signature = "", total = -1;
  do {
    if (signal.aborted) throw new DOMException("Aborted", "AbortError");
    const chunk = await queuedCall<{ data: string; offset: number; total: number; signature: string }>("recordingRecoveryAudio", [id, offset]);
    if (signal.aborted) throw new DOMException("Aborted", "AbortError");
    if (offset !== chunk.offset || (signature && signature !== chunk.signature) || (total >= 0 && total !== chunk.total)) throw new Error("Recording changed");
    signature = chunk.signature; total = chunk.total;
    const binary = atob(chunk.data);
    if (!binary.length && offset < total) throw new Error("Recording unavailable");
    parts.push(Uint8Array.from(binary, character => character.charCodeAt(0)));
    offset += binary.length;
  } while (offset < total);
  return new Blob(parts, { type: "audio/wav" });
}

export const beginRecordingPlayback = (id: string) => queuedCall<string>("beginRecordingPlayback", [id]);
export const endRecordingPlayback = (lease: string) => queuedCall<boolean>("endRecordingPlayback", [lease]);
