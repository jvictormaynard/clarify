import { moveButtonFocus } from "./button-navigation";
import { useLayoutEffect, useRef } from "react";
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
import { Button, Picker } from "./ui";
import { Dialog, DialogPopup, DialogTitle, DialogDescription, DialogFooter } from "./primitives/dialog";

function GeneralSettings({ controller }: SettingsPageProps) {
  return <><ShortcutsPage recordingOnly controller={controller} /><DictationPage controller={controller} /></>;
}

const sections = { dictation: GeneralSettings, general: GeneralPage, devices: DevicesPage, models: ModelsPage, privacy: PrivacyPage, account: AccountPage, about: GeneralPage };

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
    if (section === "models" && c.modelsView.tab !== "overview") content.current.querySelector<HTMLElement>(".model-heading h3")?.focus();
  }, [section, c.modelsView.tab]);
  const Page = sections[section];
  const options = getSettingsSections().filter(item => item.id !== "about");
  const info = options.find(item => item.id === section)!;
  const dirty = c.hasSettingsDrafts();
  return <Dialog open={c.settingsOpen} onOpenChange={open => { if (!open) c.requestCloseSettings(); }}>
    <DialogPopup className="settings-dialog max-w-[960px] w-[min(960px,calc(100vw-2rem))]" bottomStickOnMobile={false} finalFocus={returnFocus}
      initialFocus={() => c.modelsView.tab === "review" && section === "models"
        ? content.current?.querySelector<HTMLElement>(".model-heading h3") : undefined}>
      <DialogTitle className="sr-only">{t("Configurações")}</DialogTitle>
      <DialogDescription className="sr-only">{t("Preferências, modelos, atalhos e conta do Clarify.")}</DialogDescription>
      <div className="settings-dialog-layout">
        <nav onKeyDown={event => moveButtonFocus(event)} className="settings-dialog-navigation" aria-label={t("Seções das configurações")}>
          <span className="settings-dialog-label" aria-hidden="true">{t("Configurações")}</span>
          <div className="settings-switcher">
            <Picker label={t("Seções das configurações")} options={options} value={section} onChange={value => {
              const target = options.find(item => item.id === value);
              if (target) void c.navigate(target.id);
            }} />
          </div>
          {options.map(({ id, label, icon: Icon }) =>
            <button key={id} type="button" className="navigation-item" aria-label={label} title={label}
              aria-current={section === id ? "page" : undefined} onClick={() => void c.navigate(id)}>
              <Icon size={16} aria-hidden /><span>{label}</span>
            </button>)}
        </nav>
        <div className="settings-dialog-content" ref={content}>
          <header className="settings-page-header"><h2>{info.label}</h2></header>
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
