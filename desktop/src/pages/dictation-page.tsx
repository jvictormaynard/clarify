import { PracticeEntry } from "../components/dictation-practice";
import { t } from "../i18n";
import type { SettingsPageProps } from "../settings/use-settings";
import {
  Button,
  Picker,
  Row,
  Section,
} from "../components/ui";
import { RecordingOptions } from "../components/recording-options";
import { recordingDraft } from "../settings/recording";

export function DictationPage({ controller }: SettingsPageProps) {
  const { state, run, recording, setRecording } = controller;
  return (
    <>
      <Section data-setting="microphone" title={t("Entrada de áudio")}>
        <Row title={t("Microfone")}>
          <Picker
            label={t("Microfone")}
            value={state.selectedMicrophoneId || ""}
            options={state.microphoneDevices.map((device) =>
              device.id ? device : { ...device, label: t("Padrão do sistema") },
            )}
            onChange={(v) => void run("selectMicrophone", v)}
            onRefresh={() => void run("refreshMicrophones")}
            busy={state.microphoneInventoryBusy}
          />
          <Button
            disabled={state.microphoneInventoryBusy}
            onClick={() =>
              void run(
                state.microphoneTestBusy
                  ? "stopMicrophoneTest"
                  : "testMicrophone",
              )
            }
          >
            {state.microphoneTestBusy ? t("Parar teste") : t("Testar microfone")}
          </Button>
        </Row>
        {state.microphoneTestBusy && <div className="mic-test">
          <div className="wave" aria-label={t("Nível do microfone")}>
            {Array.from({ length: 36 }, (_, i) => (
              <i
                key={i}
                style={{
                  height: `${3 + (state.microphoneTestLevel * (10 + 25 * Math.abs(Math.sin(i * 1.9))))}px`,
                }}
              />
            ))}
          </div>
        </div>}
        {state.microphoneInventoryBusy && <p className="hint" role="status">{t("Carregando…")}</p>}
        {state.microphoneTestStatus && (
          <p className="hint" role="status">
            {state.microphoneTestStatus === "Test stopped."
              ? t("Teste encerrado.")
              : t(state.microphoneTestStatus)}
          </p>
        )}
      </Section>
      <Section data-setting="recording" title={t("Controles de gravação")}>
        <RecordingOptions
          value={{ ...(recording ?? recordingDraft(state.recordingControls)), enabled: state.recordingControls.vad.enabled }}
          onChange={setRecording}
          onEnabledChange={(enabled) => void run("setRecordingVadEnabled", enabled)}
        />
      </Section>
      <PracticeEntry controller={controller} />
    </>
  );
}
