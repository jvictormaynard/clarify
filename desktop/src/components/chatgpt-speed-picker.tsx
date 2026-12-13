import { t } from "../i18n";
import type { Option } from "../settings/bridge";
import { Picker } from "./ui";

const speedOptions = [
  { id: "", label: "chatgpt_speed_standard" },
  { id: "priority", label: "chatgpt_speed_fast" },
  { id: "ultrafast", label: "chatgpt_speed_ultrafast" },
];

export function ChatGPTSpeedPicker({ model, value, onChange, disabled }: {
  model: Option;
  value: string;
  onChange: (tier: string) => void;
  disabled?: boolean;
}) {
  const options = speedOptions.filter(option => !option.id || model.serviceTiers?.includes(option.id));
  const unavailable = !options.some(option => option.id === value);
  return <Picker label={t("chatgpt_speed")} value={unavailable ? t("chatgpt_speed_unavailable") : value}
    options={options} disabled={disabled} onChange={onChange} />;
}
