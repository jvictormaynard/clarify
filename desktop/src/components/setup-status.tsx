import { useEffect, useRef } from "react";
import { ArrowUpRight } from "lucide-react";
import { t, uiLanguage } from "../i18n";
import { electron } from "../platform";
import { recordingSetupText } from "../setup-labels";
import type { Settings } from "../settings/bridge";
import type { SettingsPageProps } from "../settings/use-settings";
import { shortcutKeyName } from "../settings/display-labels";
import { Button, Row, Section } from "./ui";

type Repair = "shortcuts" | "microphone" | "route" | "monitoring" | "dictation" | "accessibility";

export type SetupIssue = {
  id: string;
  title: string;
  hint?: string;
  action?: { label: string; external?: boolean; repair: Repair };
};

const shortcutText = (display: string) => display.split("+").map(shortcutKeyName).join(" + ");

/**
 * Everything that stops dictation now, in the order the user should fix it.
 * The route check is the pill's own check, so both always agree.
 */
export function setupIssues(state: Settings): SetupIssue[] {
  const issues: SetupIssue[] = [];
  const microphone = state.dictationPermissions?.microphone;
  if (microphone && microphone !== "allowed") {
    const opensSettings = microphone === "settings";
    issues.push({
      id: "microphone-permission",
      title: t("Captar sua voz"),
      hint: t("Usa o microfone quando você começa a ditar."),
      action: microphone === "pending" ? undefined : {
        label: t(opensSettings ? "Abrir Ajustes de Microfone" : "Permitir microfone"),
        external: opensSettings,
        repair: "microphone",
      },
    });
  }
  const route = state.recordingSetup;
  // A model check in progress has no page. It is not a problem yet.
  if (route?.message && route.page) {
    const service = route.page.startsWith("services:") && state.providers.find(item => item.id === route.page?.slice(9));
    issues.push({
      id: "route",
      // An unknown key from a newer engine still reads as a sentence.
      title: recordingSetupText(route.message) ?? recordingSetupText("recording_setup_unavailable") ?? "",
      action: { label: service ? t("Connect {service}", { service: service.label }) : recordingSetupText("recording_fix_setup") ?? t("Corrigir"), repair: "route" },
    });
  }
  const shortcut = state.hotkeyActions.find(action => action.id === "recording_hotkey");
  if (shortcut && state.hotkeyUnavailable?.includes(shortcut.display)) {
    const needsMacAccess = !!state.inputMonitoringStatus && state.inputMonitoringStatus !== "allowed";
    issues.push({
      id: "shortcut",
      title: t("setup_shortcut_unavailable", { shortcut: shortcutText(shortcut.display) }),
      hint: t(needsMacAccess ? "Reconhece seu atalho mesmo quando outro app está aberto." : "setup_shortcut_in_use"),
      action: needsMacAccess ? {
        label: t(state.inputMonitoringStatus === "settings" ? "Abrir Ajustes do Monitoramento de Entrada" : "Permitir atalhos globais"),
        external: state.inputMonitoringStatus === "settings",
        repair: "monitoring",
      } : { label: t("setup_change_shortcut"), repair: "shortcuts" },
    });
  }
  if (state.microphoneStatusKind === "error" && state.microphoneStatus) {
    issues.push({
      id: "microphone-device",
      title: t(state.microphoneStatus),
      action: { label: t("setup_choose_microphone"), repair: "dictation" },
    });
  }
  const accessibility = state.dictationPermissions?.accessibility;
  if (accessibility && accessibility !== "allowed") {
    issues.push({
      id: "accessibility",
      title: t("Colar o ditado em outros apps"),
      hint: t("setup_paste_hint"),
      action: {
        label: t("Abrir Ajustes de Acessibilidade"),
        external: true,
        repair: "accessibility",
      },
    });
  }
  return issues;
}

/** Shows what stops dictation on the home page, each with the one step that fixes it. */
export function SetupStatus({ controller }: SettingsPageProps) {
  const { state, run, navigate } = controller;
  const issues = setupIssues(state);
  const resolve = async (target: Repair) => {
    switch (target) {
      case "dictation":
      case "shortcuts": return navigate(target);
      case "route": return run("openRecordingSetup");
      case "microphone": return run("dictationPermissionCommand", "microphone");
      case "monitoring": return run("inputMonitoringCommand", state.inputMonitoringStatus === "settings" ? "open" : "request");
      case "accessibility": {
        const result = await run("dictationPermissionCommand", "accessibility");
        const desktop = electron();
        if (result && result.dictationPermissions?.accessibility !== "allowed" && desktop?.dragInstalledApp
          && await desktop.window("canDragInstalledApp").catch(() => false) === true) {
          await desktop.window("showPermissionGuide", { permission: "accessibility", locale: uiLanguage }).catch(() => {});
        }
      }
    }
  };
  const repair = useRef<string | null>(null);
  const first = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!repair.current || controller.settingsOpen || controller.busy || issues.some(item => item.id === repair.current)) return;
    repair.current = null;
    first.current?.focus();
  }, [controller.settingsOpen, controller.busy, issues]);
  if (!issues.length) return null;
  return <Section title={t("setup_attention_title")} labelled className="setup-status">
    <p className="hint">{t("setup_home_subtitle")}</p>
    {issues.map((issue, index) => <Row key={issue.id} title={issue.title} hint={issue.hint}>
      {issue.action
        ? <Button variant={index === 0 ? "primary" : "default"} disabled={controller.busy}
            ref={index === 0 ? first : undefined} onClick={() => { repair.current = issue.id; if (issue.action) void resolve(issue.action.repair); }}>
            {issue.action.label}{issue.action.external && <ArrowUpRight size={14} aria-hidden="true" />}
          </Button>
        : <span className="hint" role="status">{t("Aguardando o macOS…")}</span>}
    </Row>)}
  </Section>;
}
