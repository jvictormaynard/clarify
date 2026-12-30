import { t } from "../i18n";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowLeft, HardDrive, Mail } from "lucide-react";
import { Button, Field } from "./ui";
import { ProviderBrandIcon } from "./provider-brand-icon";
import { call, type Settings } from "../settings/bridge";

export type SignInStep = "methods" | "email" | "code" | "browser";

export function useSignInProviders(endpoint?: string) {
  useEffect(() => {
    if (endpoint) void call("accountCommand", "load-social-providers", "").catch(() => {});
  }, [endpoint]);
}

export function AccountSignIn({ account, command, busy = false, onContinueWithoutAccount, phone = false, onStepChange }: {
  account: NonNullable<Settings["accountState"]>;
  command: (action: string, value?: string) => void;
  busy?: boolean;
  onContinueWithoutAccount?: () => void;
  phone?: boolean;
  onStepChange?: (step: SignInStep) => void;
}) {
  const [email, setEmail] = useState(account.email || "");
  const [code, setCode] = useState("");
  const [emailEntry, setEmailEntry] = useState(!!account.pending);
  const emailInput = useRef<HTMLInputElement>(null);
  const codeInput = useRef<HTMLInputElement>(null);
  const emailChoice = useRef<HTMLButtonElement>(null);
  const returnToChoice = useRef(false);
  const step: SignInStep = account.socialPending ? "browser" : account.pending ? "code" : emailEntry ? "email" : "methods";
  // Onboarding starts discovery on the preceding device screen.
  useSignInProviders(!phone && step === "methods" ? account.endpoint : undefined);
  const providers = (["Google", "Microsoft", "GitHub"] as const)
    .filter(provider => account.socialProviders?.includes(provider.toLowerCase()));
  const compact = phone && providers.length > 1;
  useLayoutEffect(() => { onStepChange?.(step); }, [onStepChange, step]);
  useLayoutEffect(() => {
    if (account.socialPending || busy) return;
    if (account.pending) codeInput.current?.focus();
    else if (emailEntry) emailInput.current?.focus();
    else if (returnToChoice.current) {
      returnToChoice.current = false;
      emailChoice.current?.focus();
    }
  }, [emailEntry, account.pending, account.socialPending, busy]);
  if (account.socialPending) return <p role="status" className="hint">{t("Conclua o login no navegador e volte ao Clarify.")}</p>;
  return <form className="account-sign-in" onSubmit={event => {
    event.preventDefault();
    if (busy || (!account.pending && !emailEntry)) return;
    if (account.pending ? code.trim() : email.trim() && account.endpoint) {
      command(account.pending ? "confirm" : "login", account.pending ? code : email);
      setCode("");
    }
  }}>{account.pending ? <>
    {!phone && <p className="hint">{t("Digite o código enviado para {v0}. O código vale por 10 minutos.", { v0: account.email })}</p>}
    <Field ref={codeInput} className="min-h-10.5" title={t(phone ? "Código" : "Código recebido por e-mail")}
      aria-label={t("Código recebido por e-mail")} value={code} disabled={busy} inputMode="numeric"
      autoComplete="one-time-code" maxLength={16} required onChange={e => setCode(e.target.value)} />
    <div className="auth-form-actions">
      <Button variant="text" disabled={busy} onClick={() => { setCode(""); command("logout"); }}><ArrowLeft size={16} aria-hidden />{t("Voltar")}</Button>
      <Button variant="primary" type="submit" loading={busy} disabled={!code.trim()}>{t("Confirmar código")}</Button>
    </div>
  </> : emailEntry ? <>
    <Field ref={emailInput} className="min-h-10.5" title={t("E-mail")} type="email" value={email} disabled={busy} autoComplete="email" required maxLength={254} placeholder="email@example.com" onChange={e => setEmail(e.target.value)} />
    {!phone && <p className="hint">{t("Enviaremos um código para entrar ou criar sua conta. Você não precisa de senha.")}</p>}
    <div className="auth-form-actions">
      <Button variant="text" disabled={busy} onClick={() => { returnToChoice.current = true; setEmailEntry(false); }}><ArrowLeft size={16} aria-hidden />{t("Voltar")}</Button>
      <Button variant="primary" type="submit" loading={busy} disabled={!email.trim() || !account.endpoint}>{t(phone ? "Enviar código" : "Continuar")}</Button>
    </div>
  </> : <div className="social-sign-in" aria-label={t("Entrar com outra conta")}>
    {(phone || providers.length > 0) && <div className={compact ? "setup-provider-buttons" : "grid gap-2"}>
      {providers.map(provider => {
        const label = t("Continuar com {v0}", { v0: provider });
        return <Button key={provider} aria-label={label}
          className={provider === "Google" ? "google-sign-in" : undefined}
          disabled={busy || !account.endpoint} onClick={() => command("social", provider.toLowerCase())}>
          <ProviderBrandIcon provider={provider} className="text-foreground" />
          {compact ? provider : label}
        </Button>;
      })}
      {!providers.length && <span className="setup-provider-status" role="status">
        {t(account.socialProvidersReady ? "setup_email_code" : "setup_checking_sign_in")}
      </span>}
    </div>}
    <Button ref={emailChoice} disabled={busy || !account.endpoint} onClick={() => setEmailEntry(true)}>
      <Mail className="size-5" aria-hidden />{t("Continuar com e-mail")}
    </Button>
  </div>}
    {phone && step === "methods" && onContinueWithoutAccount &&
      <Button className="auth-guest-button" variant="ghost" disabled={busy} onClick={onContinueWithoutAccount}>{t("Continuar sem conta")}</Button>}
    {!phone && !account.pending && onContinueWithoutAccount && <div className="auth-guest-action">
      <p className="auth-guest-separator">{t("Ou continue sem conta")}</p>
      <Button className="auth-guest-button" disabled={busy} onClick={onContinueWithoutAccount}>
        <HardDrive className="size-5" aria-hidden />{t("Continue on this computer")}
      </Button>
    </div>}
  </form>;
}
