import { useId, type ComponentProps, type ReactNode } from "react";
import type { LucideIcon } from "lucide-react";

import { cn } from "../lib/utils";
import { Button as ButtonControl, InlineButton } from "./primitives/button";
import { Input as InputControl } from "./primitives/input";
import { Switch as SwitchControl } from "./primitives/switch";
import { Textarea as TextareaControl } from "./primitives/textarea";

export { Confirm } from "./confirm";
export { Checkbox } from "./primitives/checkbox";
export { Picker } from "./picker";
export { SettingsDisclosure } from "./settings-disclosure";
export { SettingsPage } from "./settings-page";
export { SettingsTabs } from "./primitives/tabs";

const variants = {
  default: "outline",
  primary: "default",
  ghost: "ghost",
  quiet: "ghost-muted",
  destructive: "outline",
  danger: "destructive",
} as const;

export function Button({
  variant = "default",
  className,
  type = "button",
  loading = false,
  size = "default",
  children,
  ...props
}: ComponentProps<"button"> & {
  variant?: keyof typeof variants | "text";
  loading?: boolean;
  size?: "default" | "icon" | "history-icon" | "inline-icon" | "multiline";
}) {
  const buttonProps = {
    ...props,
    disabled: props.disabled,
    "aria-busy": loading,
    type,
    loading,
  };
  const content = <>{loading && <span className="button-spinner" aria-hidden="true" />}{children}</>;

  if (variant === "text") {
    return <InlineButton {...buttonProps} className={cn("text-button", className)}>{content}</InlineButton>;
  }

  return (
    <ButtonControl
      {...buttonProps}
      variant={variants[variant]}
      size={size === "icon" ? "icon" : undefined}
      className={cn("button", variant !== "default" && variant,
        size === "history-icon" && "history-icon-action h-[30px] w-[30px] p-0 pointer-coarse:h-11 pointer-coarse:w-11",
        // A tool under a line of body text, such as Copy under an answer.
        size === "inline-icon" && "h-6 w-6 min-h-6 p-0 pointer-coarse:h-11 pointer-coarse:w-11 [&_svg]:size-3.5",
        size === "multiline" && "multiline h-auto sm:h-auto max-w-full justify-start whitespace-normal px-2 py-1 text-left",
        className)}
    >{content}</ButtonControl>
  );
}

export function Input({
  className,
  shellClassName,
  unstyled = false,
  ...props
}: ComponentProps<"input"> & { shellClassName?: string; unstyled?: boolean }) {
  return <InputControl {...props} nativeInput unstyled={unstyled} className={cn("control", shellClassName)} inputClassName={cn(unstyled && "p-0 bg-transparent", className)} />;
}

export function TextArea({
  className,
  shellClassName,
  unstyled = false,
  ...props
}: ComponentProps<"textarea"> & { shellClassName?: string; unstyled?: boolean }) {
  return <TextareaControl {...props} unstyled={unstyled} className={cn("control", shellClassName)} textareaClassName={cn(unstyled && "p-0 bg-transparent", className)} />;
}

type RowProps = {
  title: string;
  hint?: string;
  children: ReactNode;
  htmlFor?: string;
  hintId?: string;
};

export function Row({ title, hint, children, htmlFor, hintId }: RowProps) {
  return (
    <div className="row" data-slot="settings-row">
      <div className="row-layout">
        <div className="row-label">
          <h3 className="row-title">
            {htmlFor ? <label htmlFor={htmlFor}>{title}</label> : title}
          </h3>
          {hint && <p id={hintId}>{hint}</p>}
        </div>
        <div className="row-control">{children}</div>
      </div>
    </div>
  );
}

export function Field({
  title,
  hint,
  id: suppliedId,
  ...props
}: ComponentProps<"input"> & { title: string; hint?: string }) {
  const generatedId = useId();
  const id = suppliedId ?? generatedId;
  const hintId = hint ? `${id}-hint` : undefined;
  const description =
    [props["aria-describedby"], hintId].filter(Boolean).join(" ") || undefined;
  return (
    <Row title={title} hint={hint} htmlFor={id} hintId={hintId}>
      <Input {...props} id={id} aria-describedby={description} />
    </Row>
  );
}

export function Switch({
  label,
  onChange,
  className,
  ...props
}: Omit<ComponentProps<typeof SwitchControl>, "onCheckedChange"> & {
  label: string;
  onChange: (checked: boolean) => void;
}) {
  return (
    <SwitchControl
      {...props}
      nativeButton
      render={<button type="button" />}
      className={cn("switch", className)}
      aria-label={label}
      onCheckedChange={onChange}
    />
  );
}

export function Toggle({
  setting,
  title,
  hint,
  checked,
  onChange,
}: {
  setting?: string;
  title: string;
  hint?: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  const id = useId();
  const hintId = hint ? `${id}-hint` : undefined;
  return (
    <Row title={title} hint={hint} htmlFor={id} hintId={hintId}>
      <Switch
        data-setting={setting}
        id={id}
        label={title}
        aria-describedby={hintId}
        checked={checked}
        onChange={onChange}
      />
    </Row>
  );
}

/**
 * A titled group. `labelled` names the section by its title, so it becomes a
 * landmark region; use it when focus moves to the section or a test finds it.
 */
export function Section({
  title,
  children,
  className,
  grouped = true,
  labelled = false,
  ...props
}: Omit<ComponentProps<"section">, "title"> & {
  title?: ReactNode;
  grouped?: boolean;
  labelled?: boolean;
}) {
  const headingId = useId();
  const named = labelled && !!title;
  return (
    <section {...props} className={cn("settings-section", className)} data-slot="settings-section"
      aria-labelledby={named ? headingId : props["aria-labelledby"]}>
      {title && <h2 id={named ? headingId : undefined}>{title}</h2>}
      <div className={grouped ? "section-content" : "section-fields"} data-slot={grouped ? "settings-group" : "settings-fields"}>{children}</div>
    </section>
  );
}

/**
 * A status message with its optional next step, inside a Section. The text
 * explains the state; the action (usually a text Button) recovers from it.
 */
export function Notice({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="section-notice" data-slot="settings-notice">
      <p className="hint" role="status">{children}</p>
      {action}
    </div>
  );
}

/**
 * The shared empty, no-result and first-use state for lists and panels.
 * Show one icon tile, an optional short title and one sentence of guidance.
 */
export function EmptyState({ icon: Icon, title, children, action, scene, bordered = false }: {
  icon: LucideIcon; title?: ReactNode; children?: ReactNode; action?: ReactNode; bordered?: boolean;
  scene?: "history" | "dictionary" | "snippets" | "actions" | "meetings";
}) {
  return (
    <div className="empty-state" data-slot="empty-state" data-guide={scene} data-bordered={bordered || undefined}>
      <span className="empty-state-icon" aria-hidden="true"><Icon size={22} /></span>
      {title && <strong className="empty-state-title">{title}</strong>}
      {children && <p className="hint">{children}</p>}
      {action}
    </div>
  );
}
