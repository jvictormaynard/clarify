import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { ArrowUp, Check, Cloud, Copy, Lock, MessagesSquare, NotebookPen, SquarePen, Square, X } from "lucide-react";
import { ClarifyLogo } from "../components/clarify-logo";
import { Button, Confirm, TextArea } from "../components/ui";
import { meetingError, meetingFormat, meetingText as m } from "../pages/meetings-copy";
import {
  assistantAsk,
  assistantClear,
  assistantConsent,
  assistantHistory,
  assistantStop,
  meetingCopy,
  type AssistantJob,
  type AssistantMessage,
  type AssistantState,
} from "./bridge";
import { MarkdownText } from "./markdown";

const errorCode = (error: unknown) => error instanceof Error ? error.message : "assistant_failed";

/**
 * The meeting window's chat. The composer stays at the bottom on every tab; the
 * card above it shows the conversation, newest at the bottom. Python owns the
 * request, its route and the saved messages. This view only renders them.
 */
export function MeetingAssistant({ meetingId, assistant, readOnly, openModels, onAddToNotes }: {
  meetingId: string;
  assistant?: AssistantState;
  readOnly?: boolean;
  openModels: () => void;
  onAddToNotes: (text: string) => void;
}) {
  const route = assistant?.route ?? null;
  const job = assistant?.job?.meetingId === meetingId ? assistant.job : null;
  const revision = assistant?.revision ?? 0;
  const streaming = job?.status === "streaming";
  const [history, setHistory] = useState<AssistantMessage[]>([]);
  const [loaded, setLoaded] = useState(-1);
  const [historyError, setHistoryError] = useState(false);
  const [open, setOpen] = useState(false);
  // A card opened from the keyboard appears at once. Only a pointer gets the entrance.
  const [instant, setInstant] = useState(false);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);
  const [consent, setConsent] = useState<string | null>(null);
  const [confirmClear, setConfirmClear] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [done, setDone] = useState<{ seq: number; action: "copy" | "notes" } | null>(null);
  const ticket = useRef(0);
  const log = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const follow = useRef(true);
  const fieldId = useId();
  const headingId = useId();
  const hintId = useId();

  const load = useCallback(async (target: number) => {
    const current = ++ticket.current;
    try {
      const messages = await assistantHistory(meetingId);
      if (current !== ticket.current) return;
      // A failed or older backend must not break the meeting editor around the chat.
      setHistory(Array.isArray(messages) ? messages : []);
      setHistoryError(false);
      setLoaded(target);
    } catch {
      if (current === ticket.current) setHistoryError(true);
    }
  }, [meetingId]);
  const supported = assistant !== undefined;
  useEffect(() => { if (supported) void load(revision); }, [load, revision, supported]);

  // An answer started from another surface, such as the pill, opens the card.
  const requestId = job?.requestId;
  useEffect(() => {
    if (requestId) {
      follow.current = true;
      setOpen(true);
    }
  }, [requestId]);

  // Until the saved answer arrives, the live job stands in for it.
  const pending: AssistantJob | null = job && (streaming || loaded < revision) ? job : null;
  const last = history.at(-1);
  // Python saves the question before it starts the answer. Show it until that copy loads.
  const pendingQuestion = pending && !(last?.role === "user" && last.text === pending.question);
  const lastAnswer = [...history].reverse().find(message => message.role === "assistant");

  useLayoutEffect(() => {
    const box = log.current;
    if (box && follow.current) box.scrollTop = box.scrollHeight;
  }, [history, pending?.text, open]);

  const ask = async (question: string) => {
    setError("");
    setSending(true);
    try {
      await assistantAsk(meetingId, question);
      setDraft(current => current.trim() === question ? "" : current);
      follow.current = true;
      setOpen(true);
    } catch (failure) {
      const code = errorCode(failure);
      if (code === "assistant_consent") setConsent(question);
      else setError(code);
    } finally {
      setSending(false);
    }
  };
  const send = () => {
    const question = draft.trim();
    if (!question || sending || streaming || !route || readOnly) return;
    if (!route.local && !route.consented) setConsent(question);
    else void ask(question);
  };
  const stop = () => { if (job) void assistantStop(job.requestId).catch(failure => setError(errorCode(failure))); };
  const accept = async () => {
    const question = consent;
    if (!question || !route) return;
    try {
      await assistantConsent(route.key);
    } catch (failure) {
      setConsent(null);
      setError(errorCode(failure));
      return;
    }
    setConsent(null);
    await ask(question);
  };
  const clear = async () => {
    setClearing(true);
    try {
      await assistantClear(meetingId);
      setConfirmClear(false);
      setHistory([]);
      field.current?.focus();
    } catch {
      setError("askNewChatError");
      setConfirmClear(false);
    } finally {
      setClearing(false);
    }
  };
  const close = () => {
    setOpen(false);
    field.current?.focus();
  };
  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      setInstant(true);
      send();
    }
  };
  const copy = (message: AssistantMessage) => void meetingCopy(message.text)
    .then(() => setDone({ seq: message.seq, action: "copy" }))
    .catch(() => setError("copyError"));
  const addToNotes = (message: AssistantMessage) => {
    onAddToNotes(message.text);
    setDone({ seq: message.seq, action: "notes" });
  };

  const provider = route?.label ?? "";
  const unavailable = !route || readOnly;
  const hasConversation = history.length > 0 || !!pending;
  const errorText = error === "askNewChatError" || error === "copyError"
    ? m(error === "copyError" ? "copyError" : "askNewChatError")
    : error && meetingError(error, "askSetup");

  if (!supported) return null;
  return <section className="meeting-assistant" aria-labelledby={headingId}
    onKeyDown={event => { if (event.key === "Escape" && open && !consent && !confirmClear) { event.stopPropagation(); close(); } }}>
    <h2 id={headingId} className="sr-only">{m("assistant")}</h2>
    {open && hasConversation && <div className="meeting-assistant-card" data-instant={instant || undefined}>
      <header className="meeting-assistant-header">
        <span><span className="meeting-assistant-icon"><ClarifyLogo size={16} /></span>{m("assistant")}</span>
        <div className="meeting-assistant-tools">
          <Button variant="quiet" size="icon" aria-label={m("askNewChat")} title={m("askNewChat")}
            disabled={streaming || clearing || readOnly} onClick={() => setConfirmClear(true)}><SquarePen aria-hidden="true" /></Button>
          <Button variant="quiet" size="icon" aria-label={m("askClose")} title={m("askClose")} onClick={close}><X aria-hidden="true" /></Button>
        </div>
      </header>
      <div className="meeting-assistant-log" ref={log} role="log" aria-labelledby={headingId} aria-busy={streaming} tabIndex={0}
        onScroll={event => {
          const box = event.currentTarget;
          follow.current = box.scrollHeight - box.scrollTop - box.clientHeight <= 32;
        }}>
        {historyError && <p className="error" role="alert">{m("askHistoryError")}</p>}
        {history.map(message => message.role === "user"
          ? <p key={message.seq} className="meeting-assistant-question">{message.text}</p>
          : <Answer key={message.seq} message={message} job={!pending && message === lastAnswer ? job : null}
            done={done?.seq === message.seq ? done.action : null} readOnly={readOnly}
            onCopy={() => copy(message)} onAddToNotes={() => addToNotes(message)} />)}
        {pending && <>
          {pendingQuestion && <p className="meeting-assistant-question">{pending.question}</p>}
          <div className="meeting-assistant-answer">
            {pending.text ? <MarkdownText source={pending.text} streaming={pending.status === "streaming"} />
              : pending.status === "streaming" && <p className="meeting-assistant-status" role="status">
                <span className="meeting-assistant-thinking" aria-hidden="true" />{m("askThinking")}
              </p>}
            {pending.status === "error" && <p className="error" role="alert">{meetingError(pending.error, "askSetup")}</p>}
          </div>
        </>}
      </div>
    </div>}
    <div className={`meeting-assistant-composer${unavailable ? " meeting-assistant-unavailable" : ""}`}>
      <span className="meeting-assistant-icon"><ClarifyLogo size={16} /></span>
      <label className="sr-only" htmlFor={fieldId}>{m("askPlaceholder")}</label>
      {route && !readOnly ? <TextArea id={fieldId} ref={field} unstyled shellClassName="meeting-assistant-field" rows={1}
        maxLength={4000} value={draft} placeholder={m("askPlaceholder")} aria-describedby={hintId}
        onChange={event => setDraft(event.target.value)} onKeyDown={onKeyDown} />
        : <p className="hint meeting-assistant-setup" id={hintId}>
          {readOnly ? meetingError("meeting_read_only") : m("askSetup")}
        </p>}
      {route && !readOnly && <span className="meeting-assistant-route" id={hintId}
        title={route.local ? m("askLocalHint") : meetingFormat("askCloudHint", { provider })}>
        {route.local ? <Lock aria-hidden="true" /> : <Cloud aria-hidden="true" />}
        {route.local ? m("askLocal") : meetingFormat("askCloud", { provider })}
        <span className="sr-only">. {route.local ? m("askLocalHint") : meetingFormat("askCloudHint", { provider })}</span>
      </span>}
      {!route && !readOnly && <Button variant="text" onClick={openModels}>{m("askModels")}</Button>}
      {route && !readOnly && !open && hasConversation && <Button variant="quiet" size="icon" aria-label={m("askOpen")} title={m("askOpen")}
        onClick={() => { follow.current = true; setInstant(false); setOpen(true); }}><MessagesSquare aria-hidden="true" /></Button>}
      {route && !readOnly && (streaming
        ? <Button size="icon" aria-label={m("askStop")} title={m("askStop")} onClick={stop}><Square className="meeting-assistant-swap" aria-hidden="true" /></Button>
        : <Button variant="primary" size="icon" aria-label={m("askSend")} title={m("askSend")} loading={sending}
          disabled={!draft.trim() || sending} onClick={() => { setInstant(false); send(); }}>
          {/* Send returns after Stop with the same swap; it does not animate on first render. */}
          {!sending && <ArrowUp className={job ? "meeting-assistant-swap" : undefined} aria-hidden="true" />}
        </Button>)}
    </div>
    {errorText && <p className="error meeting-assistant-error" role="alert">{errorText}</p>}
    <Confirm open={consent !== null} onOpenChange={next => { if (!next) setConsent(null); }}
      title={meetingFormat("askConsentTitle", { provider })} description={meetingFormat("askConsentHint", { provider })}>
      <Button onClick={() => setConsent(null)}>{m("cancel")}</Button>
      <Button variant="primary" onClick={() => void accept()}>{meetingFormat("askConsentConfirm", { provider })}</Button>
    </Confirm>
    <Confirm open={confirmClear} onOpenChange={next => { if (!next && !clearing) setConfirmClear(false); }}
      title={m("askNewChatTitle")} description={m("askNewChatHint")}>
      <Button disabled={clearing} onClick={() => setConfirmClear(false)}>{m("cancel")}</Button>
      <Button variant="primary" loading={clearing} onClick={() => void clear()}>{m("askNewChat")}</Button>
    </Confirm>
  </section>;
}

function Answer({ message, job, done, readOnly, onCopy, onAddToNotes }: {
  message: AssistantMessage;
  job: AssistantJob | null;
  done: "copy" | "notes" | null;
  readOnly?: boolean;
  onCopy: () => void;
  onAddToNotes: () => void;
}) {
  const seconds = job?.durationMs != null && job.status === message.status
    ? (job.durationMs / 1000).toFixed(1) : null;
  return <div className="meeting-assistant-answer">
    {message.text && <MarkdownText source={message.text} />}
    {message.status === "error" && <p className="error">{meetingError(message.error, "askSetup")}</p>}
    {message.status !== "error" && <div className="meeting-assistant-meta">
      <span className="meeting-assistant-status">
        {message.status === "stopped" ? m("askStopped") : seconds && <><Check aria-hidden="true" />{meetingFormat("askDone", { seconds })}</>}
      </span>
      {message.text && <span className="meeting-assistant-actions">
        <Button variant="quiet" size="icon" aria-label={m("askCopy")} title={m("askCopy")} onClick={onCopy}>
          {done === "copy" ? <Check className="meeting-assistant-swap" aria-hidden="true" /> : <Copy aria-hidden="true" />}
        </Button>
        {!readOnly && <Button variant="quiet" size="icon" aria-label={m("askAddNotes")} title={m("askAddNotes")} onClick={onAddToNotes}>
          {done === "notes" ? <Check className="meeting-assistant-swap" aria-hidden="true" /> : <NotebookPen aria-hidden="true" />}
        </Button>}
        {done && <span className="sr-only" role="status">{m(done === "copy" ? "copied" : "askAdded")}</span>}
      </span>}
    </div>}
  </div>;
}
