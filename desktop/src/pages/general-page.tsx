import { useState } from "react";
import { interfaceLanguages } from "../settings/interface-languages";
import { isMacDesktop } from "../platform";
import { t } from "../i18n";
import type { SettingsPageProps } from "../settings/use-settings";
import { Button, Picker, Row, Section, Toggle } from "../components/ui";
export function GeneralPage({ controller }: SettingsPageProps) {
  const { state, run } = controller;
  const [copied, setCopied] = useState(false);
  const macDesktop = isMacDesktop();
  return (
    <>
      <Section>
        <Row title={t("App language")}>
          <Picker literalLabels label={t("App language")} value={state.uiLanguage || "en"}
            options={interfaceLanguages}
            disabled={controller.busy} onChange={value => void run("personalSetupCommand", "interface_language", JSON.stringify({ interfaceLanguage: value }))} />
        </Row>
        {!macDesktop && (
          <Toggle
            setting="startup"
            title={t("Iniciar com o Windows")}
            hint={t("Deixe o Clarify pronto quando você precisar.")}
            checked={state.autostart}
            onChange={(v) => void run("setAutostart", v)}
          />
        )}
      </Section>
      {!macDesktop && state.applicationVersion && (
        <Section data-setting="updates" title={t("Atualizações")}>
          <Toggle
            title={t("Atualização automática")}
            hint={t("Baixe e instale novas versões em segundo plano. O Clarify reinicia após concluir suas tarefas e fechar os Settings.")}
            checked={!!state.automaticUpdates}
            onChange={(value) => void run("setAutomaticUpdates", value)}
          />
          <Row
            title={t("Atualizações")}
            hint={
              (state.updateStatus && t(state.updateStatus)) ||
              t("Com a atualização automática desativada, o menu do Clarify avisa quando há uma nova versão.")
            }
          >
            <Button
              type="button"
              className="w-full"
              disabled={!state.updateSupported || state.updateBusy}
              onClick={() => void run(state.updateAvailable ? "installUpdate" : "checkForUpdates")}
            >{state.updateAvailable
              ? t("Instalar atualização {v0}", { v0: state.updateVersion || "" })
              : t("Verificar atualizações")}</Button>
          </Row>
        </Section>
      )}
      <Section data-setting="about" title={t("Sobre")}>
        <Row title={`Clarify · ${state.applicationVersion || "—"}`}>
          <Button disabled={!state.applicationVersion} onClick={async () => {
            try { await navigator.clipboard.writeText(state.applicationVersion ?? ""); setCopied(true); }
            catch { controller.setError(t("Não foi possível copiar o texto.")); }
          }}>{t(copied ? "Copiado." : "Copy version")}</Button>
        </Row>
      </Section>
    </>
  );
}
