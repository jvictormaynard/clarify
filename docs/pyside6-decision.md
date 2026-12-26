# PySide6 UI adoption record (issue #24)

The desktop uses PySide6 for the engine and native integrations. React and
Electron render the desktop interface. The audio-file import panel uses QML.
The launchers and PyInstaller start `clarify/desktop/qml_app.py`, which
connects the workflow service to the providers, recorder, clipboard, hotkeys,
Settings and tray. The earlier widget implementation and its comparison
scripts remain in Git history.

## Evidence protocol

Use the packaged Windows executable from `scripts/build.ps1`. Record the
commit, build configuration, dependency versions and executable SHA-256.
Use one Windows 10 or 11 machine for at least three independent post-reboot
rounds. Record reboot order and launch failures. Compute medians only for
successful launches of the same build. Keep raw measurements, screenshots,
videos and machine details outside the repository.

| Evidence | Windows acceptance |
| --- | --- |
| Startup time, idle working set and private memory | Pending independent rounds |
| Process count, thread count and package size | Pending Windows measurements |
| Screenshots at 100%, 125% and 150% DPI | Pending visual inspection |
| Overlay, focus, hotkeys and tray | Pending interaction video |
| Accessible names, tab order and keyboard focus | Pending manual checks |

## Licensing and redistribution

Qt for Python documents PySide6 as available under LGPLv3/GPLv3 and the Qt commercial license: <https://doc.qt.io/qtforpython-6/>. The detailed component notices are maintained by Qt for Python at <https://doc.qt.io/qtforpython-6/licenses.html>. Qt's commercial-use guidance warns commercial users not to use the community `pip install pyside6` distribution as a substitute for a commercial Qt license: <https://doc.qt.io/qtforpython-6.10/commercial/index.html>.

Production release engineering must:

- choose and record the applicable Community LGPLv3/GPLv3 or commercial path before shipping;
- ship the required Qt DLLs/plugins and the corresponding license/third-party notices;
- preserve the ability for LGPL users to relink or replace the Qt components as required by the selected distribution terms;
- audit PyInstaller output and every Qt add-on for its own license and notice requirements; and
- keep the production MIT license and Qt notices clearly separate.

This is a release gate, not legal advice. The Windows package now includes the
PySide6 runtime selected by the locked dependency set.

Before any production adoption, record a component-level license inventory for
the exact PySide6/Qt wheels and plugins selected by the package manifest. The
release checklist must identify whether the distribution follows the community
LGPLv3/GPLv3 path or a commercial Qt agreement, include the applicable notices,
and document how users can replace/relink the LGPL-covered components. The
MIT-licensed Clarify code remains independent of those obligations.

## Migration result and remaining acceptance

Run these checks before accepting a release candidate.

- run the packaged executable on Windows 10/11 at 100%, 125%, and 150% DPI;
- verify focus-safe paste, global hotkeys, tray activation, audio recording,
  file import, translation, and settings persistence on the target device;
- record cold-start, memory, thread-count, and package-size evidence; and
- complete the PySide6/Qt license and notices inventory for the exact release.

These checks apply to the production runtime.
