import { useRef, useState, type ReactNode } from "react";
import { RefreshCw, Trash2 } from "lucide-react";
import { t } from "../i18n";
import { Button, Switch } from "./ui";
import { PageSearch } from "./page-search";
import { FeatureGuide, type GuideKind } from "./feature-guide";
import { WorkspaceHeader } from "./workspace-header";
import type { PageId } from "../settings/navigation";
import "../styles/libraries.css";

export function LibraryPageHeader({ kind, onNavigate, children }: { kind: GuideKind; onNavigate: (id: PageId) => Promise<unknown>; children: ReactNode }) {
  return <>
    <WorkspaceHeader page={kind} onNavigate={onNavigate} info={<FeatureGuide kind={kind} />} actions={children} />
  </>;
}

export function LibraryToolbar({ label, query, onQueryChange, refreshLabel, onRefresh, busy = false }: {
  label: string; query: string; onQueryChange: (value: string) => void;
  refreshLabel: string; onRefresh: () => Promise<unknown>; busy?: boolean;
}) {
  const [refreshing, setRefreshing] = useState(false);
  const pending = useRef(false);
  const refresh = async () => {
    if (pending.current || busy) return;
    pending.current = true;
    setRefreshing(true);
    try { await onRefresh(); }
    finally { pending.current = false; setRefreshing(false); }
  };
  return <div className="library-toolbar" role="group" aria-label={t("Buscar")}>
    <PageSearch label={label} query={query} onQueryChange={onQueryChange} />
    <Button variant="ghost" className="library-refresh" aria-label={refreshLabel} title={refreshLabel}
      disabled={busy || refreshing} onClick={() => void refresh()}><RefreshCw size={16} className={refreshing || busy ? "spin" : undefined} aria-hidden /></Button>
  </div>;
}

// A single edit target keeps the row easy to hit without a second pencil button.
export function LibraryEntryRow({ name, detail, enabled, editLabel, toggleLabel, removeLabel, onEdit, onToggle, onRemove }: {
  name: string; detail: string; enabled: boolean;
  editLabel: string; toggleLabel: string; removeLabel: string;
  onEdit: () => void; onToggle: (enabled: boolean) => void; onRemove: () => void;
}) {
  return <div className="library-entry" data-enabled={enabled}>
    <div className="library-entry-copy">
      <Button variant="ghost" size="multiline" aria-label={editLabel} aria-description={name} title={editLabel} onClick={onEdit}>
        <span className="library-entry-name">{name}</span>
        {detail && <span className="library-entry-detail">{detail}</span>}
      </Button>
    </div>
    <div className="library-entry-actions">
      <Switch label={toggleLabel} checked={enabled} onChange={onToggle} />
      <Button variant="quiet" size="icon" aria-label={removeLabel}
        title={removeLabel} onClick={onRemove}><Trash2 size={16} /></Button>
    </div>
  </div>;
}
