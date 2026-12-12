import { t } from "../i18n";
import type { SettingsPageProps } from "../settings/use-settings";
import { HistoryPage } from "./history-page";
import { SetupStatus } from "../components/setup-status";

export function HomePage({ controller }: SettingsPageProps) {
  return <>
    <SetupStatus controller={controller} />
    <section className="home-history" aria-label={t("Histórico")}>
      <HistoryPage controller={controller} />
    </section>
  </>;
}
