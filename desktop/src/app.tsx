import { stopRecordingPlayback } from "./settings/recording-playback";
import { t } from "./i18n";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { LoaderCircle, UserRound, PanelLeft } from "lucide-react";
import { Titlebar } from "./components/titlebar";
import { Button } from "./components/ui";
import { SettingsNavigation, shortcutKeys } from "./components/settings-navigation";
import { WorkspaceHeader } from "./components/workspace-header";
import { ClarifyLogo } from "./components/clarify-logo";
import { SettingsDialog } from "./components/settings-dialog";
import { SettingsError } from "./components/settings-error";
import { setupIssues } from "./components/setup-status";
import { TextActionEditor } from "./components/text-action-editor";
import { TextProfileEditor } from "./components/text-profile-editor";
import { HomePage } from "./pages/home-page";
import { MeetingsPage } from "./pages/meetings-page";
import { meetingError } from "./pages/meetings-copy";
import { meetingStopFromDock } from "./meetings/bridge";
import { MeetingQuitDialog } from "./meetings/window";
import { electron } from "./platform";
import { OnboardingPage, type SetupPurpose } from "./pages/onboarding-page";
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
    if (event === "meeting-models") void currentController.current.navigate("models");
    if (event === "recording-setup") {
      const settings = currentController.current;
      if (target?.startsWith("services:")) {
        void settings.openModelServices(target.slice("services:".length));
      } else if (target === "transcription" || target === "profiles" || target === "services") {
        void settings.openModelsTab(target);
      } else if (target === "refinement" || target === "local_asr_refinement") {
        void settings.openModelsTab("review", target);
      } else if (target === "account" || target === "style" || target === "dictation") {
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
  const setupCloudSpeech = useRef(false);
  useEffect(() => {
    if (!controller.state) return;
    const completed = setupWasRequired.current && !controller.state.onboardingRequired;
    setupWasRequired.current = controller.state.onboardingRequired;
    if (completed) {
      if (setupPurpose.current !== "dictation") void currentController.current.navigate("meetings");
      if (setupCloudSpeech.current) {
        void currentController.current.openModelsTab("transcription");
        return;
      }
      if (setupPurpose.current !== "meetings") void controller.run("practiceCommand", "open");
    }
  }, [controller.state?.onboardingRequired, controller.run]);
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
  const settingsButton = useRef<HTMLButtonElement>(null);
  const settingsOpener = useRef<HTMLButtonElement>(null);
  const background = useRef(controller);
  if (!settingsOpen) background.current = controller;
  const pageController = settingsOpen ? background.current : controller;
  const pageState = pageController.state;
  useLayoutEffect(() => {
    if (scrollArea.current) scrollArea.current.scrollTop = 0;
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
        actions={state && !state.onboardingRequired && !state.practiceState?.open ? <Button variant="ghost" aria-label={t("Conta")} title={t("Conta")} onClick={() => void controller.navigate("account")}><UserRound size={18} /></Button> : undefined}
        onClose={() => controller.setClosing(true)}
        onError={controller.setError}
      />
      {state?.onboardingRequired ? <OnboardingPage controller={{ ...controller, state }} onChoosePurpose={purpose => { setupPurpose.current = purpose; setupCloudSpeech.current = false; }} onCloudSpeechSetup={() => { setupCloudSpeech.current = true; }} /> : state?.practiceState?.open ? <DictationPractice controller={{ ...controller, state }} /> : <div className="app">
        <aside id="desktop-sidebar">
          <div className="sidebar-brand"><ClarifyLogo size={20} /><span>Clarify</span></div>
          <SettingsNavigation activePage={mainPage} settingsButtonRef={settingsButton}
            dictationShortcut={dictationShortcut}
            onNavigate={controller.navigate}
            onOpenShortcut={() => void controller.navigate("dictation")}
            onOpenSettings={() => void controller.navigate(controller.settingsSection)} />
        </aside>
        <main>
          <div className="scroll-area" ref={scrollArea}>
            <div className="page">
              {mainPage !== "snippets" && mainPage !== "dictionary" && mainPage !== "actions" && mainPage !== "meetings" && <WorkspaceHeader page={mainPage} onNavigate={controller.navigate}
                title={mainPage === "history" ? t("Bem-vindo de volta") : undefined}
                subtitle={mainPage !== "history" ? undefined : state && setupIssues(state, controller).length ? t("setup_home_subtitle")
                  : t("Use {shortcut} para ditar em qualquer app. O texto aparece onde está o cursor.", { shortcut: shortcutKeys(dictationShortcut).join(" + ") || t("Atalho de ditado") })} />}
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
        <SettingsDialog controller={{ ...controller, settingsOpen: settingsOpen && !state.practiceState?.open && !state.onboardingRequired, state }} returnFocus={() => settingsOpener.current?.isConnected ? settingsOpener.current : settingsButton.current} />
        <TextActionEditor controller={{ ...controller, state }} />
        <TextProfileEditor controller={{ ...controller, state }} />
      </>}
      <SettingsDialogs controller={controller} />
      <MeetingQuitDialog />
    </div>
  );
}
