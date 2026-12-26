# Connect an iPhone to a computer

The paired computer is the mobile processing destination. It uses its own local
models or personal provider configuration. A Clarify account supplies optional
libraries and authorizes internet signaling; it supplies no inference quota.
Signing in alone does not make mobile processing ready.

The desktop owner is an opt-in host service. The containing iOS app owns scanning,
pairing, credentials and transport. The keyboard receives only the existing
nonsecret recording state and completed text. It receives no device credential,
provider key or account session.

## Pairing contract, version 1

The desktop displays a QR code with this URL:

```text
clarify://computer?data=<base64url UTF-8 JSON, without padding>
```

The JSON fields are:

```json
{
  "schema_version": 1,
  "computer_id": "<UUID>",
  "computer_name": "<display name>",
  "routes": [
    {
      "url": "https://<computer LAN address>:47653",
      "certificate_sha256": "<SHA-256 of the DER TLS certificate>"
    }
  ],
  "pairing_token": "<32 random bytes, base64url without padding>",
  "expires_at": "<UTC ISO-8601 timestamp>"
}
```

`computer_name` is a label, not an identity: `computer_id` identifies the computer.
The desktop sends the operating system's device name: the macOS Computer Name
(`scutil --get ComputerName`), or the host name on Windows and Linux without a
`.local` suffix. The user can replace it in Settings → Devices → Name on iPhone.
An empty field returns to the device name, and "Clarify Computer" is the last
fallback. Names have no control characters, at most 100 characters and at most
128 UTF-8 bytes, which is the iPhone limit. The custom name is stored in
`computer-name.json` next to `computer.sqlite3`. A rename applies to new QR codes
and status replies. A paired iPhone saves the name from each validated status
reply, so it shows the new name without pairing again. Off the LAN, the name
travels only inside the phone-to-desktop TLS session or the sealed WebRTC channel.

The bootstrap token expires after five minutes and can be used once. Creating a
new QR invalidates the previous token. The app discards this token after pairing.
Only the explicitly supplied routes can receive a pairing or device credential.
Redirects are refused. A LAN route requires the exact scanned certificate hash.
A route with a null hash requires normal system TLS trust.

An optional shared byte relay adds a remote route. Its public build configuration
is `shared/computer_connect.json`: `relay_host` is a lowercase public DNS name or
null, and `relay_port` is the public TCP port. Desktop and iOS builds use this
same file. A null host preserves direct LAN access and does not contact a relay.
The candidate has no public relay domain or deployment configured.

The remote route is `https://<namespace>.<relay-host>[:port]`. The namespace is
lowercase, unpadded Base32 of the 32-byte SHA-256 digest of the desktop leaf DER
certificate. The route carries that same exact certificate pin. It identifies
the computer independently of its current LAN addresses. The relay owns neither
the desktop TLS private key nor a processing credential. The phone's inner TLS
session ends at the desktop. The relay forwards encrypted bytes over the
desktop's outgoing, CA-validated TLS connection.

Pairing probes the QR routes serially before selecting one. A later status check
uses the paths together, as described in
[Connection speed](#connection-speed). A private LAN probe has a 1.5-second deadline; a public DNS probe has a five-second deadline.
Pairing probes status without a token, then submits one pairing POST. An uncertain
pairing or processing reply cannot trigger another POST through a different route.
Cancellation and destination changes invalidate stale discovery results.

iOS applies a scoped ATS exception only to the configured relay domain and its
subdomains. Native requests still require HTTPS, TLS 1.2 or later and the exact
desktop certificate. The parser rejects the relay apex, nested namespaces,
incorrect pins and CA-only routes in that scope. See
[native trust and acceptance](../mobile/README.md#legacy-optional-relay-build-configuration-and-trust)
and [relay operation and limits](../connect/README.md).

Pairing returns a separate revocable credential for each device. The app keeps it
in its private Keychain. The computer persists token hashes and bounded operation
state in its own SQLite store. Its private TLS identity uses the desktop secret
store. A Settings snapshot must not expose permanent device credentials.

## Internet access through WebRTC

Internet access is the standard connection. There is no Wi-Fi mode and internet
mode for the user to choose. The iPhone uses the first path that answers. New hosts use direct WebRTC data channels with TURN fallback.
They do not create Cloudflare tunnels. Mobile access itself stays opt-in on the
desktop. The computer must remain awake and run Clarify.

For a Clarify account, both apps use the production signaling URL by default:
`ClarifyWebRTCSignalURL` in `mobile/app.json` and `DEFAULT_SIGNAL_URL` in
`clarify/desktop/computer_webrtc.py`. A contract test keeps them equal.
For a private account server, desktop pairing uses the local network by default.
To enable internet access, serve `/signal` on the same HTTPS origin as the
account server and set `CLARIFY_WEBRTC_SIGNAL_URL` to that exact URL. Use the
same URL for `ClarifyWebRTCSignalURL` in the iPhone app.
An empty value disables internet access for all accounts. Relay (TURN)
traffic is an operating cost of every signed-in user.

A verified account authorizes signaling and short-lived TURN access. The phone
and the computer must use the same Clarify account. Without an account, the
phone works on the computer's LAN only; both apps show this as one limited state
with a sign-in action. A desktop sign-in or sign-out pauses mobile access and
starts it again with the new session; it keeps the start-at-login preference.

Pairing pins the computer's P-256 public key from the QR code. The signed answer
binds the ticket and SDP to that saved key; a discovered key cannot replace it.
Each processing request still needs the paired device token.

Pairing works from any network. If no QR route answers, the signed-in iPhone opens
a peer with the QR key and sends the one-use pairing POST over that peer. The
peer that paired stays open for the first status check. A phone that paired on
the LAN before the computer signed in receives the key as `webrtc` in a status
reply. It accepts that key only on a pinned LAN route, saves it once and never
replaces a saved key. Remote registration (`/v1/computer/remote`) stays blocked
on the peer.

Electron main owns the hidden data-channel peer and its private Python pipe.
Settings and pill renderers cannot access that pipe. The iOS containing app owns
a hidden WKWebView with bundled transport code; the existing audio session owns
the microphone. That view is never in a window, so the app turns off WebKit's
default suspension of idle detached pages. A suspended page stops answering ICE
checks, and the computer then drops the peer. iOS 16 has no public control for
this, so it depends on the recovery below. Account sessions stay in native code, and the keyboard receives
no connection secret. Disconnect, account transition and host shutdown cancel
peer-owned work. An uncertain processing response is never replayed on another
route. TURN sees encrypted packets and network metadata; relay bandwidth is an
operator cost. Deployment and physical-iPhone/cellular acceptance remain separate
from the Linux transport harness. See [operator setup and transport bounds](../connect/webrtc/README.md).

The phone confirms the connection before each dictation or text request and opens
a new peer if the old one is gone. Nothing has been sent at that point, so this is
not a replay. The check also starts with the recording, which hides most of the
delay. While the keyboard session is active and the computer is offline, the app
tries again after 5 seconds, with longer pauses up to 120 seconds. The open app
checks when it starts, when it becomes active and when the user opens the computer
page. It looks for an offline computer again after 5 seconds, with longer pauses up
to 60 seconds. A check that the user starts takes the result of an automatic check
that already runs. A status check
over a peer has a five-second deadline. Background checks keep the last readiness
until they have a result, so they do not block a new recording.

### Connection speed

A path that does not answer must not delay the next one. A status check starts
the paths in this order and accepts the first validated reply:

1. The open peer, if there is one. After 0.5 seconds without a reply, or at once
   after an error, the check starts the next path.
2. All saved LAN routes together. The internet path starts 0.3 seconds later.
3. A new WebRTC peer, and then any older DNS route.

On a cellular-only network the new peer starts before the LAN routes. The check
closes or cancels the paths that did not answer first. Only this status read can
use more than one path; a pairing, processing or registration request cannot.

Each side stops ICE gathering 250 ms after its first relay candidate. Slow TURN
routes can otherwise keep WebKit gathering until the 10-second limit. The phone
opens its ticket while the hidden page loads. The computer and the phone send
`wait` to the signaling service, which then holds the request until an offer or
answer arrives. An app or service without `wait` support uses repeated polls.

The desktop host accepts local TLS connections and WebRTC. Builds with a
configured TLS relay can also advertise that relay. The desktop does not
install or start a Cloudflare Tunnel connector.

## Processing API

WebRTC live recognition shares the host's durable operation admission,
cancellation and final publication rules. Frames carry mono PCM16 at 16 kHz;
partials are display-only. A final request checks the captured byte count and
digest before passing raw recognized text through the frozen dictation workflow.
See [the live wire contract](../connect/webrtc/README.md#live-recognizer-injection).
The containing app keeps incremental capture behind `ClarifyExperimentalLiveCapture`
and foreground admission pending native background acceptance. The default keyboard
and background route remains WAV, selected before capture. Normal WAV and text
processing retain the endpoints below.

| Request | Body or result |
| --- | --- |
| `POST /v1/computer/pair` | `{pairing_token, device_name}`; returns `{schema_version, computer_id, computer_name, device_id, session_token}` |
| `GET /v1/computer/status` | Returns `{schema_version, computer_id, computer_name, ready, action_readiness}` and an optional saved-action catalog |
| `POST /v1/computer/dictations` | `{operation_id, language, audio_wav}` |
| `POST /v1/computer/text` | Legacy `{operation_id, action, text, language}`; action is `rewrite` or `translate`. Saved actions also require `action_id` and `action_revision`, with `action="text_action"` |
| `DELETE /v1/computer/operations/<UUID>` | Cancels the caller's operation |
| `DELETE /v1/computer/session` | Revokes the caller's credential |
| `GET /v1/computer/library` | Returns `{schema_version, context}` and `{revision, count}` for `dictionary` and `snippets` |
| `GET /v1/computer/library/<section>` | Returns `{schema_version, context, section, revision, entries}` for `dictionary` or `snippets` |
| `PUT /v1/computer/library/<section>` | `{context, base_revision, entries}`; replaces that section and returns it like `GET` |

All routes except pairing require `Authorization: Bearer <session_token>`.
Dictation and text return
`{operation_id, transcript, text, rewritten, successful}`. Errors return a bounded
`{error}` code with a suitable HTTP status, without provider exception bodies.

`ready` retains its version 1 meaning: dictation configuration readiness.
The optional `action_readiness` object has three Boolean fields: `dictate`,
`rewrite` and `translate`. Each checks its own enabled workflow, model,
provider capability and personal credentials. A ChatGPT text route checks the
bound profile's local session permission and selected account identity.
These checks do not contact providers, discover models, refresh OAuth tokens,
or check Local Whisper installation. Actual provider processing retains its
credential and account checks. Text readiness does not depend on dictation.
The mobile connection displays the computer as available when at least one
action is ready. Explicit keyboard-session activation can support a text-only
workflow. Starting a recording still requires dictation readiness.

The host checks the requested action again at admission and against the frozen
configuration used for processing. Unknown actions are rejected. A mobile client
refreshes status before starting app text processing and checks the action at
the processing boundary. It rejects stale destinations and cancelled calls.
When an older host omits `action_readiness`, the mobile client uses `ready` for
dictation and keeps text actions unavailable. Partial or invalid capability
objects fail status validation; no hosted route is selected.

The optional `text_actions` catalog contains at most 64 descriptors. Each has
exactly `id`, `revision`, `name`, `kind`, `enabled` and `ready`. IDs use 1 to 64
ASCII letters, digits, underscores or hyphens. Revisions are positive signed
64-bit integers. Names contain at most 80 Unicode code points and no control
characters. Kinds are `rewrite`, `translation` or `custom`. The catalog contains
no prompts, processing profiles, endpoints or credentials. An omitted catalog
identifies an older host; a present empty catalog means no saved actions.

A saved-action request names an exact definition revision. The host freezes the
action, processing profile, configuration and dictionary before execution. A new
request for a changed or deleted definition returns `409/action_changed` before
provider work. Disabled or unconfigured actions return `503/not_ready`. A
successful response also echoes `action_id` and `action_revision`. An already
accepted operation returns its original result after a definition edit or
deletion; replay lookup precedes current-definition validation. An uncertain
processing POST must not be repeated automatically.

Legacy rewrite and translation resolve their saved desktop definitions while
retaining the existing 32 KiB UTF-8 input limit and accepted language tags. Saved
actions use that same input limit, with `auto`, `pt`, `en`, `es`, `de` or `ru` as
the source language. Translation requires an explicit target from that set,
except `auto`. The larger paired-computer input policy is restricted to personal
processing. It cannot expand the hosted or standard text-action input limits.

Updated hosts advertise `output_preferences_supported: true`. Dictation accepts
optional `output_language` and `writing_style`; text requests accept optional
`writing_style`. Output language is separate from source-recognition `language`.
The phone normally keeps recognition automatic. Supported output languages are
`auto`, `pt`, `en`, `es`, `de` and `ru`. New tones are `formal`, `casual` and
`very_casual`; legacy style values remain valid. Each explicit preference is part
of the operation hash. Requests without these fields retain the old contract.

Responses report requested/applied/status fields for each explicit preference.
Only successful editing reports `applied`. Disabled or failed refinement keeps
the original text and reports the unapplied choice; exact standalone snippets
report `standalone` and retain their saved contents. A preference does not enable
disabled cloud refinement or change the computer's saved configuration.

Audio is base64-encoded PCM16 mono WAV at 16 kHz, with a maximum duration of
300 seconds. The complete JSON request has a 16 MiB limit. The mobile converts
its recorded AAC clip before upload and removes its temporary WAV on every
terminal path. The computer owns its temporary input until processing ends.
Text input and each result text field have a 32 KiB UTF-8 limit, matching the
native history contract. Oversized results fail without truncation. The native
client accepts at most 512 KiB for a complete JSON response. This permits JSON
escaping of both valid result fields within their individual limits.

Remote operation IDs use [UUIDv7](https://www.rfc-editor.org/rfc/rfc9562.html#name-uuid-version-7)
and are scoped to the paired device. The native app creates one remote ID for
each explicit action and maps it to the existing local recording or text ID.
Cancellation and reply validation use that same remote ID. An identical retry
reuses a bounded stored result. Different content with the same ID is rejected.
An uncertain or expired operation must not automatically start expensive work
again. Cancellation and device revocation prevent a late result from being
published.

New IDs must have a timestamp within the previous two hours or the next five
minutes. SQLite schema 2 stores the greatest observed time before expired
metadata is removed. A restart or clock rollback cannot make a removed ID valid
again. Active claims remain protected. Existing schema 1 identity, devices and
legacy operation claims migrate without an identity reset; unknown UUIDv4
operation IDs cannot start new work.

The host retains at most 4,096 operation records. Expired inactive UUIDv7 claims
are removed automatically. `429 operation_limit` reports temporary capacity.
`409 operation_history_full` means retained legacy claims fill the store; the
user must revoke old device access on the computer to release those claims.
If the current device is revoked, it needs a new pairing. `409 operation_expired`
and `409 result_unavailable` require a new explicit action, rather than an
automatic upload with a new ID.
`400 operation_in_future` requires checking the date and time on both devices
before starting a new action.

The computer selects providers, models, prompts and its dictionary. The mobile
cannot supply provider credentials, arbitrary endpoints, file paths or tools.
Computer-scoped history must not enter account synchronization. Switching
destinations invalidates old operations and recording ownership. An unavailable
computer cannot silently select hosted processing. The computer identity owns
its iPhone history independently of network addresses. Pairing the same computer
after an address change preserves access to its existing records and deletion.

## Library API

The computer's dictionary and snippets are the only copy. They are the lists
that the computer applies to iPhone dictation. The library routes read and
replace persisted rows; they never return or save unsaved desktop Settings
drafts. A `revision` is a hash of one section's rows. `context` is an opaque
token for the computer's library owner: guest or the signed-in account.

A `PUT` replaces one section only if `context` and `base_revision` still match.
The desktop applies its Settings limits: at most 512 entries, unique terms or
triggers, single-line text of up to 256 characters, snippet text of up to 4,096
characters, and the 256 KiB account snippet limit. A section response must fit
in 448 KiB, below the 512 KiB mobile response limit. A section that cannot be
returned is not accepted for writing.

| Error | Meaning and recovery |
| --- | --- |
| `409 library_changed` | The section changed after the read. Read it again; the app keeps the open edit. |
| `409 library_context_changed` | The computer changed accounts after the read. Read it again. |
| `409 library_draft_conflict` | The new rows cannot merge with unsaved desktop edits. Save or discard them on the computer. |
| `400 invalid_library` | The rows exceed a limit or repeat a term or trigger. |
| `413 library_too_large` | The section is too large for the mobile response limit. Edit it on the computer. |
| `503 library_busy` | An account change or the desktop thread is busy. Try again. |
| `503 library_unavailable` | The library owner is closed or the file cannot be read. |

An older host returns `404 not_found`; the app asks the user to update the
computer. A write rebases unsaved desktop edits on the new rows. When the desktop
is signed in, the existing account library sync then sends the change to the
server. The phone never writes to the account library directly.

## Delivery evidence

This protocol describes the implementation boundary. It does not establish
Windows package acceptance, iPhone network acceptance, relay
availability or TestFlight availability. Those gates require evidence from the
exact delivered candidate.
