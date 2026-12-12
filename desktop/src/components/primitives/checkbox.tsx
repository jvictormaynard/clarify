import { Check } from "lucide-react";
import type { ComponentProps } from "react";

export function Checkbox(props: Omit<ComponentProps<"input">, "type" | "className">) {
  return (
    <span data-slot="checkbox" className="relative inline-grid size-[18px] shrink-0 place-items-center">
      <input
        {...props}
        type="checkbox"
        data-slot="checkbox-input"
        className="peer size-full cursor-pointer appearance-none transition-none rounded-[5px] border border-foreground/45 bg-card checked:border-primary checked:bg-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:cursor-default forced-colors:appearance-auto"
      />
      <Check aria-hidden size={13} strokeWidth={3}
        className="pointer-events-none absolute invisible transition-none text-primary-foreground peer-checked:visible forced-colors:hidden" />
    </span>
  );
}
