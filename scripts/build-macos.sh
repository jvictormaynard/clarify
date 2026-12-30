#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
if [[ $(uname -s) != Darwin ]]; then
    echo 'Build Clarify for macOS on a Mac.' >&2
    exit 1
fi

repo=$PWD
python="$repo/.venv/bin/python"
ort_notices=$("$python" -c 'from pathlib import Path; from importlib.util import find_spec; print(Path(find_spec("onnxruntime").origin).parent)')
arch=x64
if [[ $(uname -m) == arm64 ]]; then arch=arm64; fi

npm --prefix desktop ci --no-audit --no-fund
npm --prefix desktop run build:electron

shell_app="$repo/desktop/electron-dist/Clarify Desktop-darwin-$arch/Clarify Desktop.app"
output="$repo/dist/macos"
work="$repo/build/macos"
mkdir -p "$work"
app="$output/Clarify.app"
meeting_audio="$work/libclarify_meeting_audio.dylib"
xcrun clang -dynamiclib -mmacosx-version-min=13.0 -fobjc-arc -fvisibility=hidden -O2 \
    -install_name @rpath/libclarify_meeting_audio.dylib \
    -framework Foundation -framework CoreAudio \
    "$repo/clarify/desktop/native/meeting_audio.m" -o "$meeting_audio"

native_binaries=(--add-binary "$meeting_audio:.")
macos_sdk=$(xcrun --sdk macosx --show-sdk-version)
if [[ $arch == arm64 && ${macos_sdk%%.*} -ge 26 ]]; then
    apple_clarity="$work/clarify-apple-clarity"
    xcrun --sdk macosx swiftc -target arm64-apple-macos14.0 -O -parse-as-library \
        -Xlinker -weak_framework -Xlinker FoundationModels \
        "$repo/clarify/desktop/native/apple_clarity.swift" -o "$apple_clarity"
    native_binaries+=(--add-binary "$apple_clarity:.")
fi

"$python" -m PyInstaller --noconfirm --clean --onedir --windowed \
    --name Clarify --osx-bundle-identifier com.clarify.desktop \
    --icon "$repo/assets/branding/clarify.ico" \
    --distpath "$output" --workpath "$work" --specpath "$work" \
    --additional-hooks-dir "$repo/scripts/pyinstaller-hooks" \
    --paths "$repo" --paths "$repo/clarify/desktop" \
    --exclude-module _distutils_hack --exclude-module chardet --exclude-module defusedxml \
    --exclude-module lark --exclude-module lxml --exclude-module packaging \
    --exclude-module setuptools --exclude-module tomli --exclude-module typing_extensions \
    --exclude-module wheel \
    "${native_binaries[@]}" \
    --add-data "$repo/clarify/desktop/qml:qml" \
    --add-data "$repo/assets:assets" \
    --add-data "$repo/shared:shared" \
    --add-data "$repo/distribution:distribution" \
    --add-data "$repo/local_asr_manifest.json:." \
    --add-data "$repo/local_asr_manifests:local_asr_manifests" \
    --add-data "$repo/licenses:licenses" \
    --add-data "$ort_notices/LICENSE:licenses/onnxruntime" \
    --add-data "$ort_notices/ThirdPartyNotices.txt:licenses/onnxruntime" \
    --copy-metadata numpy \
    "$repo/clarify/desktop/qml_app.py"

contents="$app/Contents"
portaudio="$contents/Frameworks/_sounddevice_data/portaudio-binaries/libportaudio.dylib"
[[ -f "$portaudio" ]]
bash scripts/build-macos-portaudio.sh "$portaudio"
# The cross-platform sounddevice wheel also contains Windows-only audio DLLs.
for folder in Frameworks Resources; do
    find "$contents/$folder/_sounddevice_data/portaudio-binaries" -name '*.dll' -exec rm {} +
done
mkdir -p "$contents/Helpers"
ditto "$shell_app" "$contents/Helpers/Clarify Desktop.app"
plist="$contents/Info.plist"
version=$("$python" -c 'from version import __version__; print(__version__)')
/usr/libexec/PlistBuddy -c 'Add :LSUIElement bool true' \
    -c 'Add :LSMinimumSystemVersion string 13.0' \
    -c 'Add :NSMicrophoneUsageDescription string Clarify uses your microphone when you record.' \
    -c 'Add :NSAudioCaptureUsageDescription string Clarify uses system audio to transcribe meetings when you select it.' \
    -c "Set :CFBundleShortVersionString $version" "$plist"
codesign --force --sign - "$app"
codesign --verify --deep --strict "$app"
printf '%s\n' "$app"
