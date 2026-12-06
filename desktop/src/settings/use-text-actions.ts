import { isMacDesktop, shortcutKey } from "../platform";
import { copyTextActionPreview } from "./bridge";
import { useDraft } from "./use-draft";
import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type MouseEvent } from "react";
import { t } from "../i18n";
import type { Settings, SettingsArguments, SettingsMethod, TextAction, TextActionWrite, HotkeyDefinition } from "./bridge";
import { settingsValuesEqual } from "./state";

type Runner = <M extends SettingsMethod>(method: M, ...args: SettingsArguments[M]) => Promise<Settings | false>;
type Editor = {
  action: TextActionWrite; baseline: TextActionWrite | null; context: string; revision: string;
  savedRevision: number; isNew: boolean;
};
type ActionConflict = { action: TextAction | null; context: string; revision: string; actionId: string };
const writable = ({ revision: _revision, ...action }: TextAction): TextActionWrite => action;
const isDirty = (editor: Editor | null) => !!editor && !settingsValuesEqual(editor.action, editor.baseline);




export function useTextActions(state: Settings | undefined, run: Runner) {
  const current = useRef(state); current.current = state;
  const [editor, setEditor, editorRef] = useDraft<Editor | null>(null);
  const [error, setError] = useState("");
  const [saving, renderSaving] = useState(false);
  const savingRef = useRef(false);
  const [refreshing, renderRefreshing] = useState(false);
  const refreshingRef = useRef(false);
  const [conflict, setConflict, conflictRef] = useDraft<ActionConflict | null>(null);
  const [capturing, renderCapturing] = useState(false);
  const [captureStarting, setCaptureStarting] = useState(false);
  const capturingRef = useRef(false);
  const captureEnding = useRef(false);
  const captureEpoch = useRef(0);
  const modifier = useRef<string | null>(null);
  const [discardRequested, renderDiscardRequested] = useState(false);
  const dismissEpoch = useRef(0);
  const setDiscardRequested = (value: boolean) => { dismissEpoch.current += 1; renderDiscardRequested(value); };
  const [deleting, setDeleting] = useState<{ action: TextAction; context: string; revision: string } | null>(null);
  const opener = useRef<HTMLElement | null>(null);
  const clearError = useCallback(() => setError(""), []);
  const [using, setUsing] = useState(false);
  const [sample, renderSample] = useState("");
  const sampleRef = useRef(sample);
  const sampleLanguage = state?.language ?? "auto";
  const [preview, setPreview] = useState("");
  const [previewing, setPreviewing] = useState(false);
  const [copying, setCopying] = useState(false);
  const [copied, setCopied] = useState(false);
  const copyingRef = useRef(false);
  const previewRequest = useRef<{ actionId: string; revision: number; context: string; sample: string; generation?: number } | null>(null);
  const invalidatePreview = () => {
    const active = previewRequest.current;
    previewRequest.current = null; setPreview(""); setPreviewing(false); setCopied(false);
    if (active) void run("cancelTextActionPreview");
  };

  const cancelCapture = useCallback(async () => {
    captureEpoch.current += 1; modifier.current = null;
    if (!capturingRef.current) return true;
    if (captureEnding.current) return false;
    captureEnding.current = true;
    try {
      const result = await run("endTextActionHotkeyCapture");
      setCaptureStarting(false);
      if (!result) {
        renderCapturing(true); setError(t("Não foi possível restaurar os atalhos. Tente cancelar a captura novamente.")); return false;
      }
      capturingRef.current = false; renderCapturing(false);
      return true;
    } finally { captureEnding.current = false; }
  }, [run]);
  useEffect(() => {
    const hidden = () => { if (document.hidden) void cancelCapture(); };
    const blur = () => { if (isMacDesktop()) void cancelCapture(); };
    document.addEventListener("visibilitychange", hidden);
    window.addEventListener("blur", blur);
    return () => {
      document.removeEventListener("visibilitychange", hidden);
      window.removeEventListener("blur", blur);
    };
  }, [cancelCapture]);

  const open = (action?: TextAction, duplicate = false, use = false) => {
    const snapshot = current.current;
    if (!snapshot?.textActionContext || savingRef.current || refreshingRef.current) return;
    if (typeof document !== "undefined" && document.activeElement instanceof HTMLElement) opener.current = document.activeElement;
    invalidatePreview(); setUsing(use);
    const value = action ? writable(action) : {
      id: crypto.randomUUID(), name: "", prompt: "", kind: "custom" as const,
      enabled: true, processingProfileId: "default", shortcut: null,
    };
    const draft = duplicate ? { ...value, id: crypto.randomUUID(), name: t("Cópia de {name}", { name: value.name }), shortcut: null } : value;
    setEditor({ action: draft, baseline: duplicate ? null : value, context: snapshot.textActionContext,
      revision: snapshot.textActionsRevision ?? "", savedRevision: !action || duplicate ? 0 : action.revision, isNew: !action || duplicate });
    setError(""); setDiscardRequested(false); renderSample(""); sampleRef.current = "";
    setConflict(null);
    setPreview(""); setPreviewing(false); previewRequest.current = null;
  };
  const change = (patch: Partial<TextActionWrite>) => {
    const value = editorRef.current;
    if (!value) return;
    setEditor({ ...value, action: { ...value.action, ...patch } });
    setError(""); invalidatePreview();
  };
  const close = async (force = false) => {
    if (savingRef.current) return false;
    if (!force && isDirty(editorRef.current)) { setDiscardRequested(true); return false; }
    if (!await cancelCapture()) return false;
    setEditor(null); setDiscardRequested(false); setError("");
    setConflict(null);
    invalidatePreview(); return true;
  };
  const save = async (closeAfter = false) => {
    const captured = editorRef.current;
    if (!captured || !isDirty(captured)) return true;
    if (savingRef.current || capturingRef.current || refreshingRef.current || conflictRef.current) return false;
    if (captured.context !== current.current?.textActionContext) {
      setError(t("A conta ou o servidor mudou. Copie suas instruções antes de fechar este editor.")); return false;
    }
    if (!captured.action.name.trim() || captured.action.name.length > 80 || !captured.action.prompt.trim() ||
      new TextEncoder().encode(captured.action.prompt).length > 8192) {
      setError(t("Informe um nome de até 80 caracteres e instruções de até 8 KiB.")); return false;
    }
    const dismiss = dismissEpoch.current;
    savingRef.current = true; renderSaving(true); setError("");
    try {
      const result = await run("saveTextAction", captured.action, captured.context, captured.revision);
      if (!result) { setError(t("Não foi possível salvar a ação. Suas alterações foram mantidas.")); return false; }
      const saved = result.textActions?.find(action => action.id === captured.action.id);
      if (!saved || result.textActionContext !== captured.context) {
        setError(t("Não foi possível confirmar a ação salva. Suas alterações foram mantidas.")); return false;
      }
      const live = editorRef.current;
      if (live?.context === captured.context && live.action.id === captured.action.id) {
        setEditor({ ...live, baseline: writable(saved), action: live === captured ? writable(saved) : live.action,
          revision: result.textActionsRevision ?? "", savedRevision: saved.revision, isNew: false });
      }
      if (closeAfter && dismiss === dismissEpoch.current && !isDirty(editorRef.current)) {
        setEditor(null); previewRequest.current = null; setPreview("");
      }
      setDiscardRequested(false);
      return true;
    } finally { savingRef.current = false; renderSaving(false); }
  };
  const beginCapture = async () => {
    const value = editorRef.current;
    if (!value || capturingRef.current || value.context !== current.current?.textActionContext) return;
    const epoch = ++captureEpoch.current;
    capturingRef.current = true; setCaptureStarting(true); modifier.current = null;
    const result = await run("beginTextActionHotkeyCapture", value.context);
    if (epoch === captureEpoch.current) {
      setCaptureStarting(false);
      if (result) renderCapturing(true);
      else {
        capturingRef.current = false; setError(t("Não foi possível iniciar a captura do atalho."));
      }
    }
  };
  const applyShortcut = async (shortcut: HotkeyDefinition) => {
    change({ shortcut }); await cancelCapture();
  };
  const nativeCapture = state?.nativeHotkeyCapture;
  useEffect(() => {
    if (capturing && capturingRef.current && !captureEnding.current && nativeCapture?.shortcut && document.hasFocus() &&
      document.activeElement?.hasAttribute("data-native-hotkey-capture")) {
      void applyShortcut(nativeCapture.shortcut);
    }
  }, [nativeCapture, capturing]);
  const captureKey = async (event: KeyboardEvent<HTMLInputElement>) => {
    if (!capturingRef.current || captureEnding.current) return;
    if (isMacDesktop() && event.key === "Tab" && !event.ctrlKey && !event.altKey && !event.metaKey) return;
    event.preventDefault(); event.stopPropagation();
    if (event.key === "Escape") { await cancelCapture(); return; }
    if (event.repeat) return;
    const key = ({ Control: "CTRL", Alt: "ALT", Shift: "SHIFT", Meta: "WIN" } as Record<string, string>)[event.key];
    if (isMacDesktop() && (key || event.type === "keyup")) return;
    if (event.type === "keydown" && key) { modifier.current = event.key; return; }
    if (event.type === "keyup" && (!key || modifier.current !== event.key)) return;
    modifier.current = null;
    const modifiers = [...(event.ctrlKey ? ["ctrl"] : []), ...(event.altKey ? ["alt"] : []),
      ...(event.shiftKey ? ["shift"] : []), ...(event.metaKey ? ["win"] : [])];
    await applyShortcut({ key: key || shortcutKey(event),
      modifiers: modifiers.filter(value => value.toUpperCase() !== key) });
  };
  const captureMouse = async (event: MouseEvent<HTMLInputElement>) => {
    if (!capturingRef.current || captureEnding.current || isMacDesktop() || ![3, 4].includes(event.button)) return;
    event.preventDefault(); event.stopPropagation();
    await applyShortcut({ key: event.button === 3 ? "XBUTTON1" : "XBUTTON2",
      modifiers: [...(event.ctrlKey ? ["ctrl"] : []), ...(event.altKey ? ["alt"] : []),
        ...(event.shiftKey ? ["shift"] : []), ...(event.metaKey ? ["win"] : [])] });
  };
  const toggle = async (action: TextAction, enabled: boolean) => {
    const snapshot = current.current;
    if (!snapshot?.textActionContext || savingRef.current || refreshingRef.current) return;
    savingRef.current = true; renderSaving(true);
    try { await run("saveTextAction", { ...writable(action), enabled }, snapshot.textActionContext, snapshot.textActionsRevision ?? ""); }
    finally { savingRef.current = false; renderSaving(false); }
  };
  const requestDelete = (action: TextAction) => {
    const snapshot = current.current;
    if (snapshot?.textActionContext && !savingRef.current && !refreshingRef.current) {
      setError(""); setDeleting({ action, context: snapshot.textActionContext, revision: snapshot.textActionsRevision ?? "" });
    }
  };
  const confirmDelete = async () => {
    if (!deleting || savingRef.current || refreshingRef.current) return;
    savingRef.current = true; renderSaving(true);
    try {
      const result = await run("deleteTextAction", deleting.action.id, deleting.context, deleting.revision);
      if (result) setDeleting(null);
      else setError(t("Não foi possível excluir a ação. Atualize a lista e tente novamente."));
    } finally { savingRef.current = false; renderSaving(false); }
  };
  const refresh = async () => {
    if (savingRef.current || refreshingRef.current || capturingRef.current) return false;
    const captured = editorRef.current;
    refreshingRef.current = true; renderRefreshing(true); setError(""); invalidatePreview();
    try {
      const result = await run("refreshTextActions");
      if (!result) { setError(t("Não foi possível atualizar as ações. Seu rascunho foi mantido.")); return false; }
      const live = editorRef.current;
      if (captured && live?.action.id === captured.action.id && live.context === captured.context) {
        if (result.textActionContext !== captured.context) {
          setError(t("A conta ou o servidor mudou. Copie suas instruções antes de fechar este editor.")); return false;
        }
        const saved = result.textActions?.find(action => action.id === live.action.id);
        if ((!saved && live.isNew) || (saved && (settingsValuesEqual(writable(saved), live.baseline) || settingsValuesEqual(writable(saved), live.action)))) {
          setEditor({ ...live, baseline: saved ? writable(saved) : live.baseline,
            revision: result.textActionsRevision ?? "", savedRevision: saved?.revision ?? 0, isNew: !saved });
          setConflict(null);
        } else setConflict({ action: saved ?? null, context: captured.context, revision: result.textActionsRevision ?? "", actionId: live.action.id });
      }
      setDeleting(null);
      return true;
    } finally { refreshingRef.current = false; renderRefreshing(false); }
  };
  const resolveConflict = (useSaved: boolean) => {
    const changed = conflictRef.current, live = editorRef.current;
    if (!changed || !live || changed.context !== current.current?.textActionContext || changed.actionId !== live.action.id) return;
    if (useSaved && !changed.action) return;
    const saved = changed.action ? writable(changed.action) : null;
    setEditor({ ...live, action: useSaved ? saved! : saved ? live.action : { ...live.action, id: crypto.randomUUID() },
      baseline: saved, revision: changed.revision, savedRevision: changed.action?.revision ?? 0, isNew: !saved });
    setConflict(null); setError(""); invalidatePreview();
  };
  const setSample = (value: string) => {
    sampleRef.current = value; renderSample(value); invalidatePreview();
  };
  const setSampleLanguage = async (value: string) => {
    invalidatePreview();
    if (!await run("savePreference", "setLanguage", [value])) setError(t("Não foi possível salvar a preferência de saída. Tente novamente."));
  };
  const copyPreview = async () => {
    const request = previewRequest.current;
    if (!request || request.generation === undefined || !preview || copyingRef.current) return;
    const active = () => previewRequest.current === request && request.context === current.current?.textActionContext;
    copyingRef.current = true; setCopying(true); setCopied(false); setError("");
    try {
      const result = await copyTextActionPreview(request.context, request.generation, active);
      if (result && active()) setCopied(true);
    } catch { if (active()) setError(t("Não foi possível copiar. Tente novamente.")); }
    finally { copyingRef.current = false; setCopying(false); }
  };
  const test = async () => {
    const value = editorRef.current;
    if (!value || isDirty(value) || !sampleRef.current.trim() || previewing || current.current?.textActionPreview?.busy) return;
    const request: NonNullable<typeof previewRequest.current> = { actionId: value.action.id, revision: value.savedRevision, context: value.context, sample: sampleRef.current };
    previewRequest.current = request; setPreviewing(true); setError(""); setPreview(""); setCopied(false);
    const result = await run("previewTextAction", request.actionId, request.sample, request.context, request.revision, sampleLanguage || "auto");
    if (previewRequest.current !== request) return;
    if (!result) { setPreviewing(false); setError(t("Não foi possível testar a ação.")); return; }
    const outcome = result.textActionPreview;
    request.generation = outcome?.generation;
    if (!outcome?.busy) {
      setPreview(outcome?.text ?? ""); setError(outcome?.error ?? ""); setPreviewing(false);
    }
  };
  useEffect(() => {
    const request = previewRequest.current;
    if (request && (request.context !== state?.textActionContext ||
      state?.textActions?.find(action => action.id === request.actionId)?.revision !== request.revision)) invalidatePreview();
  }, [state?.textActionContext, state?.textActions]);
  useEffect(() => {
    const request = previewRequest.current, outcome = state?.textActionPreview;
    if (!request || request.generation === undefined || !outcome || outcome.generation !== request.generation ||
      outcome.busy || request.context !== state?.textActionContext || request.sample !== sampleRef.current) return;
    setPreview(outcome.text ?? ""); setError(outcome.error ?? ""); setPreviewing(false);
  }, [state?.textActionPreview, state?.textActionContext]);

  return { opener, using, use: (action: TextAction) => open(action, false, true), cancelPreview: invalidatePreview, editor, dirty: isDirty(editor), isDirty: () => isDirty(editorRef.current),
    error, clearError, saving, refreshing, refresh, conflict, resolveConflict, capturing, captureStarting, discardRequested, setDiscardRequested, open, change, close, save,
    beginCapture, cancelCapture, captureKey, captureMouse, toggle, deleting, requestDelete,
    cancelDelete: () => { if (!savingRef.current) { setDeleting(null); setError(""); } }, confirmDelete, sample, setSample, sampleLanguage, setSampleLanguage, preview, previewing, test, copyPreview, copying, copied };
}
