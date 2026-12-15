import { expect } from "@playwright/test";
import type { Settings } from "../src/settings/bridge";

// The page refreshes a signed-in account shortly after it opens. During that
// refresh the controller rejects account commands, and its end reloads the
// actions. The controller owns the first action refresh, so the second one marks
// the end. Wait for it before a test changes the account or the actions.
export async function startupAccountRefresh(snapshot: () => Promise<Settings>) {
  await expect.poll(async () => {
    const refresh = (await snapshot()).textActionRefresh;
    return refresh?.status === "succeeded" && refresh.generation >= 2;
  }, { message: "The start-up account refresh did not finish", timeout: 30_000 }).toBe(true);
}
