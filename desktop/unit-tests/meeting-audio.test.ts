import assert from "node:assert/strict";
import { test, vi } from "vitest";
import { invoke } from "./support/transport";
import { meetingStart, meetingStop } from "../src/meetings/bridge";

const base64 = (buffer: ArrayBuffer) => Buffer.from(buffer).toString("base64");

test("meeting audio uses native Base64 and preserves each channel with the btoa fallback", async () => {
  const track = { label: "Fake mic", addEventListener() {}, stop() {} };
  const stream = { getAudioTracks: () => [track], getVideoTracks: () => [], getTracks: () => [track] };
  vi.stubGlobal("navigator", { mediaDevices: { getUserMedia: async () => stream, getDisplayMedia: async () => stream } });
  vi.stubGlobal("AudioContext", class {
    state = "running";
    audioWorklet = { addModule: async () => {} };
    async resume() {}
    async close() {}
    createMediaStreamSource() { return { connect() {} }; }
  });
  const port = {
    onmessage(_event: { data: unknown }) {},
    postMessage(message: string) { if (message === "drain") this.onmessage({ data: "drained" }); },
  };
  vi.stubGlobal("AudioWorkletNode", class { port = port; connect() {} });
  const feeds: unknown[][] = [];
  invoke.mockImplementation(async ({ method, args }) => {
    if (method === "state") return { active: { id: "note", status: "recording" } };
    if (method === "start") return { captureId: "lease", microphone: null };
    if (method === "feed" || method === "feedChannels") feeds.push([method, ...args]);
  });
  const fallback = vi.fn<typeof btoa>(btoa);
  vi.stubGlobal("btoa", fallback);
  class LegacyBytes extends Uint8Array {}
  Object.defineProperty(LegacyBytes.prototype, "toBase64", { value: undefined });
  const packets = [0, 1, 2, 3, 10_240].map(size => ({
    pcm: Uint8Array.from({ length: size }, (_, i) => 255 - i).buffer,
    system: Uint8Array.from({ length: size }, (_, i) => i).buffer,
  }));
  for (const legacy of [false, true]) {
    if (legacy) vi.stubGlobal("Uint8Array", LegacyBytes);
    for (const source of ["mic", "system"] as const) {
      await meetingStart("note", source);
      for (const packet of packets) port.onmessage({ data: source === "mic" ? { pcm: packet.pcm } : packet });
      await meetingStop("note");
      assert.deepEqual(feeds.splice(0), packets.map(({ pcm, system }) => source === "mic"
        ? ["feed", "note", base64(pcm), false, "lease"]
        : ["feedChannels", "note", base64(pcm), base64(system), "lease"]));
    }
    assert.equal(fallback.mock.calls.length, legacy ? packets.length * 3 : 0);
  }
});
