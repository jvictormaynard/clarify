# Architecture

Clarify has a local-first Windows and macOS desktop client, an iOS client in `mobile/`,
and an optional account service in `server/`. All inference uses the user's
computer, provider credentials, or connected subscription. Clarify does not fund
transcription or text processing. Signing in does not change provider routes.
The iOS client requires an explicitly paired computer for processing; an account
alone does not enable dictation. Existing account libraries and history remain
available. Legacy funded endpoints fail with `410 inference_retired` before
reading processing input or contacting a provider.

`computer_host.py` owns the opt-in personal HTTPS listener, pairing, device
revocation and operation admission. `computer_processing.py` uses the desktop's
existing provider and dictionary contracts. The optional `computer_relay_client.py`
and `computer_relay_server.py` share a bounded TLS byte-forwarding protocol.
The operator image is in `connect/`; desktop and iOS use the public configuration
in `shared/computer_connect.json`. Processing stays on the paired computer.
See the [computer connection contract](computer-connection.md) for trust,
discovery, cancellation and ownership.

All product source remains in this public MIT repository. Production credentials,
user data, backups and administrator access stay private in the hosting platform.
There is no separate closed backend or local/cloud product fork.

Accounts share vocabulary, snippets, action definitions and account transcriptions. Pre-upgrade records, guest history and guest snippets remain local.
Account snippet caches use endpoint and account identity; signing in does not
upload guest snippets. Substitution runs once on the processing computer after recognition and before optional rewriting.
The rewrite model receives the substituted source and can adjust it with the
rest of the message. Rewrite failure returns the substituted source. The
original recognized transcript remains unchanged in history. Standalone triggers
insert the exact saved text without rewriting. Recognition hints contain only
enabled triggers; saved replacements are sent only when applied to rewrite source. Account libraries have a 256 KiB compact UTF-8 JSON limit, and
snippet-expanded dictation fields retain the existing 32 KiB UTF-8 history limit.
Rendered computer responses also have a 384 KiB bound. Excessive expansion returns
an explicit error without truncation. Account history
uses an endpoint/user-scoped offline cache and durable pending changes; local
records are never inferred to belong to the current account or uploaded.
See the [history synchronization contract](history-sync.md) for cursor,
idempotency, deletion and retry ownership. `clarify_account.py` owns the
desktop account boundary; the iOS containing app owns `CloudAccount.swift`.
Sessions stay in the desktop secret store or app-only iOS Keychain. The keyboard
extension receives neither provider keys nor account sessions. Account-scoped
vocabulary caches preserve the local dictionary when the user signs out.

The iOS containing app publishes a bounded, context-scoped text-action descriptor
catalog to the keyboard. Descriptors contain identity, revision, name, kind and
readiness; prompts and account authority stay outside the App Group. Revisions
cross the JavaScript bridge as decimal strings and the wire as signed-64-bit
integers. A missing catalog identifies an older service. Empty or failed catalogs
do not enable a different action. Preparation refreshes and freezes the selected
definition before processing, and responses must echo the same identity.

`SharedState.swift` owns the separate, nonsecret output preference file. A
cross-process file-coordination transaction changes one field without replacing
another field's concurrent change. Recording and text operations freeze these
preferences at acceptance. The containing app keeps discovery and processing
under its existing task and cancellation owner. Hosted text can reserve its UUID
while an automatic account refresh is active, then wait for that refresh during
preparation. Cancelling text leaves the account refresh active. Explicit account
changes and computer connection work still block text acceptance. The operation
pins its account identity and credential before the preparation task starts and
checks them after discovery, so a waiting operation cannot adopt another session.
The desktop toolbar globe preserves the source languages, including mixed-language
text. A flag selects the output language for dictation and saved text actions.
Operations freeze this choice at acceptance; changing the toolbar affects the next
operation. The persisted `ui_language` field retains the toolbar choice for
compatibility. Output language is independent of recognition language. Explicit
choices enter operation fingerprints and
require advertised service support; unsupported choices remain saved and return
an update-required error. Text and dictation responses use the shared
`output_language_requested`, `output_language_applied` and `output_language_status`
outcome. Clients require confirmation for explicit text-language choices; an older
service cannot silently report source-language text as an applied choice. This
metadata distinguishes applied editing from a recoverable original. Exact
standalone snippets bypass editing.
The cleanup policy and saved review setting control whether refinement runs.
On supported Macs, Apple Intelligence is an opt-in dictation review provider
for local or cloud transcription. Only its text rewrite runs on the Mac.
If Apple Intelligence is unavailable, Clarify keeps the recognized text.

The versioned processing contract owns supported choices, wire limits and error
recovery categories for both clients. Its generated Python, Swift and TypeScript
constants and shared outcome cases are checked by the mobile validation command.
Services advertise their supported choices; older services cannot silently accept
a new dictation policy. The `dictation_editing` readiness map distinguishes
recognition from editing and accounts for local review permission, the refinement
route and the selected saved action. Inline audio editing and translated output
have separate readiness flags. Mobile uses that map to hide an inapplicable
tone without clearing its saved preference. The iOS app stores the policy per account or paired
computer and freezes it when recording starts. Older saved natural mode removes
the computer's selected post-dictation action and cleanup override while retaining
its normal processing route. Compatibility modes remain readable but are not
offered for new selections. History records the actual rewrite flag independently
of successful snippet expansion. Account action editing uses the same revision
contract as desktop; full definitions and edit leases stay in the containing app.
Existing mobile installations retain the destination's policy until an explicit
choice is saved. Translation actions use the common output-language control.

The iOS keyboard receives a nonsecret App Group vocabulary projection with an
opaque account scope. A tap on a one- or two-word selection writes a separate
atomic inbox file before confirming Saved. The containing app imports these
additions into its scoped SQLite dictionary before dictation or dictionary
access, and while its microphone session is active. Imported files are removed
only after persistence. Account additions invalidate the synchronization interval
so the next account-library operation includes them. History and credentials remain
app-only; pending additions never cross account or guest scopes.

`server/` uses Django, django-allauth headless email codes, DRF and PostgreSQL.
It owns account authentication, bounded library synchronization, history and
account deletion. Text-action definitions use compare-and-swap revisions;
personal processing profiles remain on each computer. The inference retirement
middleware rejects legacy processing and usage routes before body parsing,
authentication, operation admission or provider work. Historical accounting and
finance records remain readable; no migration deletes them.
`shared/rewrite_prompts.py` owns transformation prompts and the composition of
writing style and output language for personal processing. Base rewrite
and style rules do not select a language. The selected output preference supplies
the language instruction after the task policy. The iOS app sends text and output
preferences to the paired computer; it does not contain a second
provider client or embedded rewrite prompt. Dictation editing and selected-text
rewriting share a meaning-first policy with the same organization rules in every
output language. Known saved application rewrite defaults are refreshed when
building a request; stored definitions and personal instructions are preserved.
Keep my words and legacy minimal
cleanup suppress saved tone and output-language overrides for dictation without
clearing those preferences.
Manual text actions still use their captured tone and language. Faithful rewrite
and translation reject extreme shortening before replacing a selection; this
size check does not prove semantic completeness. Custom actions may summarize.
Dictation validates against the snippet-expanded source at its processing owner,
so exact snippets are not rejected by comparing them with an unexpanded transcript.
See [server operations and release gates](../server/README.md).

Funded inference is retired. Existing funding and settlement tables and their
migrations remain for historical records. Funding flags do not reopen inference
endpoints. No user quota or donation creates inference capacity in this source.
Public financial reporting separates project treasury entries from read-only
Stripe balances and sanitized movements. API credentials and contributor identity
stay private. A declared sponsorship or spending cap never becomes a receipt.
New receipts require operating-cost confirmation before a new period can be
distributed. Each receipt retains its net processing basis and monthly release
schedule. Public finance reads use a read-only snapshot and shared request limits;
they do not acquire the financial write mutex.

Desktop startup opens Settings for an unfinished setup.
The existing config transaction saves `AppConfig.onboarding_completed` when
the configuration is ready. On macOS, `onboarding_practice_pending` keeps the
guided practice open across a restart for permissions. An explicit finish or
skip clears the pending state. Window closure and shutdown preserve it.
Desktop practice uses the existing workflow with a safe text destination. Workflow
and readiness changes publish Settings notifications, including asynchronous local
model checks; the Electron renderer does not poll for practice state.
`WorkflowProviderService.dictation_setup_problem` is the one dictation
readiness check. It returns a message key and the Settings page that fixes the
problem. The pill, practice and the Settings home page all read it. The home
page adds macOS access, a shortcut that did not register and an unusable
microphone, and gives each problem one Fix action. A failed dictation whose
cause is a setting, such as a rejected API key, offers the same Fix action in
the pill. When Windows cannot register a startup shortcut, Settings reports it.
Legacy profiles retain their choices. The iOS app stores separate app-only
presentation and setup preferences. General onboarding appears once when first
shown and can be dismissed. Existing signed-in installations and legacy setup
preferences migrate without another presentation. The guide can be replayed from
Account without resetting that marker. Protected Router screens require a selected paired computer before the iOS tabs
can be used. A saved account session alone does not satisfy this guard.
The iOS route guard checks the selected processing destination, so a completed
legacy personal-key setup cannot enable processing. Its old history remains on the device
and is never assigned to an account. The existing first-login import of local
dictionary words is preserved; the local dictionary is not deleted.
Setup does not acquire the microphone or send an email without a user action.
The sign-in form supports email codes, Google, Microsoft and GitHub. The server's
`auth/continue` adapter creates an unverified account only when needed, then uses allauth's
same login-code verification and session machinery for both paths. New-account
limits still apply; no usable password is saved. Legacy separate endpoints remain
available. Authentication forms are shared with desktop Settings and the iOS
sign-in screen. Once the selected destination is configured, the bottom tabs
contain Dictation, Actions, Library and Settings. Library opens Dictionary and
Snippets. Settings separates account, processing destination, dictation output,
microphone and keyboard, and history and privacy. It also opens the explicit
guide replay. The tabs, Settings and guide routes share the destination guard. An account
transition invalidates active work and requires the connection to be checked again.

Desktop setup guides language, a hardware-based speech recommendation, optional
text service, verified installation and practice. Model names remain visible.
`AppConfig.recognition_language` is separate from the interface and output language.
Personal provider controls remain available when signed in. OpenCode runs on the
user's computer with an isolated CLI configuration and a discovered zero-price
catalog; free availability is limited by its provider. After explicit Connect,
setup can copy a supported Windows executable into Clarify's runtime folder
after verifying its checksum. If no verified runtime is available, setup can
download the pinned CLI. A refusal never selects a paid route.
OpenCode rewrites can reuse a zero-price model check for up to one minute for
the same executable. An explicit catalog refresh always queries OpenCode.
Each rewrite starts a separate credential-free session and confirms that the
chosen model is still offered before sending text. The current zero-price check
must still be valid at that point. A refusal clears the check and ends the request.
OpenCode uses a private memory database and pipes for rewrite input and output.
After successful session deletion, Clarify can keep one process for up to
25 seconds between turns. It retires the process after six turns, when available
RAM falls below 768 MiB at the end of a turn, or when session cleanup fails.
The existing ChatGPT subscription connection is a separate text-only route.
A keyless OpenAI-compatible endpoint must be literal loopback; its requests do
not follow redirects. A missing optional text service preserves the transcript.

The native Nemotron streaming engine accepts bounded mono 16 kHz PCM frames.
The existing recorder owns the microphone for dictation. Cumulative partials are
for display; only final text enters the existing publication workflow. Whisper
remains available. The optional Apple SpeechAnalyzer adapter remains disabled
until native build and device acceptance establish its supported route.
Phone-to-computer incremental capture is separately disabled by default through
`ClarifyExperimentalLiveCapture`, with foreground-only admission when enabled.
The existing WAV path serves keyboard and background recording. An admitted live
operation is not replayed as WAV. Cached asset readiness is checked outside the
host lock; changed file identities invalidate it. Full integrity verification
still precedes native loading.

Meetings use the same pinned Nemotron model and recognition language. The
Meetings page installs the missing transcription and speaker models in one
operation. It also installs the overlap models on supported Mac computers.
The controller verifies existing assets before it starts a new recording.
Windows Light mode requires only the transcription model. The Electron workspace acquires audio only after the Qt engine accepts a user start
or resume. It matches the configured microphone by its device name. The audio
worklet sends bounded mono PCM packets over the local child pipe. On Windows,
combined capture sends synchronized microphone and loopback packets. At Start
and Resume, the controller checks how many logical CPUs the process can use.
With up to two, both capture modes use one Nemotron session and skip speaker
labeling. Combined capture mixes the two sources in this mode. The capture
queue keeps up to 64 seconds of pending PCM in memory. Pause, Stop, and normal
Quit release audio capture and give the worker up to 90 seconds to process its
backlog. Capture reports overload if the buffer fills or the recognizer exceeds
an input or processing deadline. With more than two CPUs, combined capture uses
two Nemotron sessions to keep overlapping turns in the transcript.
On macOS 14.2 and later, the meeting controller opens a private Core Audio tap
after model and microphone setup. It uses the same two-session recognition path
as Windows combined capture and keeps a bounded copy of each source in memory
when voice labeling is enabled. The tap requires system audio permission.
It captures only audio and leaves system playback active. The dock shows capture
state when the workspace is hidden. Pause, stop, lost device, and system suspend
release the streams. Desktop dictation and meeting capture have mutually exclusive
admission. Meetings reserve the native engine across transcript segments, so a
paired phone cannot start a second session on the same model between segments.

`clarify/desktop/meetings.py` owns capture and checkpoint timing.
`clarify/desktop/meeting_store.py` owns the profile's `meetings.sqlite3` and the
saved transcript view. It saves transcripts and notes with no audio files.
The optional `clarify.mcp` subprocess uses the same reader with a read-only
SQLite connection. Desktop builds route `--meeting-mcp` to this subprocess
entry point before starting Qt or acquiring the desktop lock. Only the desktop
writer initializes and recovers the store.
Meeting sync runs in the background for a signed-in account, like account
history; there is no setting. `clarify/desktop/meeting_sync.py` runs one worker
thread for all network calls. The Qt thread only reads the signed-in account and
schedules a sync at most every 15 seconds after local edits. Each upload is a
version 1 meeting document, zlib-compressed and base64-encoded within the
service's 320 KiB record limit. `server/cloud/service/meeting_sync.py` validates
the document and keeps a per-account revision cursor and tombstones. At sign-in,
local meetings without an account join the signed-in account. SQLite triggers
advance a content version for each synchronized edit. Uploads, received copies
and deletions use the same store transactions. The last accepted upload wins.
A pending local edit or deletion is not replaced by a received copy or deletion.
A deletion removes received copies; the computer that recorded the meeting keeps
it as a local meeting. Received copies are visible only while their account is
signed in. The desktop records that account in the database, so the MCP reader
applies the same rule.

After three minutes of recorded audio, Clarify can set one provisional title.
It waits for 120 letters or digits in finalized transcript segments, excluding
common greetings and audio checks. Later audio can arrive while the model
works. An edit, pause or stop cancels the pending title. When recording ends,
Clarify checks the provisional title or names a short meeting. Editing or
clearing the title sets `title_locked` on the meeting. This choice syncs as
`titleLocked`. Older records with a title keep it.

Titles and requested summaries use the enabled OpenAI-compatible text model
on the loopback interface without credentials or environment proxies. If the
model cannot supply a title, Clarify keeps the provisional title or takes a
short phrase from the notes or transcript. SQLite saves final titles and
summaries only if the meeting's content version still matches the input.

Meetings use a pinned Sortformer model to label up to four voices
per audio window. A separate worker adds labels from Nemotron token times.
On macOS with both sources selected, it runs Sortformer on system audio alone
every six seconds, with up to eight seconds of overlap. The pinned C API
accepts complete windows. Clarify matches anonymous labels through shared
speech and can revise recent turns as more audio arrives. During a pause it
keeps a short system-audio tail and speaker timings in memory to help
match labels when capture resumes. If the verified WeSpeaker asset is
available, the Mac system-audio worker can also match returning speakers after
a gap using several clean references. It keeps up to four vectors for each of
eight speakers in the active meeting, including while paused. Strong timing
matches take priority. A voice match requires two distinct references.
When clean evidence is insufficient, the timing tracker can assign a new
anonymous label after a short wait. This leaves the existing names on their
original speaker IDs. The optional inference worker skips work under memory
pressure and cannot delay finalization. Speaker continuity
works with overlap recovery off and uses the existing model without a new
download route. In two-session capture, both platforms label microphone
turns as local. The system channel keeps a source label when the worker
cannot assign a remote voice. On Windows, a separate Sortformer worker
labels turns from the system channel in two-session capture and from the
microphone in microphone-only capture. The worker starts at six seconds
between windows and can reach 0.8 seconds
when inference stays within budget. Capture or recognition backlog delays
optional windows. Pause and Stop discard pending windows. After ASR saves
the transcript, the speaker worker can make one bounded pass over an
unlabeled tail. Mac microphone-only recordings apply labels to completed
transcript blocks. Clarify saves text and labels. User-assigned names apply
only to their meeting.

Mac overlap recovery runs for every virtual meeting (microphone and system
audio) when its models are installed; there is no separate option. It uses sub-second Sortformer updates to find
two-speaker intervals in the system channel. One warm worker runs the pinned MossFormer2 ONNX
model and decodes each separated stream with its own Nemotron model handle.
The worker accepts up to two clips at a time, including the clip in progress.
When both slots are busy, the transcript keeps the original system turn.
Long overlaps can produce multiple short clips as capacity becomes available.
The microphone and system recognition sessions have their own models and queues. Pause and Stop
release the capture devices first. The worker can then finish accepted clips
within a 20-second budget. Clarify retries archived text in a bounded memory
buffer if the database write fails.

Sortformer anchors link single-speaker intervals to meeting-local speaker
IDs. Waveform correlation on the edges of each overlap and, when needed,
WeSpeaker comparisons to nearby clean turns match the separated tracks to
these IDs. Weak matches stay unlabeled. The worker retains bounded PCM in
memory and does not save voice vectors. The transcript can show recovered
turns during capture. SQLite keeps the recovered text and labels alongside
the original transcript from both channels.

Shortcut capture is owned by the Qt Settings controller, including the React
dialog's capture state. Capture temporarily releases native hotkeys and input
hooks so an existing binding cannot trigger a workflow or consume a side button.
Successful capture, cancellation, hidden or closed Settings restore the bindings.
Late input events from the replaced hook are ignored; a registration collision
can recover through the existing Apply transaction.

Vocabulary sync runs after login and local edits, then at most once per minute
while the app is active or before an account-library operation. Failed attempts also use
this interval. Conflicting edits require an explicit resolution. Each account
has its own persistent cache; guest words, guest snippets, settings, keys and history
remain on the device. A foreground refresh catches library changes made on another device.

`shared/history.ts` owns the local-calendar history grouping and date labels used
by mobile and desktop. Each UI owns its midnight refresh timer.

`shared/ui_strings.json` owns Portuguese, English and Spanish UI and email copy.
Clients select the device UI language, independently of dictation language, and
send it as `Accept-Language` for authentication. Unsupported device languages
use English. Qt and React read the shared catalog; `scripts/sync_locales.py`
generates the checked Swift copy for the app, keyboard and Live Activity. The
desktop bridge supplies the same Windows UI language used by the account client.
Authentication emails contain the code and localized instructions, without links.

Google, Microsoft and GitHub use server-owned django-allauth OAuth adapters.
The desktop system browser and the iOS authentication session share a bounded,
one-time native handoff protected by a client-generated SHA-256 proof. The
server owns provider secrets, OAuth state, provider code exchange and account
creation. Browser callback URLs contain no Clarify credentials. Native clients
receive the resulting allauth session only through the proof-protected endpoint,
then use the existing account refresh and synchronization owners. Unverified
provider emails continue through the existing email-code confirmation flow.
Matching email addresses do not authorize automatic account linking. The desktop
`social_login.py` boundary owns browser URL validation, bounded polling and
cancellation; `clarify_account.py` owns credential storage and account state.

## Runtime flow

```text
Global hotkey
    |
    v
Desktop workflow ----> temporary audio or selected text
    |                              |
    v                              v
Provider registry ----------> Gemini / OpenAI-compatible adapter
    |                              |
    |                              +----> OpenAI / Groq / custom endpoint
    v
Typed capability result
    |
    v
Focus and selection safety check
    |
    +---- unchanged ----> snapshot, atomically paste, and conditionally restore
    |
    +---- changed ------> keep result in clipboard for manual paste
```

The Qt event loop owns desktop workflows. Provider calls, audio
processing, and clipboard transactions run through scheduled workers so the
floating window remains responsive.

## Paired computer processing

`computer_host.py` owns the opt-in HTTPS listener, TLS identity, expiring one-use
pairing codes, per-device authorization and bounded operation admission. Private
identity material uses `clarify_computer` in the existing secret store. The
profile's `computer.sqlite3` stores device token hashes, operation metadata and
explicit startup consent. Result text remains in a bounded memory cache.

`computer_processing.py` adapts accepted WAV and text input to
`WorkflowProviderService`. It snapshots the computer's personal configuration
and dictionary and reuses the provider registry. It owns no microphone,
clipboard or hosted account. Provider keys, models and prompts remain on the
computer. `clarify/desktop/qml_computer.py` owns Qt lifecycle and temporary QR
presentation. Account transitions stop personal hosting before changing owners.
Application shutdown must drain mobile processing before closing shared providers.

The iOS containing app's `ComputerConnection` owns camera pairing, private
Keychain credentials and scoped HTTPS or WebRTC transport. `ProcessingDestination`
requires that paired computer. The existing recorder and keyboard bridge remain
authoritative. The keyboard receives no connection credential. Computer history
stays in its own scope on the iPhone; it does not enter account synchronization.
Computer dictation uses the computer's dictionary and snippets. The iPhone can
read and edit them through the host library routes; the computer remains the
only copy. `computer_library.py` owns the wire contract. The desktop Settings
controller owns each write on the Qt thread: it checks the persisted revision
under the account/library guard, saves only that section, rebases unsaved
Settings drafts and starts the existing account library sync. Host request
threads wait a bounded time for that owner and report `library_busy` instead of
writing late. The phone has no direct account-library route in computer mode.

`clarify/desktop/computer_webrtc.py` owns the opt-in WebRTC lifecycle and bounded
per-peer workers. Electron main owns the hidden data-channel renderer. The exact
operator HTTPS signaling URL must be configured; there is no enabled deployment
by default. A Clarify account authorizes signaling and TURN credentials. The
phone pins the host public key from trusted pairing. Device tokens still
authorize processing. Direct traffic goes between peers; TURN forwards encrypted
traffic when direct connectivity fails. New hosts do not create Cloudflare tunnels.
The signaling service persists bounded enrollment and revocation in SQLite;
short-lived tickets do not survive restart. VPS bandwidth remains an operating
cost. Local transport tests do not establish cellular or production performance.

See the [computer connection protocol](computer-connection.md) for wire bounds,
certificate pinning, operation identity and open delivery evidence.

## Settings process boundary

The desktop uses one retained Electron child for the React Settings
window and the React pill. `qml_electron.py` adapts the existing Qt controllers
to explicit workflow commands and property-change events over private pipes.
On Windows, the packaged N-API helper returns `MA_NOACTIVATE` for the passive
pill. Native mouse capture and release remain with Windows. The helper is removed
before focusable panels and restored when the pill becomes passive. Packaging
builds it with pinned node-gyp and the pinned Electron headers; it has no renderer
API or synthetic input path.

The Python engine retains recording, provider, clipboard, account and storage
ownership. Qt still supplies its event loop, native hotkeys and the file-import
panel. Electron is the required presenter; child failures use bounded recovery
and a minimal native error dialog.

The local pilot resolves `desktop-shell/Clarify Desktop.exe` beside the installed
engine, or an absolute `CLARIFY_DESKTOP_EXECUTABLE` for source development. The
shell directory is deployed beside the portable executable to avoid extracting
Chromium on each engine launch. `scripts/deploy.ps1 -DesktopShellDirectory`
installs it with a separate recoverable engine and shell backup. Public release
packaging remains on the existing release contract until separately migrated.

Settings close retains the renderer only after its save/discard guard accepts
the close. Hiding it for a workflow retains the update block until an accepted
close, because its local drafts can still be unsaved. The Electron executable
is excluded from foreground target capture before the shell starts. Meter
events use the small workflow snapshot; Settings events read notified fields
and preserve the existing account and library ownership guards.

`desktop/src/` contains the React/TypeScript Settings pages, Base UI controls,
and styles. React/Electron is the only desktop presenter. Default Windows packaging uses `scripts/build-desktop.ps1` and embeds the
complete Electron app in the portable EXE. The payload manifest and SBOM bind
the renderer, native runtime and license files to that build. The existing
portable update signature therefore covers the complete desktop application.

`clarify/desktop/qml_electron.py` starts the Electron child with Qt `QProcess`
and exchanges JSON messages over private standard input/output pipes.
`qml_web_settings.py` owns the shared, explicit Settings protocol. The Python
allowlist controls which Settings properties and methods are exposed. There is
no public HTTP Settings server. Python owns config, credentials, model assets,
and audio devices; React displays state and submits changes through this bridge.
`qml_settings.py` remains the shared controller. The engine requires the desktop shell at startup. There is no QML workflow or
Settings fallback. Unexpected renderer exits, launch failures and startup
handshake timeouts trigger at most three bounded restart attempts. A healthy
renderer resets the budget after thirty seconds. Each restarted child receives
fresh Settings and workflow snapshots. Exhaustion shows only a small native
Retry/Close error dialog, while processing and saved audio remain engine-owned.
`AudioFilesWindow.qml` is the only native product view; it owns active file import.
The Qt status controller supplies input levels, capture readiness and target
icons to Electron without rendering a second pill.

React and QML use the shared translation catalog. Desktop-only copy stays in
the reviewed desktop projection and does not add unused mobile strings.

The Settings frontend separates window composition (`desktop/src/app.tsx`),
feature pages (`pages/`), reusable controls (`components/`), and application state
(`settings/`). `settings/use-settings.ts` owns local drafts, navigation and
contextual save/discard operations. General writing tone is one configuration
value, independent of the target application. Config schema 7 migrates the older
general tone, drops executable-specific rules and prevents older readers from
overwriting the new format. An unset legacy tone remains unset. Its operation boundary controls action-local
pending state, errors and success updates. Navigation stays available during
microphone tests, refreshes and saves; it does not stage free-text drafts.
`savePreference` persists one allowlisted choice without committing other drafts.
`saveLibraryPreference` applies a library flag only under the matching persisted
entry identity and account context. Explicit text saves reserve the connection
for the full staging/persistence transaction, preserving later edits and drafts
on other pages. Library drafts retain their original persisted baseline. Save
merges local edits with a fresh library snapshot. Staging checks the expected
persisted rows under the account/library guard and rejects a stale snapshot
before changing the backend draft. This preserves remote additions received
during editing or while Save waits in the queue. The close confirmation can
explicitly save all pending drafts. `settings/use-settings-window.ts` owns native close
requests. `settings/bridge.ts` defines typed command arguments for frontend
callers without changing the Python allowlist or private pipe protocol.

The workspace separates Dictation, Style, Text actions and content libraries.
Application preferences use a Settings dialog. Opening that dialog preserves
the main destination and its drafts. Action, app-style and processing-profile
editors use explicit Save/Cancel. Native close includes their dirty state.

### Saved text actions

`text_actions.py` owns validated action definitions, processing profiles, device
bindings, limits and immutable execution snapshots. Configuration schema 5
migrates effective schema-4 rewrite/translation prompts, enabled state, routes,
ChatGPT account bindings and shortcuts. An intentionally empty catalog remains
empty. Older readers reject schema 5; newer unknown schemas remain read-only.

Schema 6 adds the general writing style. Application rules override that style.
New profiles use clarity editing, keep the source language and use an explicit
natural style that preserves the speaker's tone. Existing profiles retain their saved cleanup and style,
including an absent style override. Schema-5 readers cannot save schema-6 files,
so an older desktop cannot silently erase this preference. The existing action
catalog and personal instructions remain unchanged during migration.

`text_action_service.py` owns catalog transactions, account-context guards,
definition revisions, local shortcut registration and rollback. Personal
definitions remain on the device. Hosted definitions belong to the authenticated
account; shortcuts, profile choices and post-dictation selection remain device
preferences scoped to the endpoint and account. Signing in does not upload the
personal catalog. Profile edits address an existing profile ID without changing
the selected Settings workflow or committing unrelated drafts.

Hosted catalog writes run as explicit jobs. Network requests do not hold the
locks used by Qt snapshots. The worker performs the remote write; Qt rechecks
the context and local revision before applying shortcuts and configuration.
`textActionMutation` retains the terminal result for its generation. The private
frontend transaction waits for that same generation, including compensation,
before reporting success or releasing the pipe. A failed job returns the latest
snapshot and keeps the editor draft. Refresh also performs network work outside
the snapshot locks and publishes through the Qt mailbox. `textActionRefresh`
identifies its generation and terminal result. A successful refresh clears the
incomplete-write guard. The editor preserves the draft and requires an explicit
choice when the saved definition changed before it accepts the new revision.

Processing profiles use a dedicated model catalog command. Discovery does not
select a workflow or save a profile. Request identity includes the profile,
provider, endpoint, configured credential and ChatGPT session. Late results are
discarded. A draft endpoint requires an explicit refresh. Changing a ChatGPT
model requires its current verified catalog; another active account cannot
replace the profile's saved account binding.

`WorkflowProviderService` resolves an immutable action/profile/account snapshot
at operation start. The same transform handles selection, menu, shortcut,
preview and the optional post-dictation refinement. Custom actions use a neutral
transform policy that permits tasks such as summarization. Translation retains
an explicit target language. Local Whisper only transcribes audio; it does not
become a text model or gain an implicit cloud fallback.

`WorkflowService` retains selection capture, cancellation, overlap prevention,
operation identity, clipboard ownership and once-only publication. Legacy
rewrite and translation entrypoints resolve their stable action IDs. History
can record action ID/name/revision alongside the preserved original. Preview
accepts only a saved revision and explicit sample text. Its generation identifies
the result; closing or invalidating the preview cancels it without clipboard
publication. Cancellation is cooperative around existing blocking HTTP calls;
late cancelled or account-stale results are discarded.

`clarify_account.py` implements the account definition catalog in
[server/TEXT_ACTIONS.md](../server/TEXT_ACTIONS.md). Account catalog writes use
compare-and-swap revisions. Compensation also uses its accepted revision and
cannot overwrite a later client change. Execution resolves a personal profile on the computer. The retired hosted
execution method fails before provider work. Post-dictation selection replaces the existing
refinement pass after one snippet expansion. Standalone snippets bypass it;
cleanup permissions and original-text recovery remain in force.
Cleanup modes that do not permit AI, a disabled review route, and local
transcription with cloud refinement disabled bypass the optional action before
resolving its profile.
A disabled or unavailable optional action cannot prevent those dictations.

Periodic Settings reads use top-level deltas from one previous poll snapshot.
Initial reads and command replies remain full snapshots. Only a poll advances
the delta baseline, so an ignored background command reply cannot consume a
later update. Full replies mark changed field names for the next poll, including
transient values that return to the baseline before that poll. React merges fields with structural sharing, skips unchanged
state, and compares library drafts only when their references change. A failed
poll triggers a full read before polling continues. This remains one serialized
frontend connection; Python still reads the allowlisted properties on each poll.
Pending telemetry does not hold the user-operation busy state. Local navigation
uses the latest state and does not publish an old snapshot over a newer delta.

Microphone discovery runs on one worker per Settings controller. Repeated refresh
requests share the pending query. The last completed inventory stays available
while discovery runs. Workers publish data to a plain Python mailbox, drained
by a controller-owned timer on the Qt thread. Inventory, local-product state,
and local-device workers retain the mailbox instead of the Qt controller.
Shutdown closes and clears the mailbox before stopping its timer; generation
and shutdown checks reject late results. Optional backend loading also occurs
on the inventory worker. Device discovery does not change a saved microphone
preference or an unrelated draft error. See [desktop performance](desktop-performance.md)
for shared components, measured cases, and validation limits.

`QtRecorder` loads PortAudio lazily through one shared loader on audio workers.
Each SoX capture has its own identity. Process launch and WAV readiness reads
run outside locks used by Qt; the pill reads cached readiness. One optional
meter worker owns stream open/start/stop/close across rapid restarts. Recording
finalization does not wait for this presentation stream. Late processes and
streams cannot attach to a newer capture, and cancelled late launches repeat
their owned audio cleanup after process termination.
Windows readiness handles share delete access, so cancellation can unlink the
WAV during a pending read. Voice translation uses the same lazy audio loader
from its recording worker; the production import path does not initialize it.

Snippet draft writes retain their captured account context through persistence
and rollback. The account repository supplies an optional transaction guard;
`DictionarySnippetService` acquires it before its own lock for load, replace and
import. Settings uses the same owner guard for its complete save transaction.
The lock order is account before dictionary service, including synchronization.
A session transition cannot redirect an account draft into guest storage.

Shared Settings visual values live in `desktop/src/styles/tokens.css`; base styles,
controls, page layouts and responsive window rules have separate files. Common
fields own their accessible labels and help-text associations. The compact QML
surfaces keep their existing theme and behavior. See `desktop/README.md` for the
source map and component conventions.

## Current modules

### Personal ChatGPT plan Settings

The desktop ChatGPT subscription route is separate from Clarify-managed account
processing. `qml_settings.py` owns its Settings worker, cancellation and safe
state projection; the auth session owns credentials and protected notice
acknowledgement. The RPC allowlist exposes `chatgptState` and explicit
`chatgptCommand` actions. React never receives OAuth tokens. Identity mutations
reserve the existing
`AccountService.begin_change` operation guard, which blocks native recording;
completion or shutdown releases that reservation once. Auth errors map bounded
codes to the shared localized catalog. Catalog caches use
account identity and auth generation. Account changes invalidate cached models
and saved model choices, without changing provider selection or marking an auth
change as an unsaved config draft. Model slugs and server order are preserved;
display names are labels. Saved OAuth model selections include the local account registration ID. The
provider rejects an absent or different ID before inference, including after a
restart or a failed Settings save. ChatGPT credentials use a dedicated
`chatgpt-secrets` store so provider-key writes cannot restore rotating tokens.
ChatGPT is available only for text routes, with no
API-key draft or custom endpoint. See [ChatGPT plan support](chatgpt-plan.md) for
the direct OAuth flow, shared limits and current VM support boundary.

### `clarify/desktop/qml_app.py`, `qml_bridge.py`, and `qml_runtime.py`

These modules are the production desktop entrypoint and Qt integration layer:

- `qml_app.py` creates `QApplication`, registers the real QML controllers,
  starts the single-instance and hotkey shell, and wires shutdown ownership;
- `qml_bridge.py` exposes typed workflow state, commands, settings, files, and
  voice-translation state to the Electron protocol and native file panel;
- `qml_runtime.py` composes provider, recording, clipboard, statistics, and
  audio-file gateways without importing the old widget frontend; and
- `clarify/desktop/qml/` contains the active file-import window and its shared
  native controls. The pill, results, translation picker and Settings use React.

The old widget entrypoint is not used by `start.bat`, PyInstaller, CI, or
release packaging. Root `app.py` remains for legacy compatibility tests; new
features must not be added there. Production Qt adapters and assets live in
`clarify/desktop/`; historical comparison tools remain under `spikes/`.
The earlier Electron prototype remains in Git history. The retained desktop
host described above owns the current presentation.

### Provider layer

Provider code is split into three UI-independent modules:

- `provider_types.py` defines capabilities, metadata, connections, typed
  transcription/rewrite/translation requests and results, model catalogs, and
  actionable provider errors;
- `provider_adapters.py` implements Gemini and the shared OpenAI-compatible
  protocol used by OpenAI and Groq. Endpoint normalization and model filtering
  live here so display labels never become API IDs;
- `provider_registry.py` is authoritative for provider IDs, display metadata,
  capabilities, default endpoints/models, adapters, and request routing.

The desktop asks the registry whether a provider supports multimodal audio,
text generation, model discovery, or custom base URLs. It does not select a
workflow by comparing provider names. The QML runtime delegates operations to
typed requests and keeps provider-specific behavior out of the UI.

The HTTP dependency is intentionally the narrow `HttpClient` protocol with a
single `request` method and guarded JSON decoding. Adapters preserve the
existing request payloads and response shapes; session ownership, timeouts,
retry, cancellation, logging, and shared error policy live in `provider_http.py`.
Connections arrive from the repository-loaded configuration (with provider
secrets resolved by `SecretStore`); the transport never persists credentials or
reads environment variables itself.

### Workflow-scoped routing

`workflow_config.py` is the UI-free boundary for routing decisions. It models
independent `transcription`, `refinement`, `rewrite`, `translation`, and
`local_asr_refinement` scopes. Each route carries a canonical provider ID,
model ID, prompt policy, optional custom endpoint, an explicit enabled flag,
and an `independent` provenance marker; API keys are never part of a route.
Migrated legacy clones keep the marker false and remain synchronized with the
flat Models selectors, while a route authored through the scoped settings
controller sets it true and remains authoritative even when its values match
a legacy selector. `validate_workflow_config` checks the
registry capability required by every scope and rejects unsupported
combinations before an adapter or local sidecar can start. Custom endpoints are
HTTP(S)-only and cannot contain URL userinfo, query parameters, or fragments;
this keeps adapter path composition deterministic and avoids credential-bearing
URLs at rest. Its
`test_workflow_configuration` result is local and diagnostic-safe: it makes no
provider request and does not persist prompt text.

`workflow_settings.py` is a UI-free settings controller that only the legacy
`app.py` window uses. It keeps an immutable typed draft, changes one scope at a time, and
delegates Apply, Reset, and Test to `LocalConfigRepository` so validation and
atomic persistence remain outside the Qt event loop. The controller exposes only redacted
effective-route summaries (provider, model, endpoint, and local/cloud state).
`WorkflowProviderService` resolves the route for each operation, including the
rewrite and translation-specific prompt and endpoint. The legacy
`AppWorkflowProvider` remains a compatibility adapter in `app.py`.

### `workflow_provider.py`

`WorkflowProviderService` owns provider policy for dictation, selected-text
rewrite, and selected-text translation. It constructs typed requests, applies
workflow prompts and dictionary context, preserves raw/refined provenance,
and retains the exact raw transcript when optional refinement fails.
Cancellation still takes precedence over recovery. It delegates HTTP, retries,
and local inference to the existing provider registry.

The service accepts a read-only configuration protocol, a dictionary service,
and an optional registry. It imports no desktop framework and does not own
capture, worker scheduling, clipboard publication, or profile persistence.
`QtProviderGateway` composes this policy with Qt-owned recording preparation;
the recording gateway still owns session exclusivity, stop, and cleanup.
This boundary allows provider policy to be tested without starting Qt or a
microphone. It changes no routes, persisted schemas, prompts, or user controls.

### Dedicated voice translation (`voice_translation.py`, `voice_translation_runtime.py`)

Issue #49 adds a separate, UI-free contract for voice translation rather than
coupling voice capture to the selected-text `WorkflowService`. The versioned
`VoiceTranslationConfig` stores an automatic or explicit source language, one
explicit target language, and an independent provider/model/prompt route,
persisted under `voice_translation` in `config.json`. Route validation
delegates to the provider capability registry and therefore rejects providers
without `TEXT_GENERATION` before a request can start; it performs no network
call and keeps prompts out of diagnostics.

`VoiceTranslationWorkflow` is a deterministic transaction seam for recorder
and Windows adapters. Its immutable state machine retains the raw
transcript across translation, focus, clipboard, and publication failures. A
translation failure or empty result produces an explicit `COPY_ONLY` decision
containing that raw transcript. A successful translation is only `PASTED` when
both the captured target is still current and the clipboard adapter says it
owns the publication transaction; otherwise it is explicitly `COPY_ONLY`.
An atomic `claim_publication` state transition is a non-cancellable barrier:
once the clipboard effect starts, cancellation is ignored and the eventual
completion remains consistent with the published outcome. The application-wide
default `VoiceTranslationPublicationCoordinator` serializes external
publication effects across separately constructed workflow objects, so two
global actions cannot paste over one another. The policy is side-effect free
and can be reviewed independently of any desktop API. Every worker carries the
operation ID captured when it starts; all transitions and publication claims
verify that ID, so a late completion from a cancelled run fails closed instead
of mutating or publishing into a newer operation. Its caller receives the
originating operation's terminal snapshot, never the newer operation's state.

`VoiceTranslationRuntime` connects this contract to one recording owner and
the configurable dedicated Alt+V global action. It publishes only lifecycle
snapshots to the desktop shell and propagates the recording cancellation token through
transcription and translation. The redacted execution summary exposes local
ASR transcription, cloud translation, and the explicit local-ASR
cloud-refinement opt-in independently. Packaged Windows testing across three
representative target applications remains a release acceptance gate; unit
tests do not claim that manual evidence.

#### Adding an OpenAI-compatible provider

1. Add `ProviderMetadata` with a canonical lowercase API ID, a separate display
   name, config keys/defaults, and the capabilities the endpoint really offers.
2. Call `ProviderRegistry.register_openai_compatible`, supplying official model
   IDs or legacy label aliases only when the provider needs them.
3. Extend persisted configuration fields and provider artwork for the new ID.
4. Add fake-HTTP contract tests for discovery, authentication, transcription,
   text generation, custom URL normalization, and unsupported capabilities.

Dictation, rewrite, translation, and model-picker workflows require no new
provider-specific branch. A protocol that is not OpenAI-compatible should use a
new adapter implementing the same typed operations, then be registered once.

### `workflows.py`

Defines the staged, UI-independent application-service boundary for dictation,
rewrite, and translation. The service accepts explicit command dataclasses and
publishes immutable workflow states. It owns overlap prevention and assigns a
monotonic operation ID to every session; workers check that ID before provider
results can change the clipboard, statistics, or current state.

Gateway calls never run while the service lock is held. Dictation delivers its
terminal `COMPLETED` state before claiming clipboard/statistics publication;
rewrite and translation deliver a non-cancellable `PUBLISHING` barrier first.
Cancellation or shutdown that wins before a claim performs neither output nor
usage accounting. An accepted publication records usage once, and terminal
release waits for a blocked external gateway so the UI cannot announce `READY`
before its effect has returned.

```text
Qt/QML command bridge               React state renderer
          |                                  ^
          v                                  |
   WorkflowService ---- immutable WorkflowState
          |
          +---- ProviderGateway (typed registry facade)
          +---- AudioGateway
          +---- ClipboardGateway
          +---- WorkflowConfig
          +---- StatisticsGateway
          +---- Scheduler / Clock
```

The gateway protocols describe ownership boundaries; they do not reimplement
provider routing, HTTP policy, recording lifecycle, clipboard transactions, or
configuration persistence. `ProviderGateway` is the workflow-facing facade for
the typed requests and results routed by `ProviderRegistry`; workflows never
branch on provider IDs or call adapter HTTP directly.

The recording boundary is connected to the real `RecordingSession` lifecycle
from issue #18 through `RecordingAudioGateway`. A stop waits for startup to
become terminal and returns an immutable `RecordingSnapshot` containing both
the owned path and in-memory bytes. The session can therefore complete cleanup
as soon as the snapshot exists without tying its temporary WAV to a slow
provider request. `qml_runtime.py` connects the service to the typed provider
registry, the real recording session, and the focus-safe native clipboard.
Windows hotkeys capture the original `SelectionTarget` before the QML window
can take focus and dispatch explicit workflow commands.

### `audio_file_batch.py`

Defines the UI-independent local-file import boundary from issue #54.
`AudioFileBatchService` validates a finite local path list, exposes explicit
provider/model/language selection, snapshots WAV inputs, and normalizes other
allowlisted SoX formats into a private temporary WAV. `AudioBatchJob` submits
at most a configured number of provider operations, publishes per-file states,
propagates cooperative cancellation, and preserves successful results when
another file fails. `RegistryAudioTranscriptionGateway` reuses the typed
`ProviderRegistry` contract rather than duplicating provider or HTTP logic.

Imported paths remain user-owned. The service never deletes an original,
resolves a URL, or creates a persistent queue; conversion directories are
removed in a bounded `TemporaryDirectory` scope. `qml_audio_batch.py` owns the
QML file-picker lifecycle, retry snapshot, and scheduler handoff while
`qml_runtime.py` builds the explicit local/cloud route selection. Standard
drag-and-drop and representative Windows format/offline acceptance remain
follow-up evidence, not a claim of this source integration.

### `microphone_controls.py`

This UI-free module normalizes microphone inventories into stable identities
that do not persist transient PortAudio indexes (it keeps a current-snapshot
index for the stream), resolves a saved endpoint to `selected`, `default`,
visible `fallback_default`, or explicit `unavailable` state, and serializes
only the selected identity. Ambiguous same-name
endpoints without a backend-native ID fail closed instead of routing to an
arbitrary device.

`RecordingControls`, `MaximumDurationPolicy`, `SilenceVADPolicy`, and
`RecordingBoundaryPolicy` keep duration/VAD decisions deterministic and UI- or
provider-free. Hard duration limits and silence detection are opt-in; the
defaults preserve the current no-auto-stop behavior. Policies report terminal
reasons but do not stop streams, publish transcripts, or own temporary WAV
cleanup; `Recorder` and `RecordingSession` keep that contract.

### `history_store.py` and `QtHistoryRecorder`

Defines the opt-in, local-only transcription history boundary for issue #53.
`HistoryRecord` accepts raw/refined text, workflow, timestamp, provider/model
identifiers, status, and concise error metadata; it has no audio, API-key,
provider-payload, or telemetry fields. `HistoryStore` is disabled by default,
uses a versioned JSON document with atomic same-directory writes, recovers an
intact interrupted snapshot when the primary is missing, enforces configurable
retention, supports delete-all, and exports TXT, Markdown, or JSON. The first
version intentionally avoids SQLite because the staged boundary has no search,
sync, or high-volume requirement.

The production Qt runtime creates a profile-relative store and subscribes
`QtHistoryRecorder` to terminal workflow states. The recorder queues writes
outside the UI thread and records only when local history is enabled.
React Settings and its QML controller expose
the opt-in and retention controls. Production Settings expose paged history,
search, comparison, copy and deletion through `HistoryView`. Search covers
original and result text in records available on this device, including the
account cache; it does not query unsynchronized server records. Each continuation
scans at most 128 text blocks and returns at most 20 previews. Opaque cursors bind
the query, session context and file revision. Text readers return 4,000-character
sections. Clipboard writes resolve the original or result in Python under the
account and history locks, with no paste or transcript in Settings snapshots.
`HistoryEntryActions` and `HistoryComparison` own reusable presentation;
`HistoryPage.renderEntryAction` accepts an entry and an immutable context/revision
scope for later actions. Backend reads identify `local` or `account` ownership
separately from the source device. Export remains a storage API.
See [the history boundary](history.md) for privacy and acceptance limits.

### `desktop_state.py`

Contains the older `WorkflowController` retained for backend and contract tests.
The production QML entrypoint uses the explicit command/state model in
`workflows.py` and does not instantiate this controller.

### `provider_http.py`

Defines the shared provider transport policy: operation-specific connect/read
timeouts, bounded retries for safe requests, typed errors, cooperative
cancellation, redacted rotating logs, and user-requested safe diagnostic
exports. Provider-specific adapters keep ownership of payload and response
formats. See [Provider HTTP reliability and diagnostics](http-resilience.md).

### `windows_hotkeys.py`

Owns native Windows `RegisterHotKey` registration, scoped low-level keyboard
and mouse hooks for modifier keys and side buttons, and Ctrl-key synthesis. The
typed `HotkeySettings` value in `hotkey_config.py` persists the five actions
(recording, rewrite, selected-text translation, voice translation, and
visibility) without coupling them to provider adapters. Legacy installations
are normalised to Alt+L, Alt+K, Alt+T, and Alt+R; voice translation has no
legacy default. Conflicts are rejected
before registration, and strict registration rolls back every accepted ID if
Windows rejects one combination; settings therefore cannot leave a stale or
partially active set.

The Qt backend owns hook installation, replacement, polling, and cleanup.
Callbacks queue input to Qt. A modifier recording shortcut waits 200 ms before
starting a hold, and a clean tap is detected on release. Ordinary chords can
still use the modifier. Only configured side mouse buttons are consumed.
Injected input is ignored.

`RegisterHotKey` delivers key-down notifications. The Qt shell uses a scoped
physical-key timer to detect release. Both desktop backends send recording
edges to a shared Qt gesture handler for dictation and practice. It keeps the
same recording when a second quick press locks it for hands-free dictation.
Stored bindings keep their key combinations when the old activation preference
is present. Escape cancels while the shortcut is held. Global Escape is also
registered while the translation language picker
is open, so cancellation does not depend on Clarify taking keyboard focus.
The binding is released after a language choice or cancellation.
Selected-text translation always includes the chosen language's display name
in the provider instruction and source message. The chosen language takes
precedence over workflow prompt language requests; selected text is delimited
as source data so embedded requests are translated rather than executed.
The legacy adapter remains toggle-only. Packaged Windows builds exclude
the optional cross-platform `keyboard` module.

### `windows_clipboard.py`

Provides the Windows-only clipboard adapter. It snapshots and restores the
supported global-memory formats (text, HTML, RTF, and DIB images) without
attempting to read arbitrary clipboard formats.

The workflow capture path requires a sequence-bearing snapshot; it retries
transient snapshot contention and otherwise fails closed rather than falling
back to an unsafe text-only check-and-set. The copy records the sequence before
Ctrl+C and the sequence observed by that copy, then uses the adapter's atomic
ownership check for restoration. A concurrent clipboard write therefore keeps
the user's newer contents intact, even when the copied selection has no text.

### `local_asr.py` (optional Local Whisper provider and asset lifecycle)

Defines an isolated installer and lifecycle manager for a separately downloaded,
checksummed `whisper.cpp` Windows sidecar and model. `LocalASRProviderAdapter`
implements the typed provider-registry contract over the narrow
`LocalTranscriptionBackend` lifecycle seam. The application registers it as an
explicit provider and exposes its install/progress/cancel/remove flow in
Settings → Providers; installation remains an explicit product action and no
cloud fallback is implicit. The #32 signed MSI/update contract is for packaged
Clarify artifacts; this source-only sidecar harness does not claim
signed-release coverage or silently join that updater. It consumes the #18
`TranscriptionRequest.audio_bytes` snapshot;
`RecordingSession` remains the sole owner of the temporary WAV, while the local
adapter owns only inference cancellation and sidecar shutdown. Importing the
module never downloads assets; the application starts the sidecar only after an
explicit installed local route is selected. This product wiring does not by
itself prove the packaged Windows, offline, quality, performance, or cleanup
acceptance gates tracked in issue #23.

### `update_security.py`

Owns the manual update trust boundary. A Windows-trusted, publisher-pinned CAB
authenticates the strict release manifest. The module rejects unexpected
channels, versions, names, origins, checksums, sizes, or publishers; downloads
through a sibling `.part` file; and revalidates the MSI immediately before
launch. It does not own UI confirmation and never runs an installer by itself.

### `tests/`

The unit suite tests provider routing, URL construction, configuration,
clipboard safety, workflow state, usage statistics, and geometry calculations.
`tests/compatibility/test_workflows.py` and `tests/contract/test_workflows.py` is deliberately separate from the provider suite and
runs the core application services without importing or constructing Tk.
Windows UI acceptance still requires a real packaged build because mocked tests
cannot reveal transparency, focus, DPI, or hotkey integration defects.

Repository behavior is covered separately by configuration, migration, and
statistics tests. Every repository write is JSON-encoded to a same-directory
temporary file, flushed, and atomically replaced. Unknown fields and malformed
values are ignored so a damaged or newer settings file cannot prevent startup.

### `repositories.py`

`ConfigRepository` and `UsageStatsRepository` are the application-facing
interfaces. `LocalConfigRepository` loads the existing flat settings format,
adds `schema_version`, and applies ordered idempotent migrations. Version 2
adds a nested workflow map while retaining flat keys as a compatibility
adapter, so existing transcription/refinement behavior survives migration and
older callers can continue to read their fields. Its typed `AppConfig` model
groups provider endpoints/model IDs, independent workflow routes, provider
selection, UI preferences, and startup settings. `LocalUsageStatsRepository` preserves the
anonymous event list and its existing `version` marker while also writing an
explicit `schema_version`. A file from a newer schema is loaded read-only for
compatibility; saves are refused until a version that understands that schema
is running, so a downgrade cannot delete newer fields. The same on-disk check
guards statistics appends, including when a fresh repository instance writes
without a preceding load. The legacy mapping adapter retains recognized
startup settings such as `autostart` during round-trips. Supported provider
choices and model canonicalization come from the provider registry while the
on-disk keys remain unchanged.

Settings apply through `LocalConfigRepository.apply`: all workflow routes are
validated first, then secure credentials and JSON are committed atomically.
Secret-store read-back or file-write failure restores the prior secret and
leaves the prior configuration recoverable. `reset_workflow` and
`test_workflow` provide UI-independent reset and capability-test operations;
neither operation sends transcript/prompt content to diagnostics.
Until the existing UI is migrated to typed routes, legacy flat saves compare
against the previous on-disk flat values and synchronize only the routes whose
legacy fields changed. Routes with a false provenance marker retain that
compatibility behavior, while explicitly authored routes in any scope remain
authoritative; endpoint-bearing legacy rewrite, translation, and local-ASR
routes therefore survive a shared provider change, while the primary
refinement route drops its endpoint when its provider/model is changed. All
independent custom routes survive an unrelated settings save.

### `dictionary_snippets.py`

The local dictionary and snippets are a separate, versioned non-secret profile
artifact. `LocalDictionarySnippetsRepository` owns its JSON schema, migration,
validation, and atomic replacement; it does not read or write provider keys
and therefore does not duplicate the `SecretStore` boundary. The
`DictionarySnippetService` keeps a validated in-memory snapshot for matching
and context construction. Snippet expansion derives canonical NFC spans from
the active Unicode database and walks a bounded prefix trie, so it is
provider-neutral and does not scale with every rule at every input character;
cloud adapters receive optional vocabulary through the typed
`TranscriptionRequest`. Local Whisper sends the bounded canonical vocabulary
as `initial_prompt`, including pause-processing segments. Optional refinement
receives a separate bounded context. Terms are hints, not forced replacements.
The React Dictionary page edits a draft through `qml_settings.py` and saves or
discards through the shared Settings transaction. Usage statistics
never receive dictionary or snippet content. `DictionarySettingsController`
keeps the Settings page's search, CRUD, reset, preview, and import/export
callbacks independent from Tk and delegates every mutation to the same
validated atomic service boundary. The complete Windows manual acceptance
matrix remains a release-check item for issue #50.

### `secret_store.py`

`SecretStore` is the provider-keyed `get`/`set`/`delete` boundary. Packaged and
source Windows runs use current-user DPAPI and persist only base64 ciphertext.
The configuration repository performs first-read migration: it writes the
legacy plaintext value, reads it back through the secret store, and only then
atomically removes that provider key from `config.json`. A backend, read-back,
or cleanup failure keeps the legacy value recoverable.

Linux and macOS use a separate plaintext
`~/.clarify/secrets.json` fallback with mode `0600` where supported. This
fallback is intentionally explicit; it does not claim OS-backed protection.

## Data ownership

### Portable updates

`portable_updates.py` owns strict stable-version comparison, Ed25519 manifest
verification, bounded canonical GitHub downloads, binary checks, and atomic
replacement with recovery. The packaged `distribution/portable-update-policy.json`
pins the public key. Neither this module nor its Windows helper reads provider
credentials or user recordings.

`portable_update_windows.py` binds the helper to the installed executable's
path, hash, process ID, and creation time. It waits for graceful process exit,
stages on the installation volume, replaces the binary, and restarts an
independent PyInstaller process. A receipt after Qt, QML, and single-instance
startup confirms acceptance; failed startup restores the previous executable.
MSI-owned paths are excluded from this portable transaction.

`clarify/desktop/qml_updates.py` owns Qt state and worker cancellation. It
checks after startup and every six hours. `automatic_updates` is an optional
configuration boolean, off by default. Settings edits remain drafts until
saved. The composition root permits restart only when workflows, audio,
provider validation, and local-model work are idle, Settings are closed, and
no unsaved draft or result is open. Input is blocked during handoff.

Settings RPC exposes only explicit update status and actions. The QML home
pill shows availability and offers manual installation. Downloads, receipts,
and a failed-version marker live in `%LOCALAPPDATA%\Clarify\updates`; the latest
verified previous executable remains beside the installation. Old owned cache
attempts are pruned after 24 hours. Profiles and model data are outside this
boundary.

| Data | Location | Content |
| --- | --- | --- |
| Settings | `%APPDATA%\Clarify\config.json` | Provider endpoints, models, selections, and UI preferences; no API keys |
| Provider secrets | `%APPDATA%\Clarify\secrets.dpapi.json` | Current-user DPAPI ciphertext keyed by provider |
| ChatGPT credentials | `%APPDATA%\Clarify\chatgpt-secrets.dpapi.json` | Current-user DPAPI; isolated from provider-key writes |
| Usage stats | `%APPDATA%\Clarify\usage_stats.json` | Counts, durations, model identifiers, and estimates; no transcript text |
| Dictionary and snippets | `%APPDATA%\Clarify\dictionary.json` | Versioned local terms, aliases, and bounded replacement rules; no credentials or usage events |
| Working audio | `%APPDATA%\Clarify\clarify-recording-*.wav` | One unique session-owned file, deleted after the provider no longer needs it |

On macOS and Linux the data directory is `~/.clarify`. `CLARIFY_DATA_DIR`
selects a separate profile.

For API keys, documented environment variables (`GEMINI_API_KEY`, legacy
`API_KEY`, `OPENAI_API_KEY`, and `GROQ_API_KEY`) override the stored credential
for that process and are never persisted. Other settings retain the precedence
of persisted settings, then their environment defaults, then built-in defaults.

Recordings use session-owned temporary WAV files. A stopped desktop capture is
copied to the device-only `recording-recovery` directory before provider
finalization. Each copy appears as a normal History item with playback and
export. A failed item exposes retry directly. The desktop pill also offers
explicit retry for processing errors while detached audio is available. Pill
retries keep their result copied for manual paste because the saved window
handle cannot prove that the original text field is still selected. The pill
keeps a recovered-result message and Copy action until dismissal. Successful processing links the
audio to its text entry. History can reprocess the copy as a new operation with
the current route. These copies remain until explicit deletion and never enter
account text-history sync. Before a new microphone capture starts, Settings
must stop active playback and acknowledge the native playback lease. Cleanup must wait until no
provider, retry, or cancellation-Undo operation needs the audio. Process shutdown
and file cleanup are separate responsibilities; forced termination and cleanup
failures can leave artifacts. Do not promise secure deletion or assume a process
exit proves that audio was removed. The production lifecycle is implemented by
the Qt runtime and audio services, not the old Tk shutdown observers in `app.py`.

On Windows, a development host packaged with MSIX can redirect apparent AppData
paths into its virtual profile. Launch the installed app through Explorer and
verify the physical profile when investigating missing settings or models.
`scripts/deploy.ps1` uses this launch path and refuses to replace an app with an
active SoX recorder. Never merge, reset, or delete user profiles merely because
one launch context appears empty.

## Packaging

PyInstaller creates a one-file Windows executable containing the Python runtime,
PySide6/Qt Quick modules, native file-import assets, the complete Electron shell,
immutable distribution policy, and the vendored SoX runtime. The build verifies
that the embedded desktop manifest matches every renderer and native runtime
file. `.env` is
never bundled. End-user provider settings are read from the user data directory.

The staged distribution workflow signs the executable, embeds it in a per-user
WiX MSI, signs that MSI and a release-manifest CAB, verifies the pinned
publisher, emits checksums, and creates GitHub provenance attestations. Public
enablement remains gated as documented in
[Windows distribution security](windows-distribution.md). The local-ASR
runtime and model are deliberately excluded from this one-file application.
The current PyInstaller command includes the pinned Local ASR manifest and
license notices in the executable payload; the maintainer harness remains
source-only. This bundled definition does not claim that the runtime/model are
installed, that a Windows sidecar has run, or that the offline/manual #23 gates
are green.

The GitHub release workflow builds on a Windows runner and publishes the
executable plus a SHA-256 checksum. `scripts/deploy.ps1` is a maintainer tool for
updating an existing local installation from WSL; contributors normally use
`scripts/build.ps1`.

## Validation ownership

See [validation and delivery](ci-delivery.md). `tests/policy/test_import_layers.py`
enforces the layer boundaries described above.
