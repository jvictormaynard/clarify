import { moveButtonFocus } from "./button-navigation";
import { useLayoutEffect, useRef, type ReactNode } from "react";
import { t } from "../i18n";
import { getMainPages, navigationGroupOf, type MainPageId, type PageId } from "../settings/navigation";

const subtitles: Partial<Record<string, string>> = {
  dictionary: "Choose how to spell names and terms in your dictations.",
  snippets: "Insert saved text by saying a short phrase.",
  actions: "Run a saved instruction on selected or pasted text.",
  style: "Escolha como o Clarify ajusta o texto depois que você fala.",
  meetings: "Grave reuniões e mantenha a transcrição e as notas em um só lugar.",
};

/**
 * The shared page header: one level-one title for the task group, one sentence of
 * guidance, the page's main action, and tabs when the group has several pages.
 */
export function WorkspaceHeader({ page, onNavigate, title, subtitle, info, actions }: {
  page: MainPageId;
  onNavigate: (id: PageId) => Promise<unknown>;
  title?: string;
  subtitle?: ReactNode;
  info?: ReactNode;
  actions?: ReactNode;
}) {
  const group = navigationGroupOf(page);
  const pages = getMainPages();
  const tabs = group.pages.length > 1 ? group.pages.map(id => pages.find(item => item.id === id)!) : [];
  const description = subtitle ?? (subtitles[page] ? t(subtitles[page]!) : undefined);
  const list = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const active = list.current?.querySelector<HTMLElement>("[aria-current='page']");
    if (!list.current || !active) return;
    const element = list.current;
    const measure = () => {
      element.style.setProperty("--tab-left", `${active.offsetLeft}px`);
      element.style.setProperty("--tab-width", String(active.offsetWidth));
    };
    measure();
    const observer = new ResizeObserver(measure);
    element.querySelectorAll("button").forEach(button => observer.observe(button));
    return () => observer.disconnect();
  }, [page]);
  return <header className="workspace-page-header" data-tabs={tabs.length > 0 || undefined}>
    <div className="workspace-page-title">
      <div className="workspace-page-heading"><h1>{title ?? group.label}</h1>{info}</div>
      {description && <p className="workspace-page-subtitle">{description}</p>}
    </div>
    {actions && <div className="workspace-page-actions">{actions}</div>}
    {tabs.length > 0 && <div className="page-tabs" onKeyDown={event => moveButtonFocus(event, true)} ref={list} role="group" aria-label={group.label}>
      {tabs.map(tab => <button type="button" key={tab.id} className="page-tab"
        aria-current={tab.id === page ? "page" : undefined} onClick={() => void onNavigate(tab.id)}>
        {tab.label}
      </button>)}
      <span className="page-tabs-indicator" aria-hidden="true" />
    </div>}
  </header>;
}
