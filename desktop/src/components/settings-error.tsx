import { useEffect, useRef, useState, type ReactNode } from "react";
import { AlertCircle, CheckCircle2 } from "lucide-react";
import { t } from "../i18n";
import type { SettingsController } from "../settings/use-settings";
import { Button } from "./ui";

// Matches InputMonitoringRequired in clarify/desktop/macos_keyboard.py.
export const inputMonitoringRequired = "O macOS precisa da sua autorização para atalhos com Fn ou só modificadores.";
export const inputMonitoringAllowed = "O macOS permitiu o acesso. Faça a alteração novamente.";

type ErrorController = Pick<SettingsController, "error" | "setError" | "notice" | "setNotice" | "state" | "run">;

/** Keeps the Input Monitoring notice and its fix visible until macOS allows access. */
export function useInputMonitoringFix({ error, setError, setNotice, state, run }: ErrorController) {
  const status = state?.inputMonitoringStatus;
  const [fixing, setFixing] = useState(false);
  const active = error === inputMonitoringRequired || fixing;
  const previousStatus = useRef(status);
  useEffect(() => {
    // The failed change stays reverted, so tell the user to make it again.
    if (active && status === "allowed" && previousStatus.current !== "allowed") {
      setError("");
      setNotice(inputMonitoringAllowed);
    }
    previousStatus.current = status;
  }, [active, setError, setNotice, status]);
  const request = status === "request";
  const fix = async () => {
    setFixing(true);
    try {
      // run() clears the error first. Restore it while access can still be missing.
      const result = await run("inputMonitoringCommand", request ? "request" : "open");
      if (!result) return;
      if (result.inputMonitoringStatus === "allowed" && status !== "allowed") setNotice(inputMonitoringAllowed);
      else setError(inputMonitoringRequired);
    } finally { setFixing(false); }
  };
  const button = active && <Button loading={fixing} disabled={fixing} onClick={() => void fix()}>
    {t(request ? "Permitir atalhos globais" : "Abrir Monitoramento de Entrada")}</Button>;
  return { active, button };
}

/** Confirms a recovery in the same place as the error that it replaces. */
export function SettingsNotice({ message }: { message: string }) {
  return <div role="status" className="settings-error settings-notice">
    <div className="settings-error-message"><CheckCircle2 size={17} aria-hidden /><span>{t(message)}</span></div>
  </div>;
}

/** One look for every error that has a recovery action, on pages and in dialogs. */
export function ErrorBanner({ message, children }: { message: string; children?: ReactNode }) {
  return <div role="alert" className="error settings-error">
    <div className="settings-error-message"><AlertCircle size={17} aria-hidden /><span>{t(message)}</span></div>
    {children}
  </div>;
}

export function SettingsError({ controller }: { controller: ErrorController }) {
  const fix = useInputMonitoringFix(controller);
  const message = fix.active ? inputMonitoringRequired : controller.error;
  if (!message) return controller.notice ? <SettingsNotice message={controller.notice} /> : null;
  return <ErrorBanner message={message}>{fix.button}</ErrorBanner>;
}
