"""Write a CoreAudio input stream to the desktop recording WAV."""

from __future__ import annotations

import math
import threading
import wave
from pathlib import Path
from time import monotonic
from typing import Any, BinaryIO, Callable


def pcm_level(indata: Any) -> float:
    raw = memoryview(indata)
    samples = (
        raw
        if raw.format in {"h", "<h", "=h", "@h"} and raw.ndim == 1
        else memoryview(raw.tobytes()).cast("h")
    )
    if not samples:
        return 0.0
    rms = math.sqrt(sum(sample * sample for sample in samples) / len(samples))
    return min(1.0, rms / 32768.0 * 16)


class CoreAudioCapture:
    """Own one PortAudio input and its WAV writer until capture stops."""

    _SAMPLE_RATE = 16000
    _BLOCK_FRAMES = 256
    _INPUT_TIMEOUT_SECONDS = 5.0

    def __init__(
        self,
        backend: Any,
        path: Path,
        device: int | None,
        on_level: Callable[[float], None],
    ) -> None:
        self._path = path
        self._on_level = on_level
        self._finished = threading.Event()
        self._interrupted = threading.Event()
        self._stream_lock = threading.Lock()
        self._writer: threading.Thread | None = None
        # A Python callback would make the CoreAudio I/O thread wait for the GIL.
        # Let PortAudio fill its native ring buffer and read it on our WAV worker.
        self._stream = backend.RawInputStream(
            device=device,
            channels=1,
            samplerate=self._SAMPLE_RATE,
            blocksize=self._BLOCK_FRAMES,
            dtype="int16",
        )

    def start(self) -> None:
        sink = self._path.open("wb", buffering=0)
        writer = threading.Thread(
            target=self._write_wav,
            args=(sink, self._stream),
            name="ClarifyCoreAudioWav",
            daemon=True,
        )
        try:
            self._stream.start()
            writer.start()
        except Exception:
            sink.close()
            raise
        self._writer = writer

    @property
    def active(self) -> bool:
        try:
            with self._stream_lock:
                return bool(
                    self._writer
                    and self._writer.is_alive()
                    and self._stream is not None
                    and not self.interrupted
                    and self._stream.active
                )
        except Exception:
            return False

    @property
    def interrupted(self) -> bool:
        return self._interrupted.is_set()

    def _write_wav(self, sink: BinaryIO, stream: Any) -> None:
        try:
            with sink, wave.open(sink, "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(self._SAMPLE_RATE)
                poll_interval = self._BLOCK_FRAMES / self._SAMPLE_RATE / 2
                last_input = monotonic()
                while True:
                    # Only this worker reads. Never wait in a native read for
                    # future frames. On stop, drain one final buffer snapshot.
                    stopping = self._finished.is_set()
                    frames = stream.read_available
                    if frames:
                        block, overflow = stream.read(frames)
                        if overflow:
                            self._interrupted.set()
                            return
                        last_input = monotonic()
                        wav.writeframesraw(block)
                        self._on_level(pcm_level(block))
                    elif monotonic() - last_input >= self._INPUT_TIMEOUT_SECONDS:
                        self._interrupted.set()
                        return
                    if stopping:
                        return
                    self._finished.wait(poll_interval)
        except Exception:
            # A device read or WAV write failure invalidates the partial result.
            self._interrupted.set()

    def close(self) -> None:
        with self._stream_lock:
            stream, self._stream = self._stream, None
        if stream is None:
            return
        self._finished.set()
        try:
            if self._writer is not None:
                self._writer.join()
                if not stream.active:
                    self._interrupted.set()
                if self.interrupted:
                    stream.abort()
                else:
                    stream.stop()
        except Exception:
            self._interrupted.set()
        finally:
            try:
                stream.close()
            except Exception:
                self._interrupted.set()
