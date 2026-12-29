"""Qt recording lifecycle preserves once-only archive ownership."""

import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from clarify.desktop.qml_runtime import QtRecordingSession
from tests.support.audio_history import wav_bytes


class RecordingArchiveTests(unittest.TestCase):
    def session(self, root, enabled):
        class Recorder:
            def start(self, path, _event):
                path.write_bytes(wav_bytes())

            def stop(self):
                pass

            def cancel(self):
                pass

        config = SimpleNamespace(
            current=lambda: SimpleNamespace(experimental_audio_history=enabled)
        )
        with patch("clarify.desktop.qml_runtime._data_directory", return_value=root):
            session = QtRecordingSession(Recorder(), config)
        session.start()
        return session

    def test_recovery_revision_ignores_config_writes_and_tracks_stopped_audio(self):
        from recording_recovery import RecordingRecovery

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = RecordingRecovery(root)
            before = store.revision()
            (root / "config.json").write_text('{"dictionary": ["word"]}')
            self.assertEqual(store.revision(), before)
            working = root / "clarify-recording-abcdefgh.wav"
            working.write_bytes(wav_bytes())
            stopped = store.revision()
            self.assertNotEqual(stopped, before)
            working.unlink()
            self.assertNotEqual(store.revision(), stopped)
            token = store.save(wav_bytes())
            archived = store.revision()
            store.update(token, status="failed")
            self.assertNotEqual(store.revision(), archived)

    def test_working_file_lock_does_not_discard_audio_or_block_next_capture(self):
        with tempfile.TemporaryDirectory() as temporary:
            session = self.session(Path(temporary), False)
            read = Path.read_bytes
            unlink = Path.unlink
            busy = {"read", "delete"}
            removed = threading.Event()

            def locked(op, method, path, *args, **kwargs):
                if path == session.audio_path and op in busy:
                    busy.remove(op)
                    raise PermissionError("scanner holds file")
                result = method(path, *args, **kwargs)
                if op == "delete" and path == session.audio_path:
                    removed.set()
                return result

            with (
                patch.object(Path, "read_bytes", lambda p: locked("read", read, p)),
                patch.object(
                    Path, "unlink", lambda p, **kw: locked("delete", unlink, p, **kw)
                ),
            ):
                self.assertEqual(session.stop().audio_bytes, wav_bytes())
                self.assertTrue(session.complete())
                self.assertTrue(removed.wait(2))
            self.assertTrue(session.shutdown_complete.is_set())
            self.assertFalse(session.audio_path.exists())
            self.assertFalse(busy)

    def test_cancelled_audio_remains_private_until_windows_releases_the_file(self):
        from recording_recovery import RecordingRecovery

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            session = self.session(root, False)
            release = threading.Event()
            removed = threading.Event()
            unlink = Path.unlink

            def locked(path, **kwargs):
                if path == session.audio_path and not release.is_set():
                    raise PermissionError("locked by another process")
                unlink(path, **kwargs)
                if path == session.audio_path:
                    removed.set()

            with patch.object(Path, "unlink", locked):
                session.cancel()
                try:
                    self.assertTrue(session.audio_path.exists())
                    self.assertFalse(RecordingRecovery(root).entries())
                finally:
                    release.set()
                self.assertTrue(removed.wait(2))
                self.assertTrue(session.shutdown_complete.wait(2))
            self.assertFalse(session.audio_path.exists())

    def test_locked_cancel_stays_out_of_recovery_across_restart(self):
        from recording_recovery import RecordingRecovery

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            session = self.session(root, False)
            exhausted = threading.Event()
            unlink = Path.unlink

            def locked(path, **kwargs):
                if path == session.audio_path:
                    raise PermissionError("locked by another process")
                unlink(path, **kwargs)

            def still_locked(operation):
                try:
                    operation()
                finally:
                    exhausted.set()

            with (
                patch.object(Path, "unlink", locked),
                patch("clarify.desktop.qml_runtime._retry_locked_file", still_locked),
            ):
                session.cancel()
                self.assertTrue(exhausted.wait(2))
                self.assertTrue(session.audio_path.exists())
                # A new process has no in-memory record of the cancelled capture.
                RecordingRecovery.active(session.audio_path, False)
                recovery = RecordingRecovery(root)
                recovery.clean_abandoned_files()
                self.assertEqual(recovery.entries(), [])
                with self.assertRaises(ValueError):
                    recovery.path(session.audio_path.name)
            recovery.clean_abandoned_files()
            self.assertFalse(session.audio_path.exists())
            self.assertEqual(list(root.iterdir()), [])

    def test_startup_removes_only_obsolete_or_unusable_working_audio(self):
        from recording_recovery import RecordingRecovery

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            legacy = root / "temp_recording.wav"
            partial = root / "clarify-recording-abcdefgh.wav"
            saved = root / "clarify-recording-12345678.wav"
            active = root / "clarify-recording-00000000.wav"
            unrelated = root / "clarify-recording-personal-data.wav"
            for path in (legacy, saved):
                path.write_bytes(wav_bytes())
            for path in (partial, active, unrelated):
                path.write_bytes(b"unfinished")
            RecordingRecovery.active(active, True)
            try:
                RecordingRecovery(root).clean_abandoned_files()
            finally:
                RecordingRecovery.active(active, False)
            self.assertEqual(set(root.iterdir()), {active, unrelated, saved})

    def test_enabled_normal_stop_archives_once_and_original_is_cleaned(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            session = self.session(root, True)
            session.stop()
            session.stop()
            session.complete()
            copies = list((root / "experimental-audio").glob("*.wav"))
            self.assertEqual(len(copies), 1)
            self.assertEqual(copies[0].read_bytes(), wav_bytes())
            self.assertFalse(session.audio_path.exists())

    def test_disabled_stop_does_not_archive(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            session = self.session(root, False)
            session.stop()
            session.complete()
            self.assertFalse((root / "experimental-audio").exists())

    def test_cancel_snapshot_does_not_archive(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            session = self.session(root, True)
            session.stop_for_cancel()
            session.cancel()
            self.assertFalse((root / "experimental-audio").exists())

    def test_failed_processing_keeps_full_recording_after_session_release(self):
        from recording_recovery import RecordingRecovery

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            session = self.session(root, False)
            audio = wav_bytes(frames=16000 * 181)
            session.audio_path.write_bytes(audio)
            session.stop()
            session.stop()
            session.fail(RuntimeError("provider failed"))
            self.assertFalse(session.audio_path.exists())
            # A new store represents restarting the app. No provider or account
            # connection is required to find the exact original recording.
            store = RecordingRecovery(root)
            rows = store.entries()
            self.assertEqual(len(rows), 1)
            self.assertEqual(store.path(rows[0]["id"]).read_bytes(), audio)
            store.delete(rows[0]["id"])
            self.assertEqual(store.entries(), [])

    def test_disk_failure_preserves_working_audio(self):
        with tempfile.TemporaryDirectory() as temporary:
            session = self.session(Path(temporary), False)
            with patch(
                "recording_recovery.RecordingRecovery.save", side_effect=OSError("full")
            ):
                self.assertEqual(session.stop().audio_bytes, wav_bytes())
                session.fail(OSError("full"))
            self.assertEqual(session.audio_path.read_bytes(), wav_bytes())
            from recording_recovery import RecordingRecovery

            store = RecordingRecovery(Path(temporary))
            self.assertEqual(
                store.path(store.entries()[0]["id"]).read_bytes(), wav_bytes()
            )

    def test_undo_persists_audio_after_cancel_cleanup(self):
        from recording_recovery import RecordingRecovery

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            session = self.session(root, False)
            snapshot = session.stop_for_cancel()
            session.complete()
            self.assertEqual(RecordingRecovery(root).entries(), [])
            with patch(
                "recording_recovery.RecordingRecovery.save", side_effect=OSError("full")
            ):
                session.persist_audio(snapshot)
                self.assertEqual(RecordingRecovery(root).entries(), [])
            session.fail(RuntimeError("provider failed"))
            store = RecordingRecovery(root)
            self.assertEqual(
                store.path(store.entries()[0]["id"]).read_bytes(), wav_bytes()
            )

    def test_redirected_recovery_directory_releases_capture(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "elsewhere").mkdir()
            try:
                (root / "recording-recovery").symlink_to(
                    root / "elsewhere", target_is_directory=True
                )
            except OSError:
                self.skipTest("Directory symlinks unavailable")
            session = self.session(root, False)
            self.assertEqual(session.stop().audio_bytes, wav_bytes())
            session.fail(ValueError("unavailable"))
            self.assertTrue(session.shutdown_complete.is_set())
            self.assertTrue(session.audio_path.exists())
            from recording_recovery import RecordingRecovery

            store = RecordingRecovery(root)
            self.assertEqual(
                store.path(store.entries()[0]["id"]).read_bytes(), wav_bytes()
            )

    def test_reprocess_error_releases_dictation(self):
        from clarify.desktop.qml_app import _reprocess_recording
        from clarify.desktop.qml_runtime import QtRecordingAudioGateway
        from repositories import AppConfig
        from unittest.mock import Mock

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch("clarify.desktop.qml_runtime._data_directory", return_value=root)
        )
        path = root / "saved.wav"
        path.write_bytes(wav_bytes())
        gateway = QtRecordingAudioGateway(Mock(config=None))
        service = Mock()
        service.state.phase.value = "ready"
        service.recover_dictation.side_effect = RuntimeError("Dispatch failed")
        with self.assertRaisesRegex(RuntimeError, "Dispatch failed"):
            _reprocess_recording(
                service, gateway, SimpleNamespace(load=AppConfig), path
            )
        self.assertFalse(gateway.busy)
        self.assertTrue(path.exists())

    def test_reprocess_reuses_saved_audio_without_recording_or_deleting_original(self):
        from clarify.desktop.qml_app import _reprocess_recording
        from clarify.desktop.qml_runtime import (
            QtRecordingAudioGateway,
            QtHistoryRecorder,
        )
        from repositories import AppConfig
        from recording_recovery import RecordingRecovery
        from tests.support.workflows import WorkflowFixture
        from workflows import WorkflowPhase
        from unittest.mock import Mock

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = RecordingRecovery(root)
            # SoX on Windows can leave its open-stream sizes after termination.
            # Duration must use the captured PCM, not those declared sizes.
            audio = bytearray(wav_bytes(frames=16000 * 181))
            audio[4:8] = (0x7FFFF024).to_bytes(4, "little")
            audio[40:44] = (0x7FFFF000).to_bytes(4, "little")
            audio = bytes(audio)
            token = store.save(audio)
            recorder = Mock(sox=None, config=None)
            gateway = QtRecordingAudioGateway(recorder)
            fixture = WorkflowFixture()
            fixture.setUp()
            config = SimpleNamespace(
                path=root / "config.json",
                load=lambda: AppConfig(history_enabled=True),
            )
            history = QtHistoryRecorder(
                SimpleNamespace(config=config), fixture.scheduler
            )
            fixture.service.subscribe(history.on_state)
            with patch(
                "clarify.desktop.qml_runtime._data_directory", return_value=root
            ):
                self.assertTrue(
                    _reprocess_recording(
                        fixture.service, gateway, config, store.path(token)
                    )
                )
            self.assertEqual(
                store.metadata(token)["history_id"], history.store.list_records()[0].id
            )
            self.assertEqual(fixture.service.state.phase, WorkflowPhase.COMPLETED)
            self.assertEqual(
                fixture.provider.transcription_request[0].audio_bytes, audio
            )
            self.assertEqual(fixture.statistics.dictations[0][1], 181)
            self.assertEqual(store.path(token).read_bytes(), audio)
            import base64
            import io
            import wave

            exported = bytearray()
            while len(exported) < len(audio):
                chunk = store.audio_chunk(token, len(exported))
                exported.extend(base64.b64decode(chunk["data"]))
            with wave.open(io.BytesIO(exported), "rb") as stream:
                self.assertEqual(stream.getnframes(), 16000 * 181)
                self.assertEqual(stream.readframes(stream.getnframes()), audio[44:])
            self.assertEqual(store.path(token).read_bytes(), audio)
            self.assertEqual(len(store.entries()), 1)
            recorder.start.assert_not_called()
            self.assertFalse(gateway.busy)

    def test_cancellation_releases_processing_even_when_metadata_write_failed(self):
        from clarify.desktop.qml_runtime import QtRecordingAudioGateway
        from recording_recovery import RecordingRecovery
        from unittest.mock import Mock

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = RecordingRecovery(root)
            token = store.save(wav_bytes())
            store.update(token, status="complete")
            gateway = QtRecordingAudioGateway(Mock(config=None))
            with patch(
                "clarify.desktop.qml_runtime._data_directory", return_value=root
            ):
                session = gateway.create_recovery_session(store.path(token))
            with patch("recording_recovery.os.replace", side_effect=OSError("full")):
                session.begin_processing()
            self.assertEqual(store.entries()[0]["status"], "processing")
            session.cancel()
            self.assertEqual(store.entries()[0]["status"], "complete")
            store.delete(token)
            self.assertEqual(store.entries(), [])
