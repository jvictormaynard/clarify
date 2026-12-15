import assert from "node:assert/strict";
import { act } from "react";
import { Picker } from "../src/components/picker";
import { test } from "vitest";
import { mountPage } from "./support/react-fixture";

const options = [{ id: "first", label: "First model" }, { id: "second", label: "Second model" }];

test("a picker disabled while its list is open closes the list and gets focus back when enabled", async () => {
  const controller = { disabled: false };
  function Probe({ controller: state }: { controller: typeof controller }) {
    return <Picker label="Model" value="first" options={options} literalLabels disabled={state.disabled} onChange={() => {}} />;
  }
  const page = await act(async () => mountPage(Probe, controller));
  const trigger = page.container.querySelector<HTMLButtonElement>("[role=combobox]")!;
  await act(async () => { trigger.click(); });
  assert.equal(trigger.getAttribute("aria-expanded"), "true");

  // A background refresh disables the picker while the list is open.
  controller.disabled = true;
  await act(async () => { page.render(); });
  assert.equal(trigger.getAttribute("aria-expanded"), "false");
  (document.activeElement as HTMLElement | null)?.blur();

  controller.disabled = false;
  await act(async () => { page.render(); });
  assert.equal(trigger.getAttribute("aria-expanded"), "false");
  assert.equal(document.activeElement, trigger);
});
