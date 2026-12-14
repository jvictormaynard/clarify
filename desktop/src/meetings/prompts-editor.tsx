import { useEffect, useId, useRef, useState, type KeyboardEvent, type MouseEvent } from "react";
import { Monitor, Pencil, Plus } from "lucide-react";
import { Button, Field, Input, Notice, Row, Section, Switch, TextArea } from "../components/ui";
import {
  Dialog, DialogFooter, DialogHeader, DialogPopup, DialogTitle,
} from "../components/primitives/dialog";
import { ShortcutButton } from "../components/shortcut-button";
import { meetingError, meetingText as m } from "../pages/meetings-copy";
import { isMacDesktop, shortcutKey } from "../platform";
import type { HotkeyDefinition, MeetingPromptSetting } from "../settings/bridge";
import type { SettingsPageProps } from "../settings/use-settings";
import { MAX_ASSISTANT_TEXT, useMeetings } from "./bridge";

const MAX_PROMPTS = 12;
/** A long prompt shows only its start in the list; the editor shows all of it. */
const excerpt = (text: string) => text.length > 200 ? `${text.slice(0, 200).trimEnd()}…` : text;
type Draft = MeetingPromptSetting & { isNew: boolean };

/**
 * Saved meeting prompts on the Meetings page. The list saves at once, like the
 * other preferences; the editor dialog keeps its draft until Save.
 */
export function MeetingPromptsSection({ controller }: SettingsPageProps) {
  const prompts = controller.state.meetingPrompts ?? [];
  // Default prompts have no name; the meeting state carries their translated label.
  const labels = new Map((useMeetings()?.assistant?.prompts ?? []).map(prompt => [prompt.id, prompt.label]));
  const label = (prompt: MeetingPromptSetting) => prompt.name.trim() || labels.get(prompt.id) || prompt.id;
  const [draft, setDraft] = useState<Draft | null>(null);
  const trigger = useRef<HTMLButtonElement | null>(null);

  const open = (prompt: MeetingPromptSetting | null, button: HTMLButtonElement) => {
    trigger.current = button;
    controller.setError("");
    setDraft(prompt ? { ...prompt, isNew: false }
      : { id: `p${Date.now().toString(36)}`, name: "", text: "", shortcut: null, isNew: true });
  };
  const save = async (next: MeetingPromptSetting[]) => {
    const saved = await controller.run("setMeetingPrompts", next.map(
      ({ id, name, text, shortcut, includeScreen = false }) => ({ id, name, text, shortcut, includeScreen }),
    ));
    if (saved) setDraft(null);
    return !!saved;
  };

  return <>
    <Section title={m("promptsTitle")} labelled>
      <Notice action={prompts.length < MAX_PROMPTS && <Button onClick={event => open(null, event.currentTarget)}>
        <Plus aria-hidden="true" />{m("promptsAdd")}
      </Button>}>{m("promptsIntro")}</Notice>
      {prompts.map(prompt => <Row key={prompt.id} title={label(prompt)} hint={excerpt(prompt.text)}>
        <span className="meeting-prompt-tools">
          {prompt.includeScreen && <span title={m("promptScreen")}><Monitor role="img" aria-label={m("promptScreen")} size={16} /></span>}
          {prompt.shortcut && <ShortcutButton shortcut={prompt.shortcut} label={`${m("promptShortcut")}: ${prompt.shortcutLabel}`}
            onClick={event => open(prompt, event.currentTarget)} />}
          <Button variant="quiet" size="icon" aria-label={`${m("promptEdit")}: ${label(prompt)}`} title={m("promptEdit")}
            onClick={event => open(prompt, event.currentTarget)}><Pencil aria-hidden="true" /></Button>
        </span>
      </Row>)}
    </Section>
    {draft && <PromptEditor draft={draft} placeholder={labels.get(draft.id) ?? ""} controller={controller}
      onClose={() => setDraft(null)} trigger={trigger}
      onSave={value => save(draft.isNew ? [...prompts, value] : prompts.map(prompt => prompt.id === value.id ? value : prompt))}
      onDelete={draft.isNew ? undefined : () => save(prompts.filter(prompt => prompt.id !== draft.id))} />}
  </>;
}

function PromptEditor({ draft, placeholder, controller, trigger, onClose, onSave, onDelete }: SettingsPageProps & {
  draft: Draft;
  placeholder: string;
  trigger: { current: HTMLButtonElement | null };
  onClose: () => void;
  onSave: (value: MeetingPromptSetting) => Promise<boolean>;
  onDelete?: () => Promise<boolean>;
}) {
  const [value, setValue] = useState<MeetingPromptSetting>(draft);
  const [saving, setSaving] = useState(false);
  const capture = useShortcutCapture(controller, shortcut => setValue(current => ({ ...current, shortcut })));
  const textId = useId();
  const screenId = useId();
  const error = controller.error.startsWith("meeting_prompt") ? meetingError(controller.error, "promptsTitle") : "";
  const valid = !!value.text.trim() && (!!value.name.trim() || !!placeholder);

  const run = async (operation: () => Promise<boolean>) => {
    setSaving(true);
    try { await capture.cancel(); await operation(); } finally { setSaving(false); }
  };
  return <Dialog open onOpenChange={next => { if (!next && !saving) { void capture.cancel(); onClose(); } }}>
    <DialogPopup finalFocus={trigger}>
      <DialogHeader><DialogTitle>{m(draft.isNew ? "promptNew" : "promptEdit")}</DialogTitle></DialogHeader>
      <div className="meeting-prompt-editor">
        <Field title={m("promptName")} value={value.name} maxLength={60} placeholder={placeholder} autoFocus
          onChange={event => setValue(current => ({ ...current, name: event.target.value }))} />
        <div className="meeting-prompt-text">
          <label htmlFor={textId}>{m("promptText")}</label>
          <TextArea id={textId} value={value.text} maxLength={MAX_ASSISTANT_TEXT} aria-describedby={`${textId}-hint`}
            onChange={event => setValue(current => ({ ...current, text: event.target.value }))} />
          <p id={`${textId}-hint`} className="hint">{m("promptTextHint")}</p>
        </div>
        <Row title={m("promptShortcut")} hint={m("promptShortcutHint")}>
          <span className="meeting-prompt-tools">
            {capture.capturing ? <Input aria-label={m("promptShortcut")} placeholder={m("promptShortcutCapture")}
              readOnly autoFocus data-native-hotkey-capture onKeyDownCapture={capture.key} onKeyUp={capture.key}
              onMouseDown={event => { if ([3, 4].includes(event.button)) event.preventDefault(); }}
              onMouseUp={capture.mouse} onAuxClick={event => event.preventDefault()} />
              : <ShortcutButton shortcut={value.shortcut} disabled={capture.starting} onClick={() => void capture.begin()} />}
            {capture.capturing ? <Button variant="ghost" onClick={() => void capture.cancel()}>{m("promptShortcutCancel")}</Button>
              : value.shortcut && <Button variant="ghost" onClick={() => setValue(current => ({ ...current, shortcut: null, includeScreen: false }))}>{m("promptShortcutRemove")}</Button>}
          </span>
        </Row>
        <Row title={m("promptScreen")} htmlFor={screenId} hintId={`${screenId}-hint`}
          hint={m(value.shortcut ? "promptScreenHint" : "promptScreenSetup")}>
          <Switch id={screenId} label={m("promptScreen")} aria-describedby={`${screenId}-hint`}
            disabled={!value.shortcut || saving || capture.capturing} checked={!!value.includeScreen}
            onChange={includeScreen => setValue(current => ({ ...current, includeScreen }))} />
        </Row>
        {error && <p className="error" role="alert">{error}</p>}
      </div>
      <DialogFooter>
        {onDelete && <Button className="meeting-destructive" disabled={saving} onClick={() => void run(onDelete)}>{m("promptDelete")}</Button>}
        <Button disabled={saving} onClick={() => { void capture.cancel(); onClose(); }}>{m("cancel")}</Button>
        <Button variant="primary" loading={saving} disabled={!valid} onClick={() => void run(() => onSave(value))}>{m("promptSave")}</Button>
      </DialogFooter>
    </DialogPopup>
  </Dialog>;
}

/**
 * Records one shortcut with the same native capture as text actions. Native
 * capture turns the global shortcuts off while the user presses keys, so they
 * reach this field instead of starting dictation.
 */
function useShortcutCapture(controller: SettingsPageProps["controller"], onShortcut: (shortcut: HotkeyDefinition) => void) {
  const [capturing, setCapturing] = useState(false);
  const [starting, setStarting] = useState(false);
  const active = useRef(false);
  const modifier = useRef<string | null>(null);
  const begin = async () => {
    const context = controller.state.textActionContext;
    if (active.current || !context) return;
    setStarting(true);
    const started = await controller.run("beginTextActionHotkeyCapture", context);
    setStarting(false);
    if (started) { active.current = true; setCapturing(true); }
  };
  const cancel = async () => {
    if (!active.current) return;
    active.current = false;
    setCapturing(false);
    await controller.run("endTextActionHotkeyCapture");
  };
  const apply = async (shortcut: HotkeyDefinition) => { onShortcut(shortcut); await cancel(); };
  const native = controller.state.nativeHotkeyCapture;
  useEffect(() => {
    if (capturing && active.current && native?.shortcut && document.activeElement?.hasAttribute("data-native-hotkey-capture")) {
      void apply(native.shortcut);
    }
  }, [native, capturing]);
  useEffect(() => () => { if (active.current) void controller.run("endTextActionHotkeyCapture"); }, []);
  const modifiers = (event: { ctrlKey: boolean; altKey: boolean; shiftKey: boolean; metaKey: boolean }) =>
    [...(event.ctrlKey ? ["ctrl"] : []), ...(event.altKey ? ["alt"] : []), ...(event.shiftKey ? ["shift"] : []), ...(event.metaKey ? ["win"] : [])];
  const key = async (event: KeyboardEvent<HTMLInputElement>) => {
    if (!active.current) return;
    if (isMacDesktop() && event.key === "Tab" && !event.ctrlKey && !event.altKey && !event.metaKey) return;
    event.preventDefault(); event.stopPropagation();
    if (event.key === "Escape") { await cancel(); return; }
    if (event.repeat) return;
    const name = ({ Control: "CTRL", Alt: "ALT", Shift: "SHIFT", Meta: "WIN" } as Record<string, string>)[event.key];
    // macOS reports the finished shortcut through native capture.
    if (isMacDesktop() && (name || event.type === "keyup")) return;
    if (event.type === "keydown" && name) { modifier.current = event.key; return; }
    if (event.type === "keyup" && (!name || modifier.current !== event.key)) return;
    modifier.current = null;
    await apply({ key: name || shortcutKey(event), modifiers: modifiers(event).filter(value => value.toUpperCase() !== name) });
  };
  const mouse = async (event: MouseEvent<HTMLInputElement>) => {
    if (!active.current || isMacDesktop() || ![3, 4].includes(event.button)) return;
    event.preventDefault(); event.stopPropagation();
    await apply({ key: event.button === 3 ? "XBUTTON1" : "XBUTTON2", modifiers: modifiers(event) });
  };
  return { capturing, starting, begin, cancel, key, mouse };
}
