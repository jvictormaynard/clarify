import { t } from "../i18n";
import { useRef, type Ref } from "react";
import { Mic, Settings2 } from "lucide-react";
import { getNavigationGroups, navigationGroupOf, type MainPageId, type PageId } from "../settings/navigation";
import { shortcutKeyName } from "../settings/display-labels";
import { ScrollArea } from "./primitives/scroll-area";

export function shortcutKeys(display?: string) {
  return (display || "").split("+").filter(Boolean).map(shortcutKeyName);
}

/** The sidebar: a dictation shortcut card, task groups, and Settings at the bottom. */
export function SettingsNavigation({ activePage, onNavigate, onOpenSettings, onOpenShortcut, dictationShortcut, settingsButtonRef }: {
  activePage: MainPageId;
  onNavigate: (id: PageId) => Promise<unknown>;
  onOpenSettings: () => void;
  onOpenShortcut: () => void;
  dictationShortcut?: string;
  settingsButtonRef?: Ref<HTMLButtonElement>;
}) {
  // A group reopens the page the user last viewed inside it.
  const lastPage = useRef(new Map<string, MainPageId>());
  const activeGroup = navigationGroupOf(activePage);
  lastPage.current.set(activeGroup.id, activePage);
  const keys = shortcutKeys(dictationShortcut);

  return <>
    <button type="button" className="sidebar-dictate" title={t("Alterar atalho")}
      aria-label={t("Ditar com {shortcut}. Alterar atalho", { shortcut: keys.join("+") || t("Definir atalho") })}
      onClick={onOpenShortcut}>
      <span className="sidebar-dictate-icon" aria-hidden="true"><Mic size={15} /></span>
      <span className="sidebar-dictate-label">{t("Ditar")}</span>
      {keys.length > 0 && <span className="sidebar-dictate-keys" aria-hidden="true">{keys.map((key, index) => <kbd key={index}>{key}</kbd>)}</span>}
    </button>
    <nav aria-label={t("Configurações")}>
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
  </>;
}
