"""Load macOS permission bindings without enumerating Objective-C classes."""

import unittest
from unittest.mock import Mock, patch

from clarify.desktop.macos_clipboard import _accessibility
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
