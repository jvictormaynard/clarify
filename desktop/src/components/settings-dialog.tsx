import { SettingsIndex, type SettingsDestination } from "./settings-index";
import { useLayoutEffect, useRef, useState } from "react";
import { t } from "../i18n";
import type { SettingsPageProps } from "../settings/use-settings";
import { getSettingsSections } from "../settings/navigation";
import { DictationPage } from "../pages/dictation-page";
import { GeneralPage } from "../pages/general-page";
import { ModelsPage } from "../pages/models-page";
import { ShortcutsPage } from "../pages/shortcuts-page";
import { PrivacyPage } from "../pages/privacy-page";
import { AccountPage } from "../pages/account-page";
import { DevicesPage } from "../pages/devices-page";
import { SettingsError } from "./settings-error";
import { Button } from "./ui";
import { Dialog, DialogPopup, DialogTitle, DialogDescription, DialogFooter } from "./primitives/dialog";

const sections = { dictation: DictationPage, shortcuts: ShortcutsPage, general: GeneralPage, devices: DevicesPage, models: ModelsPage, privacy: PrivacyPage, account: AccountPage, about: GeneralPage };

export function SettingsDialog({ controller: c, returnFocus }: SettingsPageProps & { returnFocus: () => HTMLButtonElement | null }) {
  const section = c.settingsSection;
  const previousTask = useRef(c.modelsView.tab);
  const content = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!content.current) return;
    content.current.scrollTop = 0;
    if (section === "models" && c.modelsView.tab === "overview" && previousTask.current !== "overview")
      content.current.querySelector<HTMLButtonElement>(`[data-model-task="${previousTask.current}"]`)?.focus();
    previousTask.current = section === "models" ? c.modelsView.tab : "overview";
    if (section === "models" && c.modelsView.tab !== "overview") content.current.querySelector<HTMLElement>(".model-heading h2")?.focus();
  }, [section, c.modelsView.tab]);
  const Page = sections[section];
  const info = getSettingsSections().find(item => item.id === section)!;
  const [jump, setJump] = useState<SettingsDestination>();
  useLayoutEffect(() => {
    if (!jump) return;
    setJump(undefined);
    if (!content.current || section !== jump.section) return;
    if (jump.tab) {
      content.current.scrollTop = 0;
      content.current.querySelector<HTMLElement>(".model-heading h2")?.focus();
      return;
    }
    const target = jump.anchor && content.current.querySelector<HTMLElement>(`[data-setting="${jump.anchor}"]`);
    const control = "button:not(:disabled), input:not(:disabled)";
    const focus = target ? target.matches(control) ? target : target.querySelector<HTMLElement>(control) : null;
    (focus ?? content.current.querySelector<HTMLElement>(".settings-page-header h2"))?.focus({ preventScroll: true });
    if (target) target.scrollIntoView({ block: "nearest" });
    else content.current.scrollTop = 0;
  }, [jump, section]);
  const dirty = c.hasSettingsDrafts();
  return <Dialog open={c.settingsOpen} onOpenChange={open => { if (!open) c.requestCloseSettings(); }}>
    <DialogPopup className="settings-dialog max-w-[960px] w-[min(960px,calc(100vw-2rem))]" bottomStickOnMobile={false} finalFocus={returnFocus}
      initialFocus={() => c.modelsView.tab === "review" && section === "models"
        ? content.current?.querySelector<HTMLElement>(".model-heading h2") : undefined}>
      <DialogTitle className="sr-only">{t("Configurações")}</DialogTitle>
      <DialogDescription className="sr-only">{t("Preferências, modelos, atalhos e conta do Clarify.")}</DialogDescription>
      <div className="settings-dialog-layout">
        <SettingsIndex controller={c} onSelect={(target, fromSearch) => {
          if (fromSearch) setJump(target);
          if (target.tab) void c.openModelsTab(target.tab);
          else void c.navigate(target.section);
        }} />
        <div className="settings-dialog-content" ref={content}>
          {(section !== "models" || c.modelsView.tab === "overview") &&
            <header className="settings-page-header"><h2 tabIndex={-1}>{info.label}</h2></header>}
          <SettingsError controller={c} />
          {c.state.onboardingPracticePending && c.state.personalSetupState?.cloudSpeechSetup && <div className="inline-actions">
            <span>{t("setup_cloud_speech_title")}</span>
            <Button variant="text" disabled={dirty || c.busy} onClick={async () => {
              if (await c.run("practiceCommand", "done")) c.requestCloseSettings();
            }}>{t("Finish later")}</Button>
          </div>}
          <div className="page-content"><Page controller={c} />
          </div>
        </div>
      </div>
      <span className="sr-only" role="status">{c.saved ? t("Alterações salvas") : ""}</span>
      {(dirty || c.settingsDismissRequested) && <DialogFooter>
        {c.settingsDismissRequested && <span className="settings-dialog-unsaved" role="status">{t("Há alterações não salvas nas configurações.")}</span>}
        {c.settingsDismissRequested && <Button variant="ghost" onClick={() => c.setSettingsDismissRequested(false)}>{t("Continuar editando")}</Button>}
        {dirty ? <>
          <Button variant="ghost" disabled={c.saving || c.discardingDrafts || c.routeLoading}
            onClick={() => void c.discardSettings(c.settingsDismissRequested)}>{t("Descartar")}</Button>
          {c.providerDirty ? <Button variant="primary"
            disabled={c.state.providerBusy || c.validatingProvider || c.selectingProvider || c.discardingDrafts}
            onClick={() => {
              if (section !== "models" || c.modelsView.tab !== "services") void c.openModelsTab("services");
              else { c.setSettingsDismissRequested(false); void c.validateProvider(); }
            }}>
            {section === "models" && c.modelsView.tab === "services" ? t("Validar e salvar chave") : t("Manage connections")} · {c.state.providerDisplayName}
          </Button> : <Button variant="primary" aria-label={t("Salvar alterações")} disabled={c.saving || c.discardingDrafts || c.routeLoading}
            onClick={() => void c.saveSettings(c.settingsDismissRequested)}>{t("Salvar")}</Button>}
        </> : <Button onClick={c.requestCloseSettings}>{t("Concluído")}</Button>}
      </DialogFooter>}
    </DialogPopup>
  </Dialog>;
}
