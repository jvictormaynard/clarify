import { stopRecordingPlayback } from "./settings/recording-playback";
import { t } from "./i18n";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { LoaderCircle, PanelLeft } from "lucide-react";
import { Titlebar } from "./components/titlebar";
import { Button } from "./components/ui";
import { SettingsNavigation } from "./components/settings-navigation";
import { WorkspaceHeader } from "./components/workspace-header";
import { ClarifyLogo } from "./components/clarify-logo";
import { SettingsDialog } from "./components/settings-dialog";
import { SettingsError } from "./components/settings-error";
import { setupDestination } from "./settings/setup-flow";
import { TextActionEditor } from "./components/text-action-editor";
import { TextProfileEditor } from "./components/text-profile-editor";
import { HomePage } from "./pages/home-page";
import { MeetingsPage } from "./pages/meetings-page";
import { meetingError } from "./pages/meetings-copy";
import { meetingStopFromDock } from "./meetings/bridge";
import { MeetingQuitDialog } from "./meetings/window";
import { electron } from "./platform";
import { OnboardingPage, type SetupPurpose } from "./pages/onboarding-page";
import { ComputerAccess } from "./components/computer-access";
import { DictationPractice } from "./components/dictation-practice";

import { StylePage } from "./pages/style-page";
import { ActionsPage } from "./pages/actions-page";
import { SnippetsPage } from "./pages/snippets-page";
import { DictionaryPage } from "./pages/dictionary-page";
import { SettingsDialogs } from "./settings/settings-dialogs";
import { useSettings } from "./settings/use-settings";

const pageComponents = {
  history: HomePage,
  style: StylePage,
  actions: ActionsPage,
  dictionary: DictionaryPage,
  snippets: SnippetsPage,
};

export function App() {
  const controller = useSettings();
  const [meetingOpen, setMeetingOpen] = useState<{ target?: string } | null>(null);
  const acknowledgeMeetingOpen = useCallback((request: { target?: string }) => {
    setMeetingOpen(current => current === request ? null : current);
  }, []);
  const currentController = useRef(controller);
  currentController.current = controller;
  useEffect(() => electron()?.onWindow((event, target) => {
    if (event === "meetings") {
      setMeetingOpen({ target });
    }
    if (event === "meeting-stop" && target) {
      void meetingStopFromDock(target).catch(error => {
        setMeetingOpen({ target });
        currentController.current.setError(meetingError(error instanceof Error ? error.message : ""));
      });
    }
    if (event === "meeting-models") void currentController.current.openModelsTab(target === "assistant" ? "assistant" : "services");
    if (event === "recording-setup") {
      const settings = currentController.current;
      if (target?.startsWith("services:")) {
        void settings.openModelServices(target.slice("services:".length));
      } else if (target === "transcription" || target === "profiles" || target === "services") {
        void settings.openModelsTab(target);
      } else if (target === "refinement" || target === "local_asr_refinement") {
        void settings.openModelsTab("review", target);
      } else if (target === "account" || target === "style" || target === "dictation" || target === "history") {
        void settings.navigate(target);
      }
    }
  }), []);
  const canOpenMeeting = !!controller.state && !controller.state.onboardingRequired && !controller.state.practiceState?.open;
  useEffect(() => {
    if (meetingOpen && canOpenMeeting) void currentController.current.navigate("meetings");
  }, [meetingOpen, canOpenMeeting]);
  const setupWasRequired = useRef(false);
  const setupPurpose = useRef<SetupPurpose>("dictation");
  const setupPhone = useRef(false);
  const [pairing, setPairing] = useState(false);
  const offerPairing = () => {
    if (!setupPhone.current) return;
    setupPhone.current = false;
    setPairing(true);
  };
  const [firstPractice, setFirstPractice] = useState(false);
  const setupCloudSpeech = useRef(false);
  useEffect(() => {
    if (!controller.state) return;
    const completed = setupWasRequired.current && !controller.state.onboardingRequired;
    setupWasRequired.current = controller.state.onboardingRequired;
    if (completed) {
      const destination = setupDestination(setupPurpose.current, setupCloudSpeech.current);
      if (destination === "meetings") {
        void currentController.current.navigate("meetings");
        offerPairing();
      }
      else if (destination === "transcription") {
        if (setupPurpose.current === "both") void currentController.current.navigate("meetings");
        void currentController.current.openModelsTab("transcription");
      }
      else {
        setFirstPractice(true);
        if (!controller.state.practiceState?.open) void controller.run("practiceCommand", "open");
      }
    }
  }, [controller.state?.onboardingRequired, controller.run]);
  const practicing = controller.state?.practiceState?.open;
  useEffect(() => { if (!practicing) setFirstPractice(false); }, [practicing]);
  const resumeCloud = controller.state?.personalSetupState?.cloudSpeechSetup && controller.state.onboardingPracticePending && !practicing;
  const cloudReady = resumeCloud && !!controller.state?.recordingSetup && !controller.state.recordingSetup.message && !controller.dirty && !controller.busy;
  const resuming = useRef(false);
  useEffect(() => {
    if (!cloudReady || resuming.current) return;
    resuming.current = true;
    setFirstPractice(true);
    void currentController.current.run("practiceCommand", "open");
  }, [cloudReady]);
  const [collapsed, setCollapsed] = useState(false);
  const [compact, setCompact] = useState(() => window.matchMedia("(max-width: 767px)").matches);
  useEffect(() => {
    const media = window.matchMedia("(max-width: 767px)");
    const change = () => setCompact(media.matches);
    media.addEventListener("change", change);
    return () => media.removeEventListener("change", change);
  }, []);
  const { state, mainPage, settingsOpen, saved, saving, discardingDrafts } = controller;
  useEffect(() => {
    if (state?.audioPlaybackStopRequest) void stopRecordingPlayback(state.audioPlaybackStopRequest).catch(() => {});
  }, [state?.audioPlaybackStopRequest]);
  const scrollArea = useRef<HTMLDivElement>(null);
  const restoreTabFocus = useRef(false);
  const previousIndicator = useRef<string | null>(null);
  const settingsButton = useRef<HTMLButtonElement>(null);
  const settingsOpener = useRef<HTMLButtonElement>(null);
  const background = useRef(controller);
  if (!settingsOpen) background.current = controller;
  const pageController = settingsOpen ? background.current : controller;
  const pageState = pageController.state;
  useLayoutEffect(() => {
    if (scrollArea.current) scrollArea.current.scrollTop = 0;
    if (restoreTabFocus.current) {
      scrollArea.current?.querySelector<HTMLButtonElement>('.page-tab[aria-current="page"]')?.focus({ preventScroll: true });
      const indicator = scrollArea.current?.querySelector<HTMLElement>(".page-tabs-indicator");
      if (indicator && previousIndicator.current && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
        const style = getComputedStyle(indicator);
        indicator.animate([{ transform: previousIndicator.current }, { transform: style.transform }], {
          duration: parseFloat(style.getPropertyValue("--duration-tab")),
          easing: style.getPropertyValue("--ease-out").trim(),
        });
      }
      previousIndicator.current = null;
      restoreTabFocus.current = false;
    }
  }, [mainPage]);
  const Page = mainPage === "meetings" ? MeetingsPage : pageComponents[mainPage];
  const dictationShortcut = state?.hotkeyActions.find(action => action.id === "recording_hotkey")?.display;

  return (
    <div className="settings-window" data-sidebar-collapsed={collapsed || compact} onClickCapture={event => {
      if (!settingsOpen && event.target instanceof Element) settingsOpener.current = event.target.closest("button");
    }}>
      <Titlebar
        showBrand={false}
        navigation={state && !state.onboardingRequired && !state.practiceState?.open ? <Button variant="ghost" disabled={compact} aria-label={t("Barra lateral")} title={t("Barra lateral")} aria-expanded={!collapsed && !compact} aria-controls="desktop-sidebar" onClick={() => setCollapsed(value => !value)}><PanelLeft size={18} /></Button> : undefined}
        pageLabel={undefined}
        onClose={() => controller.setClosing(true)}
        onError={controller.setError}
      />
      {state?.onboardingRequired ? <OnboardingPage controller={{ ...controller, state }} onChooseSetup={(purpose, device) => {
        setupPurpose.current = purpose;
        setupPhone.current = device === "iphone";
        setupCloudSpeech.current = false;
      }} onCloudSpeechSetup={() => { setupCloudSpeech.current = true; }} /> : state?.practiceState?.open ? <DictationPractice onPairPhone={setupPhone.current ? offerPairing : undefined} quickStart={firstPractice || setupWasRequired.current || state.onboardingPracticePending} meetings={(firstPractice || setupWasRequired.current) && setupPurpose.current === "both"} controller={{ ...controller, state }} /> : <div className="app">
        <aside id="desktop-sidebar">
          <div className="sidebar-brand"><ClarifyLogo size={20} /><span>Clarify</span></div>
          <SettingsNavigation activePage={mainPage} settingsButtonRef={settingsButton}
            dictationShortcut={dictationShortcut}
            onNavigate={controller.navigate}
            onOpenShortcut={opener => controller.setCapture("recording_hotkey", opener)}
            onOpenSettings={() => void controller.navigate(controller.settingsSection)} />
        </aside>
        <main>
          <div className="scroll-area" ref={scrollArea} onClickCapture={event => {
            // Each workspace owns its header. Restore tab focus after the header remounts.
            const tab = (event.target as Element).closest(".page-tab");
            restoreTabFocus.current = !!tab && !tab.hasAttribute("aria-current");
            const indicator = tab?.parentElement?.querySelector(".page-tabs-indicator");
            previousIndicator.current = event.detail && indicator ? getComputedStyle(indicator).transform : null;
          }}>
            <div className="page">
              {mainPage === "style" && <WorkspaceHeader page={mainPage} onNavigate={controller.navigate} />}
              <SettingsError controller={controller} />
              {!pageState ? (
                <div className="connection" role="status">
                  <LoaderCircle className="spin" size={22} />{t("Conectando ao Clarify…")}</div>
              ) : (
                <div className="page-content">
                  <Page key={mainPage === "snippets" || mainPage === "dictionary"
                    ? `${mainPage}:${pageState.snippetContext}` : mainPage} controller={{ ...pageController, state: pageState }}
                    meetingOpen={meetingOpen} acknowledgeMeetingOpen={acknowledgeMeetingOpen} />
                </div>
              )}
              {pageController.pageDirty && <div className="draft-actions" role="group" aria-label={t("Alterações pendentes")}>
                <span>{t("Alterações pendentes")}</span>
                <Button variant="ghost" disabled={saving || discardingDrafts}
                  onClick={() => controller.setDiscarding(true)}>{t("Descartar")}</Button>
                <Button variant="primary" aria-label={t("Salvar alterações")}
                  disabled={saving || discardingDrafts || !state}
                  onClick={() => void controller.save()}>
                  {saving && <LoaderCircle size={15} className="spin" />}{t("Salvar")}
                </Button>
              </div>}
            </div>
          </div>
          <span className="sr-only" role="status">
            {saved ? t("Alterações salvas") : ""}
          </span>
        </main>
      </div>}
      {state && <>
        {pairing && !settingsOpen && !state.practiceState?.open && !state.onboardingRequired &&
          <ComputerAccess controller={{ ...controller, state }} onSetupDone={() => setPairing(false)} />}
        <SettingsDialog controller={{ ...controller, settingsOpen: settingsOpen && !state.practiceState?.open && !state.onboardingRequired, state }} returnFocus={() => settingsOpener.current?.isConnected ? settingsOpener.current : settingsButton.current} />
        <TextActionEditor controller={{ ...controller, state }} />
        <TextProfileEditor controller={{ ...controller, state }} />
      </>}
      <SettingsDialogs controller={controller} />
      <MeetingQuitDialog />
    </div>
  );
}
