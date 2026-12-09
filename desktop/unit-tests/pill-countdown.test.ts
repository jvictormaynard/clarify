import assert from "node:assert/strict";
import { dismissDelay } from "../src/meetings/pill-assistant";
import { test } from "./support/react-fixture";

test("a shortcut answer stays 10 s plus 1 s for each 15 words, at most 30 s", () => {
  assert.equal(dismissDelay(""), 10_000);
  assert.equal(dismissDelay("Say that Friday works."), 10_000);
  assert.equal(dismissDelay(Array(60).fill("word").join(" ")), 14_000);
  assert.equal(dismissDelay(Array(1000).fill("word").join(" ")), 30_000);
});
