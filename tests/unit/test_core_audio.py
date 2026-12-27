import threading
import unittest
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from clarify.desktop.core_audio import CoreAudioCapture


class CoreAudioCaptureTests(unittest.TestCase):
    def test_close_drains_the_last_callback_without_a_queue_timeout(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "capture.wav"
        backend = Mock()
        level = Mock()
        capture = CoreAudioCapture(backend, path, None, level)
        receive = backend.RawInputStream.call_args.kwargs["callback"]
        stream = backend.RawInputStream.return_value
        stream.stop.side_effect = lambda: receive(b"\x02\x00", 1, None, None)
        waiting, woke = threading.Event(), threading.Event()
        stream.close.side_effect = lambda: waiting.wait(2)
        get = capture._blocks.get

        def read(block=True, timeout=None):
            if level.call_count < 2:
                return get(block, timeout)
            # Hold stream.close until the writer needs a wakeup after the last block.
            waiting.set()
            item = get(timeout=timeout or 2)
            woke.set()
            return item

        with patch.object(capture._blocks, "get", read):
            capture.start()
            receive(b"\x01\x00", 1, None, None)
            capture.close()

        with wave.open(str(path)) as wav:
            self.assertEqual(wav.readframes(wav.getnframes()), b"\x01\x00\x02\x00")
        self.assertTrue(woke.is_set())
