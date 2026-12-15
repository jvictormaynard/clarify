import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { ArrowUp, ChevronDown, ChevronUp, Square, X } from "lucide-react";
import { electron } from "../platform";
import { meetingText as m } from "../pages/meetings-copy";
import { AssistantLog, AssistantPrompts, sendOnEnter, useAssistantChat } from "./assistant";
import { MAX_ASSISTANT_TEXT, type AssistantState } from "./bridge";
import "../styles/meetings.css";

/** 10 s, plus 1 s for each 15 words, at most 30 s. */
export function dismissDelay(text: string) {
  const words = text.trim() ? text.trim().split(/\s+/).length : 0;
  return Math.min(30_000, 10_000 + Math.round(words / 15) * 1000);
}

/**
 * A shortcut answer closes by itself. A bar drains from full to empty, with no
 * label; it starts only after the answer is complete. The pointer anywhere on
 * the pill or card pauses it, and it resumes with at least 5 s left. Reduced
 * motion keeps the bar but moves it in 1 s steps.
 */
function useDismissCountdown(active: boolean, text: string, key: string, onEnd: () => void) {
  const bar = useRef<HTMLDivElement>(null);
  const ended = useRef(onEnd);
  ended.current = onEnd;
  // Hover is known before the bar starts: a reader may already point at the card.
  const hovering = useRef(false);
  const change = useRef<((hover: boolean) => void) | null>(null);
  useEffect(() => electron()?.onWindow(event => {
    if (event !== "pointer-enter" && event !== "pointer-leave") return;
    hovering.current = event === "pointer-enter";
    change.current?.(hovering.current);
  }), []);
  useLayoutEffect(() => {
    const element = bar.current;
    if (!active || !element) return;
    const duration = dismissDelay(text);
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const animation = element.animate([{ transform: "scaleX(1)" }, { transform: "scaleX(0)" }], {
      duration, easing: reduced ? `steps(${Math.round(duration / 1000)})` : "linear", fill: "forwards",
    });
    animation.onfinish = () => ended.current();
    change.current = hover => {
      if (hover) { animation.pause(); return; }
      const left = duration - Number(animation.currentTime ?? 0);
      // Give the reader at least 5 s after they move away.
      animation.updatePlaybackRate(left < 5000 ? left / 5000 : 1);
      animation.play();
    };
    if (hovering.current) animation.pause();
    return () => { change.current = null; animation.onfinish = null; animation.cancel(); };
  }, [active, key, text]);
  return bar;
}

/**
 * The meeting assistant in the always-on-top pill. The pill stays passive while
 * the call has focus. It asks the host for focus only while the user types, and
 * gives it back on Escape, on Close and when the user clicks another app.
 */
export function usePillAssistant(meetingId: string | undefined, assistant: AssistantState | null | undefined) {
  const [asking, setAsking] = useState(false);
  const [open, setOpen] = useState(false);
  // A card opened from the keyboard (Enter, or a global shortcut) appears at once.
  const [instant, setInstant] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);
  const log = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const focused = useRef(false);
  const dismissedSend = useRef(false);
  const chat = useAssistantChat({
    meetingId: meetingId ?? "",
    assistant: meetingId ? assistant : null,
  });
  const available = !!meetingId && !!chat.route;

  const focus = useCallback(async () => {
    if (!focused.current) {
      focused.current = true;
      await electron()?.window("assistantFocus", true).catch(() => { focused.current = false; });
    }
    if (focused.current) field.current?.focus({ preventScroll: true });
  }, []);
  const release = useCallback(() => {
    if (!focused.current) return;
    focused.current = false;
    void electron()?.window("assistantFocus", false).catch(() => {});
  }, []);
  const reveal = (keyboard: boolean) => {
    dismissedSend.current = false;
    follow.current = true;
    setInstant(keyboard);
    setOpen(true);
    void focus();
  };
  const ask = (keyboard = false) => {
    if (asking) { void focus(); return; }
    setAsking(true);
    reveal(keyboard);
  };
  const hide = useCallback(() => {
    dismissedSend.current = chat.sending;
    setOpen(false);
  }, [chat.sending]);
  const collapse = useCallback(() => {
    hide();
    field.current?.blur();
    setAsking(false);
    chat.cancelConsent();
    release();
  }, [chat.cancelConsent, hide, release]);

  // A click in another app takes focus away: give the pill back its passive state.
  useEffect(() => {
    window.addEventListener("blur", release);
    return () => window.removeEventListener("blur", release);
  }, [release]);
  // An ended meeting, or a removed route, closes the assistant.
  useEffect(() => { if (!available) collapse(); }, [available, collapse]);
  // Escape or Hide wins over a late reply. A new shortcut can still open
  // a card without taking keyboard focus from the call.
  const requestId = chat.job?.requestId;
  const shortcut = chat.job?.origin === "shortcut";
  useLayoutEffect(() => {
    dismissedSend.current = false;
    setOpen(false);
    setAsking(false);
    release();
  }, [meetingId, release]);
  useEffect(() => {
    if (!requestId) return;
    if (dismissedSend.current && !shortcut) {
      dismissedSend.current = false;
      return;
    }
    if (shortcut || !asking) setInstant(true);
    follow.current = true;
    setOpen(true);
  }, [requestId, shortcut]);
  useEffect(() => {
    if (chat.notice || (asking && (chat.errorText || chat.consent))) setOpen(true);
  }, [chat.notice?.code, chat.notice?.promptId, chat.errorText, !!chat.consent, asking]);
  const send = (keyboard: boolean) => {
    if (!chat.draft.trim() || chat.sending || chat.streaming) return;
    reveal(keyboard);
    chat.send();
  };

  const showCard = available && open && !!(chat.hasConversation || chat.submitting || chat.consent || chat.errorText || chat.historyError);
  // Reserve transparent space once. A growing answer must not move or
  // resize the native window for every new line.
  useLayoutEffect(() => {
    if (!showCard) return;
    let reserved = 0;
    const reserve = () => {
      const height = Math.round(screen.availHeight * 0.4);
      if (height === reserved) return;
      reserved = height;
      document.documentElement.style.setProperty("--pill-assistant-max", height + "px");
      void electron()?.window("assistantHeight", height).catch(() => {});
    };
    reserve();
    window.addEventListener("resize", reserve);
    return () => {
      window.removeEventListener("resize", reserve);
      void electron()?.window("assistantHeight", 0).catch(() => {});
    };
  }, [showCard]);
  // A long question grows upward. Keep the card above the last input line.
  useLayoutEffect(() => {
    const pill = field.current?.closest<HTMLElement>(".workflow-pill");
    if (!pill || (!asking && !showCard)) return;
    const measure = () => document.documentElement.style.setProperty(
      "--pill-composer-height", Math.ceil(pill.getBoundingClientRect().height) + "px");
    const observer = new ResizeObserver(measure);
    observer.observe(pill);
    measure();
    return () => observer.disconnect();
  }, [asking, showCard]);

  // Only a finished shortcut answer counts down, and only while nobody types.
  const job = chat.job;
  const countdown = showCard && !asking && !chat.consent && !!job && job.origin === "shortcut"
    && (job.status === "done" || job.status === "stopped");
  const countdownBar = useDismissCountdown(countdown, job?.text ?? "", job?.requestId ?? "", () => setOpen(false));

  const showPrompts = available && asking && !showCard && !chat.draft.trim() && !chat.streaming && chat.prompts.length > 0;
  return { chat, asking, reveal, instant, showCard, showPrompts, available, field, log, follow, ask, send, focus, collapse, hide, countdown, countdownBar };
}
type PillAssistant = ReturnType<typeof usePillAssistant>;

/** The same field accepts the first keystroke and the rest of the question.
 * Hover alone must never take native focus away from the call. */
export function PillComposer({ assistant, visible }: { assistant: PillAssistant; visible: boolean }) {
  const { chat, field, asking, ask, collapse, send } = assistant;
  const fieldId = useId();
  return <div className="pill-assistant-composer" inert={!visible} aria-hidden={!visible}>
    <label className="pill-sr-only" htmlFor={fieldId}>{m("askPlaceholder")}</label>
    <textarea id={fieldId} ref={field} rows={1} maxLength={MAX_ASSISTANT_TEXT}
      value={asking ? chat.draft : ""} placeholder={m("askInline")}
      onPointerDown={event => {
        if (event.button !== 0) return;
        if (!asking) event.preventDefault();
        ask();
      }}
      onChange={event => {
        if (!asking) ask(true);
        chat.setDraft(asking ? event.target.value : (chat.draft + event.target.value).slice(0, MAX_ASSISTANT_TEXT));
      }}
      onKeyDown={sendOnEnter(() => asking ? send(true) : ask(true))} />
    {asking && <>
      {!assistant.showCard && chat.hasConversation &&
        <button type="button" aria-label={m("askOpen")} onClick={event => assistant.reveal(event.detail === 0)}>
          <ChevronUp aria-hidden="true" />
        </button>}
      {chat.streaming
        ? <button type="button" className="pill-assistant-stop" aria-label={m("askStop")} onClick={() => { void assistant.focus(); chat.stop(); }}><Square className="meeting-assistant-swap" aria-hidden="true" /></button>
        : <button type="button" className="pill-assistant-send" aria-label={m("askSend")} disabled={!chat.draft.trim() || chat.sending} onClick={event => send(event.detail === 0)}>
          <ArrowUp className={chat.job ? "meeting-assistant-swap" : undefined} aria-hidden="true" />
        </button>}
      <button type="button" aria-label={m("askClose")} onClick={collapse}><X aria-hidden="true" /></button>
    </>}
  </div>;
}

/** Quick prompts above the pill while the user asks and no card is open. */
export function PillPrompts({ assistant }: { assistant: PillAssistant }) {
  const { chat } = assistant;
  return <div data-pill-interactive className="pill-assistant-prompt-row"
    onClickCapture={event => {
      if ((event.target as Element).closest("button")) assistant.reveal(event.detail === 0);
    }}
    onKeyDown={event => { if (event.key === "Escape") { event.stopPropagation(); assistant.collapse(); } }}>
    <AssistantPrompts chat={chat} pill />
  </div>;
}

/** The card above the pill: the conversation, or the consent for a cloud route. */
export function PillCard({ assistant }: { assistant: PillAssistant }) {
  const { chat, log, follow, collapse, hide, instant, countdown, countdownBar } = assistant;
  const headingId = useId();
  return <div data-pill-interactive className="meeting-assistant-card pill-assistant-card" data-instant={instant || !!chat.notice || undefined}
    onKeyDown={event => { if (event.key === "Escape") { event.stopPropagation(); collapse(); } }}>
    {/* No visible header: it would only repeat where the user is. The title stays
        for screen readers. The consent is its own question and Cancel closes it. */}
    <span id={headingId} className="pill-sr-only">{m("assistant")}</span>
    {chat.consent === null && <button type="button" className="pill-assistant-close"
      aria-label={m(assistant.asking ? "askHide" : "askClose")}
      onClick={() => {
        hide();
        if (assistant.asking) void assistant.focus();
      }}>
      {assistant.asking ? <ChevronDown aria-hidden="true" /> : <X aria-hidden="true" />}
    </button>}
    {chat.consent !== null ? <div className="pill-assistant-consent" role="alertdialog" aria-labelledby={`${headingId}-consent`}>
      <strong id={`${headingId}-consent`}>{chat.consentTitle}</strong>
      <p>{chat.consentHint}</p>
      <div>
        <button type="button" onClick={() => { chat.cancelConsent(); if (assistant.asking) void assistant.focus(); }}>{m("cancel")}</button>
        <button type="button" className="pill-assistant-primary" onClick={() => { if (assistant.asking) void assistant.focus(); void chat.accept(); }}>{chat.consentAction}</button>
      </div>
    </div> : (chat.hasConversation || chat.submitting || chat.historyError) &&
      <AssistantLog chat={chat} labelledBy={headingId} follow={follow} log={log} />}
    {chat.errorText && <p className="error meeting-assistant-error" role="alert">{chat.errorText}</p>}
    {countdown && <div ref={countdownBar} className="pill-assistant-countdown" aria-hidden="true" />}
  </div>;
}
