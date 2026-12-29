"""Simulate the native input buffer without opening a device."""

from unittest.mock import Mock


class BufferedInput:
    def __init__(self):
        self.active = True
        self.start = Mock()
        self.stop = Mock()
        self.close = Mock()
        self.abort = Mock()
        self.pcm = bytearray()
        self.overflow = False

    def feed(self, pcm):
        self.pcm.extend(bytes(pcm))

    @property
    def read_available(self):
        return len(self.pcm) // 2

    def read(self, frames):
        if not 0 < frames <= self.read_available:
            raise AssertionError("Read would block the capture worker")
        data = bytes(self.pcm[: frames * 2])
        del self.pcm[: frames * 2]
        return data, self.overflow
