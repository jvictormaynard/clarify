import threading
import unittest
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from clarify.desktop.core_audio import CoreAudioCapture
from tests.support.core_audio import BufferedInput


class CoreAudioCaptureTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "capture.wav"
        self.stream = BufferedInput()
        self.backend = Mock()
        self.backend.RawInputStream.return_value = self.stream

    def test_native_input_keeps_running_while_python_writer_is_busy(self):
        entered, release = threading.Event(), threading.Event()

        def report_level(_level):
            entered.set()
            release.wait(2)

        capture = CoreAudioCapture(self.backend, self.path, None, report_level)
        try:
            capture.start()
            self.assertIsNone(
                self.backend.RawInputStream.call_args.kwargs.get("callback")
            )
            self.stream.feed(b"\x01\x00" * 256)
            self.assertTrue(entered.wait(1))
            self.stream.feed(b"\x02\x00")
        finally:
            release.set()
            capture.close()
        with wave.open(str(self.path)) as wav:
            self.assertEqual(
                wav.readframes(wav.getnframes()), b"\x01\x00" * 256 + b"\x02\x00"
            )
        self.stream.stop.assert_called_once()
        self.stream.close.assert_called_once()

    def test_overflow_rejects_audio_even_if_stop_precedes_monitor(self):
        capture = CoreAudioCapture(self.backend, self.path, None, Mock())
        capture.start()
        self.stream.overflow = True
        self.stream.feed(bytes(512))
        capture.close()
        self.assertTrue(capture.interrupted)
        self.stream.abort.assert_called_once()
        self.stream.close.assert_called_once()
