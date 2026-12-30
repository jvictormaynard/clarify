#!/usr/bin/env bash
set -euo pipefail

# PortAudio #1175 defers IsRunning queries off the CoreAudio I/O thread.
# The sounddevice 0.5.6 wheel still ships the deadlocking listener.
revision=1ca0eeedb678c3cca80f3306c474d69a7a4b5278
sha256=2602de95236428dcf1329e66f1adb1b603b12d16f8d368e11f909a84ba1ccd83
output=${1:?expected destination for libportaudio.dylib}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
curl -fsSL --retry 3 "https://codeload.github.com/PortAudio/portaudio/tar.gz/$revision" -o "$work/source.tar.gz"
echo "$sha256  $work/source.tar.gz" | shasum -a 256 -c -
tar -xzf "$work/source.tar.gz" -C "$work"
(
    cd "$work/portaudio-$revision"
    xcrun clang -dynamiclib -mmacosx-version-min=13.0 -O2 -Wno-deprecated-declarations \
        -DPA_USE_COREAUDIO=1 -DPA_GIT_REVISION="$revision" \
        -Iinclude -Isrc/common -Isrc/os/unix -Isrc/hostapi/coreaudio \
        src/common/*.c src/os/unix/*.c src/hostapi/coreaudio/*.c \
        -framework CoreAudio -framework AudioToolbox -framework AudioUnit \
        -framework CoreFoundation -framework CoreServices \
        -install_name @rpath/libportaudio.dylib -o "$work/libportaudio.dylib"
)
codesign --force --sign - "$work/libportaudio.dylib"
install -m 755 "$work/libportaudio.dylib" "$output"
