import { t } from "../i18n";
import downloadQr from "../assets/clarify-iphone-qr.svg";
import "../styles/mobile-app-card.css";

export function MobileAppDownload() {
  return <div className="mobile-download">
    <img src={downloadQr} width="112" height="112" alt={t("QR para baixar o Clarify na App Store")} />
    <div><strong>{t("Leia com a câmera do iPhone")}</strong><p>{t("Baixe o Clarify na App Store.")}</p></div>
  </div>;
}
