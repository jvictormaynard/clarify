import { useEffect, useId, useRef, useState } from "react";
import { Laptop } from "./setup-devices";
import { ClarifyLogo } from "./clarify-logo";
import { CircleCheck, LoaderCircle } from "lucide-react";
import { t } from "../i18n";
import { Button, Input, Notice, Row, Section, Switch } from "./ui";
import { Dialog, DialogPopup, DialogHeader, DialogTitle, DialogDescription, DialogFooter } from "./primitives/dialog";
import { call, getComputerPairing } from "../settings/bridge";
import type { SettingsPageProps } from "../settings/use-settings";
import type { ComputerState } from "../settings/bridge";

const errors: Record<string, string> = {
  unavailable: "O acesso pelo celular não está disponível nesta versão.",
  qr_unavailable: "Não foi possível gerar o QR. Atualize o Clarify e tente novamente.",
  failed: "Não foi possível alterar o acesso do celular. Verifique a conexão e tente novamente.",
};

/**
 * The label paired phones show. Empty means the device name people already know
 * from AirDrop and system settings. Saves on Enter or when focus leaves.
 */
function ComputerNameRow({ access, busy, run }: {
  access: ComputerState; busy: boolean;
  run: SettingsPageProps["controller"]["run"];
}) {
  const id = useId();
  const saved = access.customComputerName ?? "";
  const [draft, setDraft] = useState(saved);
  const editing = useRef(false);
  useEffect(() => { if (!editing.current) setDraft(saved); }, [saved]);
  const save = () => {
    editing.current = false;
    const value = draft.trim();
    setDraft(value);
    if (value !== saved) void run("computerCommand", "name", value);
  };
  return <Row title={t("Nome no iPhone")} htmlFor={id} hintId={`${id}-hint`}
    hint={t("Os celulares pareados mostram este nome. Deixe vazio para usar o nome deste computador.")}>
    <Input id={id} aria-describedby={`${id}-hint`} value={draft} maxLength={100} disabled={busy && !editing.current}
      placeholder={access.systemComputerName} autoComplete="off" spellCheck={false}
      onFocus={() => { editing.current = true; }}
      onChange={event => { editing.current = true; setDraft(event.target.value); }}
      onBlur={save}
      onKeyDown={event => {
        if (event.key === "Enter") { event.preventDefault(); event.currentTarget.blur(); }
        if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); setDraft(saved); editing.current = false; }
      }} />
  </Row>;
}

const reachMessages = {
  ready: "Os celulares pareados usam este computador em qualquer lugar.",
  connecting: "Preparando a conexão pela internet…",
  sign_in: "Os celulares só conectam na mesma rede Wi-Fi. Entre na sua conta para usar em qualquer lugar.",
  unavailable: "A conexão pela internet não está disponível agora. Na mesma rede Wi-Fi, o iPhone continua conectando.",
} as const;

/** Older hosts report only the legacy relay. Treat a live relay as ready. */
function reachOf(access?: ComputerState): keyof typeof reachMessages {
  const value = access?.internet;
  if (value === "ready" || value === "connecting" || value === "sign_in") return value;
  if (!value && access?.relayConnected) return "ready";
  return value ? "unavailable" : "sign_in";
}

export function ComputerAccess({ controller, onSetupDone }: SettingsPageProps & { onSetupDone?: () => void }) {
  const onboarding = !!onSetupDone;
  const { state, run, closing, settingsOpen } = controller;
  const access = state.computerState;
  const [open, setOpen] = useState(onboarding);
  const knownDevices = useRef(new Set(access?.devices.map(device => device.id)));
  const connected = onboarding && access?.devices.find(device => !knownDevices.current.has(device.id));
  const [image, setImage] = useState("");
  const [expires, setExpires] = useState(0);
  const [now, setNow] = useState(Date.now() / 1000);
  const [readError, setReadError] = useState(false);
  const autoPair = useRef(false);
  const qrContainer = useRef<HTMLDivElement>(null);
  const panelGeneration = useRef(0);
  const busy = !!access?.busy;

  const close = () => {
    panelGeneration.current += 1;
    autoPair.current = false;
    if (onSetupDone) return onSetupDone();
    setImage(""); setExpires(0); setOpen(false); setReadError(false);
    void call("computerCommand", "close", "").catch(() => {});
  };
  useEffect(() => {
    const hidden = () => { if (document.hidden) close(); };
    document.addEventListener("visibilitychange", hidden);
    return () => {
      panelGeneration.current += 1;
      document.removeEventListener("visibilitychange", hidden);
      void call("computerCommand", "close", "").catch(() => {});
    };
  }, []);
  useEffect(() => { if (closing || (!onboarding && !settingsOpen)) close(); }, [closing, settingsOpen, onboarding]);
  useEffect(() => {
    if (!open) return;
    const timer = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(timer);
  }, [open]);
  useEffect(() => {
    if (open && autoPair.current && access?.running && !busy) {
      autoPair.current = false;
      void run("computerCommand", "pair", "");
    }
  }, [open, access?.running, busy, run]);
  useEffect(() => {
    setImage(""); setExpires(0);
    if (!open || !access?.running || !access.pairingReady) return;
    let live = true;
    const generation = panelGeneration.current;
    void getComputerPairing().then(pairing => {
      if (live && generation === panelGeneration.current && pairing.expiresAt && pairing.expiresAt > Date.now() / 1000) {
        setImage(pairing.image ?? ""); setExpires(pairing.expiresAt);
      }
    }).catch(() => { if (live) setReadError(true); });
    return () => { live = false; };
  }, [open, access?.running, access?.pairingReady, access?.pairingExpiresAt]);
  useEffect(() => {
    if (expires && now >= expires) { setImage(""); setExpires(0); }
  }, [now, expires]);
  useEffect(() => {
    if (image) qrContainer.current?.scrollIntoView({ block: "nearest" });
  }, [image]);

  const pair = () => {
    setImage(""); setExpires(0); setReadError(false);
    void run("computerCommand", "pair", "");
  };
  const error = readError ? errors.failed : access?.error ? errors[access.error] ?? errors.failed : "";
  const devices = access?.devices ?? [];
  const reach = reachOf(access);
  const unavailable = !access || access.blocked || access.error === "unavailable";
  const canDefer = onboarding && !connected && !access?.enabled;
  const description = connected ? "setup_pair_ready"
    : onboarding && !unavailable && !access.enabled ? "setup_pair_consent" : "Use os modelos deste computador no iPhone.";
  // One level of grouping: each Section is one panel of rows. Paired phones are
  // a sibling panel, never a card nested inside the access card.
  return <>
  {!onboarding && <>
  {access?.enabled && <Section title={t("Celulares pareados")}>
    {devices.length === 0 ? <Notice>{t("Nenhum celular pareado.")}</Notice>
      : devices.map(device => <Row key={device.id} title={device.name || t("Celular")}>
        <Button disabled={busy} aria-label={t("Revogar acesso de {name}", { name: device.name || t("Celular") })}
          onClick={() => void run("computerCommand", "revoke", device.id)}>{t("Revogar")}</Button>
      </Row>)}
  </Section>}
  <Section>
    {access && !access.enabled && !unavailable && <div className="pairing-preview" aria-hidden="true">
      <Laptop />
      <div className="pairing-phone"><ClarifyLogo size={20} /></div>
    </div>}
    <Row title={t("Connect iPhone")}
      hint={t("Use os modelos deste computador no iPhone.")}>
      <Button variant={!devices.length && !open ? "primary" : "default"} disabled={!access || access.error === "unavailable" || access.blocked || busy}
        onClick={() => { setOpen(true); if (access?.running) pair(); }}>
        {t("Conectar celular")}
      </Button>
    </Row>
    {access?.enabled && <>
      {/* One connection state. Internet access is the standard; the local
          network is a fallback the user never has to choose. */}
      <Notice action={access.running && reach === "sign_in" && <Button variant="text" onClick={() => void controller.navigate("account")}>{t("Entrar ou criar conta")}</Button>}>
        {!access.running ? t("O computador está offline. Pare o acesso e tente novamente.") : t(reachMessages[reach])}
      </Notice>
      <Row title={t("Manter acesso ao iniciar o Clarify")}>
        <Switch label={t("Manter acesso ao iniciar o Clarify")} checked={access.durable} disabled={busy}
          onChange={value => void run("computerCommand", "durable", String(value))} />
      </Row>
      <ComputerNameRow access={access} busy={busy} run={run} />
      <Row title={t("Parar acesso")} hint={t("Os celulares pareados deixam de usar este computador até você ativar o acesso de novo.")}>
        <Button disabled={busy} onClick={() => { close(); void run("computerCommand", "stop", ""); }}>{t("Parar acesso")}</Button>
      </Row>
    </>}
    {error && <p role="alert" className="error">{t(error)}</p>}
  </Section>
  </>}
  <Dialog open={open} onOpenChange={value => { if (!value) close(); }}>
    <DialogPopup className="max-w-lg" bottomStickOnMobile={false} showCloseButton={!onboarding}>
      <DialogHeader className={onboarding ? "pe-6" : undefined}>
        <DialogTitle aria-live="polite">
          {connected ? <span className="flex items-center gap-2">
            <CircleCheck size={20} aria-hidden />
            {t("setup_phone_connected", { name: connected.name || "iPhone" })}
          </span> : t(onboarding ? "Connect your iPhone" : "Conectar celular")}
        </DialogTitle>
        <DialogDescription>{t(description)}</DialogDescription>
      </DialogHeader>
      {!connected && <div className="computer-pairing" role="region" aria-label={t("Conectar celular")}>
      {unavailable || !access.enabled ? <>
        <p>{t(onboarding || unavailable ? "setup_pair_later" : "Permita que os celulares pareados usem os modelos deste PC.")}</p>
        <div className="grid gap-2">
          {!unavailable && <Button variant="primary" disabled={busy} onClick={() => {
            autoPair.current = true; void run("computerCommand", "enable", "");
          }}>{t("Ativar acesso e gerar QR")}</Button>}
          {canDefer && <Button onClick={close}>{t("Not now")}</Button>}
        </div>
      </> : <>
        {access.running ? <>
          <h3>{t("Scan in Clarify")}</h3>
          <p>{t("setup_pair_scan")}</p>
          <p className="hint">{t(reach === "ready" ? "setup_pair_networks" : "setup_pair_wifi")}</p>
          {image && now < expires && <>
            <div className="computer-qr" ref={qrContainer}><img src={image} alt={t("QR para parear o iPhone")} width={256} height={256} /></div>
            <p role="status">{t("Expira em {seconds} s", { seconds: Math.max(0, Math.ceil(expires - now)) })}</p>
          </>}
          {!image && !busy && <p role="status">{t("Gere um novo QR para conectar o celular.")}</p>}
        </> : !busy && <>
          <output>{t("setup_pair_offline")}</output>
          <Button onClick={() => void run("computerCommand", "stop", "")}>{t("Parar acesso")}</Button>
        </>}
        <Button disabled={busy || !access.running} onClick={pair}>{t("Gerar outro QR")}</Button>
      </>}
      {busy && <p role="status"><LoaderCircle className="spin" size={16} />{t("Carregando…")}</p>}
      {error && <p role="alert" className="error">{t(error)}</p>}
      </div>}
      {!canDefer && <DialogFooter><Button onClick={close}>{t("Concluído")}</Button></DialogFooter>}
    </DialogPopup>
  </Dialog></>;
}
