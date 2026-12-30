# Clarify privacy notice

Source notice updated: 30 December 2026. Deployment of this source is a separate step.

Clarify is an open-source app maintained by João Victor Maynard Mota. This
notice describes the optional account service at `clarify-api.victormaynard.com`
and the Clarify desktop and iOS clients. Self-hosted services have their own
operators and policies.

## Choose how to process your audio

- Desktop local inference processes audio on the computer. It does not silently
  switch to a cloud provider. Signing in does not change this route.
- A personal provider key sends audio or text directly to the selected provider.
  The Clarify account service does not receive this processing input.
- A connected eligible ChatGPT subscription can rewrite, translate or refine text.
  Source text, instructions and applied vocabulary or snippets go directly to
  OpenAI. This route sends no audio and grants no access to conversations or memories.
- OpenCode runs on the user's computer with a separate local configuration. Its
  selected free provider receives the text needed for that operation. Free access
  has provider limits. A refusal does not select a paid provider automatically.
- On iPhone, processing uses an explicitly paired computer. The computer uses its
  own models and provider settings. Computer history stays on the iPhone and does
  not synchronize with a Clarify account. Optional on-device Apple speech source
  remains disabled until native acceptance.
- Clarify-funded transcription and text processing are retired. Legacy endpoints
  reject requests with an update-required error before reading processing input
  or calling a provider. An account alone does not enable mobile processing.

Signing in automatically synchronizes the account dictionary and new account
transcriptions, including their original and revised text, timestamp and source
device. An offline copy remains on each signed-in device. Pre-upgrade history,
transcriptions made without an account, guest snippets and personal provider keys
remain on the original device and are not uploaded. Snippets created while signed
in synchronize with that account. Guest snippets are not imported automatically. Choose Continue without an
account to keep vocabulary and history local. Earlier app versions do not
synchronize history.

## iPhone keyboard typing

The Clarify keyboard corrects and suggests words on the iPhone. It reads the
text near the cursor for this purpose and keeps it only in memory. Typing sends
nothing over the network. Text leaves the keyboard only when you dictate or run
an action on text that you selected.

Personalize suggestions is off until you turn it on. While it is on, the keyboard
counts dictionary words and word pairs that you type again. It keeps at most 384
counts in a file on this iPhone, and does not synchronize them. It counts nothing
in password, code, email, web address, search and number fields, or in fields
where the app turns correction off. Clear learning data deletes the file. Turning the
setting off deletes it too.

## Optional dictation counts

**Share usage data** is off by default. You can turn it on or off in the
privacy settings on each device, with or without an account. This choice is
independent of saving history. Enabling it does not send earlier activity.
If you enabled sharing in a test build that used the relay, sharing starts
off again. Turn it on only if you accept direct reporting to Railway.

While sharing is on, Clarify groups counts in memory. It sends a batch about
once a minute over HTTPS to `clarify-api.victormaynard.com/v1/metrics/dictation`.
The iPhone can send it sooner when the app goes into the background.
Each batch describes one system and one model category. The iPhone reports
its processing mode. Desktop groups unrecognized models by local or remote use.

The counters cover completed, failed and canceled dictations. For completed
dictations, the app groups the wait after recording into four ranges, from
less than one second to ten seconds or more. Desktop also counts successful,
failed and canceled speech model installations. No audio, text, exact timings,
account, cookie, device ID, custom model name or provider key is sent.

The app keeps the UTC date of the last accepted batch with a completed
dictation. A flag marks the first such report of the day and month. This
lets us estimate active installations. A person with multiple devices
can count more than once. Failed reports are dropped. Turning sharing off
discards pending counts. Past contributions cannot be isolated for deletion.

Railway hosts the API. Before Clarify processes each request, Railway logs
your IP address, the request time, path, status and user agent. Both apps use
the same user agent, `Clarify`. [Railway retains these technical logs for up to
90 days](https://station.railway.com/questions/can-http-request-logging-be-disabled-or-30c1f581).
These logs can identify a connection. On iPhone, we treat them as potentially
linked diagnostic data for service operation. We do not use IP addresses to
measure activity, infer location or track users. Turning off sharing stops new
reports. It does not erase existing network logs.

Clarify strips network identifiers before counting. It does not record
individual usage events or link the totals to accounts or network logs.
It stores daily totals by system and model for the current UTC month and
the two previous months. It keeps global one-minute totals for about 30
minutes to detect slow responses and failures.

## Paired computer access

The camera reads a one-use QR inside the iOS app. This code expires after five
minutes. The app uses it to obtain its own revocable device credential. The
credential and trusted computer routes remain in the containing app's Keychain;
they are not shared with JavaScript or the keyboard extension. The computer's
private TLS identity uses the desktop credential store. Its local database stores
paired-device names, token hashes and operation metadata. Result text remains in
a bounded memory cache and is discarded when the host stops.

Desktop access is off until you enable it. Startup access needs a separate
explicit choice. You can revoke a paired device or stop access in General
settings. The direct LAN route requires the devices to share a reachable local
network and uses the certificate fingerprint supplied by the QR. An unavailable
computer does not silently switch processing to the hosted service. Temporary
audio is removed after normal processing; a crash or forced shutdown can leave
files until they are removed. Deleting the executable does not delete the profile.

When a remote relay is configured, it forwards encrypted traffic between the
iPhone and computer. The TLS session ends at the computer. The relay receives no
audio, text or device credential in plaintext. Its operator can see network
addresses, the computer's public certificate and route, connection times and
traffic volume. The included relay saves aggregate monthly byte-budget counters;
it does not save device credentials, desktop certificates, audio or text.
This optional TLS relay does not require a Clarify account. It remains disabled
in builds without a configured relay service.

New internet connections use WebRTC, directly when possible or through a TURN
relay. A verified Clarify account authorizes signaling and short-lived relay
access. Device credentials still authorize processing. Trusted pairing saves the
computer's public key; signaling cannot replace it. The signaling operator stores
bounded host enrollment and revocation metadata. Audio and text travel inside the
encrypted peer connection. The TURN operator can see network addresses, connection
times and traffic volume. Account sessions stay in native code, outside the
hidden transport page and keyboard extension. The desktop does not create Cloudflare
tunnels.
Internet access stays disabled without an operator-configured signaling endpoint.

## Account information and security

The service stores the email address, verified account status, sessions,
account dictionary, account snippets, action definitions, synchronized history
and synced meetings.
Historical processing and funding records remain for accounting; new processing
does not consume a Clarify inference allocation.
Resend delivers the email codes. Enter the code in the app; the email does not
require a browser link. Codes expire after 10 minutes. Sessions expire after
14 days and can be revoked by signing out.

You can also sign in or create an account with Google, Microsoft or GitHub.
The selected provider receives the sign-in request in your system browser.
Clarify receives the provider account identifier, email address and basic
profile information needed to identify the account. Clarify does not receive
your provider password and does not request access to repositories, files or
contacts. Provider access tokens are not stored. The Clarify session stays in
the client's credential store; it does not appear in browser callback URLs.
An email address that the provider has not verified requires an email code.
Accounts with the same email address are not linked automatically.

The separate ChatGPT plan connection stores the verified OpenAI account
identifier, email, client registration, host identifier, and OAuth credentials
in a separate `chatgpt-secrets` desktop credential store. Windows protects this
record with current-user DPAPI. Linux and macOS use an owner-restricted file. Tokens are not sent to the Clarify account service or Settings web
interface. Signing out clears the selected connection's tokens and attempts to
revoke its renewable session. If revocation cannot be confirmed, disconnect the
app in ChatGPT settings. Retained account registrations allow later sign-in;
signing out does not delete the OpenAI account.

To prevent abuse, the service stores hashes derived from IP addresses or account
IDs, plus request counters and expiry times for rate-limit windows. These IP and
account rate-limit records expire within two hours. Periodic cleanup removes
expired records.

The service uses HTTPS and a private PostgreSQL database hosted on Railway.
Snippet triggers are replaced after recognition and before optional rewriting.
Applied saved text is sent to the rewrite provider as part of the source message;
the model can adjust its wording and formatting. Only enabled trigger phrases
can be sent as recognition or vocabulary hints. A standalone trigger inserts its
exact saved text without a rewrite request. Substituted text can appear in
synchronized transcription history; the original recognized transcript is retained.

Authorized service operators can access server data; dictionary, snippet and history sync are not
end-to-end encrypted. Windows protects stored keys and account sessions with
current-user DPAPI. iOS stores credentials in Keychain. Linux and macOS use
owner-restricted files that contain plaintext credentials.

## Retention and deletion

Desktop dictation keeps stopped recordings in the profile's
`recording-recovery` folder, including failed processing attempts. History lists
these recordings even when text history is disabled. They remain until you delete
the corresponding History item. They do not synchronize with account history. Retry sends
the selected audio through the current personal provider settings as a new
request. Cancelled recordings are not added. A crash during capture, before the
local copy is saved, can leave only the working file. History can also find
remaining working files after processing ends or the app restarts. A full disk
can prevent either copy from being saved.

Desktop Meetings transcribes microphone audio on your computer. When you select
system audio, it also transcribes sound from apps on Windows and macOS 14.2 or
later. On macOS, the system audio permission covers audio only.
Clarify does not save meeting audio. It saves titles, notes, transcripts and
summaries in the local profile. You can delete them from Meetings. Meetings
sync when you sign in to a Clarify account.

The meeting assistant uses the transcript, notes and earlier chat. You can turn
on **Include a screenshot** for a saved prompt with a shortcut. It is
off by default. Each time you use that shortcut while recording or paused,
Clarify captures the display under the pointer and excludes its own windows.
The image can include private details from other apps. Typed questions and
clicks on saved prompts do not capture the screen.

A local assistant processes the image on this computer. For a cloud assistant,
Clarify asks for permission before it first sends screenshots to that service.
The selected provider receives the image with the question. Clarify does not
save or sync the image. The saved answer can include details from the image.

If you leave the title blank, Clarify can add a title after about three minutes
of recording. It waits until the transcript has enough text. When you stop
recording, Clarify checks the title against the finished meeting or adds a
title if the meeting was short. If you edit or clear the title, Clarify stops
naming that meeting.

To name a meeting, Clarify sends excerpts from your notes and transcript to
the text model you configured on this computer. It includes the provisional
title when it checks it. If the model is unavailable, Clarify keeps the
provisional title or uses a short phrase from your notes or transcript.
If you request a summary, Clarify sends your notes and transcript to the same
local model.

When speaker labels are enabled, Clarify analyzes voices on the device. It
saves the labels and names you assign with the transcript. It does not save
voiceprints or use the names to identify people in other meetings.
On Mac, when the local speaker comparison model is installed, Clarify can
compare clean system speech to keep a speaker's label after a long gap.
The comparison vectors stay on the device, in memory, until the active
meeting ends. This includes time spent paused.

If you enable overlap recovery on Mac, Clarify keeps up to two short
excerpts of system audio in the queue at a time, including the one it is
processing. It can compare recovered
speech with nearby clean speech to match speaker labels in the same meeting.
Audio and voice vectors stay in memory and are released when processing ends.
Clarify saves recovered text and any supported labels alongside the original
transcript.

When you sign in to a Clarify account, Desktop Meetings syncs with that
account, like account history. There is no separate setting. A synced meeting
contains its title, notes, generated notes and transcript with times and
speaker names. Clarify also syncs whether you edited the title. Audio is not
sent. The account service stores synced meetings in your account, and they
travel over HTTPS. Meetings on the computer, including those
recorded while signed out, sync with the account you sign in to. Your other
signed-in computers receive them. Deleting a meeting removes it from your account
and your other computers; the computer that recorded it keeps its copy when you
delete it elsewhere. When you sign out, meetings received from that account are
hidden. Account deletion removes them from the service and this computer. An AI
app that you connect through MCP can read the synced meetings on that computer.

iPhone stopped recordings remain in the app's private Application Support
storage until explicit deletion from a History item in Dictation. Audio is excluded from device
backup and is not synchronized with account history or shared with the keyboard.
Reprocess uses the paired computer as a new request. Clearing
text history does not delete recordings. An interrupted capture or a failed
storage move can leave a working clip in temporary storage; recovery can list
that clip while it remains available. iOS can remove temporary storage, and a
forced termination during capture can leave an incomplete recording.

Playback and audio export read the local recording. Undo AI edit changes the
text shown on this device to the original transcription; it leaves the account's
stored text unchanged. Deleting an item removes its local audio and deletes its
text under the existing local or account history policy. Clearing text history
leaves local audio as items that can still be played, exported or retried.

Desktop maintainer experiments can explicitly enable local benchmark audio
collection. It is disabled by default and separate from account history. When
enabled, normal stopped recordings retain a local WAV copy, limited to 64 MiB
per clip and 256 MiB in total. The next app start or archive access removes
copies older than seven days; removal cannot run while the app is closed.
These copies do not synchronize or upload automatically. A separate explicit
benchmark command can send selected copies to the configured test provider.

Computer processing uses temporary audio files removed after normal processing.
A crash or forced shutdown can leave temporary files. The computer keeps a bounded
in-memory result cache and durable operation metadata for duplicate and cancelled
request handling. The account service receives no new inference uploads. Historical
server processing caches and operation records retain their existing cleanup policy.
Synchronized account history is stored separately until you delete entries,
clear account history, or delete the account. Deletion removes stored transcript
text and retains only a record identifier and synchronization revision so an
offline device cannot restore a known deleted entry. Account deletion removes
these synchronization records too. Local caches preserve pending changes when
offline and synchronize automatically when the app can reach the service.
Monthly aggregate budget counters are retained for accounting and abuse control.
Weekly accounting records remain for financial reconciliation. Account deletion
detaches them from the account. Financial records do not contain transcript text.
Application logs exclude audio, transcripts, credentials and request headers.
Hosting and provider services can retain their own connection and usage metadata.

Use the account controls in Settings / Ajustes to delete the account and confirm.
This removes the account, synchronized dictionary and snippets, synchronized history and its local
cache on the device performing deletion, clears processing text and content
hashes, and detaches processing accounting records. It does not erase guest or
pre-upgrade local history. Clear local history separately in the app. Daily database
backups can retain deleted data for up to six days before rotation. Restoring
a backup requires reapplying subsequent deletion requests.

## External services and contact

The public financial page shows amounts, dates and neutral movement categories.
It excludes account and donor names, email addresses, operator references,
payment identifiers and bank details. Stripe is not connected. A future
read-only Stripe connection can publish normalized balances and movements,
separated by currency. It does not expose a private dashboard or API key. A
verified payment link, if enabled later, opens Stripe's own payment page.

Provider terms apply to data sent to them. Groq can retain request data for
reliability and abuse investigations under its own policy; do not assume that
deleting a Clarify account deletes provider records. Read
[Groq's data policy](https://console.groq.com/docs/your-data),
[Railway's privacy policy](https://railway.com/legal/privacy), and
[Resend's privacy policy](https://resend.com/legal/privacy-policy).
Social sign-in also follows the selected provider's privacy policy:
[Google](https://policies.google.com/privacy),
[Microsoft](https://privacy.microsoft.com/privacystatement), or
[GitHub](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement).
Personal-key providers and custom endpoints have their own terms.
ChatGPT plan processing follows the connected account's OpenAI terms and
settings. Requests set `store: false`; this does not promise that OpenAI retains
no connection or usage data. Review the
[ChatGPT plan integration guide](https://developers.openai.com/siwc/token-sharing-open-source).

For privacy requests, contact the maintainer through the links on
[the maintainer's profile](https://github.com/jvictormaynard). Establish a
private channel before sharing account details. Do not post email codes,
provider keys, recordings or private transcripts in public issues.
