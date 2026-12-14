import { RotateCcw } from "lucide-react";
import { ShortcutButton } from "../components/shortcut-button";
import { electron } from "../platform";
import { t } from "../i18n";
import type { SettingsPageProps } from "../settings/use-settings";
import { Button, Row, Section } from "../components/ui";
import { shortcutKeyName } from "../settings/display-labels";

export function ShortcutsPage({ controller }: SettingsPageProps) {
  return <>
    <ShortcutGroup controller={controller} recordingOnly />
    <ShortcutGroup controller={controller} recordingOnly={false} />
  </>;
}

function ShortcutGroup({ controller, recordingOnly }: SettingsPageProps & { recordingOnly: boolean }) {
  const { state, run, setCapture, setConfirmAction } = controller;
  return (
    <Section title={recordingOnly ? t("Atalho de ditado") : t("Atalhos do aplicativo")}>
      {!recordingOnly && !!state.hotkeyUnavailable?.length && <p className="hint" role="status">
        {t("Atalhos indisponíveis ({v0})", {v0: state.hotkeyUnavailable.map(item => item.split("+").map(shortcutKeyName).join("+")).join(", ")})}
      </p>}
      {state.hotkeyActions.filter(item => (item.id === "recording_hotkey") === recordingOnly && !["rewrite_hotkey", "translation_hotkey"].includes(item.id)).map((item) => (
        <Row key={item.id}
          title={t(item.id === "toggle_visibility" && electron() ? "Expandir / recolher dock" : item.label)}
          hint={item.id === "recording_hotkey" ? t("dictation_shortcut_hint") : undefined}>
          <div className="inline-actions">
            <ShortcutButton label={t(item.label)} display={item.display || item.definition?.display}
              onClick={event => setCapture(item.id, event.currentTarget)} />
            <Button
              variant="quiet"
              size="icon"
              aria-label={t("Restaurar {name}", { name: item.label })}
              title={t("Restaurar")}
              onClick={() => void run("resetHotkey", item.id)}
            ><RotateCcw aria-hidden="true" /></Button>
          </div>
        </Row>
      ))}
      {!recordingOnly && <Button
        variant="text"
        onClick={() => setConfirmAction("resetAllHotkeys")}
      >{t("Restaurar atalhos padrão")}</Button>}
    </Section>
  );
}
