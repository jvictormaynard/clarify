import { ShortcutButton } from "../components/shortcut-button";
import { useState } from "react";
import { LibraryPageHeader, LibraryToolbar } from "../components/library-page-layout";
import { LoaderCircle, MoreVertical, Plus, Copy, SearchX, Zap, Trash2 } from "lucide-react";
import { t } from "../i18n";
import type { SettingsPageProps } from "../settings/use-settings";
import { Button, EmptyState } from "../components/ui";
import { Menu, MenuTrigger, MenuPopup, MenuItem, MenuSeparator } from "../components/primitives/menu";
import { actionDisplayName } from "../settings/display-labels";

export function ActionsPage({ controller: c }: SettingsPageProps) {
  const [query, setQuery] = useState("");
  const actions = c.state.textActions ?? [];
  const visible = actions.filter(action => `${actionDisplayName(action)} ${action.prompt}`.toLocaleLowerCase().includes(query.toLocaleLowerCase()));
  const busy = c.textActions.saving || c.textActions.refreshing || c.state.textActionMutation?.busy || c.state.textActionsBusy;
  return <section className="library-page">
    <LibraryPageHeader kind="actions" onNavigate={c.navigate}>
      <Button variant="primary" disabled={!c.state.textActionContext || busy}
        onClick={() => c.textActions.open()}><Plus size={16} />{t("Nova ação")}</Button>
    </LibraryPageHeader>
    <LibraryToolbar label={t("Buscar ações")} query={query} onQueryChange={setQuery}
      refreshLabel={t("Atualizar ações")} busy={busy} onRefresh={() => c.textActions.refresh()} />

    {c.state.textActionsError && <p className="error" role="alert">{t(c.state.textActionsError)}</p>}
    <div className="library-list" role="group" aria-label={t("Minhas ações")}>
      {!actions.length && <EmptyState scene={c.state.textActionsBusy ? undefined : "actions"} icon={c.state.textActionsBusy ? LoaderCircle : Zap}>{c.state.textActionsBusy ? t("Carregando…") : t("Crie uma ação para usar suas instruções em outros aplicativos.")}</EmptyState>}
      {actions.length > 0 && !visible.length && <EmptyState icon={SearchX}>{t("Nenhum resultado encontrado.")}</EmptyState>}
      {visible.map(action => {
        const profile = c.state.textActionProfiles?.find(item => item.id === action.processingProfileId);
        const unavailable = !profile || !profile.enabled || !profile.available;
        return <div className="text-action-row" key={action.id} id={`text-action-${action.id}`}>
          <div className="text-action-summary">
            <h3 aria-label={actionDisplayName(action)}><Button variant="ghost" size="multiline" disabled={!c.state.textActionContext || busy}
              aria-label={`${t("Usar ação")}: ${actionDisplayName(action)}`} onClick={() => c.textActions.use(action)}>{actionDisplayName(action)}<span className="action-use hint" aria-hidden>{t("Usar ação")}</span></Button></h3>
            {!action.enabled && <span className="hint">{t("Desativada")}</span>}
          </div>
          <div className="text-action-controls">
            {unavailable && <Button variant="text" disabled={busy} onClick={() => {
              if (profile?.sourceScope === "refinement") void c.openModelsTab("review", "refinement");
              else if (profile && !profile.managed) c.textProfileEditor.open(profile);
              else void c.openModelsTab("profiles");
            }}>{t("Set up")}</Button>}
            <ShortcutButton shortcut={action.shortcut} label={t("Editar ação")} disabled={busy} onClick={() => c.textActions.open(action)} />
            <Menu><MenuTrigger aria-label={t("Mais opções de {name}", { name: actionDisplayName(action) })}
              title={t("Mais opções")} disabled={busy}
              render={<Button variant="quiet" size="icon" />}><MoreVertical size={16} aria-hidden="true" /></MenuTrigger>
              <MenuPopup><MenuItem onClick={() => void c.textActions.toggle(action, !action.enabled)}>{t(action.enabled ? "Desativar ação" : "Ativar ação")}</MenuItem><MenuItem onClick={() => c.textActions.open(action, true)}><Copy />{t("Duplicar")}</MenuItem>
                <MenuSeparator /><MenuItem variant="destructive" onClick={() => c.textActions.requestDelete(action)}><Trash2 />{t("Excluir")}</MenuItem>
              </MenuPopup>
            </Menu>
          </div>
        </div>;
      })}
    </div>
  </section>;
}
