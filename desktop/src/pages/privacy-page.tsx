import { useEffect, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";
import { t } from "../i18n";
import type { SettingsPageProps } from "../settings/use-settings";
import { Button, Confirm, Field, Notice, Section, TextArea, Toggle } from "../components/ui";
import { Menu, MenuItem, MenuPopup, MenuTrigger } from "../components/primitives/menu";
import { exportHistory, getDiagnostics, type HistoryScope } from "../settings/bridge";

function HistoryExport({ scope, unsaved }: { scope: HistoryScope; unsaved: boolean }) {
  const [status, setStatus] = useState<"idle" | "saving" | "saved" | "failed">("idle");
  const save = async (format: "txt" | "md" | "json") => {
    if (unsaved || status === "saving") return;
    setStatus("saving");
    try { setStatus(await exportHistory(scope, format) ? "saved" : "idle"); }
    catch { setStatus("failed"); }
  };
  return <Notice action={<Menu>
    <MenuTrigger disabled={unsaved || status === "saving"} render={<Button loading={status === "saving"} />}>
      {t("history_export")}<ChevronDown size={14} aria-hidden="true" />
    </MenuTrigger>
    <MenuPopup>
      <MenuItem onClick={() => void save("txt")}>TXT</MenuItem>
      <MenuItem onClick={() => void save("md")}>Markdown</MenuItem>
      <MenuItem onClick={() => void save("json")}>JSON</MenuItem>
    </MenuPopup>
  </Menu>}>
    {unsaved ? t("history_export_unsaved") : status === "failed" ? t("history_export_failed")
      : status === "saved" ? t("history_export_saved") : t("history_export_hint")}
  </Notice>;
}

function Diagnostics() {
  const [report, setReport] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef(false);
  const generate = async () => {
    if (pending.current) return;
    pending.current = true;
    setBusy(true);
    setError("");
    setReport("");
    try { setReport(await getDiagnostics()); }
    catch { setError(t("Não foi possível gerar o diagnóstico. Tente novamente.")); }
    finally { pending.current = false; setBusy(false); }
  };
  const download = () => {
    const url = URL.createObjectURL(new Blob([report], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "clarify-diagnostics.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  };
  return <Section data-setting="diagnostics" title={t("Diagnóstico")}>
    <Notice action={<Button loading={busy} onClick={() => void generate()}>{t("Gerar diagnóstico")}</Button>}>
      {t("Gere um arquivo com versão, ambiente e erros técnicos. Revise antes de compartilhar. Nada é enviado automaticamente.")}
    </Notice>
    {error && <p role="alert" className="error">{error}</p>}
    {report && <>
      <TextArea aria-label={t("Conteúdo do diagnóstico")} readOnly rows={8} value={report} />
      <Button onClick={download}>{t("Salvar diagnóstico")}</Button>
    </>}
  </Section>;
}

export function PrivacyPage({ controller }: SettingsPageProps) {
  const { state, run, retention, setRetention, navigate } = controller;
  const context = state.historyState?.context || "";
  const [confirmation, setConfirmation] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);
  const pending = useRef(false);
  useEffect(() => setConfirmation(null), [context]);
  const clear = async () => {
    if (!confirmation || confirmation !== context || pending.current) return;
    pending.current = true;
    setDeleting(true);
    try { if (await run("clearHistory", confirmation)) setConfirmation(value => value === confirmation ? null : value); }
    finally { pending.current = false; setDeleting(false); }
  };
  const managed = !!(state.accountState?.managed || state.accountState?.signedIn);
  const scope = t(managed
    ? "Account transcripts are cleared on all synced devices. Local transcripts are cleared on this computer. Saved audio stays here."
    : "This clears transcript text on this computer. Saved audio stays here.");
  return <><Section title={t("Histórico")}>
    {managed ? <Notice action={<Button variant="text" onClick={() => void navigate("history")}>{t("Abrir histórico")}</Button>}>
      {t("O histórico está vinculado à sua conta.")}
    </Notice> : <>
      <Toggle title={t("Salvar histórico")} hint={t("Mantenha suas transcrições neste computador.")}
        checked={state.historyEnabled} onChange={value => void run("setHistoryEnabled", value)} />
      {state.historyEnabled && <Field title={t("Retenção do histórico")}
        hint={t("Em dias. Deixe vazio para não definir um prazo.")} type="number" min="0" max="3650"
        value={retention} onChange={event => setRetention(event.target.value)} />}
      {state.historyEnabled && state.historyState?.context && <HistoryExport key={context} scope={state.historyState}
        unsaved={retention !== String(state.historyRetentionDays ?? "")} />}
    </>}
    <Notice action={<Button variant="destructive" disabled={!context || deleting} onClick={() => setConfirmation(context)}>{t("Clear transcript text")}</Button>}>
      {scope}
    </Notice>
    <Confirm open={confirmation !== null && confirmation === context} onOpenChange={open => { if (!open && !pending.current) setConfirmation(null); }}
      title={t("Clear transcript text")} description={scope}>
      <Button autoFocus disabled={deleting} onClick={() => setConfirmation(null)}>{t("Cancelar")}</Button>
      <Button variant="destructive" disabled={deleting || confirmation !== context} onClick={() => void clear()}>{t("Clear transcript text")}</Button>
    </Confirm>
  </Section>
  <Section title={t("Estatísticas de uso")}>
    <Toggle title={t("Compartilhar dados de uso")}
      hint={t("O Railway registra seu IP por até 90 dias. O Clarify envia estatísticas de uso, erros e tempo de espera por modelo, sem áudio, texto ou ID da conta.")}
      checked={state.usageMetricsEnabled} onChange={value => void run("setUsageMetricsEnabled", value)} />
  </Section><Diagnostics /></>;
}
