import { t } from "../i18n";
import { useEffect, useId, useMemo, useState, type ReactNode, type Ref } from "react";
import { Check, RefreshCw } from "lucide-react";
import type { Option } from "../settings/bridge";
import { Button } from "./primitives/button";
import { SelectButton } from "./primitives/select";
import {
  useComboboxFilter, Combobox, ComboboxEmpty, ComboboxItem, ComboboxList,
  ComboboxPopup, ComboboxSearchInput, ComboboxTrigger,
} from "./primitives/combobox";

type PickerOption = Option & { description?: string };

export function Picker({
  label, value, options, onChange, onRefresh, busy, disabled, literalLabels = false,
  renderValue, empty = t("Nenhuma opção disponível."), triggerRef,
}: {
  label: string;
  value: string;
  options: PickerOption[];
  renderValue?: (option: PickerOption) => ReactNode;
  literalLabels?: boolean;
  onChange: (value: string) => void;
  onRefresh?: () => void;
  busy?: boolean;
  disabled?: boolean;
  empty?: string;
  triggerRef?: Ref<HTMLButtonElement>;
}) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const pickerId = useId();
  const [wasDisabled, setWasDisabled] = useState(!!disabled);
  const [restoreFocus, setRestoreFocus] = useState(false);
  if (wasDisabled !== !!disabled) {
    // The owner can disable the picker while its list is open, for example
    // during a background refresh. The disabled list would keep no keyboard
    // focus, so close it and give focus back to the trigger when it is enabled.
    setWasDisabled(!!disabled);
    if (disabled) {
      setRestoreFocus(open);
      setOpen(false);
    }
  }
  useEffect(() => {
    if (disabled || !restoreFocus) return;
    const active = document.activeElement;
    if (active && active !== document.body) return;
    [...document.querySelectorAll<HTMLElement>("[data-picker-trigger]")]
      .find(element => element.dataset.pickerTrigger === pickerId)?.focus();
  }, [disabled, restoreFocus, pickerId]);
  const { contains } = useComboboxFilter();
  const filteredOptions = useMemo(
    () => options.filter(item => contains(literalLabels ? item.label : t(item.label), search.trim()) ||
      (!!item.description && contains(item.description, search.trim()))),
    [options, search, contains, literalLabels],
  );
  const selected = options.find(item => item.id === value) ?? null;
  const searchLabel = t("Buscar {label}", { label: label.toLocaleLowerCase() });

  return (
    <Combobox
      items={options}
      filteredItems={open ? filteredOptions : undefined}
      autoHighlight
      value={selected}
      itemToStringLabel={item => literalLabels ? item.label : t(item.label)}
      itemToStringValue={item => item.id}
      isItemEqualToValue={(item, current) => item.id === current.id}
      open={open}
      disabled={disabled}
      inputValue={search}
      onInputValueChange={setSearch}
      onOpenChange={next => {
        if (next) setSearch("");
        setOpen(next);
      }}
      onValueChange={item => {
        if (item !== null) onChange(item.id);
      }}
    >
      <ComboboxTrigger
        ref={triggerRef}
        data-picker-trigger={pickerId}
        role="combobox"
        aria-label={label}
        render={<SelectButton className="min-w-0" />}
      >
        {selected ? renderValue?.(selected) ?? (literalLabels ? selected.label : t(selected.label)) : t(value || "Selecionar…")}
      </ComboboxTrigger>
      <ComboboxPopup onKeyDown={event => {
        if (event.key === "Escape") { event.stopPropagation(); setOpen(false); }
      }}>
        <div className={`relative shrink-0 ${onRefresh ? "pe-9" : ""}`}>
          <ComboboxSearchInput
            onKeyDown={event => {
              if (event.key !== "Enter" || event.nativeEvent.isComposing || event.keyCode === 229 ||
                  event.altKey || event.ctrlKey || event.metaKey || event.shiftKey ||
                  event.currentTarget.hasAttribute("aria-activedescendant") || filteredOptions.length !== 1) return;
              // Pasted text can leave the single match without a virtual highlight.
              event.preventBaseUIHandler();
              event.preventDefault();
              onChange(filteredOptions[0]!.id);
              setOpen(false);
            }}
            aria-label={searchLabel}
            placeholder={t("Buscar {label}…", { label: label.toLocaleLowerCase() })}
          />
          {onRefresh && (
            <Button
              variant="ghost"
              size="icon-sm"
              className="absolute end-1 top-1.5"
              aria-label={t("Atualizar {label}", { label: label.toLocaleLowerCase() })}
              onClick={onRefresh}
              loading={busy}
              aria-busy={busy || undefined}
            >
              <RefreshCw size={15} className={busy ? "spin" : undefined} aria-hidden />
            </Button>
          )}
        </div>
        <ComboboxEmpty>{busy ? t("Carregando…") : empty}</ComboboxEmpty>
        <ComboboxList>
          {(item: PickerOption) => (
            <ComboboxItem key={item.id} value={item}>
              {item.description ? <span className="grid min-w-0 flex-1 gap-0.5 py-1 text-left whitespace-normal">
                <span className="font-medium">{literalLabels ? item.label : t(item.label)}</span>
                <span className="text-xs text-muted-foreground">{item.description}</span>
              </span> : <span className="min-w-0 flex-1 truncate">{literalLabels ? item.label : t(item.label)}</span>}
              <Check size={16} className={item.id === value ? "opacity-100" : "opacity-0"} aria-hidden />
            </ComboboxItem>
          )}
        </ComboboxList>
      </ComboboxPopup>
    </Combobox>
  );
}
