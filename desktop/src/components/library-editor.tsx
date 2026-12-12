import { useLayoutEffect, useState, type ReactNode } from "react";
import { t } from "../i18n";
import { Button } from "./ui";
import { Dialog, DialogPopup, DialogTitle, DialogDescription } from "./primitives/dialog";

export function LibraryEditor({ open, title, snippet = false, valid, saving, error, dirty, registerCloseGuard, onClose, onApply, children }: {
  open: boolean; title: string; snippet?: boolean; valid: boolean; saving: boolean; error: string; dirty: boolean;
  registerCloseGuard: (guard: () => boolean) => () => void;
  onClose: () => void; onApply: () => void; children: ReactNode;
}) {
  const [closeBlocked, setCloseBlocked] = useState(false);
  useLayoutEffect(() => {
    setCloseBlocked(false);
    if (!open || !dirty) return;
    return registerCloseGuard(() => { setCloseBlocked(true); return true; });
  }, [open, dirty, registerCloseGuard]);
  return <Dialog open={open} onOpenChange={value => { if (!value && !saving) onClose(); }}>
    <DialogPopup bottomStickOnMobile={false} showCloseButton={false}
      className={`library-editor${snippet ? " library-editor-snippet" : ""}`}>
      <form onSubmit={event => { event.preventDefault(); if (valid && !saving) onApply(); }}
        onKeyDown={event => {
          if (snippet && event.key === "Enter" && !event.ctrlKey && !event.metaKey && event.target instanceof HTMLInputElement) {
            event.preventDefault();
          }
          if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && !event.nativeEvent.isComposing) {
            event.preventDefault(); if (valid && !saving) onApply();
          }
        }}>
        <div><DialogTitle className="library-editor-title">{title}</DialogTitle>
          <DialogDescription className="library-editor-description">{t(snippet ? "Say the phrase on its own to insert the exact text. In longer messages, editing can change it." : "Enter the spelling you want in your transcript.")}</DialogDescription></div>
        <fieldset disabled={saving} className="library-editor-fields">{children}</fieldset>
        {(error || closeBlocked) && <p className="error" role="alert">{error || t("Save or cancel before closing.")}</p>}
        <div className="library-editor-actions">
          <Button disabled={saving} onClick={onClose}>{t("Cancelar")}</Button>
          <Button type="submit" variant="primary" disabled={!valid || saving} loading={saving}>{t(snippet ? "Save snippet" : "Save term")}</Button>
        </div>
      </form>
    </DialogPopup>
  </Dialog>;
}
