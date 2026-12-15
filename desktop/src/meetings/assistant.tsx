import { memo, useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type RefObject } from "react";
import { ArrowUp, Check, Copy, MessagesSquare, NotebookPen, SquarePen, Square, X } from "lucide-react";
import { Button, Confirm, TextArea } from "../components/ui";
import { meetingError, meetingFormat, meetingText as m } from "../pages/meetings-copy";
import {
  assistantAsk,
  assistantClear,
  assistantConsent,
  assistantDismiss,
  assistantHistory,
  assistantPrompt,
  assistantStop,
  meetingCopy,
  MAX_ASSISTANT_TEXT,
  type AssistantJob,
  type AssistantMessage,
  type AssistantState,
} from "./bridge";
import { MarkdownText, type CiteHandler } from "./markdown";

const errorCode = (error: unknown) => error instanceof Error ? error.message : "assistant_failed";
type Action = "copy" | "notes";
/** A question waiting for cloud consent: typed text, or a saved prompt by its ID. */
type Consent = { question: string; promptId?: string; screen?: boolean };

/**
 * The chat state shared by the meeting window and the pill. Python owns the
 * request, its route and the saved messages; this hook only follows them.
 */
export function useAssistantChat({ meetingId, assistant, readOnly, onAsked, onAddToNotes }: {
  meetingId: string;
  assistant?: AssistantState | null;
  readOnly?: boolean;
  onAsked?: () => void;
  onAddToNotes?: (text: string) => void;
}) {
  const route = assistant?.route ?? null;
  const job = assistant?.job?.meetingId === meetingId ? assistant.job : null;
  const revision = assistant?.revision ?? 0;
  const streaming = job?.status === "streaming";
  const supported = !!assistant;
  const [history, setHistory] = useState<AssistantMessage[]>([]);
  const [loaded, setLoaded] = useState(-1);
  const [historyError, setHistoryError] = useState(false);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  const [submission, setSubmission] = useState<{ question: string; previous?: string } | null>(null);
  const sending = submission !== null;
  const [asked, setConsent] = useState<Consent | null>(null);
  const [done, setDone] = useState<{ seq: number; action: Action } | null>(null);
  const ticket = useRef(0);
  const currentMeeting = useRef(meetingId);
  // The pill stays mounted when the user ends a call and starts another one.
  useLayoutEffect(() => {
    if (currentMeeting.current === meetingId) return;
    currentMeeting.current = meetingId;
    ticket.current++;
    setHistory([]);
    setLoaded(-1);
    setHistoryError(false);
    setDraft("");
    setSubmission(null);
    setConsent(null);
    setDone(null);
    setError("");
  }, [meetingId]);

  const load = useCallback(async (target: number) => {
    const current = ++ticket.current;
    try {
      const messages = await assistantHistory(meetingId);
      if (current !== ticket.current) return;
      // A failed or older backend must not break the surface around the chat.
      setHistory(Array.isArray(messages) ? messages : []);
      setHistoryError(false);
      setLoaded(target);
    } catch {
      if (current === ticket.current) setHistoryError(true);
    }
  }, [meetingId]);
  useEffect(() => { if (supported) void load(revision); }, [load, revision, supported]);

  // Until the saved answer arrives, the live job stands in for it.
  const pending: AssistantJob | null = job && (streaming || loaded < revision) ? job : null;
  const last = history.at(-1);
  // Python saves the question before it starts the answer. Show it until that copy loads.
  const pendingQuestion = !!pending && !(last?.role === "user" && last.text === pending.question);
  const prompts = assistant?.prompts ?? [];
  // A shortcut that could not ask. Consent is asked here; other reasons show as errors.
  const notice = assistant?.notice?.meetingId === meetingId ? assistant.notice : null;
  const noticeLabel = prompts.find(prompt => prompt.id === notice?.promptId)?.label ?? "";
  const screen = notice?.code === "assistant_screen_consent";
  const consent: Consent | null = asked ?? (notice && (screen || notice.code === "assistant_consent")
    ? { question: noticeLabel, promptId: notice.promptId, screen } : null);
  const consentTitle = meetingFormat(consent?.screen ? "askScreenTitle" : "askConsentTitle", { provider: route?.label ?? "" });
  const consentHint = m(consent?.screen ? "askScreenHint" : "askConsentHint");
  const consentAction = m(consent?.screen ? "askScreenAllow" : "askConsentConfirm");

  const askedLatest = useRef(onAsked);
  askedLatest.current = onAsked;
  // The first job update can arrive before the send promise resolves.
  // Show the question immediately, then let that update take over.
  const submit = async ({ question, promptId }: Consent) => {
    setError("");
    setSubmission({ question, previous: job?.requestId });
    if (!promptId) setDraft(current => current.trim() === question ? "" : current);
    try {
      if (promptId) await assistantPrompt(meetingId, promptId);
      else await assistantAsk(meetingId, question);
      if (currentMeeting.current === meetingId) askedLatest.current?.();
    } catch (failure) {
      if (currentMeeting.current !== meetingId) return;
      if (!promptId) setDraft(current => current || question);
      const code = errorCode(failure);
      if (code === "assistant_consent") setConsent({ question, promptId });
      else setError(code);
    } finally {
      if (currentMeeting.current === meetingId) setSubmission(null);
    }
  };
  const send = () => {
    const question = draft.trim();
    if (!question || sending || streaming || !route || readOnly) return;
    if (!route.local && !route.consented) setConsent({ question });
    else void submit({ question });
  };
  const askPrompt = async (promptId: string) => {
    const question = prompts.find(prompt => prompt.id === promptId)?.label ?? "";
    if (sending || streaming || !route || readOnly) return;
    if (!route.local && !route.consented) { setConsent({ question, promptId }); return; }
    await submit({ question, promptId });
  };
  const cancelConsent = () => {
    setConsent(null);
    if (notice) void assistantDismiss().catch(() => {});
  };
  const stop = () => { if (job) void assistantStop(job.requestId).catch(failure => setError(errorCode(failure))); };
  const accept = async () => {
    const waiting = consent;
    if (!waiting || !route) return;
    try {
      if (waiting.screen) {
        await assistantConsent(`screen|${route.key}`);
        return;
      }
      await assistantConsent(route.key);
    } catch (failure) {
      if (currentMeeting.current !== meetingId) return;
      cancelConsent();
      setError(errorCode(failure));
      return;
    }
    if (currentMeeting.current !== meetingId) return;
    setConsent(null);
    await submit(waiting);
  };
  const clear = async () => {
    await assistantClear(meetingId);
    setHistory([]);
  };
  // Finished answers are memoized. A stable handler keeps them from drawing and
  // parsing again for every piece of a streaming answer.
  const addLatest = useRef(onAddToNotes);
  addLatest.current = onAddToNotes;
  const act = useCallback((message: AssistantMessage, action: Action) => {
    if (action === "copy") {
      void meetingCopy(message.text)
        .then(() => setDone({ seq: message.seq, action }))
        .catch(() => setError("copyError"));
    } else {
      addLatest.current?.(message.text);
      setDone({ seq: message.seq, action });
    }
  }, []);
  const shown = error || (notice && !screen && notice.code !== "assistant_consent" ? notice.code : "");
  const errorText = shown === "askNewChatError" || shown === "copyError"
    ? m(shown)
    : shown && meetingError(shown, "askSetup");

  return {
    route, job, streaming, supported, history, historyError, pending, pendingQuestion,
    submitting: submission?.previous === job?.requestId ? submission?.question : undefined,
    consentTitle, consentHint, consentAction,
    draft, setDraft, sending, consent, cancelConsent, done, error, setError, errorText, prompts, notice,
    send, askPrompt, stop, accept, clear, act, canAddToNotes: !!onAddToNotes && !readOnly,
    hasConversation: history.length > 0 || !!pending,
  };
}
type Chat = ReturnType<typeof useAssistantChat>;

/** The conversation, newest at the bottom. It follows new text unless the user scrolled up. */
export function AssistantLog({ chat, labelledBy, follow, log, onCite }: {
  chat: Chat;
  labelledBy: string;
  follow: RefObject<boolean>;
  log: RefObject<HTMLDivElement | null>;
  /** With a transcript to show, citations become buttons. Keep it stable. */
  onCite?: CiteHandler;
}) {
  const { history, pending, pendingQuestion, streaming, submitting, done, act, canAddToNotes } = chat;
  useLayoutEffect(() => {
    const box = log.current;
    if (box && follow.current) box.scrollTop = box.scrollHeight;
  }, [history, submitting, pending?.text, follow, log]);
  return <div className="meeting-assistant-log" ref={log} role="log" aria-labelledby={labelledBy} aria-busy={streaming || !!submitting} tabIndex={0}
    onScroll={event => {
      const box = event.currentTarget;
      follow.current = box.scrollHeight - box.scrollTop - box.clientHeight <= 32;
    }}>
    {chat.historyError && <p className="error" role="alert">{m("askHistoryError")}</p>}
    {history.map(message => message.role === "user"
      ? <p key={message.seq} className="meeting-assistant-question">{message.text}</p>
      : <Answer key={message.seq} message={message} onCite={onCite}
        done={done?.seq === message.seq ? done.action : null} canAddToNotes={canAddToNotes} onAction={act} />)}
    {submitting && <>
      <p className="meeting-assistant-question">{submitting}</p>
      <p className="meeting-assistant-status" role="status">{m("askThinking")}</p>
    </>}
    {pending && !submitting && <>
      {pendingQuestion && <p className="meeting-assistant-question">{pending.question}</p>}
      <div className="meeting-assistant-answer">
        {pending.text ? <MarkdownText source={pending.text} streaming={pending.status === "streaming"} onCite={onCite} />
          : pending.status === "streaming" && <p className="meeting-assistant-status" role="status">
            <span className="meeting-assistant-thinking" aria-hidden="true" />
            {pending.phase === "summarizing" && pending.progress
              ? meetingFormat("askSummarizing", { done: String(pending.progress[0]), total: String(pending.progress[1]) })
              : m("askThinking")}
          </p>}
        {pending.status === "error" && <p className="error" role="alert">{meetingError(pending.error, "askSetup")}</p>}
      </div>
    </>}
  </div>;
}

/** Send, or Stop while an answer streams. */
export function AssistantSend({ chat, onSend }: { chat: Chat; onSend: () => void }) {
  return chat.streaming
    ? <Button size="icon" aria-label={m("askStop")} title={m("askStop")} onClick={chat.stop}><Square className="meeting-assistant-swap" aria-hidden="true" /></Button>
    : <Button variant="primary" size="icon" aria-label={m("askSend")} title={m("askSend")} loading={chat.sending}
      disabled={!chat.draft.trim() || chat.sending} onClick={onSend}>
      {/* Send returns after Stop with the same swap; it does not animate on first render. */}
      {!chat.sending && <ArrowUp className={chat.job ? "meeting-assistant-swap" : undefined} aria-hidden="true" />}
    </Button>;
}

/**
 * Saved prompts as quick prompts. They show only while the field is empty and
 * no answer streams: they are suggestions, and they give way once the user types.
 * They appear and go without motion, because they change with every keystroke.
 */
export function AssistantPrompts({ chat, pill = false }: { chat: Chat; pill?: boolean }) {
  if (!chat.route || !chat.prompts.length || chat.draft.trim() || chat.streaming) return null;
  return <div className={pill ? "pill-assistant-prompts" : "meeting-assistant-prompts"} role="group" aria-label={m("promptsTitle")}>
    {chat.prompts.map(prompt => pill
      ? <button key={prompt.id} type="button" disabled={chat.sending} onClick={() => void chat.askPrompt(prompt.id)}>{prompt.label}</button>
      : <Button key={prompt.id} disabled={chat.sending} onClick={() => void chat.askPrompt(prompt.id)}>{prompt.label}</Button>)}
  </div>;
}

/** Enter sends; Shift+Enter adds a line; an input method can still compose. */
export const sendOnEnter = (send: () => void) => (event: KeyboardEvent<HTMLTextAreaElement>) => {
  if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
    event.preventDefault();
    send();
  }
};

/**
 * The meeting window's chat. The composer stays at the bottom on every tab; the
 * card above it shows the conversation, newest at the bottom.
 */
export function MeetingAssistant({ meetingId, assistant, readOnly, openModels, onAddToNotes, onCite }: {
  meetingId: string;
  assistant?: AssistantState;
  readOnly?: boolean;
  openModels: () => void;
  onAddToNotes: (text: string) => void;
  /** Shows the cited line in the transcript. */
  onCite?: CiteHandler;
}) {
  const [open, setOpen] = useState(false);
  // The card covers most of the window, so a citation closes it to show the line.
  const citeLatest = useRef(onCite);
  citeLatest.current = onCite;
  const cite = useCallback<CiteHandler>(seconds => {
    setOpen(false);
    citeLatest.current?.(seconds);
  }, []);
  // A card opened from the keyboard appears at once. Only a pointer gets the entrance.
  const [instant, setInstant] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const [clearing, setClearing] = useState(false);
  const log = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const follow = useRef(true);
  const fieldId = useId();
  const headingId = useId();
  const chat = useAssistantChat({
    meetingId, assistant, readOnly,
    onAddToNotes: onAddToNotes && (text => { onAddToNotes(text); setOpen(false); }),
    onAsked: () => { follow.current = true; setOpen(true); },
  });
  const { route, consent } = chat;

  // An answer started from another surface, such as the pill, opens the card.
  const requestId = chat.job?.requestId;
  useEffect(() => {
    if (requestId) {
      follow.current = true;
      setOpen(true);
    }
  }, [requestId]);

  const clear = async () => {
    setClearing(true);
    try {
      await chat.clear();
      setConfirmClear(false);
      field.current?.focus();
    } catch {
      chat.setError("askNewChatError");
      setConfirmClear(false);
    } finally {
      setClearing(false);
    }
  };
  const close = () => {
    setOpen(false);
    field.current?.focus();
  };

  if (!chat.supported) return null;
  const question = chat.pending?.question || [...chat.history].reverse().find(item => item.role === "user")?.text;
  return <section className="meeting-assistant" aria-labelledby={headingId}
    onKeyDown={event => { if (event.key === "Escape" && open && !consent && !confirmClear) { event.stopPropagation(); close(); } }}>
    <h2 id={headingId} className="sr-only">{m("assistant")}</h2>
    {open && chat.hasConversation && <div className="meeting-assistant-card" data-instant={instant || chat.job?.origin === "shortcut" || undefined}>
      <header className="meeting-assistant-header">
        <span>{m("assistant")}</span>
        <div className="meeting-assistant-tools">
          <Button variant="quiet" size="icon" aria-label={m("askNewChat")} title={m("askNewChat")}
            disabled={chat.streaming || clearing || readOnly} onClick={() => setConfirmClear(true)}><SquarePen aria-hidden="true" /></Button>
          <Button variant="quiet" size="icon" aria-label={m("askClose")} title={m("askClose")} onClick={close}><X aria-hidden="true" /></Button>
        </div>
      </header>
      <AssistantLog chat={chat} labelledBy={headingId} follow={follow} log={log} onCite={onCite ? cite : undefined} />
    </div>}
    {!open && question && <Button variant="ghost" className="max-w-full" aria-label={m("askOpen")}
      onClick={() => { follow.current = true; setInstant(false); setOpen(true); }}>
      <MessagesSquare size={15} aria-hidden /><span className="truncate">{question}</span>
    </Button>}
    {!readOnly && (open || !question) && <AssistantPrompts chat={chat} />}
    <div className={`meeting-assistant-composer${!route || readOnly ? " meeting-assistant-unavailable" : ""}`}>
      <label className="sr-only" htmlFor={fieldId}>{m("askPlaceholder")}</label>
      {route && !readOnly ? <TextArea id={fieldId} ref={field} unstyled shellClassName="meeting-assistant-field" rows={1}
        maxLength={MAX_ASSISTANT_TEXT} value={chat.draft} placeholder={m("askPlaceholder")}
        onChange={event => chat.setDraft(event.target.value)}
        onKeyDown={sendOnEnter(() => { setInstant(true); chat.send(); })} />
        : <p className="hint meeting-assistant-setup">
          {readOnly ? meetingError("meeting_read_only") : m("askSetup")}
        </p>}
      {!route && !readOnly && <Button variant="text" onClick={openModels}>{m("askModels")}</Button>}
      {route && !readOnly && !open && !question && chat.hasConversation && <Button variant="quiet" size="icon" aria-label={m("askOpen")} title={m("askOpen")}
        onClick={() => { follow.current = true; setInstant(false); setOpen(true); }}><MessagesSquare aria-hidden="true" /></Button>}
      {route && !readOnly && <AssistantSend chat={chat} onSend={() => { setInstant(false); chat.send(); }} />}
    </div>
    {chat.errorText && <p className="error meeting-assistant-error" role="alert">{chat.errorText}</p>}
    <Confirm open={consent !== null} onOpenChange={next => { if (!next) chat.cancelConsent(); }}
      title={chat.consentTitle} description={chat.consentHint}>
      <Button onClick={chat.cancelConsent}>{m("cancel")}</Button>
      <Button variant="primary" onClick={() => void chat.accept()}>{chat.consentAction}</Button>
    </Confirm>
    <Confirm open={confirmClear} onOpenChange={next => { if (!next && !clearing) setConfirmClear(false); }}
      title={m("askNewChatTitle")} description={m("askNewChatHint")}>
      <Button disabled={clearing} onClick={() => setConfirmClear(false)}>{m("cancel")}</Button>
      <Button variant="primary" loading={clearing} onClick={() => void clear()}>{m("askNewChat")}</Button>
    </Confirm>
  </section>;
}

/**
 * One answer. Its tools sit right under the text and show while the pointer is
 * on the answer, or a tool has keyboard focus; a touch screen always shows them.
 */
const Answer = memo(function Answer({ message, done, canAddToNotes, onAction, onCite }: {
  message: AssistantMessage;
  done: Action | null;
  canAddToNotes: boolean;
  onAction: (message: AssistantMessage, action: Action) => void;
  onCite?: CiteHandler;
}) {
  return <div className="meeting-assistant-answer">
    {message.text && <MarkdownText source={message.text} onCite={onCite} />}
    {message.status === "error" && <p className="error">{meetingError(message.error, "askSetup")}</p>}
    {message.status === "stopped" && <p className="meeting-assistant-status">{m("askStopped")}</p>}
    {message.status !== "error" && message.text && <span className="meeting-assistant-actions" data-done={done ?? undefined}>
      <Button variant="quiet" size="inline-icon" aria-label={m("askCopy")} title={m("askCopy")} onClick={() => onAction(message, "copy")}>
        {done === "copy" ? <Check className="meeting-assistant-swap" aria-hidden="true" /> : <Copy aria-hidden="true" />}
      </Button>
      {canAddToNotes && <Button variant="quiet" size="inline-icon" aria-label={m("askAddNotes")} title={m("askAddNotes")} onClick={() => onAction(message, "notes")}>
        {done === "notes" ? <Check className="meeting-assistant-swap" aria-hidden="true" /> : <NotebookPen aria-hidden="true" />}
      </Button>}
      {done && <span className="sr-only" role="status">{m(done === "copy" ? "copied" : "askAdded")}</span>}
    </span>}
  </div>;
});
