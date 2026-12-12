import "../styles/speech-advice.css";
import { AudioLines, Gauge } from "lucide-react";
import { t, uiLanguage } from "../i18n";
import type { PersonalSetupState } from "../settings/bridge";
import { speechModelOption } from "../settings/speech-models";
import type { SettingsPageProps } from "../settings/use-settings";
import { Button, Picker, Row } from "./ui";

type Recommendation = PersonalSetupState["recommendation"];

export function SpeechPriority({ value, disabled, onChange }: {
  value: string; disabled: boolean; onChange: (id: string) => void;
}) {
  return <Row title={t("Prioritize")}>
    <Picker label={t("Prioritize")} value={value} disabled={disabled} onChange={onChange}
      options={[
        { id: "balanced", label: t("Balanced") },
        { id: "accuracy", label: t("Accuracy") },
        { id: "speed", label: t("Speed") },
        { id: "live", label: t("Live text") },
      ]} />
  </Row>;
}

const reasons: Record<string, string> = {
  setup_recommend_gpu: "Uses your NVIDIA GPU",
  setup_recommend_parakeet: "Prioritizes accuracy on CPU",
  setup_recommend_granite: "Uses less memory",
  setup_recommend_base: "Small download",
  setup_recommend_live: "Shows text as you speak",
  setup_recommend_apple: "Live text on Apple silicon",
};

export function SpeechSelection({ label, recommendation, detail }: {
  label: string; recommendation?: Recommendation; detail?: string;
}) {
  const reason = recommendation && reasons[recommendation.reason];
  return <span className="speech-selection">
    <span className="speech-mark"><AudioLines aria-hidden className="size-6" /></span>
    <span className="speech-summary">
      <span className="speech-title">{label}
        {recommendation && !recommendation.lowDisk && <span>{t("setup_recommended")}</span>}
      </span>
      <span className="speech-meta">{[reason && t(reason), detail].filter(Boolean).join(" · ")}</span>
    </span>
  </span>;
}

export function SpeedCheck({ controller, setup = false }: SettingsPageProps & { setup?: boolean }) {
  const { state, run } = controller;
  const speed = state.localSpeed;
  const id = state.localModelIds?.[state.localProfileIndex];
  const live = id === "nemotron-3.5-streaming";
  const busy = state.localBenchmarkBusy;
  const measured = !!speed?.elapsedMs && !!speed.sampleSeconds && speed.modelId === id;
  const seconds = new Intl.NumberFormat(uiLanguage, { maximumFractionDigits: 2 });
  const other = state.localModelIds?.indexOf(speed?.alternative ?? "") ?? -1;
  const alternative = other >= 0 && speechModelOption(speed!.alternative!, state.localProfiles[other]!).label;
  if (state.localAsrStatus !== "installed") return null;
  return <div className="speed-check">
    <Gauge size={17} aria-hidden />
    <div role="status" aria-atomic="true">
      <strong>{busy ? t("Testing with sample audio…") : measured ? t("Tested on this computer") :
        speed?.error ? t("Speed check unavailable") : t("Transcription speed")}</strong>
      <p className="hint">{measured ? t("{sample} s of audio in {time} s", {
        sample: seconds.format(speed.sampleSeconds!), time: seconds.format(speed.elapsedMs! / 1000),
      }) : t("Uses a built-in sample. No microphone or downloads.")}</p>
      {measured && !!speed.count && !live && <p className="hint">{alternative ?
        t("{model} took {gain}% less time.", { model: alternative, gain: speed.gainPercent! }) :
        speed.incomplete ? t("Some models could not be tested.") : speed.count === 1 ? t("No other compatible model is installed.") : t("No other model was significantly faster.")}</p>}
    </div>
    {busy ? <Button variant="text" onClick={() => void run("cancelLocalMeasurement")}>{t("Cancelar medição")}</Button>
      : measured && alternative && !setup ? <Button onClick={() => void run("selectLocalProfile", other)}>{t("View model")}</Button>
      : <Button variant="text" onClick={() => void run("compareLocalModels")}>{t(live ? "Test speed" : "Compare installed models")}</Button>}
  </div>;
}
