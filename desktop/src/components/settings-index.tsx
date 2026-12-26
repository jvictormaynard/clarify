import { Search, X } from "lucide-react";
import { Fragment, useLayoutEffect, useRef, useState } from "react";
import { t } from "../i18n";
import { isMacDesktop } from "../platform";
import { getSettingsSections, modelTaskLabels, type ModelsTab, type SettingsSectionId } from "../settings/navigation";
import type { SettingsPageProps } from "../settings/use-settings";
import { moveButtonFocus } from "./button-navigation";
import { Button, Input, Picker } from "./ui";
import "../styles/page-search.css";

export type SettingsDestination = {
  section: SettingsSectionId;
  tab?: ModelsTab;
  anchor?: string;
};

type Entry = SettingsDestination & { title: string; keywords: string[] };
const normalize = (value: string) => value.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "");
const sections = () => getSettingsSections().filter(item => item.id !== "about");

// Index the labels, never a user's field values, keys, or device names.
function matches(query: string, { state }: SettingsPageProps["controller"]) {
  const options = sections();
  const entries: Entry[] = [];
  const add = (section: SettingsSectionId, title: string, keywords: string[], anchor?: string) =>
    entries.push({ section, title: t(title), keywords: keywords.map(key => t(key)), anchor });
  const task = (tab: keyof typeof modelTaskLabels, keywords: string[]) =>
    entries.push({ section: "models", title: t(modelTaskLabels[tab]), keywords: keywords.map(key => t(key)), tab });
  add("dictation", "Microfone", ["Entrada de áudio", "Testar microfone"], "microphone");
  add("dictation", "Limites e parada automática", ["Controles de gravação", "Stop after silence", "Duração máxima", "Limiar de voz"], "recording");
  add("dictation", "practice_open", ["practice_title"], "practice");
  add("shortcuts", "Atalhos", ["Atalho de ditado", "Atalhos do aplicativo", ...state.hotkeyActions.filter(item => !["rewrite_hotkey", "translation_hotkey"].includes(item.id)).map(item => item.label)]);
  task("transcription", ["Ativar ditado", "Instruções da transcrição"]);
  task("review", ["Ativar revisão por IA", "Instruções da revisão"]);
  task("profiles", ["Editar perfil"]);
  task("assistant", ["Instruções do assistente"]);
  task("local", ["Local Whisper", "GPU", "Comparar modelos instalados"]);
  task("services", ["Manage connections", "Chave de API", "Endpoint", ...state.providers.filter(p => p.id !== "local_asr").map(p => p.label)]);
  add("devices", "Dispositivos", ["iPhone", "QR", "Get the app"]);
  add("privacy", "Histórico", ["Salvar histórico", "Retenção do histórico", "history_export", "Clear transcript text"]);
  add("privacy", "Diagnóstico", ["Gerar diagnóstico"], "diagnostics");
  add("general", "App language", []);
  if (!isMacDesktop()) add("general", "Iniciar com o Windows", [], "startup");
  if (!isMacDesktop() && state.applicationVersion) add("general", "Atualizações", ["Atualização automática"], "updates");
  add("general", "Sobre", ["Copy version", "Clarify"], "about");
  add("account", "Conta", ["Entrar ou criar conta", "Sair da conta", "Servidor próprio", "Excluir conta"]);
  const terms = normalize(query.trim()).split(/\s+/);
  // Prefer a control name to a match in the parent section.
  const contains = (text: string) => terms.every(term => text.includes(term));
  const rank = (entry: Entry) => {
    const title = normalize(entry.title);
    if (contains(title)) return 0;
    const labels = normalize([entry.title, ...entry.keywords].join(" "));
    if (contains(labels)) return 1;
    const group = options.find(item => item.id === entry.section)!.label;
    return contains(labels + " " + normalize(group)) ? 2 : 3;
  };
  return entries.map(entry => ({ entry, rank: rank(entry) })).filter(item => item.rank < 3)
    .sort((a, b) => a.rank - b.rank).map(item => item.entry);
}

export function SettingsIndex({ controller, onSelect }: SettingsPageProps & {
  onSelect: (target: SettingsDestination, fromSearch: boolean) => void;
}) {
  const section = controller.settingsSection;
  const [query, setQuery] = useState("");
  // External setup commands and the draft footer can change the page too.
  useLayoutEffect(() => { setQuery(""); }, [section, controller.modelsView.tab, controller.settingsOpen]);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const options = sections();
  const results = query.trim() ? matches(query, controller) : null;
  const clear = () => { setQuery(""); input.current?.focus(); };
  const select = (target: SettingsDestination) => { setQuery(""); onSelect(target, !!results); };
  return <nav className="settings-dialog-navigation" aria-label={t("Seções das configurações")}
    onKeyDownCapture={event => {
      if (event.key === "Escape" && query && !event.nativeEvent.isComposing && event.currentTarget.contains(event.target as Node)) {
        event.preventDefault();
        event.stopPropagation();
        clear();
      }
    }} onKeyDown={event => moveButtonFocus(event)}>
    <span className="settings-dialog-label" aria-hidden="true">{t("Configurações")}</span>
    <div className="settings-tools">
      <div className="settings-switcher">
        <Picker label={t("Seções das configurações")} options={options} value={section} onChange={value => {
          const target = options.find(item => item.id === value);
          if (target) select({ section: target.id });
        }} />
      </div>
      <div className="page-search settings-search" data-open>
        <Search size={15} aria-hidden />
        <Input ref={input} type="search" unstyled aria-label={t("Search settings")} placeholder={t("Search settings")}
          value={query} onChange={event => setQuery(event.target.value)} onKeyDown={event => {
            if (event.nativeEvent.isComposing || !results?.length) return;
            if (event.key === "Enter") { event.preventDefault(); select(results[0]!); }
            if (event.key === "ArrowDown") { event.preventDefault(); list.current?.querySelector("button")?.focus(); }
          }} />
        {query && <Button variant="ghost" size="icon" className="mr-0.5 size-7" aria-label={t("Limpar busca")} onClick={clear}><X size={14} /></Button>}
      </div>
    </div>
    {results ? <div ref={list} className="settings-results">
      {!results.length && <p role="status" className="hint">{t("Nenhum resultado encontrado.")}</p>}
      {results.map((entry, i) => {
        const label = options.find(item => item.id === entry.section)!.label;
        return <Fragment key={entry.title}>
          {results[i - 1]?.section !== entry.section && label !== entry.title && <p className="hint">{label}</p>}
          <Button variant="ghost" size="multiline" className="w-full min-h-9" onClick={() => select(entry)}>{entry.title}</Button>
        </Fragment>;
      })}
    </div> : options.map(({ id, label, icon: Icon }) =>
      <button key={id} type="button" className="navigation-item" data-section={id} aria-label={label} title={label}
        aria-current={section === id ? "page" : undefined} onClick={() => select({ section: id })}>
        <Icon size={16} aria-hidden /><span>{label}</span>
      </button>)}
  </nav>;
}
