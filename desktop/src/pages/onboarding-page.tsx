import "../styles/onboarding.css";
import { t } from "../i18n";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { ArrowLeft, CalendarDays, Check, ChevronRight, Languages, KeyRound, Mic, MoreHorizontal, Settings2 } from "lucide-react";
import { DeviceChoice, IPhoneDownload } from "../components/setup-devices";
import { ClarifyLogo } from "../components/clarify-logo";
import { Button, Checkbox, Field, Input, Picker, SettingsDisclosure } from "../components/ui";
import { LanguageMark } from "../components/language-mark";
import { SpeechPriority, SpeechSelection, SpeedCheck } from "../components/speech-advice";
import { speechModelOption, speechModelRequirements } from "../settings/speech-models";
import { interfaceLanguages } from "../settings/interface-languages";
import { previousPhase, setupAction, type SetupPhase as Step, type SetupDevice, type SetupPurpose } from "../settings/setup-flow";
import { Dialog, DialogPopup, DialogHeader, DialogTitle, DialogDescription } from "../components/primitives/dialog";
import { ProviderBrandIcon } from "../components/provider-brand-icon";
import { AccountSignIn, useSignInProviders, type SignInStep } from "../components/account-sign-in";
import { ChatGPTPlan } from "../components/chatgpt-plan";
import { ChatGPTSpeedPicker } from "../components/chatgpt-speed-picker";
import type { SettingsPageProps } from "../settings/use-settings";

export type { SetupPurpose } from "../settings/setup-flow";
const setupFeatures = [
  { id: "dictation", title: "Dictate text", hint: "setup_purpose_dictation_hint", Icon: Mic },
  { id: "meetings", title: "Record a meeting", hint: "setup_purpose_meetings_hint", Icon: CalendarDays },
] as const;
function chooseRadio(event: KeyboardEvent<HTMLDivElement>) {
  if (!["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
  const radios = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('button[role="radio"]:not(:disabled)')];
  const index = radios.indexOf(event.target as HTMLButtonElement);
  if (index < 0) return;
  event.preventDefault();
  const next = event.key === "Home" ? 0 : event.key === "End" ? radios.length - 1 : (index + (["ArrowUp", "ArrowLeft"].includes(event.key) ? -1 : 1) + radios.length) % radios.length;
  radios[next]?.focus(); radios[next]?.click();
}

export function OnboardingPage({ controller, onChooseSetup, onCloudSpeechSetup }: SettingsPageProps & {
  onChooseSetup: (purpose: SetupPurpose, device: SetupDevice) => void;
  onCloudSpeechSetup: () => void;
}) {
  const { state, busy, error, run } = controller;
  const setup = state.personalSetupState;
  const speechIds = state.localModelIds || [];
  const account = state.accountState;
  const accountBusy = !!account?.busy || controller.accountPending;
  const [accountStep, setAccountStep] = useState<SignInStep>("methods");
  const accountCommand = (action: string, value = "") => {
    if (action === "cancel-social" ? account?.socialPending && !controller.accountPending : !accountBusy)
      void run("accountCommand", action, value);
  };
  const [step, setStep] = useState<Step>("language");
  const [device, setDevice] = useState<SetupDevice>("computer");
  const needsProviders = device === "iphone" && (step === "devices" || step === "account") &&
    !account?.signedIn && !account?.pending && !account?.socialPending && !account?.socialProviders?.length;
  useSignInProviders(needsProviders ? account?.endpoint : undefined);
  const [syncDetails, setSyncDetails] = useState(false);
  const [features, setFeatures] = useState({ dictation: false, meetings: false });
  const purpose: SetupPurpose | null = features.dictation
    ? features.meetings ? "both" : "dictation"
    : features.meetings ? "meetings" : null;
  const cloudSpeechSetup = setup?.cloudSpeechSetup === true;
  const [language, setLanguage] = useState(setup?.language || "auto");
  const [speech, setSpeech] = useState("");
  const [provider, setProvider] = useState("none");
  const [model, setModel] = useState("");
  const [speed, setSpeed] = useState("");
  const preparedProvider = useRef<string | null>(null);
  const setupChoice = ["openai", "groq", "gemini"].includes(provider) ? "openai" : provider;
  const [saving, setSaving] = useState(false);
  const [advancing, setAdvancing] = useState(false);
  const [endpointOpen, setEndpointOpen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [connectionOpen, setConnectionOpen] = useState(false);
  const [search, setSearch] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  const recommendation = setup?.recommendation;
  const speechModel = speech || recommendation?.modelId || "";
  const displayLanguages = step === "speech" && !cloudSpeechSetup
    ? new Intl.DisplayNames([state.uiLanguage || "en"], { type: "language" }) : undefined;
  const speechOptions = speechIds.flatMap((id, index) =>
    id === "ggml-small" || id === "ggml-medium" || (state.supportedSpeechModels && !state.supportedSpeechModels.includes(id)) ? [] : [speechModelOption(id, state.localProfiles[index] || id)]);
  const speechLabel = speechOptions.find(option => option.id === speechModel)?.label ?? recommendation?.label ?? "";
  const usesRecommendation = speechModel === recommendation?.modelId && language === recommendation?.recognitionLanguage;
  const gpuSpeech = usesRecommendation && recommendation.executionDevice.startsWith("cuda:");
  const browsedSpeechMatches = speechIds[state.localProfileIndex] === speechModel;
  const speechDescription = speechModel === recommendation?.modelId ? recommendation.description : browsedSpeechMatches ? state.localModelDescription : "";
  const speechRequirements = speechModel === recommendation?.modelId ? recommendation.requirementsList || [] : browsedSpeechMatches ? state.localAsrRequirementsList : [];
  const selected = setup?.textOptions.find(option => option.id === provider);
  const textError = error || setup?.error || (provider === "chatgpt" && (state.chatgptState?.error || state.providerError)) || (provider === state.selectedProviderId && state.providerError) || "";
  const catalogKey = provider === "chatgpt" ? `${state.chatgptState?.accountId}:${state.chatgptState?.generation}` : provider;
  const previousCatalog = useRef(catalogKey);
  useEffect(() => {
    if (previousCatalog.current !== catalogKey) { setModel(""); setSpeed(""); previousCatalog.current = catalogKey; }
    if (selected?.models?.length && !selected.models.some(item => item.id === model)) {
      setModel(selected.models.find(item => item.id === selected.modelId)?.id || selected.models[0].id);
      setSpeed("");
    }
  }, [catalogKey, model, selected?.models]);
  const pending = busy || !!setup?.busy || saving || state.providerBusy || controller.validatingProvider ||
    (step === "account" && accountBusy) ||
    (["speech", "install"].includes(step) && (state.localAsrBusy || state.localBenchmarkBusy));
  // These choices change only this page. Do not lock them during the background
  // account refresh: a button that is disabled between press and release gets no click.
  const choicesLocked = saving || advancing;
  const installed = state.localAsrStatus === "installed" && browsedSpeechMatches;
  const priority = recommendation?.priority ?? "balanced";
  const textModelId = model || selected?.modelId || "";
  const chatgptModel = provider === "chatgpt" ? selected?.models?.find(item => item.id === textModelId) : undefined;
  const options = { priority, language, speechModelId: speechModel, textProvider: provider, textModelId,
    textServiceTier: chatgptModel?.serviceTiers?.includes(speed) ? speed : "" };
  const textReady = provider === "none" || !!(selected?.connected && options.textModelId &&
    (!["chatgpt", "opencode"].includes(provider) || selected.models?.some(item => item.id === options.textModelId)));
  const accountAccepted = step === "account" && !!account?.signedIn;
  const showDownload = accountAccepted || !account?.endpoint || accountStep === "methods";
  const accountTitle = accountAccepted ? "You’re signed in" : showDownload ? "Connect your iPhone"
    : accountStep === "code" ? "setup_check_email" : "Sign in or create an account";
  const accountHint = accountAccepted ? "setup_phone_signed_in" : !account?.endpoint ? "setup_phone_offline"
    : accountStep === "methods" ? "setup_phone_account" : accountStep === "email" ? "setup_code_expiry" : null;
  useEffect(() => { heading.current?.focus(); heading.current?.closest("main")?.scrollTo({ top: 0 }); }, [step, accountAccepted]);
  const command = (action: "recommend" | "prepare_speech" | "complete" | "connect_opencode" | "cancel" | "reset_text_choice" | "cuda_license", overrides: Partial<typeof options> = {}) =>
    run("personalSetupCommand", action, JSON.stringify({ ...options, ...overrides }));
  // Browsing starts a read-only check. Only finish the request that
  // initiated it, and only after the backend has published the result.
  const checking = useRef<string | null>(null);
  useEffect(() => {
    if (pending || step !== "install" || checking.current !== speechModel) return;
    checking.current = null;
    if (installed && !setup?.error) void command("complete");
  });
  const verify = async () => {
    setSaving(true);
    try {
      if (!await command("prepare_speech")) return;
      checking.current = speechModel;
      setStep("install");
    } finally { setSaving(false); }
  };
  const action = setupAction(step, {
    needsService: cloudSpeechSetup, editing: provider !== "none",
    installed, connected: !!selected?.connected, textReady,
  });
  const needsDownload = usesRecommendation ? !recommendation.installed : browsedSpeechMatches && !installed;
  const nextLabel = action === "connectSpeech" ? "Modelos e serviços"
    : action === "prepare" && needsDownload ? "Review download"
    : action === "prepare" || action === "verify" ? "Try dictation" : "Continuar";
  const start = async () => {
    if (!purpose || pending) return;
    onChooseSetup(purpose, device);
    if (purpose === "meetings") return run("completeOnboarding", "meetings", "");
    if (cloudSpeechSetup || await command("recommend")) setStep("speech");
  };
  const next = async () => {
    if (pending) return;
    setAdvancing(true);
    try { return await advance(); } finally { setAdvancing(false); }
  };
  const advance = async () => {
    switch (action) {
      case "purpose": return setStep("purpose");
      case "devices": return purpose && setStep("devices");
      case "choose": return device === "iphone" ? setStep("account") : start();
      case "start": return start();
      case "verify": return command("complete");
      case "connectSpeech":
        onCloudSpeechSetup();
        return run("completeOnboarding", "cloud-practice", "");
      case "selectService":
        if (await selectText(provider)) setStep("text");
        return;
      case "prepare":
        if (step === "text" || await selectText(provider)) await verify();
    }
  };
  const selectText = async (value: string) => {
    if (preparedProvider.current === value) return true;
    if (!await command("reset_text_choice")) return false;
    controller.setApiKey(""); controller.setEndpoint(null);
    if (!["none", "opencode"].includes(value)) {
      if (!await run("selectProvider", value)) return false;
      if (!await run("selectWorkflow", "local_asr_refinement")) return false;
    }
    preparedProvider.current = value;
    setProvider(value); setModel(""); setSpeed(""); setEndpointOpen(false);
    return true;
  };
  const connectText = async () => {
    if (pending) return;
    if (provider === "opencode") await command("connect_opencode");
    else setConnectionOpen(true);
  };
  const connectionAction = provider === "opencode"
    ? selected?.connected ? "Atualizar modelos" : selected?.runtimeInstalled ? "setup_connect_free" : "setup_install_opencode"
    : selected?.connected ? "setup_manage_connection" : "setup_connect";
  const skipText = async () => {
    if (!pending && await selectText("none")) await verify();
  };
  const titles: Record<Step, string> = {
    language: "setup_choose_language", welcome: "setup_choose_rewriting", purpose: "setup_choose_purpose",
    devices: "Where will you use Clarify?", account: accountTitle, install: "setup_install",
    speech: cloudSpeechSetup ? "setup_cloud_speech_title" : "Prepare dictation",
    text: provider === "opencode" ? "setup_free_models_title" : provider === "chatgpt" ? "setup_subscription_title" : "setup_connect_plan",
  };
  const stepHint = {
    language: "setup_interface_hint", welcome: "setup_rewriting_hint", purpose: "setup_purpose_hint",
    devices: "You can connect another device anytime.", account: accountHint, install: "setup_install_hint",
    speech: cloudSpeechSetup ? "setup_cloud_speech_hint" : "setup_location",
    text: provider === "opencode" ? "setup_free_models_hint" : provider === "chatgpt" ? "setup_subscription_hint" : "setup_connect_hint",
  }[step];
  return <main className="onboarding onboarding-page onboarding-flow personal-setup" data-step={step}>
    <div className="setup-art" aria-hidden="true">
      <div className="setup-signature"><ClarifyLogo size={60} />Clarify</div>
    </div>
    <div className="onboarding-content">
      <div className="onboarding-heading">
        {step === "language" && <div className="setup-brand"><ClarifyLogo size={36} /><span>Clarify</span></div>}
        <h1 ref={heading} tabIndex={-1}>{t(titles[step])}</h1>
        {stepHint && <p className="hint">{t(stepHint)}</p>}
        {step === "account" && !showDownload && accountStep === "code" &&
          <p className="hint account-email"><bdi>{account?.email}</bdi></p>}
      </div>
      <div className="setup-body">
        {step !== "text" && (error || setup?.error) && <p className="error setup-error" role="alert">{t(error || setup?.error || "")}</p>}
        {step === "language" && <div className="setup-languages" role="group" aria-label={t("App language")}
          onKeyDown={event => {
            const keys = ["ArrowDown", "ArrowUp", "Home", "End"];
            if (!keys.includes(event.key)) return;
            event.preventDefault();
            const buttons = Array.from(event.currentTarget.querySelectorAll("button"));
            const current = buttons.indexOf(event.target as HTMLButtonElement);
            const next = event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1
              : current + (event.key === "ArrowDown" ? 1 : -1);
            buttons[next]?.focus();
          }}>
          {interfaceLanguages.map(item => {
            const active = (state.uiLanguage || "en").startsWith(item.id);
            return <Button key={item.id} variant="ghost" aria-pressed={active} aria-disabled={pending}
              onClick={() => {
                if (!active && !pending) void run("personalSetupCommand", "interface_language", JSON.stringify({ interfaceLanguage: item.id }));
              }}>
              <LanguageMark code={item.id} /><span lang={item.id}>{item.label}</span>
              {active && <Check size={18} aria-hidden />}
            </Button>;
          })}
        </div>}
        {step === "purpose" && <div className="setup-choice-list" role="group" aria-label={t("setup_choose_purpose")}>
          {setupFeatures.map(({ id, title, hint, Icon }) => <label key={id} className="setup-choice">
            <span className="setup-provider-brand"><Icon size={20} aria-hidden="true" /></span>
            <span><strong>{t(title)}</strong><small id={hint}>{t(hint)}</small></span>
            <Checkbox aria-label={t(title)} aria-describedby={hint} disabled={choicesLocked}
              checked={features[id]} onChange={event => {
                const checked = event.currentTarget.checked;
                setFeatures(current => ({ ...current, [id]: checked }));
              }} />
          </label>)}
        </div>}
        {step === "devices" && <DeviceChoice device={device} onChange={setDevice} disabled={choicesLocked} />}
        {step === "account" && <div className={accountAccepted ? "setup-phone signed-in" : showDownload ? "setup-phone" : "setup-credentials"}>
          {showDownload && <IPhoneDownload />}
          <div className="setup-account-form">
            {account?.error && <p className="error setup-error" role="alert">{t(account.error)}</p>}
            {account?.signedIn ? <p className="setup-identity" role="status"><Check aria-hidden size={16} />{account.email}</p> : account?.endpoint ? <>
              {accountStep === "methods" && <>
                <p className="hint setup-privacy">{t("setup_sync_notice")}{" "}
                  <Button variant="text" aria-haspopup="dialog" onClick={() => setSyncDetails(true)}>{t("What syncs?")}</Button>
                </p>
                <Dialog open={syncDetails} onOpenChange={setSyncDetails}>
                  <DialogPopup bottomStickOnMobile={false}>
                    <DialogHeader>
                      <DialogTitle>{t("What syncs?")}</DialogTitle>
                      <DialogDescription>{t("account_sync_hint")}</DialogDescription>
                    </DialogHeader>
                  </DialogPopup>
                </Dialog>
              </>}
              <AccountSignIn account={account} command={accountCommand} busy={pending} phone
                onStepChange={setAccountStep} onContinueWithoutAccount={() => void start()} />
              {account.socialPending && <Button disabled={controller.accountPending}
                onClick={() => accountCommand("cancel-social")}>{t("Cancelar")}</Button>}
            </> : <Button disabled={pending} onClick={() => void start()}>{t("Continuar sem conta")}</Button>}
          </div>
        </div>}
        {step === "welcome" && <div className="setup-choice-list" role="radiogroup" onKeyDown={chooseRadio} aria-label={t("setup_choose_rewriting")}>
          {[
            { id: "none", title: "Keep my words", hint: "setup_raw_hint", icon: () => <Mic aria-hidden="true" size={20} /> },
            { id: "opencode", title: "setup_free_choice", hint: "setup_free", icon: () => <ProviderBrandIcon provider="OpenCode" /> },
            { id: "chatgpt", title: "setup_subscription_choice", hint: "setup_subscription", icon: () => <ProviderBrandIcon provider="ChatGPT" /> },
            { id: "openai", title: "setup_personal_choice", hint: "setup_key_hint", icon: () => <KeyRound aria-hidden="true" size={20} /> },
          ].map(({ id, title, hint, icon: Icon }) => <button key={id} type="button" role="radio" aria-checked={setupChoice === id} disabled={choicesLocked}
            className="setup-choice" onClick={() => setProvider(id === "openai" && setupChoice === "openai" ? provider : id)}><span className="setup-provider-brand"><Icon /></span><span><strong>{t(title)}</strong><small>{t(hint)}</small></span><span className="setup-radio" aria-hidden="true">{setupChoice === id && <Check size={12} />}</span></button>)}
        </div>}
        {step === "speech" && !cloudSpeechSetup && <>
          <div className="speech-preferences">
            <div className="speech-model">
              <Picker label={t("setup_speech_model")} value={speechModel} options={speechOptions} disabled={pending}
                onChange={async id => {
                  if (id !== speechModel && await command("prepare_speech", { speechModelId: id }))
                    setSpeech(id === recommendation?.modelId ? "" : id);
                }}
                renderValue={option => <SpeechSelection label={option.label}
                  recommendation={usesRecommendation ? recommendation : undefined}
                  detail={usesRecommendation ? recommendation.installed ? t("Installed")
                    : t("{size} MiB download", { size: Math.ceil(recommendation.downloadBytes / 1048576) })
                    : installed ? t("Installed") : option.description} />} />
            </div>
            <div className="speech-row">
              <Languages size={17} aria-hidden /><span>{t("Spoken language")}</span>
              <Picker label={t("Spoken language")} value={language}
                options={state.languages.map(id => ({ id, label: id === "auto" ? t("Automatic") : displayLanguages?.of(id) || id }))}
                onChange={async id => { if (id !== language && await command("recommend", { language: id })) setLanguage(id); }} disabled={pending} />
            </div>
            <div className="speech-row">
              <Settings2 size={17} aria-hidden /><span>{t("Editing")}</span>
              <Button variant="ghost" aria-label={t("Set up editing")} aria-describedby="setup-editing-value" disabled={pending} onClick={() => setStep("welcome")}>
                <span id="setup-editing-value">{provider === "none" ? t("Keep my words") : selected?.label}</span><ChevronRight size={16} aria-hidden />
              </Button>
            </div>
          </div>
          {usesRecommendation && recommendation.lowMemory && <p className="hint" role="status">{t("setup_recommend_low_memory", { v0: recommendation.availableRamMiB ?? 0 })}</p>}
          {usesRecommendation && recommendation.lowDisk && <p className="hint" role="status">{t("setup_recommend_low_disk")}</p>}
          {/* Animating the height moves the centered picker while its menu measures the space below it. */}
          <SettingsDisclosure title={t("Model details")} className="setup-model-options" animate={false}>
            <SpeechPriority value={priority} disabled={pending} onChange={id => void command("recommend", { priority: id })} />
            {speech && !usesRecommendation && recommendation?.recognitionLanguage === language &&
              <Button disabled={pending} onClick={() => setSpeech("")}>
                {t("setup_recommended")} · {speechModelOption(recommendation.modelId, recommendation.label).label}
              </Button>}
            {priority === "live" && recommendation?.modelId !== "nemotron-3.5-streaming" &&
              <p role="status">{t("Live text is unavailable on this computer.")}</p>}
            {usesRecommendation && <p>{t(recommendation.reason, recommendation.reasonValues)}</p>}
            {speechDescription && <p className="hint">{t(speechDescription)}</p>}
            <ul>{speechModelRequirements(speechRequirements).map(item => <li key={item}>{item}</li>)}</ul>
            <Button variant="text" disabled={pending} onClick={() => void command("recommend")}>{t("setup_check_again")}</Button>
          </SettingsDisclosure>
        </>}
        {step === "text" && <>
          <p className="hint">{t("Only text goes to {service}. Usage limits or fees may apply.", { service: selected?.label || provider })}</p>
          <div className="setup-provider-section">
            <p className="setup-field-label" id="setup-provider-label">{t("setup_text_service")}</p>
            <div className="setup-provider-list" role="group" aria-labelledby="setup-provider-label">
              {(setup?.textOptions || []).filter(option => option.id === provider).map(option => <div className="setup-provider-row" key={option.id} data-selected="true">
                <div className="setup-provider-identity">
                  <span className="setup-radio" aria-hidden="true"><Check size={12} /></span>
                  <span className="setup-provider-brand" aria-hidden="true">
                    {option.id === "chatgpt" ? <ProviderBrandIcon provider="ChatGPT" /> : option.id === "opencode" ? <ProviderBrandIcon provider="OpenCode" /> : <KeyRound size={18} />}
                  </span>
                  <span><strong>{option.id === "openai" ? "OpenAI" : t(option.label)}</strong><small>{t(option.connected ? "setup_connected" : option.id === "opencode" && !option.runtimeInstalled ? "setup_runtime_needed" : "setup_not_connected")}</small></span>
                </div>
                {option.connected && <Button className="setup-provider-action" disabled={pending} onClick={() => void connectText()}>{t(connectionAction)}</Button>}
              </div>)}
            </div>
            {setupChoice === "openai" && <Button className="setup-more" variant="text" disabled={pending} onClick={() => { setSearch(""); setMoreOpen(true); }}><MoreHorizontal size={16} aria-hidden="true" />{t("setup_more_providers")}</Button>}
          </div>
          {setup?.busy && provider === "opencode" && <div className="setup-connection-status" role="status"><progress aria-label={t("setup_connecting")} /><span>{t("setup_connecting")}</span></div>}
          {textError && <p className="error setup-error" role="alert">{t(textError)}</p>}
          {provider !== "none" && selected?.connected && <div className="setup-provider">
            {(selected.models?.length ? <div className="setup-form-field"><p className="setup-field-label">{t("setup_rewriting_model")}</p><Picker label={t("setup_rewriting_model")} value={textModelId} options={selected.models} disabled={pending} onChange={value => { setModel(value); setSpeed(""); }} /></div> : !["chatgpt", "opencode"].includes(provider) && <Field title={t("setup_rewriting_model")} value={textModelId} onChange={event => setModel(event.target.value)} />)}
            {chatgptModel && !!chatgptModel.serviceTiers?.length && <div className="setup-form-field">
              <p className="setup-field-label">{t("chatgpt_speed")}</p>
              <ChatGPTSpeedPicker model={chatgptModel} value={options.textServiceTier} disabled={pending} onChange={setSpeed} />
              <p className="hint">{t("chatgpt_speed_hint")}</p>
            </div>}
          </div>}
          <Dialog open={moreOpen} onOpenChange={setMoreOpen}>
            <DialogPopup className="setup-dialog" bottomStickOnMobile={false}>
              <DialogHeader><DialogTitle>{t("setup_more_providers")}</DialogTitle><DialogDescription>{t("setup_key_hint")}</DialogDescription></DialogHeader>
              <div className="setup-dialog-body"><Input aria-label={t("setup_search_providers")} placeholder={t("setup_search_providers")} value={search} onChange={event => setSearch(event.target.value)} />
                <div className="setup-choice-list">{(setup?.textOptions || []).filter(option => ["openai", "groq", "gemini"].includes(option.id) && option.label.toLowerCase().includes(search.toLowerCase())).map(option => <Button key={option.id} variant="ghost" disabled={pending} onClick={async () => { if (await selectText(option.id)) { setMoreOpen(false); setConnectionOpen(true); } }}><KeyRound size={18} aria-hidden="true" />{option.id === "openai" ? "OpenAI" : t(option.label)}</Button>)}</div>
              </div>
            </DialogPopup>
          </Dialog>
          <Dialog open={connectionOpen} onOpenChange={setConnectionOpen}>
            <DialogPopup className="setup-dialog" bottomStickOnMobile={false}>
              <DialogHeader><DialogTitle>{provider === "openai" ? "OpenAI" : t(selected?.label || "")}</DialogTitle><DialogDescription>{t(provider === "chatgpt" ? "setup_browser_connection" : "setup_key_hint")}</DialogDescription></DialogHeader>
              <div className="setup-dialog-body setup-provider">
                {textError && <p className="error setup-error" role="alert">{t(textError)}</p>}
                {provider === "chatgpt" && <>
                  <ChatGPTPlan controller={controller} setup />
                  {selected?.connected && <Button disabled={pending && !controller.validatingProvider} loading={controller.validatingProvider} onClick={() => void controller.validateProvider()}>{t("Atualizar modelos ChatGPT")}</Button>}
                </>}
                {!["none", "chatgpt", "opencode"].includes(provider) && <>
              {provider === "openai" && state.providerSupportsCustomEndpoint && <SettingsDisclosure title={t("setup_custom_endpoint")} className="setup-endpoint" open={endpointOpen} onOpenChange={setEndpointOpen}>
                <Field title={t("Endpoint")} value={controller.endpoint} onChange={event => controller.setEndpoint(event.target.value)} />
                <p className="hint">{t("setup_local_endpoint_hint")}</p>
              </SettingsDisclosure>}
              <Field title={t("Chave de API")} type="password" autoComplete="off" value={controller.apiKey} onChange={event => controller.setApiKey(event.target.value)} />
              <Button variant={selected?.connected ? "default" : "primary"} loading={controller.validatingProvider} disabled={pending && !controller.validatingProvider} onClick={() => void controller.validateProvider()}>{t("Validar e salvar chave")}</Button>
                </>}
                {selected?.connected && <Button onClick={() => setConnectionOpen(false)}>{t("Continuar")}</Button>}
              </div>
            </DialogPopup>
          </Dialog>
        </>}
        {step === "install" && <>
          <div className="setup-recommendation">
            <SpeechSelection label={speechLabel} recommendation={usesRecommendation ? recommendation : undefined}
              detail={installed ? t("Installed") : gpuSpeech ? "GPU" : "CPU"} />
            <div className="setup-review-row">
              <span>{t("Editing")}</span>
              <span>{provider === "none" ? t("Keep my words") : `${selected?.label} · ${options.textModelId}`}</span>
            </div>
            {installed && <SpeedCheck controller={controller} setup />}
          </div>
          {usesRecommendation && !installed && <p className="hint">{t("setup_download", { v0: Math.ceil(recommendation.downloadBytes / 1024 / 1024) })}</p>}
          {!usesRecommendation && !installed && browsedSpeechMatches && <ul>
            {speechModelRequirements(state.localAsrRequirementsList).map(item => <li key={item}>{item}</li>)}
          </ul>}
          {!installed && !setup?.error && <p role="status">{t(state.localAsrDetail || "setup_needs_install")}</p>}
          {gpuSpeech && !installed && <Button variant="text" onClick={() => void command("cuda_license")}>{t("setup_cuda_license")}</Button>}
          {state.localAsrBusy && <progress aria-label={t("setup_install")} max={1} value={state.localAsrProgress > 1 ? state.localAsrProgress / 100 : state.localAsrProgress} />}
          {!pending && !installed && <Button variant="primary" onClick={() => void run("installLocalAsr")}>{t(setup?.error ? "setup_retry_install" : "setup_download_install")}</Button>}
        </>}
      </div>
      <div className="onboarding-flow-actions setup-footer">
        {setup?.busy ? <Button onClick={() => {
          checking.current = null;
          if (state.chatgptState?.busy) void run("chatgptCommand", "cancel", "");
          else void command("cancel");
        }}>{t("Cancelar")}</Button> : action === "connectText"
          ? <Button variant="primary" disabled={pending} onClick={() => void connectText()}>{t(connectionAction)}</Button>
          : step === "speech" && !cloudSpeechSetup && !speech && !usesRecommendation
          ? <Button variant="primary" disabled={pending} onClick={() => void command("recommend")}>{t("setup_check_again")}</Button>
          : (step !== "account" || account?.signedIn) && action !== "download" && action !== "chooseModel" && <Button variant="primary" disabled={pending || !setup || (action === "devices" && !purpose)} onClick={() => void next()}>{t(nextLabel)}</Button>}
        {step !== "language" && (step !== "account" || accountAccepted || !account?.endpoint || accountStep === "methods") && <Button variant={step === "text" ? "default" : "text"} disabled={pending} onClick={() => setStep(previousPhase(step, provider !== "none", device))}>{step !== "text" && <ArrowLeft size={16} />}{t("Voltar")}</Button>}
        {step === "text" && provider !== "none" && !setup?.busy && <Button variant="text" disabled={pending} onClick={() => void skipText()}>{t("Continue without editing")}</Button>}
      </div>
    </div>
  </main>;
}
