import type { SettingsPageProps } from "../settings/use-settings";
import { ComputerAccess } from "../components/computer-access";
import { IPhoneDemo } from "../components/iphone-demo";
import { MobileAppDownload } from "../components/mobile-app-card";
import { SettingsDisclosure } from "../components/ui";
import { t } from "../i18n";

export function DevicesPage({ controller }: SettingsPageProps) {
  return <>
    <ComputerAccess controller={controller} />
    <SettingsDisclosure title={t("Get the app")}>
      <div className="mobile-device-guide"><IPhoneDemo /><div className="mobile-device-download"><MobileAppDownload /></div></div>
    </SettingsDisclosure>
  </>;
}
