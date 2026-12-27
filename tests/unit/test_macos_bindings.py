"""Load macOS permission and paste bindings without scanning Objective-C classes."""

import sys
import unittest
from unittest.mock import ANY, Mock, call, patch

from clarify.desktop.macos_clipboard import _accessibility, _quartz
from clarify.desktop.macos_microphone_permission import _av_capture


class MacOSBindingTests(unittest.TestCase):
    def setUp(self):
        def load_bundle(name, symbols, *, bundle_path, scan_classes=True):
            self.assertFalse(scan_classes, name)
            return name

        def load_symbols(bundle, symbols, declarations, **options):
            for name, *_ in declarations:
                symbols[name] = getattr(self.objc, name)

        self.objc = Mock(
            loadBundle=load_bundle,
            loadBundleFunctions=load_symbols,
            loadBundleVariables=load_symbols,
        )
        self.enterContext(patch.dict("sys.modules", objc=self.objc))

    def test_accessibility_binds_only_named_functions(self):
        ax = _accessibility.__wrapped__()
        self.assertIs(ax.AXValueGetValue, self.objc.AXValueGetValue)

    def test_capture_looks_up_the_device_class_by_name(self):
        device, media = _av_capture.__wrapped__()
        self.objc.lookUpClass.assert_called_once_with("AVCaptureDevice")
        self.assertIs(device, self.objc.lookUpClass.return_value)
        self.assertIs(media, self.objc.AVMediaTypeAudio)

    def test_paste_registers_both_event_types_without_importing_quartz(self):
        self.objc.CGEventGetTypeID.return_value = 101
        self.objc.CGEventSourceGetTypeID.return_value = 102
        with patch.dict("sys.modules", Quartz=None):
            events = _quartz.__wrapped__()

        self.assertIs(events.CGEventPostToPid, self.objc.CGEventPostToPid)
        self.objc.registerCFSignature.assert_has_calls(
            [
                call("CGEventRef", b"^{__CGEvent=}", 101),
                call("CGEventSourceRef", b"^{__CGEventSource=}", 102),
            ],
            any_order=True,
        )

    def test_missing_paste_symbol_falls_back_before_registering_event_types(self):
        quartz = Mock()
        self.objc.error = LookupError
        self.objc.loadBundleFunctions = Mock(
            side_effect=self.objc.error("CGEventPostToPid")
        )
        with patch.dict("sys.modules", Quartz=quartz):
            self.assertIs(_quartz.__wrapped__(), quartz)

        self.objc.loadBundleFunctions.assert_called_once_with(
            ANY, ANY, ANY, skip_undefined=False
        )
        self.objc.registerCFSignature.assert_not_called()


@unittest.skipUnless(sys.platform == "darwin", "Requires macOS CoreGraphics")
class CoreGraphicsBindingTests(unittest.TestCase):
    def test_paste_signatures_ownership_and_masks_match_quartz(self):
        events = _quartz.__wrapped__()
        import Quartz

        self.assertIsNot(events, Quartz)
        for name in (
            "CGEventGetTypeID",
            "CGEventSourceGetTypeID",
            "CGPreflightPostEventAccess",
            "CGEventSourceFlagsState",
            "CGEventCreateKeyboardEvent",
            "CGEventSetFlags",
            "CGEventPostToPid",
        ):
            with self.subTest(name=name):
                self.assertEqual(
                    getattr(events, name).__metadata__(),
                    getattr(Quartz, name).__metadata__(),
                )
        for name in (
            "kCGEventSourceStateCombinedSessionState",
            "kCGEventFlagMaskShift",
            "kCGEventFlagMaskControl",
            "kCGEventFlagMaskAlternate",
            "kCGEventFlagMaskCommand",
            "kCGEventFlagMaskSecondaryFn",
        ):
            self.assertEqual(getattr(events, name), getattr(Quartz, name), name)
