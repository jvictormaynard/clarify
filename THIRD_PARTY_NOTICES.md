# Third-party notices

Clarify includes or depends on third-party software. Each component remains
under its own license; the project MIT license does not replace those terms.

`scripts/portable_crypto_inventory.py` verifies the pinned cryptography wheel,
its bundled OpenSSL version, and preserved license hashes. Packaging embeds
`Clarify-crypto-NOTICES.txt`; the release ZIP includes the same full notices.
The release SBOM records cryptography and its statically linked OpenSSL.

## Bundled in the Windows executable

| Component | Purpose | License information |
| --- | --- | --- |
| SoX 14.4.2 and its bundled codecs | Audio conversion | GPL-2.0-or-later; vendored text at `extra/sox-14.4.2/LICENSE.GPL.txt` |
| Python | Runtime | Python Software Foundation License |
| PySide6 / Qt | Desktop engine and native file import | PySide6 metadata: LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only; Qt module and distribution terms must be reviewed for the release |
| React / React DOM | Settings interface | MIT; Meta Platforms, Inc. and affiliates |
| Base UI | Settings controls | MIT; Material-UI SAS |
| t3code | Adapted Settings controls | MIT; T3 Tools Inc.; preserved in `desktop/licenses/t3code-MIT.txt` |
| Inter Variable | Desktop interface typography | OFL-1.1; preserved in `desktop/licenses/Inter-OFL-1.1.txt` |
| Google Sans | Google sign-in button typography | OFL-1.1; preserved in `desktop/licenses/Google-Sans-OFL-1.1.txt` |
| Lucide | Settings icons | ISC, with Feather portions under MIT; see the package LICENSE |
| Electron | Desktop presentation host | MIT; Chromium, Node.js and bundled third-party notices are included in its runtime inventory |
| Pillow | Image rendering | HPND |
| python-qrcode 8.2 | Local pairing QR generation | BSD-3-Clause, with inherited MIT attribution; preserved in `licenses/qrcode-BSD.txt` |
| Requests | HTTP client | Apache-2.0 |
| cryptography 50.0.2 | Portable-update authentication and paired-computer TLS identity | Apache-2.0 OR BSD-3-Clause; preserved in `licenses/cryptography-APACHE.txt` and `licenses/cryptography-BSD.txt` |
| OpenSSL 4.0.3 | Static dependency of the Windows cryptography wheel | Apache-2.0; preserved in `licenses/OpenSSL-APACHE.txt` |
| sounddevice | Audio capture | MIT |
| PyInstaller bootloader | Portable packaging | GPL-2.0-or-later with a special exception for bundled applications |

PyInstaller is a build dependency. Its bootloader becomes part of the portable
executable under PyInstaller's documented exception.

Internet computer access downloads Cloudflare's `cloudflared` 2026.10.4 connector
on demand. Clarify verifies the pinned download hash before execution. This
separate process is licensed under [Apache-2.0](https://github.com/cloudflare/cloudflared/blob/2026.10.4/LICENSE).
It is not part of the bundled Windows executable.

Google, Microsoft, GitHub and ChatGPT marks identify their sign-in or connection
actions. Their trademark and brand-use terms remain separate from Clarify's MIT
license. Sources, revisions and preserved code notices are recorded in
`desktop/licenses/provider-brand-icons-NOTICE.txt` and included in the Settings
dependency inventory.

The SoX runtime is invoked as a separate process and is not linked into the
Clarify source. Every tagged release provides `sox-14.4.2-source.tar.gz`
next to the Windows binary. The release workflow downloads the archive from the
[official SoX 14.4.2 files](https://sourceforge.net/projects/sox/files/sox/14.4.2/)
and requires this SHA-256 before publication:

```text
b45f598643ffbd8e363ff24d61166ccec4836fea6d3888881b8df53e3bb55f6c
```

The upstream Windows README names the codec and runtime projects used in that
distribution and is preserved at `extra/sox-14.4.2/README.win32.txt` and inside
the portable package.

## Bundled in the macOS app

The Apple Silicon app uses the Python, Qt, Electron, and Settings components
listed above. It also includes PyObjC (MIT) for native Accessibility, pasteboard
access and screen capture, and PortAudio (MIT) for Core Audio input. The PortAudio copyright and
license text are available with the app and in the repository.
[PortAudio license](licenses/portaudio-MIT.txt)

The macOS ZIP contains the runtime SBOM and separate Qt, Python, crypto, and
Settings license notices. Both platforms use the same pinned Qt source archive.

## Optional local-ASR assets (not bundled)

The Local Whisper provider can download the following assets after explicit
user action in Settings. The runtime and weights are not bundled in the portable
executable. Their manifests and notices are bundled.

| Component | Purpose | Version/model | License |
| --- | --- | --- | --- |
| [whisper.cpp](https://github.com/ggml-org/whisper.cpp/tree/v1.9.1) | Local transcription sidecar, CPU or compatible NVIDIA GPU | v1.9.1 Windows x64 | MIT, copyright the ggml authors |
| [Whisper ggml small model](https://huggingface.co/ggerganov/whisper.cpp/blob/80da2d8bfee42b0e836fc3a9890373e5defc00a6/ggml-small.bin) | Multilingual local ASR weights converted for whisper.cpp | `ggml-small` | MIT per the upstream model card; derived from [OpenAI Whisper](https://github.com/openai/whisper) |

Exact URLs, sizes, SHA-256 digests, and extracted runtime file hashes are in
`local_asr_manifest.json` and `local_asr_manifests/`, including the Base, Small,
and Medium profiles. Their copyright and license notices must remain in
distributed Clarify documentation. The complete notices are preserved in
`licenses/whisper.cpp-MIT.txt` and `licenses/openai-whisper-MIT.txt`; the
maintainer harness copies them beside an isolated installation. The upstream
warning not to run the example HTTP server with administrative privileges
applies; Clarify binds it only to loopback.

Meetings can download the [Sortformer 2.1 Q8_0 GGUF weights](https://huggingface.co/handy-computer/diar_streaming_sortformer_4spk-v2.1-gguf/tree/60ebab3ef7cae9869be0abcde13360347e96ba03).
Handy Computer converted and quantized NVIDIA's published model for
transcribe.cpp. The publisher's NVIDIA Open Model License accompanies the
download reference in `local_asr_manifests/sortformer21-LICENSE.txt`.

Mac overlap recovery can download the [ipsilondev MossFormer2 INT8 ONNX conversion](https://huggingface.co/ipsilondev/MossFormer2-SS-16K-ONNX/tree/abd8b1268dfded6b0e972ddae4c2dd6a3faf4f8a)
of [Alibaba Speech Lab's MossFormer2_SS_16K weights](https://huggingface.co/alibabasglab/MossFormer2_SS_16K/tree/407cb030cd66340918ebb6c8cc63b18f8592cdbe).
The original and the conversion use Apache-2.0. The bundle includes
`local_asr_manifests/mossformer2-LICENSE.txt`, the MIT license and third-party
notices from the ONNX Runtime CPU wheel, and the NumPy BSD license.

Optional speaker matching uses the [WeSpeaker VoxCeleb ResNet34 ONNX weights](https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34/tree/ff1ac5bca8ef11e90662b879aa923979e0bd277b)
from the WeSpeaker project. The model card lists Apache-2.0. The project's
[pretrained model terms](https://github.com/wenet-e2e/wespeaker/blob/master/docs/pretrained.md#model-license)
specify [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/)
for the VoxCeleb weights. Clarify downloads the publisher's ONNX file unchanged.

## Flag assets

The extracted flag-icons SVGs are covered by the upstream MIT notice retained
at `licenses/flag-icons-MIT.txt` (Panayiotis Lipiridis). No flag-icons runtime
dependency is required.

## Settings dependency inventory

The table above is a component overview. `scripts/settings_inventory.py` also
collects the license texts of installed npm production dependencies and the
packaged Electron runtime. Each Settings build produces
`Clarify-settings-NOTICES.txt` and `Clarify-settings.sbom.json`. Both files are
embedded beside the Settings child in the portable executable; the notices are
also included in the release ZIP. The release SBOM merges Settings with the
existing Python and SoX inventory.

Adapted frontend source is recorded in
[`desktop/licenses/source-components.json`](desktop/licenses/source-components.json)
with its source revision and preserved license. The Settings notices and SBOM
include these components with the npm dependencies and Electron runtime.

The Settings SBOM records the payload manifest, npm lock hash, Electron version
and bundled runtime license texts. Copied-source notices retain source URLs and
SHA-256 checks in `desktop/licenses/source-components.json`. Missing license
texts or changed source notices fail the build. See
[source notice provenance](desktop/licenses/README.md).

Qt 6.11.2 and PySide/Shiboken source archives are supplied separately as
`Clarify-qt-sources.zip`, with pinned upstream hashes. `Clarify-qt-NOTICES.txt`
contains their license and third-party attribution texts and is included in the
executable and release ZIP. See [source and replacement instructions](docs/qt-distribution.md).
This inventory is engineering evidence, not legal certification; see
[Release readiness](docs/release-readiness.md).
The [publication review](docs/release-review-2026-09-13.md) records why the
default Qt plugin collection is restricted before distribution approval.

## Provider marks

The OpenAI, Gemini, and Groq marks under `assets/providers/` identify compatible
API providers. The names and marks remain the property of their respective
owners. Their presence does not imply endorsement or affiliation.

Maintainers should update this file whenever a distributed dependency or
third-party asset changes.

## Optional NVIDIA CUDA runtime

Local GPU setup downloads the pinned CUDA runtime and cuBLAS package. Their
license is retained in `licenses/NVIDIA-CUDA-runtime.txt`; NVIDIA terms apply.
The runtime packages and model weights are downloaded only during explicit local
model installation and are not bundled in the portable executable.
