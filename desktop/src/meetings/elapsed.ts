export function elapsed(value: number) {
  const seconds = Math.max(0, Math.floor(value));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor(seconds / 60) % 60;
  return [hours ? String(hours) : "", String(minutes).padStart(2, "0"), String(seconds % 60).padStart(2, "0")]
    .filter(Boolean).join(":");
}
