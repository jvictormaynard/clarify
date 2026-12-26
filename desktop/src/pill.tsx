import { moveButtonFocus } from "./components/button-navigation";
import { PillOverlay } from './pill-overlay';
import { useDockPresentation } from './use-dock-presentation';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { TriangleAlert, UsersRound, Ellipsis, Eye, Check, Copy, FileAudio, LoaderCircle, Mic, Pause, RotateCcw, Settings, Square, X, ClipboardPaste, Sparkles, ChevronRight } from 'lucide-react';
import { LanguageMark } from './components/language-mark';
import { electron } from './platform';
import { setUiLanguage } from './i18n';
import { pillText as t } from './pill-labels';
import { elapsed } from "./meetings/elapsed";
import { meetingsLabel, type MeetingActivity } from './meetings/labels';
import { meetingText } from './pages/meetings-copy';
import { PillCard, PillComposer, PillPrompts, usePillAssistant } from './meetings/pill-assistant';
import type { AssistantState } from './meetings/bridge';
import './styles/pill.css';
import type { WritingStyle } from './settings/bridge';

/**
 * Bars that start between device pixels are drawn with soft edges, and bars
 * with different offsets then look different in width. Snap the bar width and
 * gap to whole device pixels, and shift each bar so it starts on one.
 */
function useSnappedMeter(meter: React.RefObject<HTMLDivElement | null>) {
  useLayoutEffect(() => {
    const element = meter.current;
    if (!element) return;
    const snap = () => {
      const bars = Array.from(element.children) as HTMLElement[];
      element.style.removeProperty('--meter-bar');
      element.style.removeProperty('--meter-gap');
      bars.forEach(bar => bar.style.removeProperty('--bar-x'));
      const ratio = devicePixelRatio || 1;
      const style = getComputedStyle(element);
      const width = parseFloat(style.getPropertyValue('--meter-bar'));
      const pitch = width + parseFloat(style.getPropertyValue('--meter-gap'));
      const pixels = Math.max(1, Math.round(width * ratio));
      element.style.setProperty('--meter-bar', `${pixels / ratio}px`);
      element.style.setProperty('--meter-gap', `${Math.max(1, Math.round(pitch * ratio) - pixels) / ratio}px`);
      // Layout keeps sizes in 1/64 px, so gaps can drift at scales such as 125%.
      // Shift each bar on its own; the error cannot add up from bar to bar.
      const offsets = bars.map(bar => bar.getBoundingClientRect().x * ratio);
      bars.forEach((bar, index) => {
        const offset = offsets[index];
        const shift = (Math.round(offset) - offset) / ratio;
        if (Math.abs(shift) > .001) bar.style.setProperty('--bar-x', `${shift}px`);
      });
    };
    snap();
    // Recalculate after a change to the final control layout.
    const pill = element.closest<HTMLElement>('.workflow-pill');
    const observer = new ResizeObserver(snap);
    if (pill) observer.observe(pill);
    const scale = matchMedia(`(resolution: ${devicePixelRatio}dppx)`);
    scale.addEventListener('change', snap);
    window.addEventListener('resize', snap);
    return () => {
      observer.disconnect();
      scale.removeEventListener('change', snap);
      window.removeEventListener('resize', snap);
    };
  }, [meter]);
}

/** Keep the track still and animate only the bars that change by a device pixel. */
function CaptureWave({level, active, bars: count = 17}: {level: number; active: boolean; bars?: number}) {
  const bars = useRef<HTMLDivElement>(null);
  const update = useRef<((level: number) => void) | null>(null);
  useLayoutEffect(() => {
    if (!active || !bars.current) return;
    const motion = matchMedia('(prefers-reduced-motion: reduce)');
    let frame: number | null = null;
    let previous = 0;
    // Sample by time so the same speech occupies the same width at 60 and 120 Hz.
    const spacing = 50;
    const elements = Array.from(bars.current.children) as HTMLElement[];
    const heights = new Array<number>(count);
    const range = count === 8 ? 12 : 17;
    let lastRatio = 0;
    const history: {time: number; value: number}[] = [];
    let lastChange = -Infinity;
    let smoothed = 0;
    let target = 0;
    const draw = (now: number) => {
      const elapsed = Math.min(64, Math.max(0, now - previous));
      previous = now;
      if (smoothed !== target) {
        const response = Math.abs(target - smoothed) < .06 ? 80 : target > smoothed ? 28 : 65;
        smoothed += (target - smoothed) * (1 - Math.exp(-elapsed / response));
        if (Math.abs(target - smoothed) < .0001) smoothed = target;
        lastChange = now;
      }
      history.push({time: now, value: smoothed});
      const oldest = now - (count - 1) * spacing;
      while (history.length > 2 && history[1].time < oldest) history.shift();
      let cursor = 0;
      const ratio = devicePixelRatio || 1;
      const reduced = motion.matches;
      const width = Math.round(2 * ratio);
      elements.forEach((bar, index) => {
        const time = oldest + index * spacing;
        while (cursor + 2 < history.length && history[cursor + 1].time < time) cursor++;
        const a = history[cursor], b = history[cursor + 1];
        const fraction = Math.max(0, (time - a.time) / Math.max(1, b.time - a.time));
        const sample = reduced ? smoothed : a.value + fraction * (b.value - a.value);
        const envelope = .65 + .35 * Math.sin(index / (count - 1) * Math.PI);
        // Keep both ends of a bar on device pixels, including at fractional scales.
        const height = Math.round((2 + range * Math.min(1, sample * 1.65) * envelope) * ratio);
        if (heights[index] === height && lastRatio === ratio) return;
        heights[index] = height;
        const odd = (Math.round(20 * ratio) - height) % 2 !== 0;
        // Scale the 2px bar without stretching its round caps or laying out the dock.
        bar.style.transform = `translateY(${odd ? -.5 / ratio : 0}px) scaleY(${height / (2 * ratio)})`;
        bar.style.borderRadius = `50% / ${50 * width / height}%`;
      });
      lastRatio = ratio;
      // Once the last change leaves the track, a steady signal costs no frames.
      frame = smoothed !== target || (!reduced && lastChange > oldest) ? requestAnimationFrame(draw) : null;
    };
    const wake = () => {
      if (frame !== null) return;
      previous = performance.now();
      history.length = 0;
      history.push({time: previous, value: smoothed});
      frame = requestAnimationFrame(draw);
    };
    update.current = level => {
      const value = Number.isFinite(level) ? Math.max(0, Math.min(1, level)) : 0;
      if (value === target || (value !== 0 && Math.abs(value - target) < .015)) return;
      target = value;
      wake();
    };
    wake();
    window.addEventListener('resize', wake);
    return () => {
      update.current = null;
      if (frame !== null) cancelAnimationFrame(frame);
      window.removeEventListener('resize', wake);
    };
  }, [active, count]);
  useLayoutEffect(() => { update.current?.(level); }, [active, count, level]);
  useSnappedMeter(bars);
  return <div ref={bars} className="pill-meter" aria-hidden="true">{Array.from({length: count}, (_, index) => <i key={index} />)}</div>;
}

function RecordingNotice({text, warning}: {text?: string; warning?: boolean}) {
  const transcript = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const node = transcript.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [text]);
  return <div className="pill-live-transcript">
    {warning && <output><strong>{t('recording_stops_soon')}</strong></output>}
    {text && <span ref={transcript} role="status" aria-live="polite" aria-atomic="true" aria-label={t('Transcrição ao vivo')}>{text}</span>}
  </div>;
}

export interface WorkflowState {
  liveTranscript?: string;
  durationWarning?: boolean;
  surface: string; status: string; result: string; busy: boolean; recording: boolean;
  showRecordingStop: boolean; refinementFailed: boolean; canShowResult: boolean;
  recoveryResultVisible: boolean; canRetryTranscription: boolean; failureSetupPage?: string; cancellationVisible: boolean; canUndoCancellation: boolean;
  feedbackVisible: boolean; feedbackOperationId: number; feedbackTitle: string; completionId: string; recordingShortcut: string;
  recordingSetupMessage: string; recordingSetupAvailable: boolean; recordingSetupFeedback: boolean; canOpenRecordingSetup: boolean;
  transitionPending: boolean; writingStyleCaption: string; writingStyleFinished: boolean;
  writingStyleApplied: boolean; mode: string; language: string;
  translationOptions: {code: string; label?: string; name?: string}[];
  canPasteLastTranscription: boolean; recordingReady: boolean; level: number; levels: number[]; uiLanguage: string;
  targetIcon: string;
  microphoneDevices: {id: string; label: string}[]; quickMicrophoneId: string; microphoneInventoryBusy: boolean;
  textActions: {id: string; name: string; enabled: boolean}[];
  updateAvailable: boolean; updateBusy: boolean; updateVersion: string;
  dictationWritingStyle: WritingStyle | ''; writingStyleRefinementAllowed: boolean;
}
type Method = 'startRecordingFromButton' | 'stopRecording' | 'cancelRecording' | 'chooseTranslation' | 'cancelTranslation' | 'openSettings' | 'openRecordingSetup' | 'resolveRecordingSetup' | 'openFiles' | 'showResult' | 'copyResult' | 'finish' | 'reset' | 'undoCancellation' | 'dismissFeedback' | 'retryTranscription' | 'openFailureSetup' | 'pasteLastTranscription' | 'toggleWindow' | 'quit' | 'runTextAction' | 'selectQuickMicrophone' | 'refreshMicrophones' | 'installUpdate';
type MeetingIndicator = { status?: MeetingActivity; id?: string; level?: number; duration?: number; assistant?: AssistantState | null };
function languageName(code: string, locale: string) {
  const name = new Intl.DisplayNames([locale], {type:'language'}).of(code) || code;
  return name.charAt(0).toLocaleUpperCase(locale) + name.slice(1);
}
export function Pill() {
  const [state, setState] = useState<Partial<WorkflowState>>({surface: 'idle'});
  const [indicator, setMeeting] = useState<MeetingIndicator>({});
  const { status: meetingActivity, id: meetingId, level: meetingLevel, duration: meetingDuration = 0, assistant: meetingAssistant } = indicator;
  // The meeting assistant lives in the pill while a meeting records or is paused.
  const timed = meetingActivity === "recording" || meetingActivity === "paused";
  const assistant = usePillAssistant(timed ? meetingId : undefined, meetingAssistant);
  const meetingActive = !!meetingActivity && meetingActivity !== "interrupted";
  const result = !meetingActive && !state.recordingSetupFeedback && ['result', 'voice_result', 'voice_error'].includes(state.surface || '');
  const translation = !meetingActive && state.surface === 'translation_picker';
  const [meetingFocus, setMeetingFocus] = useState(false);
  const [openingMeeting, setOpeningMeeting] = useState(false);
  const [error, setError] = useState('');
  const outputTrigger = useRef<HTMLButtonElement>(null);
  const outputMenu = useRef<HTMLElement>(null);
  const keyboardOpen = useRef(false);
  const moreOptions = useRef<HTMLButtonElement>(null);
  const [menu, setMenu] = useState(false);
  const [languageMenu, setLanguageMenu] = useState(false);
  const [submenu, setSubmenu] = useState<'microphone' | 'actions' | null>(null);
  const quickMenu = useRef<HTMLElement>(null);
  const sideMenu = useRef<HTMLElement>(null);
  const microphoneTrigger = useRef<HTMLButtonElement>(null);
  const actionsTrigger = useRef<HTMLButtonElement>(null);
  const submenuTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const focusSubmenu = useRef(false);
  const [submenuPosition, setSubmenuPosition] = useState({left: 8, top: 8});
  useLayoutEffect(() => {
    if (!keyboardOpen.current || (!menu && !languageMenu)) return;
    keyboardOpen.current = false;
    const list = languageMenu ? outputMenu.current : quickMenu.current;
    list?.querySelector<HTMLButtonElement>(languageMenu ? 'button[aria-pressed=true]' : 'button:not(:disabled)')?.focus();
  }, [menu, languageMenu]);
  const clearSubmenuTimer = () => { clearTimeout(submenuTimer.current); submenuTimer.current = undefined; };
  const openSubmenu = (next: 'microphone' | 'actions' | null, keyboard = false) => {
    clearSubmenuTimer();
    if (keyboard && next === submenu) {
      const first = sideMenu.current?.querySelector<HTMLButtonElement>('button:not(:disabled)');
      focusSubmenu.current = !first; first?.focus({preventScroll:true}); return;
    }
    focusSubmenu.current = keyboard;
    setSubmenu(next);
  };
  const hoverSubmenu = (next: 'microphone' | 'actions' | null) => {
    clearSubmenuTimer();
    submenuTimer.current = setTimeout(() => { focusSubmenu.current = false; setSubmenu(next); }, 120);
  };
  useEffect(() => {
    clearSubmenuTimer();
    return clearSubmenuTimer;
  }, [menu, state.surface]);
  useLayoutEffect(() => {
    if (!menu || !submenu || !quickMenu.current || !sideMenu.current) return;
    const parent = quickMenu.current;
    const trigger = (submenu === 'microphone' ? microphoneTrigger : actionsTrigger).current;
    // Use layout coordinates even while the menu is entering.
    const child = sideMenu.current;
    const right = parent.offsetLeft + parent.offsetWidth + 6;
    const left = Math.max(8, Math.min(innerWidth - child.offsetWidth - 8, right + child.offsetWidth <= innerWidth - 8 ? right : parent.offsetLeft - child.offsetWidth - 6));
    const top = Math.max(8, Math.min(parent.offsetTop + (trigger?.offsetTop ?? 0) - parent.scrollTop, innerHeight - child.offsetHeight - 8));
    setSubmenuPosition(previous => previous.left === left && previous.top === top ? previous : {left, top});
    if (focusSubmenu.current) {
      const first = sideMenu.current.querySelector<HTMLButtonElement>('button:not(:disabled)');
      if (first) { focusSubmenu.current = false; first.focus({preventScroll:true}); }
    }
  }, [menu, submenu, state.microphoneDevices, state.microphoneInventoryBusy, state.textActions]);
  const dock = useDockPresentation(() => { setMenu(false); setLanguageMenu(false); setSubmenu(null); }, menu || languageMenu);
  const [completion, setCompletion] = useState("");
  const seenCompletion = useRef("");
  const run = (method: Method, ...args: unknown[]) => {
    setMenu(false); setLanguageMenu(false); setSubmenu(null); setError('');
    void electron()?.call('workflow', method, args).catch(error => setError(String(error)));
  };
  const newMeeting = async () => {
    setMenu(false); setLanguageMenu(false); setSubmenu(null); setError('');
    setOpeningMeeting(true);
    try {
      await electron()?.window('newMeeting');
    } catch {
      setError(meetingText('createError'));
    } finally {
      setOpeningMeeting(false);
    }
  };
  useEffect(() => {
    dock.workflowChanged();
  }, [state.surface, meetingActivity]);
  useLayoutEffect(() => { setMeetingFocus(false); }, [meetingId, assistant.asking]);
  useEffect(() => {
    const key = (event: KeyboardEvent) => {
      // Electron can restore focus to the timer when the assistant closes.
      // Only keyboard navigation should keep the actions open after hover ends.
      if (event.key === 'Tab' && timed && !assistant.asking &&
          (event.target === document.body || content.current?.contains(event.target as Node))) {
        setMeetingFocus(true);
      }
      if (event.key !== 'Escape') return;
      if (submenu) { clearSubmenuTimer(); setSubmenu(null); (submenu === 'microphone' ? microphoneTrigger : actionsTrigger).current?.focus(); return; }
      if (menu || languageMenu) { (menu ? moreOptions : outputTrigger).current?.focus(); setMenu(false); setLanguageMenu(false); return; }
      if (translation) run('cancelTranslation');
      else if (result) run('reset');
      else if (state.recordingSetupFeedback && state.feedbackVisible) run('dismissFeedback', state.feedbackOperationId);
      else dock.collapse();
    };
    document.addEventListener('keydown', key);
    return () => document.removeEventListener('keydown', key);
  }, [translation, result, menu, languageMenu, submenu, timed, assistant.asking, state.recordingSetupFeedback, state.feedbackVisible, state.feedbackOperationId]);
  useEffect(() => {
    if (!translation) return;
    const focusLanguage = () => {
      const list = document.querySelector('.pill-languages');
      if (!list?.contains(document.activeElement)) list?.querySelector<HTMLButtonElement>('button')?.focus({preventScroll: true});
    };
    focusLanguage();
    window.addEventListener('focus', focusLanguage);
    return () => window.removeEventListener('focus', focusLanguage);
  }, [translation]);
  useEffect(() => {
    document.documentElement.classList.add('pill-surface');
    document.title = 'Clarify';
    const off = electron()?.subscribe(message => {
      if (message.event === 'workflow') { const next = message.state as unknown as WorkflowState; setUiLanguage(next.uiLanguage); setState(next); }
      if (message.event === 'meeting-status') setMeeting(message.state as MeetingIndicator);
    });
    void electron()?.ready();
    return () => {
      off?.(); document.documentElement.classList.remove('pill-surface');
    };
  }, []);
  useLayoutEffect(() => {
    if (!state.completionId || state.busy || state.recording || state.transitionPending || state.feedbackVisible) { setCompletion(""); return; }
    if (seenCompletion.current === state.completionId) return;
    seenCompletion.current = state.completionId;
    setCompletion(state.completionId);
    const timer = setTimeout(() => setCompletion(""), 1200);
    return () => clearTimeout(timer);
  }, [state.completionId, state.busy, state.recording, state.transitionPending, state.feedbackVisible]);
  const persistentFeedback = state.canRetryTranscription || state.recoveryResultVisible || state.recordingSetupFeedback || state.failureSetupPage;
  const feedbackDuration = !state.feedbackVisible || persistentFeedback ? 0 : state.cancellationVisible || state.refinementFailed ? 5000 : 3200;
  useEffect(() => {
    if (!feedbackDuration) return;
    const timer = setTimeout(() => run('dismissFeedback', state.feedbackOperationId), feedbackDuration);
    return () => clearTimeout(timer);
  }, [feedbackDuration, state.feedbackOperationId]);
  const frame = useRef<HTMLSpanElement>(null);
  const content = useRef<HTMLDivElement>(null);
  // Native hit testing must follow the painted edges throughout expansion.
  useLayoutEffect(() => {
    const host = electron();
    const elements = Array.from(document.querySelectorAll('[data-pill-interactive]:not([inert] *)'));
    let previousRegions = '';
    const update = () => {
      const regions = elements.map(element => {
        const bounds = element.getBoundingClientRect();
        const padding = element.hasAttribute("data-dock-hover-target") ? 8 : 0;
        const x = Math.max(0, bounds.x - padding), y = Math.max(0, bounds.y - padding);
        return {x, y, width: Math.min(innerWidth, bounds.right + padding) - x, height: Math.min(innerHeight, bounds.bottom + padding) - y};
      });
      // Controls lay out at their destination. Reveal only the part inside
      // the moving edge, and let tooltips extend outside once it settles.
      if (frame.current && content.current) {
        const bounds = frame.current.getBoundingClientRect();
        const box = content.current.getBoundingClientRect();
        const top = bounds.top - box.top;
        const left = bounds.left - box.left;
        const right = box.right - bounds.right;
        // The wave stays still on hover. It follows the edge only as chat opens or closes.
        if (timed) {
          const offset = Math.round((left + 1) * devicePixelRatio) / devicePixelRatio;
          content.current.style.setProperty('--meeting-offset', `${offset}px`);
        }
        // A shrinking frame can still contain the outgoing, wider controls.
        const clip = timed || top > 0 || left > 0 || right > 0 || content.current.closest('.pill-capture');
        content.current.style.clipPath = clip ? `inset(${top}px ${right}px 0 ${left}px round 18px)` : '';
      }
      const serialized = JSON.stringify(regions);
      if (serialized === previousRegions) return;
      previousRegions = serialized;
      void host?.window('regions', regions);
    };
    const observer = new ResizeObserver(update);
    window.addEventListener('resize', update);
    elements.forEach(element => observer.observe(element));
    update();
    // A transform changes the painted bounds without notifying ResizeObserver.
    const transitions = elements.flatMap(element => element.getAnimations()).filter(animation =>
      animation instanceof CSSTransition && ['scale', 'transform'].includes(animation.transitionProperty));
    let nextFrame = 0;
    const track = () => {
      update();
      if (transitions.some(animation => animation.playState === 'running')) nextFrame = requestAnimationFrame(track);
    };
    if (transitions.length) nextFrame = requestAnimationFrame(track);
    return () => { cancelAnimationFrame(nextFrame); observer.disconnect(); window.removeEventListener('resize', update); };
  }, [state.surface, menu, languageMenu, submenu, submenuPosition, completion, error, dock.expanded, meetingFocus, state.feedbackVisible, timed, meetingActivity, meetingId, assistant.asking, assistant.showCard, assistant.available, assistant.showPrompts]);
  const button = (label: string, icon: React.ReactNode, method: Method, disabled = false) => {
    const labeled = ['copyResult', 'finish', 'showResult', 'retryTranscription'].includes(method);
    return <button type="button" aria-label={t(label)} className={labeled ? 'pill-action' : undefined}
      disabled={disabled} onClick={() => run(method)}>{icon}{labeled && t(label)}</button>;
  };
  const processing = state.busy || state.transitionPending || state.surface === 'processing' || state.surface === 'voice_processing';
  const done = !!completion && !processing && !state.recording && !state.feedbackVisible;
  const capture = !meetingActive && !!(state.recording || processing || state.feedbackVisible || done);
  const starting = capture && ((state.transitionPending && !state.canRetryTranscription && !state.cancellationVisible) || (state.recording && !state.recordingReady));
  const problem = !!state.feedbackVisible && (state.surface === 'error' || state.surface === 'voice_error' || !!state.refinementFailed || !!state.recordingSetupFeedback);
  const listening = !!state.recording && !starting && !state.feedbackVisible;
  const showControls = state.showRecordingStop && (starting || listening) && !state.feedbackVisible;
  const processingLabel = state.mode === 'translation' || state.mode === 'voice_translation' ? 'Traduzindo' : 'Processando';
  const meeting = !capture && !result && !translation ? meetingActivity : undefined;
  const meetingRecording = meeting === "recording";
  const controls = timed && !!meetingId && !assistant.asking && (dock.expanded || meetingFocus);
  const time = timed && !assistant.asking ? elapsed(meetingDuration) : undefined;
  const meetingButton = meeting && <button type="button" className="pill-meeting-open"
    aria-label={meetingRecording ? meetingsLabel("workspace") : meeting === "paused" ? meetingsLabel("paused") : undefined}
    aria-description={time}
    onClick={() => void electron()?.call("meetings", "open", []).catch(error => setError(String(error)))}>
    {meetingRecording ? <CaptureWave level={meetingLevel ?? 0} active bars={8} />
      : meeting === "paused" ? <Pause aria-hidden="true" /> : <span key={meeting}>{meetingsLabel(meeting)}</span>}
    {time && <span className="pill-meeting-time">{time}</span>}
  </button>;
  const collapsed = !dock.expanded && !capture && !result && !translation && !meeting && !menu && !languageMenu && !error;
  // The dock and capture share a layer so their controls can crossfade.
  // Keep the meter mounted while composing so it retains the latest audio history.
  const view = result ? "result" : translation ? "translation"
    : meeting ? "meeting" : "dock";
  const showTools = !capture && !result && !translation && (!meeting || meeting === "interrupted");
  return <main className="pill-stage" onPointerDownCapture={dock.press} onPointerUpCapture={dock.release} onPointerCancelCapture={dock.release}>
    <section data-collapsed={collapsed} data-surface={state.surface} data-feedback={!!state.feedbackVisible}
      data-setup-feedback={!!state.recordingSetupFeedback} data-feedback-problem={problem}
      data-starting={!!starting} data-done={done} data-target={!!state.targetIcon} data-recording={!!state.recording}
      data-meeting={meeting} data-asking={!!meeting && assistant.asking} data-controls={controls}
      data-assistant={!!meeting && assistant.available}
      className={`workflow-pill ${result || translation ? 'pill-panel' : capture ? 'pill-capture' : 'pill-idle'}${meeting ? ' pill-meeting' : ''}${collapsed ? ' pill-collapsed' : ''}`} aria-label={meeting ? meetingsLabel(meeting) : t(state.status || 'Clarify')} aria-busy={!!starting}
      tabIndex={!meeting && !capture && !result && !translation ? 0 : undefined}
      onPointerEnter={dock.pointerEnter} onPointerLeave={dock.pointerLeave}
      onFocusCapture={timed ? undefined : dock.expand}
      onBlurCapture={event => {
        if (timed && !event.currentTarget.contains(event.relatedTarget)) setMeetingFocus(false);
      }}
      onKeyDown={event => {
        if (timed && event.key === 'Escape') setMeetingFocus(false);
        if (assistant.asking && event.key === 'Escape') { event.stopPropagation(); assistant.collapse(); return; }
        if (!capture && !result && !translation && (event.key === 'Enter' || event.key === ' ') && event.target === event.currentTarget) { event.preventDefault(); dock.expand(); return; }
        if (!translation || !['ArrowDown', 'ArrowUp'].includes(event.key)) return;
        event.preventDefault();
        const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('.pill-languages button'));
        if (!buttons.length) return;
        const index = buttons.indexOf(document.activeElement as HTMLButtonElement);
        const next = index < 0 ? (event.key === 'ArrowDown' ? 0 : buttons.length - 1) : (index + (event.key === 'ArrowDown' ? 1 : buttons.length - 1)) % buttons.length;
        buttons[next]?.focus();
      }}
    >
      <span className="pill-size" aria-hidden="true">
        <span ref={frame} className="pill-frame" data-pill-interactive data-dock-hover-target={!result && !translation ? "" : undefined}>
          <span className="dock-handle" />
        </span>
      </span>
      <div ref={content} key={view} className="pill-content" inert={collapsed} aria-hidden={collapsed}>
      {result ? <>
        <div className="pill-result" aria-label={t('Resultado')}>{state.result || t(state.status || '')}</div>
        <div className="pill-actions">{button('Copiar', <Copy />, 'copyResult')}{state.surface === 'result' && button('Concluir', <Check />, 'finish')}{button('Fechar', <X />, 'reset')}</div>
      </> : translation ? <>
        <div className="pill-actions"><span>{t('Traduzir para')}</span>{button('Cancelar', <X />, 'cancelTranslation')}</div>
        <div className="pill-languages">{state.translationOptions?.map(option => <button key={option.code} onClick={() => run('chooseTranslation', option.code)}><LanguageMark code={option.code} /><span>{option.label || option.name || option.code}</span></button>)}</div>
      </> : capture ? <>
        {state.targetIcon && !done && !state.feedbackVisible && !showControls && <img className="pill-target-icon" src={state.targetIcon} alt="" />}
        <span className="pill-sr-only" role="status">{t(done ? 'Concluído' : state.feedbackVisible ? state.feedbackTitle || '' : state.status || (starting ? 'Iniciando' : processing ? processingLabel : ''))}</span>
        <div className="pill-live-layer" inert={!!state.feedbackVisible} data-visible={!state.feedbackVisible && !done} aria-hidden={!!state.feedbackVisible || done}>
          <div className="pill-motion-layer" aria-hidden="true" data-visible={!!starting}><LoaderCircle className="pill-spinner" /></div>
          <div className="pill-motion-layer" aria-hidden="true" data-visible={listening}>
            <CaptureWave level={state.level || 0} active={listening} />
          </div>
          <div className="pill-motion-layer" aria-hidden="true" data-visible={!!processing && !starting && !state.recording}><div className="pill-typing"><i /><i /><i /></div></div>
          <PillOverlay>{showControls && <div className="pill-recording-actions">
            <div className="pill-cancel">{button('Cancelar gravação', <X />, 'cancelRecording', !state.recordingReady)}</div>
            <div className="pill-stop">{button('Parar gravação', <Square />, 'stopRecording', !state.recordingReady)}</div>
          </div>}</PillOverlay>
        </div>
        <PillOverlay>{state.feedbackVisible && <div key={state.feedbackOperationId} className="pill-feedback-layer" data-problem={problem} data-cancelled={!!state.cancellationVisible}>
          {problem ? <TriangleAlert className="pill-problem-icon" aria-hidden="true" />
            : state.targetIcon && <img className="pill-target-icon" src={state.targetIcon} alt="" />}
          <span className="pill-feedback-label" title={t(state.feedbackTitle || '')}>{t(state.cancellationVisible ? 'Cancelada' : state.feedbackTitle || '')}</span>
          <div className="pill-feedback-actions">
            {state.recordingSetupFeedback ? <>
              {state.canOpenRecordingSetup && <button className="pill-undo" onClick={() => run('openRecordingSetup', state.feedbackOperationId)}>{t('recording_fix_setup')}</button>}
              <button aria-label={t('Fechar')} onClick={() => run('dismissFeedback', state.feedbackOperationId)}><X /></button>
            </> : state.cancellationVisible ? <button className="pill-undo" disabled={!state.canUndoCancellation} onClick={() => run('undoCancellation')}>{t('Desfazer')}</button> : <>
              {state.recoveryResultVisible ? button('Copiar', <Copy />, 'copyResult') : state.canShowResult && button('Ver resultado', <Eye />, 'showResult')}
              {state.failureSetupPage && <button className="pill-undo" onClick={() => run('openFailureSetup')}>{t('recording_fix_setup')}</button>}
              {state.canRetryTranscription && button('Tentar novamente', <RotateCcw />, 'retryTranscription')}
              <button aria-label={t('Fechar')} onClick={() => run('dismissFeedback', state.feedbackOperationId)}><X /></button>
            </>}
          </div>
        </div>}</PillOverlay>
      </> : <>
        {meetingButton}
        {assistant.available && <PillComposer assistant={assistant} visible={controls || assistant.asking} />}
        {timed && meetingId && !assistant.asking && <div className="pill-meeting-actions" inert={!controls} aria-hidden={!controls}>
          <button type="button" className="pill-meeting-stop" aria-label={meetingsLabel("stop")}
            onClick={() => void electron()?.window("stopMeeting", meetingId).catch(error => setError(String(error)))}>
            <Square aria-hidden="true" />
          </button>
        </div>}
      </>}
      {view === "dock" && <div className="pill-motion-layer pill-done-layer" data-visible={done} aria-hidden="true">
        <span className="pill-done-content"><Check className="pill-success" /><span>{t("Concluído")}</span></span>
      </div>}
      <PillOverlay>{showTools && <div className="pill-tools">
          <span className="pill-dictate-wrap">
            <button type="button" className="pill-dictate" aria-label={t('Iniciar gravação')}
              aria-description={state.recordingSetupMessage ? t(state.recordingSetupMessage) : undefined}
              disabled={!!state.recordingSetupMessage} onClick={() => run('startRecordingFromButton')}>
              <Mic />
            </button>
            <span className="pill-tooltip" aria-hidden="true">{state.recordingSetupMessage
              ? t(state.recordingSetupMessage)
              : <>{t('Ditar')}{state.recordingShortcut && <kbd>{state.recordingShortcut}</kbd>}</>}</span>
          </span>
          {electron()?.separateMeetingWindow && !meetingActivity && <button type="button" className="pill-new-meeting"
            aria-label={meetingText('create')} disabled={openingMeeting} onClick={event => {
              if (event.detail <= 1) void newMeeting();
            }}>
            <UsersRound aria-hidden="true" /><span className="pill-tooltip">{meetingText('create')}</span>
          </button>}
          <span className="pill-separator" aria-hidden="true" />
          <button ref={outputTrigger} className="pill-language" aria-label={t('Idioma de saída')} aria-expanded={languageMenu}
            aria-description={state.language && state.language !== 'auto' ? languageName(state.language, state.uiLanguage || 'en') : t('Keep original language')}
            onClick={event => {
              keyboardOpen.current = event.detail === 0;
              clearSubmenuTimer(); setSubmenu(null); setLanguageMenu(!languageMenu); setMenu(false);
            }}>
            <LanguageMark code={state.language} />
            <span className="pill-tooltip">{t("Idioma de saída")}</span>
          </button>
          <button ref={moreOptions} aria-label={t('Mais opções')} aria-expanded={menu} onClick={event => {
            keyboardOpen.current = event.detail === 0;
            setMenu(!menu); setLanguageMenu(false); setSubmenu(null);
            if (!menu) void electron()?.call('workflow', 'refreshMicrophones', []).catch(error => setError(String(error)));
          }}><Ellipsis /><span className="pill-tooltip">{t("Mais opções")}</span>{state.updateAvailable && <i className="pill-update-dot" />}</button>
      </div>}</PillOverlay>
      </div>
    </section>
    {meeting && <PillOverlay key={meetingId}>{assistant.showCard && <PillCard assistant={assistant} />}</PillOverlay>}
    {meeting && <PillOverlay>{assistant.showPrompts && <PillPrompts assistant={assistant} />}</PillOverlay>}
    <PillOverlay>{capture && listening && (state.liveTranscript || state.durationWarning) &&
      <RecordingNotice text={state.liveTranscript} warning={state.durationWarning} />}</PillOverlay>
    <PillOverlay>{languageMenu && <nav ref={outputMenu} onKeyDown={event => moveButtonFocus(event)} data-pill-interactive className="pill-menu pill-language-menu" onPointerEnter={dock.pointerEnter} onPointerLeave={dock.pointerLeave} aria-label={t('Idioma de saída')}>
      {['auto', 'en', 'pt', 'es', 'de', 'ru'].map(code => <button key={code} aria-pressed={(state.language || "auto") === code} onClick={event => {
        if (event.detail === 0) outputTrigger.current?.focus();
        setLanguageMenu(false);
        void electron()?.call('settings', 'savePreference', ['setLanguage', [code]]).catch(error => setError(String(error)));
      }}><LanguageMark code={code} /><span>{code === 'auto' ? t('Keep original language') : languageName(code, state.uiLanguage || 'en')}</span>{state.language === code && <Check className="language-selected" />}</button>)}
    </nav>}</PillOverlay>
    <PillOverlay>{menu && <nav ref={quickMenu} onKeyDown={event => moveButtonFocus(event)} data-pill-interactive className="pill-menu pill-quick-menu" onPointerEnter={dock.pointerEnter} onPointerLeave={dock.pointerLeave} aria-label={t('Mais opções')}>
      {state.recordingSetupAvailable && <button aria-description={t(state.recordingSetupMessage || '')} onPointerEnter={() => hoverSubmenu(null)} onClick={() => run('resolveRecordingSetup')}><TriangleAlert />{t('recording_fix_setup')}</button>}
      <button ref={microphoneTrigger} className="pill-submenu-trigger" aria-haspopup="menu" aria-expanded={submenu === 'microphone'}
        onPointerEnter={() => hoverSubmenu('microphone')} onClick={() => openSubmenu('microphone')}
        onKeyDown={event => { if (event.key === 'ArrowRight') { event.preventDefault(); openSubmenu('microphone', true); } }}><Mic />{t('Microfone')}<ChevronRight className="pill-submenu-chevron" aria-hidden /></button>
      <button ref={actionsTrigger} className="pill-submenu-trigger" aria-haspopup="menu" aria-expanded={submenu === 'actions'}
        onPointerEnter={() => hoverSubmenu('actions')} onClick={() => openSubmenu('actions')}
        onKeyDown={event => { if (event.key === 'ArrowRight') { event.preventDefault(); openSubmenu('actions', true); } }}><Sparkles aria-hidden />{t('Ações de texto')}<ChevronRight className="pill-submenu-chevron" aria-hidden /></button>
      <button onPointerEnter={() => hoverSubmenu(null)} onClick={() => run('openSettings')}><Settings />{t('Configurações')}</button>
      <button onPointerEnter={() => hoverSubmenu(null)} onClick={() => run('openFiles')}><FileAudio />{t('Transcrever arquivos')}</button>
      <button onPointerEnter={() => hoverSubmenu(null)} disabled={!state.canPasteLastTranscription} onClick={() => run('pasteLastTranscription')}><ClipboardPaste />{t('Colar última transcrição')}</button>
      {state.updateAvailable && <button onPointerEnter={() => hoverSubmenu(null)} disabled={state.updateBusy} onClick={() => run('installUpdate')}><RotateCcw />{t('Instalar atualização')} {state.updateVersion}</button>}
    </nav>}</PillOverlay>
    <PillOverlay>{menu && submenu && <nav key={submenu} ref={sideMenu} data-pill-interactive className="pill-menu pill-submenu" role="menu" style={submenuPosition}
      aria-label={t(submenu === 'microphone' ? 'Microfone' : 'Ações de texto')}
      onPointerEnter={() => { clearSubmenuTimer(); dock.pointerEnter(); }} onPointerLeave={dock.pointerLeave}
      onKeyDown={event => {
        if (event.key === 'ArrowLeft') { event.preventDefault(); event.stopPropagation(); openSubmenu(null); (submenu === 'microphone' ? microphoneTrigger : actionsTrigger).current?.focus(); }
        moveButtonFocus(event);
      }}>
      {submenu === 'microphone' ? state.microphoneDevices?.length ? state.microphoneDevices.map(device => <button key={device.id} role="menuitemradio" aria-checked={state.quickMicrophoneId === device.id}
        disabled={state.microphoneInventoryBusy} onClick={() => run('selectQuickMicrophone', device.id)}><Check className="pill-submenu-check" data-selected={state.quickMicrophoneId === device.id} aria-hidden /><span>{device.label}</span></button>)
        : <button role="menuitem" disabled>{t(state.microphoneInventoryBusy ? 'Carregando…' : 'Sem microfones')}</button>
        : state.textActions?.length ? state.textActions.map(action => <button key={action.id} role="menuitem" disabled={!action.enabled || state.busy} onClick={() => run('runTextAction', action.id)}><span>{action.name}</span></button>)
        : <button role="menuitem" disabled>{t('Nenhuma ação salva.')}</button>}
    </nav>}</PillOverlay>
    <PillOverlay>{error && <div data-pill-interactive className="pill-error" onPointerEnter={dock.pointerEnter} onPointerLeave={dock.pointerLeave} role="alert">{error}<button onClick={() => setError('')} aria-label={t('Fechar')}><X /></button></div>}</PillOverlay>
  </main>;
}
