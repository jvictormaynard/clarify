"""Play complete dictation cues through a reusable output stream."""

import sys
import threading
import wave
from contextlib import suppress
from functools import partial
from pathlib import Path


class DictationCuePlayer:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._closed = threading.Event()
        self._stream = None
        self._device = None
        self._samples: dict[str, bytes] = {}
        self._use_callback = sys.platform == "darwin"
        self._pending = memoryview(b"")
        self._finished = threading.Event()

    def _open(self) -> None:
        import sounddevice

        device = sounddevice.default.device[1]
        if self._stream is not None and self._device == device:
            return
        self._discard_stream()
        roots = []
        if root := getattr(sys, "_MEIPASS", None):
            roots.append(Path(root))
        if getattr(sys, "frozen", False):
            roots.append(Path(sys.executable).resolve().parent)
        roots.append(Path(__file__).resolve().parents[2])
        formats = []
        for cue in ("start", "stop", "lock"):
            name = f"dictation-{cue}.wav"
            path = next(
                root / "assets" / "sounds" / name
                for root in roots
                if (root / "assets" / "sounds" / name).is_file()
            )
            with wave.open(str(path), "rb") as audio:
                formats.append(
                    (audio.getframerate(), audio.getnchannels(), audio.getsampwidth())
                )
                self._samples[cue] = audio.readframes(audio.getnframes())
        if any(format != formats[0] for format in formats) or formats[0][2] != 2:
            raise ValueError("Dictation cues require matching 16-bit PCM formats")
        rate, channels, _ = formats[0]
        # Opening the Windows output can take seconds. Keep it open, but stop
        # between cues so idle playback cannot underflow or record silence.
        playback = {}
        if self._use_callback:
            playback = {
                "callback": partial(self._fill_buffer, sounddevice.CallbackStop),
                "finished_callback": self._finished.set,
            }
        self._stream = sounddevice.RawOutputStream(
            samplerate=rate,
            channels=channels,
            dtype="int16",
            device=device,
            latency="low",
            **playback,
        )
        self._device = device

    def _fill_buffer(self, callback_stop, output, _frames, _time, _status) -> None:
        size = min(len(output), len(self._pending))
        output[:size] = self._pending[:size]
        self._pending = self._pending[size:]
        if size < len(output):
            output[size:] = bytes(len(output) - size)
        # CoreAudio can stop its audio unit during the final callback.
        # Submit all cue samples before the callback that stops it.
        if not size:
            raise callback_stop

    def _play_callback(self, samples: bytes) -> None:
        stream = self._stream
        bytes_per_second = stream.samplesize * stream.channels * stream.samplerate
        duration = len(samples) / bytes_per_second
        # CoreAudio can request output as soon as the stream starts.
        self._pending = memoryview(samples)
        self._finished.clear()
        stream.start()
        if not self._finished.wait(duration + stream.latency + 1):
            raise TimeoutError("Dictation cue output did not finish")
        stream.stop(ignore_errors=False)

    def prepare(self) -> None:
        """Open output on a startup worker; sound failure must not block startup."""
        with self._lock:
            if self._closed.is_set():
                return
            try:
                self._open()
            except Exception:
                self._discard_stream()

    def __call__(self, starting: bool) -> None:
        self._play("start" if starting else "stop")

    def play_lock(self) -> None:
        with suppress(Exception):
            self._play("lock")

    def _play(self, cue: str) -> None:
        with self._lock:
            if self._closed.is_set():
                return
            try:
                self._open()
                if self._use_callback:
                    self._play_callback(self._samples[cue])
                    return
                self._stream.start()
                self._stream.write(self._samples[cue])
                # stop drains queued frames. close/abort would cut off the tail.
                self._stream.stop()
            except Exception:
                self._discard_stream()
                raise

    def reset_devices(self, reset) -> None:
        """Release the idle output and prevent playback until the device table is ready."""
        with self._lock:
            if self._stream is not None:
                self._stream.close()
                self._stream = None
            reset()

    def _discard_stream(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.close()
            except Exception:
                pass

    def close(self) -> None:
        self._closed.set()
        with self._lock:
            self._discard_stream()
