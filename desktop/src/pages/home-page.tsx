import { t } from "../i18n";
import type { SettingsPageProps } from "../settings/use-settings";
import { HistoryPage } from "./history-page";
import { MobileAppCard } from "../components/mobile-app-card";
import { SetupStatus, setupIssues } from "../components/setup-status";

export function HomePage({ controller }: SettingsPageProps) {
  // While dictation is blocked, the fix is the only suggestion on the page.
  const ready = !setupIssues(controller.state, controller).length;
  return <>
    <SetupStatus controller={controller} />
    {ready && <MobileAppCard paired={!!controller.state.computerState?.devices?.length} />}
    <section className="home-history" aria-label={t("Histórico")}>
      <HistoryPage controller={controller} />
    </section>
  </>;
}
