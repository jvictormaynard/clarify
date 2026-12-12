import { SpeechPriority, SpeechSelection, SpeedCheck } from "../components/speech-advice";
import { speechModelOption, speechModelRequirements } from "../settings/speech-models";
import { t } from "../i18n";
import type { SettingsPageProps } from "../settings/use-settings";
import {
  Button,
  Field,
  Input,
  Picker,
  Row,
  Section,
  SettingsDisclosure,
  SettingsPage,
  Toggle,
} from "../components/ui";
import { ArrowLeft, ChevronRight, Check, LoaderCircle, Download, AudioLines, HardDrive, WandSparkles, MessageSquare, Cable, TextCursorInput } from "lucide-react";
import { ChatGPTPlan } from "../components/chatgpt-plan";
import { DictationModelSettings } from "../components/dictation-model-settings";
import { actionDisplayName, profileName } from "../settings/display-labels";

export function ModelsPage({ controller }: SettingsPageProps) {
  const {
    state,
    run,
    setConfirmAction,
    apiKey,
    setApiKey,
    endpoint,
    setEndpoint,
    validatingProvider,
    selectingProvider,
    selectProvider,
    validateProvider,
    useLocalModel,
  } = controller;
  const routes = state.modelOverview;
  const { tab } = controller.modelsView;
  const setup = state.personalSetupState;
  const recommended = setup?.recommendation.recognitionLanguage === setup?.language
    ? setup?.recommendation : undefined;
  const profile = state.localModelIds?.[state.localProfileIndex];
  const compared = !!state.localSpeed?.count && state.localSpeed.modelId === profile;
  const matches = !compared && profile === recommended?.modelId;
  const checking = state.localAsrBusy || state.localBenchmarkBusy || !!setup?.busy;
  const recommend = (priority: string) => run("personalSetupCommand", "recommend", JSON.stringify({ priority }));
  const recommendationName = recommended && speechModelOption(recommended.modelId, recommended.label).label;
  const activeModel = routes?.transcription?.model;
  const activeIndex = state.localModelIds?.indexOf(activeModel ?? "") ?? -1;
  const activeLabel = activeIndex < 0 ? activeModel : speechModelOption(activeModel!, state.localProfiles[activeIndex]!).label;
  const localFirst = state.textActionDictationContext === "local_asr";
  const localActive = localFirst && routes?.transcription?.enabled &&
    routes.transcription.model === state.localModelIds?.[state.localProfileIndex];
  const requirements = speechModelRequirements(state.localAsrRequirementsList);
  const openCode = state.selectedProviderId === "opencode";
  const openCodeOption = state.personalSetupState?.textOptions.find(
    (option) => option.id === "opencode",
  );
  const openCodeInstalled = openCodeOption?.runtimeInstalled;
  const cloudSection = (
      <Section
        key="cloud-services" id="cloud-services"
        title={
          <>{t("Serviços na nuvem")}{!openCode && <span className="badge">{t(state.selectedProviderId === "chatgpt" ? "Seu plano ChatGPT" : "Sua chave de API")}</span>}
          </>
        }
      >
        <Row title={t("Serviço")}>
          <Picker
            label={t("Serviço na nuvem")}
            disabled={selectingProvider || controller.providerDirty}
            value={state.selectedProviderId}
            options={state.providers.filter((p) => p.id !== "local_asr")}
            onChange={(value) => void selectProvider(value)}
          />
        </Row>
        {state.selectedProviderId === "chatgpt" ? <ChatGPTPlan controller={controller} /> : openCode ? (
          <>
            <p className="hint">{t("setup_free")}</p>
            <div className="service-actions">
              <span className="hint" role="status">
                {state.providerError ? t(state.providerError)
                  : state.providerStatus === "active" ? t("setup_connected")
                  : openCodeInstalled === false ? t("setup_runtime_needed")
                  : t("setup_not_connected")}
              </span>
              <Button
                disabled={state.providerBusy || validatingProvider || selectingProvider}
                onClick={() => void validateProvider()}
              >
                {state.providerBusy ? t("setup_connecting")
                  : openCodeInstalled === false ? t("setup_install_opencode")
                  : t("setup_connect_free")}
              </Button>
            </div>
            {!!openCodeOption?.models?.length && (
              <Button variant="text" onClick={() => void controller.openModelsTab("profiles")}>{t("Abrir modelos das ações")}</Button>
            )}
          </>
        ) : state.selectedProviderId !== "local_asr" && (
          <>
            <Field
              title={t("Chave de API")}
              hint={
                state.providerHasApiKey
                  ? t("Uma chave já está salva. Preencha apenas para substituí-la.")
                  : t("A chave fica no armazenamento seguro do Clarify.")
              }
              disabled={selectingProvider}
              type="password"
              autoComplete="off"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder={
                state.providerHasApiKey ? "••••••••••••••••" : t("Cole sua chave")
              }
            />
            {state.providerSupportsCustomEndpoint && (
              <SettingsDisclosure title={t("Endereço personalizado")}>
                <Input
                  aria-label={t("Endpoint")}
                  disabled={selectingProvider}
                  value={endpoint}
                  onChange={(e) => setEndpoint(e.target.value)}
                />
              </SettingsDisclosure>
            )}
            <div className="service-actions">
              <span className="hint" role="status">
                {(state.providerError && t(state.providerError)) ||
                  (state.providerHasApiKey
                    ? t("Chave configurada")
                    : t("Needs a key"))}
              </span>
              {!controller.providerDirty && state.providerHasApiKey && <Button
                disabled={state.providerBusy || validatingProvider || selectingProvider}
                onClick={() => void validateProvider()}
              >{t("Verificar")}</Button>}
            </div>
            {state.providerHasApiKey && (
              <Button
                variant="text"
                disabled={state.providerBusy}
                onClick={() => setConfirmAction("clearProvider", state.selectedProviderId)}
              >{t("Remover chave salva")}</Button>
            )}
          </>
        )}
      </Section>
  );
  const localSection = (
      <Section
        key="local-models" id="local-models"
        title={tab === "local" ? undefined :
          <>{t("Modelos locais")}<span className="badge">{t("No seu computador")}</span>
          </>
        }
      >
        <div className="speech-model">
          <Picker
            label={t("Modelo local")}
            disabled={checking}
            renderValue={option => <SpeechSelection label={option.label}
              recommendation={matches ? recommended : undefined}
              detail={matches ? undefined : option.description || t("No seu computador")} />}
            value={String(state.localProfileIndex)}
            options={state.localProfiles.flatMap((label, i) => {
              const id = state.localModelIds?.[i] ?? "";
              if (i !== state.localProfileIndex && state.supportedSpeechModels && !state.supportedSpeechModels.includes(id)) return [];
              return [{ ...speechModelOption(id, label), id: String(i) }];
            })}
            onChange={(v) => void run("selectLocalProfile", Number(v))}
          />
        </div>
        {recommended && !matches && !compared && <div className="model-advice">
          <div><strong>{t("setup_recommended")} · {recommendationName}</strong>
            <p className="hint">{t(recommended.reason, recommended.reasonValues)}</p></div>
          <Button disabled={checking} onClick={() => void run("personalSetupCommand", "prepare_speech",
            JSON.stringify({ speechModelId: recommended.modelId }))}>{t("View model")}</Button>
        </div>}
        {recommended ? <SpeechPriority value={recommended.priority ?? "balanced"} disabled={checking}
          onChange={id => void recommend(id)} /> :
          <Row title={t("Based on your computer and spoken language.")}>
            <Button disabled={checking} onClick={() => void recommend("balanced")}>{t("Find a model")}</Button>
          </Row>}
        {setup?.error && !["invalid", "error"].includes(state.localAsrStatus) && <p className="error" role="alert">{t(setup.error)}</p>}
        {recommended?.priority === "live" && recommended.modelId !== "nemotron-3.5-streaming" &&
          <p className="hint" role="status">{t("Live text is unavailable on this computer.")}</p>}
        {!compared && recommended?.lowMemory && <p className="hint" role="status">{t("setup_recommend_low_memory", { v0: recommended.availableRamMiB ?? 0 })}</p>}
        {!compared && recommended?.lowDisk && <p className="hint" role="status">{t("setup_recommend_low_disk")}</p>}
        {state.localSupportsGpu !== false && state.localDevices.length > 1 && <Row title={t("Processamento")}>
          <Picker
            label={t("Processamento")}
            disabled={state.localAsrBusy || state.localBenchmarkBusy}
            value={String(state.localDeviceIndex)}
            options={state.localDevices.map((label, i) => ({
              id: String(i),
              label,
            }))}
            onChange={(v) => void run("selectLocalDevice", Number(v))}
          />
        </Row>}
        <div className="installation">
          <div>
            <div className="installation-status">
              {state.localAsrStatus === "installed" ? (
                <>
                  <Check size={17} />{t(localActive ? "In use for dictation" : "Installed")}</>
              ) : state.localAsrBusy ? (
                <>
                  <LoaderCircle size={17} className="spin" />{t("Preparando modelo…")}</>
              ) : (
                t("Instalação do modelo")
              )}
            </div>
            {state.localAsrStatus !== "installed" && <p className="hint">{t(state.localAsrDetail)}</p>}
          </div>
          <div className="inline-actions">
            {state.localAsrStatus === "installed" && !localActive && (
              <Button
                variant="primary"
                disabled={state.localAsrBusy || state.localBenchmarkBusy}
                onClick={() => void useLocalModel()}
              >{t("Usar este modelo")}</Button>
            )}
            {state.localAsrBusy ? (
              <Button onClick={() => void run("cancelLocalAsr")}>{t("Cancelar")}</Button>
            ) : state.localAsrStatus !== "installed" &&
              state.localAsrCanInstall ? (
              <Button variant="primary" onClick={() => void run("installLocalAsr")}>
                <Download size={16} />{t("Instalar")}</Button>
            ) : (
              <Button disabled={state.localBenchmarkBusy} onClick={() => void run("refreshLocalAsr")}>{t("Verificar")}</Button>
            )}
          </div>
        </div>
        {state.localAsrBusy && (
          <progress
            aria-label={t("Instalação do modelo")}
            max="1"
            value={
              state.localAsrProgress >= 0 ? state.localAsrProgress : undefined
            }
          />
        )}
        <SpeedCheck controller={controller} />
        {(requirements.length > 0 || state.localModelDescription) && (
          <SettingsDisclosure title={t("Requisitos do modelo")}>
            {state.localModelDescription && <p className="hint">{t(state.localModelDescription)}</p>}
            {state.localAsrStatus === "installed" && state.localAsrDetail && <p className="hint">{t(state.localAsrDetail)}</p>}
            <ul>
              {requirements.map((value) => (
                <li key={value}>{value}</li>
              ))}
            </ul>
          </SettingsDisclosure>
        )}
        {(state.localAsrStatus === "installed" || (state.localSupportsGpu && (state.localDevices.length > 2 || state.localStreaming))) && <SettingsDisclosure title={t("Opções do modelo local")}>
          {state.localSupportsGpu !== false && (state.localDevices.length > 2 || state.localStreaming) && <Toggle
            title={t("Reconhecer durante a gravação (experimental)")}
            hint={t("Requer GPU NVIDIA. Pode reduzir a espera ao terminar com uma pausa, mas pode aumentar a espera em fala contínua. Mantém a gravação completa.")}
            checked={state.localStreaming}
            onChange={(v) => void run("setLocalStreaming", v)}
          />}
          <div className="inline-actions">
            {state.localSupportsGpu !== false && state.localDevices.length > 2 &&
              <Button disabled={checking} onClick={() => void run("installLocalAsr")}>{t("Optimize CPU/GPU")}</Button>}
            {state.localAsrStatus === "installed" && (
              <Button
                variant="ghost"
                disabled={state.localAsrBusy || state.localBenchmarkBusy}
                onClick={() => setConfirmAction("removeLocalAsr", undefined, state)}
              >{t("Remover modelo")}</Button>
            )}
          </div>
        </SettingsDisclosure>}
      </Section>
  );
  const routeLabel = (scope: string) => {
    const route = routes?.[scope];
    if (!route) return t("Sem modelo");
    if (scope === "meeting_assistant" && !route.enabled) return t("Use the local notes model");
    const status = !route.enabled ? t("Desativada")
      : scope.endsWith("refinement") && state.dictationReviewStatus !== "ready" ? t("Keep my words")
      : route.needsConnection || !route.model || (scope === "transcription" && state.recordingSetup?.message)
        ? t("Set up") : t("Pronto para usar");
    return [route.provider, scope === "transcription" && localFirst ? activeLabel : route.model, status].filter(Boolean).join(" · ");
  };
  const tasks = [
    { id: "transcription", icon: AudioLines, title: t("Transcrição de áudio"), detail: routeLabel("transcription") },
    { id: "review", icon: WandSparkles, title: t("Dictation editing"), detail: routeLabel(localFirst ? "local_asr_refinement" : "refinement") },
    { id: "profiles", icon: TextCursorInput, title: t("Modelos das ações"), detail: (state.textActionProfiles ?? []).filter(p => !p.managed).map(p => profileName(p.id)).join(" · ") },
    { id: "assistant", icon: MessageSquare, title: t("Assistente da reunião"), detail: routeLabel("meeting_assistant") },
    { id: "local", icon: HardDrive, title: t("Modelos locais"), detail: localFirst && activeLabel ? activeLabel : t("Find, install and compare speech models") },
    { id: "services", icon: Cable, title: t("Manage connections"), detail: t("Serviços na nuvem") },
  ] as const;
  if (tab === "overview") return <Section><div className="model-tasks">
    {tasks.map(task => <Button variant="ghost" size="multiline" key={task.id} data-model-task={task.id} aria-label={task.title} onClick={() => void controller.openModelsTab(task.id)}>
      <task.icon aria-hidden size={18} /><span className="flex-1">{task.title}<span className="hint">{task.detail}</span></span><ChevronRight size={16} aria-hidden />
    </Button>)}
  </div></Section>;
  return <SettingsPage.Root>
    <div className="model-heading">
      <Button variant="text" onClick={() => void controller.openModelsTab("overview")}><ArrowLeft size={16} />{t("Voltar")}</Button>
      <h3 tabIndex={-1}>{tasks.find(task => task.id === tab)?.title}</h3>
    </div>
    {tab === "local" ? localSection : tab === "services" ? <>
      {localFirst ? localSection : cloudSection}
      {localFirst ? cloudSection : localSection}
    </> : tab === "profiles" ?
          <Section>
            <p className="hint">{t("As ações usam estes perfis. Alterar um perfil não altera suas instruções.")}</p>
            {(state.textActionProfiles ?? []).filter(profile => !profile.managed).map(profile => (
              <Row key={profile.id} title={profileName(profile.id)}
                hint={[profile.sourceScope === "refinement" ? t("Uses dictation editing") : state.textActionProviders?.find(provider => provider.id === profile.providerId)?.label ?? profile.providerId,
                  profile.modelId || t("Sem modelo"), state.textActions?.filter(action => action.processingProfileId === profile.id).map(actionDisplayName).join(", ")].filter(Boolean).join(" · ")}>
                {profile.sourceScope === "refinement"
                  ? <Button onClick={() => void controller.openModelsTab("review", "refinement")}>{t("Configurar revisão na nuvem")}</Button>
                  : <Button aria-label={t("Editar perfil de {name}", { name: profileName(profile.id) })}
                    onClick={() => controller.textProfileEditor.open(profile)}>{t("Editar perfil")}</Button>}
              </Row>
            ))}
          </Section>
      : <DictationModelSettings controller={controller} />}
  </SettingsPage.Root>;
}
