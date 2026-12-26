import unittest

from windows_clipboard import (
    CF_DIB,
    CF_UNICODETEXT,
    ClipboardFormat,
    ClipboardSnapshot,
    MAX_FORMAT_BYTES,
    WindowsClipboardAdapter,
)


class ClipboardSnapshotTests(unittest.TestCase):
    def test_unicode_snapshot_text_is_decoded_without_terminal_nul(self):
        snapshot = ClipboardSnapshot(
            (ClipboardFormat(CF_UNICODETEXT, "rich text\x00".encode("utf-16-le")),), 1
        )
        self.assertEqual(snapshot.text, "rich text")

    def test_unicode_snapshot_ignores_capacity_bytes_after_terminator(self):
        data = "rich text\x00".encode("utf-16-le") + b"\xff\xfe\x01\x02"
        snapshot = ClipboardSnapshot((ClipboardFormat(CF_UNICODETEXT, data),), 1)
        self.assertEqual(snapshot.text, "rich text")

    def test_unicode_snapshot_ignores_false_unaligned_terminator(self):
        data = b"A\x00\x00\x00" + b"capacity\x00\x00"
        snapshot = ClipboardSnapshot((ClipboardFormat(CF_UNICODETEXT, data),), 1)
        self.assertEqual(snapshot.text, "A")

    def test_unicode_snapshot_decodes_surrogate_pair(self):
        data = "A \U0001f600\x00".encode("utf-16-le")
        snapshot = ClipboardSnapshot((ClipboardFormat(CF_UNICODETEXT, data),), 1)
        self.assertEqual(snapshot.text, "A \U0001f600")

    def test_unicode_snapshot_rejects_odd_length_buffer(self):
        data = "valid\x00".encode("utf-16-le") + b"\x01"
        snapshot = ClipboardSnapshot((ClipboardFormat(CF_UNICODETEXT, data),), 1)
        self.assertIsNone(snapshot.text)

    def test_unicode_snapshot_rejects_missing_terminator(self):
        data = "missing terminator".encode("utf-16-le")
        snapshot = ClipboardSnapshot((ClipboardFormat(CF_UNICODETEXT, data),), 1)
        self.assertIsNone(snapshot.text)

    def test_unicode_snapshot_large_buffer_uses_native_code_unit_search(self):
        code_units = (MAX_FORMAT_BYTES // 2) - 1
        data = (b"A\x00" * code_units) + b"\x00\x00"
        snapshot = ClipboardSnapshot((ClipboardFormat(CF_UNICODETEXT, data),), 1)
        self.assertEqual(len(snapshot.text), code_units)

    def test_unsupported_only_clipboard_is_not_a_restorable_empty_snapshot(self):
        adapter = _EnumeratingAdapter([9001], {})
        snapshot = adapter.snapshot()
        self.assertEqual(snapshot.formats, ())
        self.assertFalse(snapshot.restorable)

    def test_supported_format_survives_auxiliary_clipboard_format(self):
        adapter = _EnumeratingAdapter([CF_DIB, 9001], {CF_DIB: b"dib-bytes"})
        snapshot = adapter.snapshot()
        self.assertEqual(snapshot.formats, (ClipboardFormat(CF_DIB, b"dib-bytes"),))
        self.assertTrue(snapshot.restorable)

    def test_oversized_supported_format_is_not_restorable(self):
        adapter = _EnumeratingAdapter([CF_DIB], {CF_DIB: None})
        snapshot = adapter.snapshot()
        self.assertEqual(snapshot.formats, ())
        self.assertFalse(snapshot.restorable)

    def test_restore_preallocates_before_emptying_clipboard(self):
        adapter = _RestoreAdapter(allocation_failure_at=2)
        snapshot = ClipboardSnapshot(
            (
                ClipboardFormat(CF_UNICODETEXT, b"one"),
                ClipboardFormat(CF_DIB, b"two"),
            ),
            1,
        )

        with self.assertRaises(OSError):
            adapter.restore(snapshot)

        self.assertEqual(adapter.user32.empty_calls, 0)

    def test_set_data_failure_repairs_generated_text_before_close(self):
        adapter = _RestoreAdapter(set_failure_at=1)
        snapshot = ClipboardSnapshot((ClipboardFormat(CF_UNICODETEXT, b"old"),), 1)

        with self.assertRaises(OSError):
            adapter._restore_open_clipboard(
                snapshot, adapter.user32, fallback_text="generated"
            )

        self.assertEqual(len(adapter.user32.set_calls), 2)
        self.assertEqual(adapter.user32.empty_calls, 2)
        self.assertEqual(adapter.allocation_empty_counts, [0, 0])


class _FakeFunction:
    def __init__(self, callback):
        self.callback = callback

    def __call__(self, *args):
        return self.callback(*args)


class _FakeUser32:
    def __init__(self, formats):
        self.formats = formats
        self.EnumClipboardFormats = _FakeFunction(self._enum)
        self.GetClipboardData = _FakeFunction(lambda format_id: format_id)
        self.CloseClipboard = _FakeFunction(lambda: None)

    def _enum(self, previous):
        if previous == 0:
            return self.formats[0] if self.formats else 0
        index = self.formats.index(previous) + 1
        return self.formats[index] if index < len(self.formats) else 0


class _RestoreUser32:
    def __init__(self, set_failure_at=None):
        self.set_failure_at = set_failure_at
        self.empty_calls = 0
        self.set_calls = []
        self.failure_triggered = False
        self.EmptyClipboard = _FakeFunction(self._empty)
        self.SetClipboardData = _FakeFunction(self._set)
        self.CloseClipboard = _FakeFunction(lambda: None)

    def _empty(self):
        self.empty_calls += 1
        return True

    def _set(self, format_id, handle):
        self.set_calls.append((format_id, handle))
        if (
            self.set_failure_at is not None
            and not self.failure_triggered
            and len(self.set_calls) == self.set_failure_at
        ):
            self.failure_triggered = True
            return False
        return True


class _RestoreAdapter(WindowsClipboardAdapter):
    def __init__(self, allocation_failure_at=None, set_failure_at=None):
        super().__init__(is_windows=True)
        self.user32 = _RestoreUser32(set_failure_at)
        self.allocation_failure_at = allocation_failure_at
        self.allocations = 0
        self.allocation_empty_counts = []

    def _user32(self):
        return self.user32

    def _open(self, timeout=0.25):
        return None

    def _allocate_global_memory(self, data):
        self.allocations += 1
        self.allocation_empty_counts.append(self.user32.empty_calls)
        if self.allocations == self.allocation_failure_at:
            raise OSError("allocation failed")
        return self.allocations

    def _kernel32(self):
        return _RestoreKernel32()


class _RestoreKernel32:
    def __init__(self):
        self.GlobalFree = _FakeFunction(lambda _handle: None)


class _EnumeratingAdapter(WindowsClipboardAdapter):
    def __init__(self, formats, data):
        super().__init__(is_windows=True)
        self.user32 = _FakeUser32(formats)
        self.data = data

    def _user32(self):
        return self.user32

    def _supported_formats(self):
        return {CF_DIB}

    def _open(self, timeout=0.25):
        return None

    def _read_global_memory(self, handle):
        return self.data.get(handle)

    def sequence(self):
        return 1
