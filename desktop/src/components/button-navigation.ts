import type { KeyboardEvent } from "react";

/** Arrow keys move within the current list. Only workspace tabs activate on focus. */
export function moveButtonFocus(event: KeyboardEvent<HTMLElement>, horizontal = false) {
  const { key, currentTarget, target } = event;
  const previous = horizontal ? "ArrowLeft" : "ArrowUp";
  const next = horizontal ? "ArrowRight" : "ArrowDown";
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey ||
      ![previous, next, "Home", "End"].includes(key)) return;
  const items = Array.from(currentTarget.querySelectorAll<HTMLButtonElement>(
    horizontal ? ".page-tab" : "button:not(:disabled)",
  )).filter(item => item.offsetWidth && !item.closest(".settings-switcher"));
  const at = items.indexOf(target as HTMLButtonElement);
  if (at < 0) return;
  event.preventDefault();
  const index = key === "Home" ? 0 : key === "End" ? items.length - 1 :
    (at + (key === previous ? -1 : 1) + items.length) % items.length;
  const item = items[index]!;
  item.focus();
  if (horizontal && at !== index) item.click();
}
