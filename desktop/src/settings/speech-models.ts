import { t } from "../i18n";

// Keep the service IDs intact. Explain the trade-off beside each name.
const speechDescriptions: Record<string, string> = {
  "ggml-small": "Compatibility model",
  "ggml-medium": "Compatibility model",
  "ggml-base": "Uses less memory. Accuracy can be lower.",
  "parakeet-v3-int8": "Prioritizes accuracy on CPU · Preview",
  "granite-5-turboctc": "Multilingual, lower memory use · Preview",
  "ggml-turbo-q5": "Optimized for NVIDIA GPUs · Preview",
  "nemotron-3.5-streaming": "Shows text as you speak · Preview",
};

export function speechModelOption(id: string, label: string) {
  const hint = speechDescriptions[id];
  if (!hint) return { id, label: t(label) };
  return { id, label: label.split(" (")[0], description: t(hint) };
}

// The desktop bridge supplies formatted byte sizes. Preserve unfamiliar
// hardware requirements verbatim when a newer engine sends them.
export function speechModelRequirements(lines: string[]) {
  return [...new Set(lines)].flatMap(line => {
    if (!line) return [];
    const size = line.match(/^([0-9.]+ [KMGT]?i?B) (maximum download|free disk|RAM)$/);
    if (!size) return [t(line)];
    if (size[1] === "0 B") return [];
    return [t(`{size} ${size[2]}`, { size: size[1] })];
  });
}
