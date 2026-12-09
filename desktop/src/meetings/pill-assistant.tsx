import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { ArrowUp, MessageCircle, Square, X } from "lucide-react";
import { electron } from "../platform";
import { meetingFormat, meetingText as m } from "../pages/meetings-copy";
import { AssistantLog, AssistantPrompts, sendOnEnter, useAssistantChat } from "./assistant";
import type { AssistantState } from "./bridge";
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
  const asked = useRef(false);
  const field = useRef<HTMLTextAreaElement>(null);
  const card = useRef<HTMLDivElement>(null);
  const log = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const focused = useRef(false);
  const chat = useAssistantChat({
    meetingId: meetingId ?? "",
    assistant: meetingId ? assistant : null,
    onAsked: () => { follow.current = true; setOpen(true); },
  });
  // Errors and the cloud consent appear in the card, so it opens for them.
  const needsCard = !!chat.errorText || chat.consent !== null;
  useEffect(() => { if (needsCard) setOpen(true); }, [needsCard]);
  const available = !!meetingId && !!chat.route;

  const focus = useCallback(async () => {
    if (!focused.current) {
      focused.current = true;
      await electron()?.window("assistantFocus", true).catch(() => { focused.current = false; });
    }
    field.current?.focus();
  }, []);
  const release = useCallback(() => {
    if (!focused.current) return;
    focused.current = false;
    void electron()?.window("assistantFocus", false).catch(() => {});
  }, []);
  const ask = () => { setAsking(true); void focus(); };
  const collapse = useCallback(() => {
    setAsking(false);
    setOpen(false);
    chat.cancelConsent();
    release();
  }, [chat.cancelConsent, release]);

  // A click in another app takes focus away: give the pill back its passive state.
  useEffect(() => {
    window.addEventListener("blur", release);
    return () => window.removeEventListener("blur", release);
  }, [release]);
  // An ended meeting, or a removed route, closes the assistant.
  useEffect(() => { if (!available) collapse(); }, [available, collapse]);
  // An answer started elsewhere, such as a shortcut, opens the card without taking focus.
  const requestId = chat.job?.requestId;
  useEffect(() => {
    if (!requestId) return;
    if (!asked.current) setInstant(true);
    asked.current = false;
    follow.current = true;
    setOpen(true);
  }, [requestId]);
  const send = (keyboard: boolean) => {
    asked.current = true;
    setInstant(keyboard);
    chat.send();
  };

  const showCard = available && open && (chat.hasConversation || chat.consent !== null || !!chat.errorText);
  // The card may use 40% of the screen. The host grows the window upward to fit it.
  useLayoutEffect(() => {
    document.documentElement.style.setProperty("--pill-assistant-max", `${Math.round(screen.availHeight * 0.4)}px`);
  }, []);
  // A long question grows the composer upward, up to three lines. The card
  // sits above whatever height the composer has.
  useLayoutEffect(() => {
    const pill = field.current?.closest<HTMLElement>(".workflow-pill");
    const element = card.current;
    const root = document.documentElement;
    const report = (height: number) => void electron()?.window("assistantHeight", height).catch(() => {});
    if (!asking && !showCard) { report(0); return; }
    const measure = () => {
      const composer = Math.ceil(pill?.getBoundingClientRect().height ?? 40);
      root.style.setProperty("--pill-composer-height", `${composer}px`);
      if (showCard && element) report(Math.ceil(element.getBoundingClientRect().height) + Math.max(0, composer - 40) + 12);
    };
    const observer = new ResizeObserver(measure);
    if (pill) observer.observe(pill);
    if (element) observer.observe(element);
    measure();
    return () => { observer.disconnect(); report(0); };
  }, [asking, showCard]);

  // Only a finished shortcut answer counts down, and only while nobody types.
  const job = chat.job;
  const countdown = showCard && !asking && !chat.consent && !!job && job.origin === "shortcut"
    && (job.status === "done" || job.status === "stopped");
  const countdownBar = useDismissCountdown(countdown, job?.text ?? "", job?.requestId ?? "", () => setOpen(false));

  return { chat, asking, open, instant, showCard, available, field, card, log, follow, ask, send, focus, collapse, setOpen, countdown, countdownBar };
}
type PillAssistant = ReturnType<typeof usePillAssistant>;

/** The pill row while the user asks: live wave, question field, Send or Stop, and Close. */
export function PillComposer({ assistant, wave }: { assistant: PillAssistant; wave: ReactNode }) {
  const { chat, field, focus, collapse, send } = assistant;
  const fieldId = useId();
  return <div className="pill-assistant-composer" onKeyDown={event => { if (event.key === "Escape") { event.stopPropagation(); collapse(); } }}>
    {wave}
    <label className="pill-sr-only" htmlFor={fieldId}>{m("askPlaceholder")}</label>
    <textarea id={fieldId} ref={field} rows={1} maxLength={4000} value={chat.draft} placeholder={m("askPlaceholder")}
      onPointerDown={() => void focus()} onChange={event => chat.setDraft(event.target.value)} onKeyDown={sendOnEnter(() => send(true))} />
    {chat.streaming
      ? <button type="button" aria-label={m("askStop")} onClick={chat.stop}><Square className="meeting-assistant-swap" aria-hidden="true" /></button>
      : <button type="button" className="pill-assistant-send" aria-label={m("askSend")} disabled={!chat.draft.trim() || chat.sending} onClick={() => send(false)}>
        <ArrowUp className={chat.job ? "meeting-assistant-swap" : undefined} aria-hidden="true" />
      </button>}
    <button type="button" aria-label={m("askClose")} onClick={collapse}><X aria-hidden="true" /></button>
  </div>;
}

/** Quick prompts above the pill while the user asks and no card is open. */
export function PillPrompts({ assistant }: { assistant: PillAssistant }) {
  const { chat, asking, showCard, available } = assistant;
  if (!available || !asking || showCard || chat.draft.trim() || chat.streaming || !chat.prompts.length) return null;
  return <div data-pill-interactive className="pill-assistant-prompt-row"
    onKeyDown={event => { if (event.key === "Escape") { event.stopPropagation(); assistant.collapse(); } }}>
    <AssistantPrompts chat={chat} pill />
  </div>;
}

/** The Ask button in the small recording pill. */
export function PillAskButton({ assistant }: { assistant: PillAssistant }) {
  return <button type="button" className="pill-assistant-ask" aria-label={m("assistant")} onClick={assistant.ask}>
    <MessageCircle aria-hidden="true" />
  </button>;
}

/** The card above the pill: the conversation, or the consent for a cloud route. */
export function PillCard({ assistant }: { assistant: PillAssistant }) {
  const { chat, card, log, follow, collapse, setOpen, showCard, instant, countdown, countdownBar } = assistant;
  const headingId = useId();
  if (!showCard) return null;
  const provider = chat.route?.label ?? "";
  return <div ref={card} data-pill-interactive className="meeting-assistant-card pill-assistant-card" data-instant={instant || undefined}
    onKeyDown={event => { if (event.key === "Escape") { event.stopPropagation(); collapse(); } }}>
    {/* No visible header: it would only repeat where the user is. The title stays
        for screen readers. The consent is its own question and Cancel closes it. */}
    <span id={headingId} className="pill-sr-only">{m("assistant")}</span>
    {chat.consent === null && <button type="button" className="pill-assistant-close" aria-label={m("askClose")}
      onClick={() => setOpen(false)}><X aria-hidden="true" /></button>}
    {chat.consent !== null ? <div className="pill-assistant-consent" role="alertdialog" aria-labelledby={`${headingId}-consent`}>
      <strong id={`${headingId}-consent`}>{meetingFormat("askConsentTitle", { provider })}</strong>
      <p>{m("askConsentHint")}</p>
      <div>
        <button type="button" onClick={chat.cancelConsent}>{m("cancel")}</button>
        <button type="button" className="pill-assistant-primary" onClick={() => void chat.accept()}>{m("askConsentConfirm")}</button>
      </div>
    </div> : <AssistantLog chat={chat} labelledBy={headingId} follow={follow} log={log} />}
    {chat.errorText && <p className="error meeting-assistant-error" role="alert">{chat.errorText}</p>}
    {countdown && <div ref={countdownBar} className="pill-assistant-countdown" aria-hidden="true" />}
  </div>;
}
