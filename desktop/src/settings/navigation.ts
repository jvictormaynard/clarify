import { t } from "../i18n";
import {
  Settings2, Keyboard, Mic, Zap, Cpu, BookOpen, TextQuote, UserRound, House, Paintbrush, Shield, Smartphone, Info, NotebookPen, PenLine,
} from "lucide-react";
import { meetingsLabel } from "../meetings/labels";

export const getMainPages = () => [
  { id: "history", label: t("Início"), icon: House, group: "workspace" },
  { id: "meetings", label: meetingsLabel("workspace"), icon: NotebookPen, group: "workspace" },
  { id: "dictionary", label: t("Dicionário"), icon: BookOpen, group: "workspace" },
  { id: "snippets", label: t("Snippets"), icon: TextQuote, group: "workspace" },
  { id: "style", label: t("Estilo"), icon: Paintbrush, group: "workspace" },
  { id: "actions", label: t("Ações"), icon: Zap, group: "workspace" },
] as const;

export const getSettingsSections = () => [
  { id: "dictation", label: t("Ditado"), icon: Mic, group: "settings" },
  { id: "shortcuts", label: t("Atalhos"), icon: Keyboard, group: "settings" },
  { id: "models", label: t("Modelos e serviços"), icon: Cpu, group: "settings" },
  { id: "devices", label: t("Dispositivos"), icon: Smartphone, group: "settings" },
  { id: "privacy", label: t("Dados e privacidade"), icon: Shield, group: "settings" },
  { id: "general", label: t("App"), icon: Settings2, group: "settings" },
  { id: "account", label: t("Conta"), icon: UserRound, group: "settings" },
  { id: "about", label: t("Sobre"), icon: Info, group: "settings" },
] as const;

export type MainPageId = ReturnType<typeof getMainPages>[number]["id"];

/**
 * The sidebar shows task groups. A group with several pages shows them as tabs in
 * its page header. Page IDs stay stable because preferences and commands use them.
 */
export const getNavigationGroups = () => [
  { id: "home", label: t("Início"), icon: House, pages: ["history"] },
  { id: "library", label: t("Biblioteca"), icon: BookOpen, pages: ["dictionary", "snippets"] },
  { id: "writing", label: t("Escrita"), icon: PenLine, pages: ["style", "actions"] },
  { id: "meetings", label: meetingsLabel("workspace"), icon: NotebookPen, pages: ["meetings"] },
] as const satisfies readonly { id: string; label: string; icon: unknown; pages: readonly MainPageId[] }[];

export type NavigationGroup = ReturnType<typeof getNavigationGroups>[number];
export const navigationGroupOf = (page: MainPageId) =>
  getNavigationGroups().find(group => (group.pages as readonly MainPageId[]).includes(page))!;
export type SettingsSectionId = ReturnType<typeof getSettingsSections>[number]["id"];

export type SettingsPage = ReturnType<typeof getMainPages>[number] | ReturnType<typeof getSettingsSections>[number];
export type PageId = MainPageId | SettingsSectionId;

export const isSettingsSection = (id: PageId): id is SettingsSectionId =>
  id === "dictation" || id === "shortcuts" || id === "general" || id === "devices" || id === "models" || id === "privacy" || id === "account" || id === "about";

export const reviewScopes = ["refinement", "local_asr_refinement"] as const;
export type ReviewScope = typeof reviewScopes[number];
export const dictationModelScopes = ["transcription", ...reviewScopes, "meeting_assistant"] as const;

export type ModelsTab = "overview" | "local" | "services" | "transcription" | "review" | "assistant" | "profiles";
export type ModelsView =
  | { tab: "overview" | "local" | "services" | "profiles" }
  | { tab: "transcription"; scope: "transcription" }
  | { tab: "review"; scope: ReviewScope }
  | { tab: "assistant"; scope: "meeting_assistant" };

export const modelTaskLabels = {
  transcription: "Transcrição de áudio",
  review: "Dictation editing",
  profiles: "Modelos das ações",
  assistant: "Assistente da reunião",
  local: "Modelos locais",
  services: "Serviços na nuvem",
} as const satisfies Record<Exclude<ModelsTab, "overview">, string>;
