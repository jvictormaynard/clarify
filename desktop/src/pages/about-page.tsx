import { ClarifyLogo } from "../components/clarify-logo";
import type { SettingsPageProps } from "../settings/use-settings";
import { t } from "../i18n";

export function AboutPage({ controller }: SettingsPageProps) {
  return <section className="about-page" aria-label="Clarify">
    <ClarifyLogo size={48} />
    <h3>Clarify</h3>
    <p>{t("Versão")} {controller.state.applicationVersion || "—"}</p>
  </section>;
}
