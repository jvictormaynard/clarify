import { useState } from "react";
import { Check } from "lucide-react";
import { t, uiLanguage } from "../i18n";
import { electron } from "../platform";
import type { SetupDevice } from "../settings/setup-flow";
import { IPhoneDemo } from "./iphone-demo";
import { ClarifyLogo } from "./clarify-logo";
import downloadQr from "../assets/clarify-iphone-qr.svg";
import de from "../assets/app-store/de-de.svg";
import en from "../assets/app-store/en-us.svg";
import es from "../assets/app-store/es-es.svg";
import pt from "../assets/app-store/pt-br.svg";
import ru from "../assets/app-store/ru-ru.svg";
import "../styles/setup-devices.css";

const badges = { de, en, es, pt, ru };

export function Laptop() {
  return <div aria-hidden className="setup-laptop">
    <div className="laptop-screen">
      <ClarifyLogo size={36} />
      <svg className="laptop-pill" viewBox="0 0 56 18" width="56" height="18" fill="none">
        <path d="M10 8v2m3-4v6m3-7v8m3-6v4m3-9v14m3-10v6m3-4v2m3-6v10m3-8v6m3-7v8m3-6v4m3-5v6m3-4v2"
          stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
      </svg>
    </div>
    <div className="laptop-base" />
  </div>;
}

const devices = [
  { id: "computer", label: "Only on this computer", hint: "setup_computer_hint" },
  { id: "iphone", label: "Computer and iPhone", hint: "setup_iphone_hint" },
] as const;

export function DeviceChoice({ device, onChange, disabled }: {
  device: SetupDevice; onChange: (device: SetupDevice) => void; disabled: boolean;
}) {
  const [playing, setPlaying] = useState(false);
  return <div className="setup-devices" role="radiogroup" aria-label={t("Where will you use Clarify?")}>
    {devices.map(({ id, label, hint }) => <label key={id} className="device-choice">
      <input type="radio" name="device" value={id} aria-label={t(label)} aria-describedby={hint}
        disabled={disabled} checked={device === id} onChange={event => {
          setPlaying(id === "iphone" && !event.target.matches(":focus-visible") &&
            !window.matchMedia("(prefers-reduced-motion: reduce)").matches);
          onChange(id);
        }} />
      <div className="device-preview" data-playing={playing && id === "iphone"}
        onAnimationEnd={event => { if (event.animationName === "iphone-camera") setPlaying(false); }}>
        {id === "computer" ? <Laptop /> : <IPhoneDemo />}
      </div>
      <span className="device-title">{t(label)}<span className="setup-radio" aria-hidden>
        {device === id && <Check size={12} strokeWidth={3} />}
      </span></span>
      <span className="device-hint" id={hint}>{t(hint)}</span>
    </label>)}
  </div>;
}

export function IPhoneDownload() {
  const [failed, setFailed] = useState(false);
  return <div className="setup-download">
    <img className="download-code" src={downloadQr} width="144" height="144" alt={t("QR para baixar o Clarify na App Store")} />
    <strong>{t("setup_download_phone")}</strong>
    <p>{t("setup_download_camera")}</p>
    <button type="button" className="store-badge" onClick={async () => {
      try { await electron()?.window("openIPhoneApp"); setFailed(false); }
      catch { setFailed(true); }
    }}>
      <img src={badges[uiLanguage]} width="120" height="40" alt={t("Baixe o Clarify na App Store.")} />
    </button>
    {failed && <p role="alert">{t("setup_store_error")}</p>}
  </div>;
}
