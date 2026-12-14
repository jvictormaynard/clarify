import { moveButtonFocus } from "./button-navigation";
import { t } from "../i18n";
import { useRef, type Ref } from "react";
import { Keyboard, Settings2, Pencil } from "lucide-react";
import { getNavigationGroups, navigationGroupOf, type MainPageId, type PageId } from "../settings/navigation";
import { shortcutKeyName } from "../settings/display-labels";
import { ScrollArea } from "./primitives/scroll-area";

export function shortcutKeys(display?: string) {
  return (display || "").split("+").filter(Boolean).map(shortcutKeyName);
}

/** The task groups scroll. Settings and the dictation shortcut stay at the bottom. */
export function SettingsNavigation({ activePage, onNavigate, onOpenSettings, onOpenShortcut, dictationShortcut, settingsButtonRef }: {
  activePage: MainPageId;
  onNavigate: (id: PageId) => Promise<unknown>;
  onOpenSettings: () => void;
  onOpenShortcut: (opener: HTMLButtonElement) => void;
  dictationShortcut?: string;
  settingsButtonRef?: Ref<HTMLButtonElement>;
}) {
  // A group reopens the page the user last viewed inside it.
  const lastPage = useRef(new Map<string, MainPageId>());
  const activeGroup = navigationGroupOf(activePage);
  lastPage.current.set(activeGroup.id, activePage);
  const keys = shortcutKeys(dictationShortcut);

  return <>
    <nav onKeyDown={event => moveButtonFocus(event)} aria-label={t("Configurações")}>
      <ScrollArea hideScrollbars scrollFade scrollFadePadding={false} viewportTabIndex={-1}
        className="h-auto min-h-0 flex-1 [&>[data-slot=scroll-area-viewport]]:[--fade-size:0.75rem]">
        <div className="settings-navigation-content">
          <div className="navigation-group navigation-group-workspace" role="group">
            {getNavigationGroups().map(({ id, label, icon: Icon, pages }) => <button type="button" key={id}
              className="navigation-item" aria-label={label} title={label}
              aria-current={activeGroup.id === id ? "page" : undefined}
              onClick={() => void onNavigate(lastPage.current.get(id) ?? pages[0])}>
              <Icon size={18} strokeWidth={2} aria-hidden /><span>{label}</span>
            </button>)}
          </div>
        </div>
      </ScrollArea>
      <div className="navigation-group navigation-group-account">
        <button ref={settingsButtonRef} type="button" className="navigation-item" aria-label={t("Configurações")} title={t("Configurações")}
          onClick={onOpenSettings}>
          <Settings2 size={18} strokeWidth={2} aria-hidden /><span>{t("Configurações")}</span>
        </button>
      </div>
    </nav>
    <button type="button" className="sidebar-dictate" title={t("Alterar atalho")}
      aria-label={`${t("Atalho de ditado")} · ${keys.join("+") || t("Definir atalho")}`}
      onClick={event => onOpenShortcut(event.currentTarget)}>
      <span className="sidebar-dictate-icon" aria-hidden="true"><Keyboard size={16} /></span>
      <span className="sidebar-dictate-label">{t("Atalho de ditado")} <Pencil size={12} aria-hidden /></span>
      {keys.length ? <span className="sidebar-dictate-keys" aria-hidden="true">{keys.map((key, index) => <kbd key={index}>{key}</kbd>)}</span> : <span className="sidebar-dictate-keys">{t("Definir atalho")}</span>}
    </button>
  </>;
}
