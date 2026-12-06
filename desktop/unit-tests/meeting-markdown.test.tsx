import assert from "node:assert/strict";
import { MarkdownText } from "../src/meetings/markdown";
import { test, mountPage } from "./support/react-fixture";

function render(source: string, streaming = false) {
  const controller = { source, streaming };
  function Probe({ controller: state }: { controller: typeof controller }) {
    return <MarkdownText source={state.source} streaming={state.streaming} />;
  }
  return mountPage(Probe, controller).container;
}

test("model answers render tables, code, nested numbered lists and right-to-left lines", () => {
  const page = render([
    "| Item | Owner |",
    "| --- | --- |",
    "| Pricing page | Bartholomew Fitzgerald |",
    "| Onboarding copy |",
    "```",
    "curl https://api.example.com/v1/projects",
    "```",
    "1. First point",
    "   - Nested point",
    "2. Second point",
    "مرحبا [03:10, Omar]",
    "<img src=x onerror=alert(1)>",
  ].join("\n"));
  assert.deepEqual([...page.querySelectorAll("th")].map(cell => cell.textContent), ["Item", "Owner"]);
  assert.deepEqual([...page.querySelectorAll<HTMLTableRowElement>("tbody tr")].map(row => [...row.cells].map(cell => cell.textContent)),
    [["Pricing page", "Bartholomew Fitzgerald"], ["Onboarding copy", ""]]);
  assert.equal(page.querySelector("pre code")?.textContent, "curl https://api.example.com/v1/projects");
  assert.equal(page.textContent?.includes("```"), false);
  const list = page.querySelector("ol")!;
  assert.equal(list.children.length, 2);
  assert.equal(list.querySelector("ul li")?.textContent, "Nested point");
  assert.equal(page.querySelector('p[dir="auto"] .meeting-citation')?.textContent, "[03:10, Omar]");
  // Model text never becomes markup.
  assert.equal(page.querySelector("img"), null);
});

test("streaming text hides an open marker and shows an open fence as code", () => {
  assert.equal(render("The launch is **Fri", true).querySelector("p")?.textContent, "The launch is Fri");
  assert.equal(render("Run this:\n```\nnpm run", true).querySelector("pre code")?.textContent, "npm run");
});
