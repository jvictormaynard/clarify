# Desktop design system

The React/Electron desktop window uses Clarify's own black-and-white system:
neutral grays, ink-colored primary actions and one Clarify blue for signals. It
follows the system light or dark appearance. Shared React controls retain their
existing focus, keyboard, bridge and lifecycle owners. Its workspace includes dictation, style, text actions, dictionary,
snippets and history. Application preferences and account access use a Settings
dialog. The dock and quick menus use their existing compact React styles. The native
file-import panel retains its Qt/QML theme. Mobile and the server are outside this system.

## Required use

This guide is the sole visual specification for React/Electron desktop pages and
controls, including new pages. Read it before any desktop visual change. Apply
the standard within authorized UI work even when the request has no prior
conversation or does not repeat the style requirement. Routine work that follows
this standard does not need another style approval.

Follow the [Emil workflows in Clarify UI](../.agents/skills/clarify-ui/SKILL.md#emil-workflows)
for design, implementation, and review. Use these workflows with the shared
desktop controls, tokens, and native shell rules in this guide.

Every React surface follows this guide, including separate windows such as the
meeting window. Never write a feature tablist, select or radio card: use
`SettingsTabs`, `Picker`, `Switch` and `Notice`. `npm run lint:ui` rejects
`role="tab"`, `role="tablist"` and a native `select` outside
`components/primitives/`. Why: the meeting window kept its own tabs and tokens
after the redesign, because the rule named only pages.
<!-- 2026-12-06: "The tabs button are not the ones we have in the clarify configuration page… Maybe not even the same components" -->

Inspect the current tokens, shared controls and an existing page for the same
type of content before editing. Compose new pages from those owners. Matching
colors in separate page controls is not sufficient. Keep visual metrics here;
update the shared implementation and this guide together when the standard
changes. Do not create another style guide or copy the metrics into `AGENTS.md`.

The pill and quick menus have one React/Electron implementation. Qt/QML owns
only the native file-import panel and its dark theme. The panel shows the
audio destination above the route controls. Choose files is the main action
until the user selects files. Then Transcribe becomes the main action.
Preserve passive pill
focus and the native input ownership contracts.

## Source reference

Clarify's design system is its own. It no longer follows the Wispr Flow layout.
The design method comes from Emil Kowalski's design-engineering skills in
`.agents/skills/`: motion decided by frequency, strong ease-out curves, press
feedback, origin-aware popovers and reduced motion.

Base UI controls and the original T3-derived implementation retain their source
notices. The system UI font is used first. The bundled Inter variable font, under the SIL
Open Font License, is the fallback. Exact provenance is in
`desktop/licenses/source-components.json`. No remote font is loaded.

## Tokens and typography

`shared/ui-colors.json` owns the semantic dark and light colors shared by
desktop and mobile. Mobile reads it directly. `npm run colors:sync` in
`desktop/` generates `styles/shared-colors.css`; do not edit that output.
`desktop/src/styles/tokens.css` maps the shared roles and owns desktop surfaces,
effects and geometry. Native mobile keeps its existing surface and contrast choices.
Earlier `--color-*`
names remain aliases for page styles. Do not create a second palette in a page.
`styles.css` maps the semantic roles into Tailwind utilities. Document defaults
use the base layer, shared and feature layouts use the components layer, and
primitive utilities provide the final control states.

| Role | Value or rule |
| --- | --- |
| Themes | Light by default; dark follows `prefers-color-scheme`; `data-theme` forces one (the dictation pill is always dark) |
| Surfaces, back to front | Light: chrome `#f4f4f5`, panel and cards `#ffffff`, sunken `#f7f7f8`. Dark: chrome `#000000`, panel `#0c0c0d`, cards `#141416`, popovers `#1b1b1e` |
| Main text | `#0a0a0a` light / `#fafafa` dark |
| Muted text / placeholder | `#a3a3a3` |
| Primary action | Ink: `--primary` is the text color (black in light, white in dark) |
| Brand blue | `--brand` `oklch(0.571 0.21 264)` (0.65 lightness in dark) for focus, selected icons, switches that are on, links and the dictation card |
| Focus / error | Brand blue / `#c9302c` light, `#f87171` dark |
| Border / subtle divider / input border | White at 7% / 5% / 10% |
| Sidebar / hover / selection | Window chrome / ink at 5% / a raised panel-colored chip with `--shadow-selected` |
| Typography | System UI (SF Pro on macOS, Segoe UI Variable on Windows, bundled Inter as fallback); body 14/20, metadata 13/20; workspace and Settings titles 30/36 at 700 with -0.035em tracking and a 14/21 subtitle; dialog titles 22/28 at 600 |
| Geometry | 36 px inputs and normal buttons; 8 px controls; 14 px cards (`--radius-card`), 16 px content panel (`--radius-panel`); 16 px dialogs |
| Window | 216 px sidebar, 256 px maximized, 60 px collapsed; 44 px header |
| Content | Raised panel with `--shadow-panel`; padding 36/40 px; max content width max(800 px, 50vw) |
| Forms | 14 px/600 section titles outside the card; 56 px minimum rows; 14 px/500 row labels; 13 px descriptions; free-text fields in a two-column row are at least 288 px wide |
| Row descriptions | 18 px line height; balanced wrapping; 672 px maximum |
| Navigation | 12 px outer inset; 38 px rows with 9/12 px padding and a 4 px gap, 18 px icons; 14/20 type at weight 500 |
| Menus | 28 px minimum row height from 640 px; 32 px below; 16/18 px icons |
| Scrollbars | 6 px; foreground at 8%, 12% on hover; 3 px radius |
| Advanced disclosure | 40 px minimum trigger; 12 px/500 muted label; 14 px chevron; 6 px gap; 12/16 px side padding |
| Spacing | 4, 8, 12, 16, 20, 24 and 32 px |
| Motion | Press 150 ms to scale 0.97, release in 100 ms, hover tones 150 ms ease; popovers 160 ms from scale 0.96; dialogs 220 ms from scale 0.96; tab indicator 180 ms; switches 100/150 ms; immediate page navigation |

The root font size is 16 px so rem-based control geometry remains predictable. Shared
controls have one desktop size in every window: `styles.css` sets the `sm`
breakpoint to 0, so a narrow window such as the 540 px meeting window never
gets the control kit's phone text sizes or bottom-sheet dialogs. Do not add
viewport breakpoints to control sizes; use `pointer-coarse:` for touch.
The body uses the system UI font at 14/20. Page titles use 30/36 at weight
700 with -0.035em tracking in the workspace and in Settings.
Use monospace for captured keybindings, versions and technical metadata. Error and warning
states need text as well as color. Lucide supplies shared icons.

Use semantic roles for surfaces, text, borders and states. Each surface layer is
a little lighter than the one behind it: chrome, panel, card, popover. Do not put
a card directly on the chrome, and do not use translucent card mixes. Cards use
`--card`, `--border` and `--shadow-card` (a 1 px top highlight and a soft drop). `--muted` and `--accent` provide the shared selection and hover
tones. Use `--primary` for the main action in its context and `--ring` for focus.
Use `--destructive` for destructive actions and errors, and `--success` for
success feedback. Do not replace these roles with page-specific color values.
Provider brand colors remain within their brand controls.

Use color sparingly. Black and white carry the hierarchy; blue marks only what
is active, focused or on. Do not use blue for a primary button.

## Motion

Motion follows Emil Kowalski's design-engineering rules in
[`emil-design-eng`](../.agents/skills/emil-design-eng/SKILL.md). Motion is
feedback, not decoration. `styles/tokens.css` owns every timing and curve below.
Use the tokens; do not write a duration, curve or press scale in a page.

| Token | Value | Use |
| --- | --- | --- |
| `--ease-out` | `cubic-bezier(0.23, 1, 0.32, 1)` | Entry, exit and press feedback |
| `--ease-in-out` | `cubic-bezier(0.77, 0, 0.175, 1)` | An element that moves on screen |
| `--ease-drawer` | `cubic-bezier(0.32, 0.72, 0, 1)` | Sheets and drawers |
| `--duration-press` / `--press-scale` | 150 ms / 0.97 | Pressed buttons |
| `--duration-release` | 100 ms | Button release |
| `--duration-tab` | 180 ms | Tab indicator after a pointer selection |
| `--duration-hover` | 150 ms, `ease` | Hover and selected tones |
| `--duration-popover` | 160 ms | Menus, pickers and tooltips |
| `--duration-dialog` | 220 ms | Dialogs and their backdrops |

Decide by frequency first:

- An action that the user does many times each day, or starts from the keyboard,
  has no animation. Page navigation, shortcut capture and list keyboard focus
  change immediately.
- Hover and selection change color only, over `--duration-hover`.
- Occasional surfaces (menus, pickers, dialogs, disclosures, tabs) animate with
  `--ease-out`. Never use `ease-in` for interface motion.
- Rare moments (onboarding steps, success confetti) can add delight.

Shared buttons scale to `--press-scale` under the pointer and return with
`--ease-out`. Full rows, keyboard actions and disabled or busy buttons stay still. Sidebar rows scale to 0.98.
Anchored popups use the `popover-motion` utility in `styles/primitives.css`. They
fade and scale from 0.96 at Base UI's `--transform-origin`, so they grow from
their trigger. Exit takes 110 ms. Dialogs are not anchored: they scale from 0.96
at the center, and their backdrops fade with them. Nothing appears from scale 0.
Pointer selection moves the tab underline over 180 ms. Keyboard selection and
reduced motion update it immediately. Tab labels stay on one line. Icon swaps, such as Copy to Check, cross-fade with a 2 px blur and a
0.8 scale. Switch tracks change over 100 ms and thumbs travel over 150 ms with
`--interaction-spring-ease`.

**An auto-dismiss timer shows only a bar that drains from full to empty. It
never shows a seconds label.** Why: a number pulls the eye, for example during
a call.
<!-- 2026-12-06: "I dont think a label is necessary, just a 'progress bar', but reverted" -->

Use CSS transitions, not keyframes, for state that the user can interrupt.
Animate only `transform`, `scale`, `opacity`, `filter` and colors. Keep Base UI's
lifecycle attributes on the animated popup so close transitions finish before it
unmounts. Reduced motion removes movement and scale; state changes stay visible.
Keep the existing Clarify surface colors, glass effects, focus rings and draft guards.
Static reference inspection does not prove every runtime or native interaction.

## Component ownership and design decisions

These rules adapt T3 Code's [Web UI guidance](https://github.com/pingdotgg/t3code/blob/e8bfabaa398f98031bf09c0f1496225e38365cbf/docs/internals/web-ui.md)
and [component ownership and performance guidance](https://github.com/pingdotgg/t3code/blob/e8bfabaa398f98031bf09c0f1496225e38365cbf/AGENTS.md#taste).
The existing T3 MIT notice is in `desktop/licenses/t3code-MIT.txt`.
Clarify's geometry, CSS layers, native focus contracts and motion values in this
document remain authoritative. Keep the current React memoization patterns;
T3's compiler-specific rules do not apply to Clarify.

- Search the facade, primitives and an existing page before adding a control.
  Shared controls own their appearance. Select a `variant` or `size`; add a
  reusable treatment there when no option fits. Put placement and surrounding
  spacing on the parent. A feature-specific treatment stays with its feature.
- Compose shared parts instead of copying markup and classes. Extend existing
  search, library, disclosure and dialog owners before adding another pattern.
  Keep state, draft handling and commands with their existing controller.
- Use the existing typography, spacing and semantic roles. Keep a clear primary
  action, quiet secondary actions and visible state. Add borders, cards, icons
  and motion only when they explain grouping, action or state. Follow the task
  navigation defined here; do not add navigation for unsupported features.
- **Chat and assistant surfaces (composers, their cards and card headers) show
  no decorative mark: never an AI sparkle and never the Clarify logo. An icon
  appears only inside a button, for that button's action.**
  Why: a mark adds noise and says nothing about state or action.
  Lint blocks `Sparkles` in `src/meetings/`.
  <!-- 2026-12-06: "Remove that ai icon. instead, use clarify icon", then "remove the clarify icons, actually." -->
- **A card or dialog never has a header that only repeats where the user
  already is. When a card holds a question, the question is its heading.**
  Why: a repeated title takes space and attention and gives no new information.
  <!-- 2026-12-06: "Why this this dialog has this assistente de reuniao heading? it does not add anything" -->
- Keep keyboard operation, accessible names, focus return and reduced motion.
  Check empty, loading, disabled, error, long-content and translated states where
  applicable. Verify the full flow in its real container, including cancel and undo.
- Bound list and payload work. Keep paged history, debounced search and deferred
  detail loading. Avoid continuous decorative repainting. Measure a performance
  problem before adding caches or abstractions; do not replace existing guide
  artwork or animations as part of unrelated work.

`npm run lint:ui` in `desktop/` checks control restyling, Tailwind colors and
arbitrary visual values, static inline styling, Base UI import boundaries, shared-color synchronization,
and literal colors in application CSS. `npm run typecheck` runs it too, so the
existing `settings_unit` CI task enforces the policy. The lint fixtures check
that rejected and permitted patterns still work.

The lint contracts name existing feature-owned CSS classes. Additions need a
clear owner and a reason; do not widen contracts or suppress rules to pass a
check. Unstyled disclosure parts accept feature styling. Native titlebar controls
retain their own scoped contract. Runtime meters, waveform timing, native input
style forwarding and pill positioning have narrow inline-style exceptions. Flags and provider marks retain fixed SVG colors.
The CSS check permits literals only in the palette, generated shared colors,
provider branding and the existing guide/phone illustration files. Keep those
exceptions confined to their existing purpose. Lint does not judge hierarchy,
CSS overrides through allowed feature classes, or usability; rendered review does.

## Reusable controls

`components/primitives/` contains the reusable Base UI components. Their
composition, Tailwind variants, `data-slot` names and state attributes form the
common control layer. Keep Base UI imports there rather than rebuilding keyboard,
focus, disabled or popup behavior in feature pages. `lib/utils.ts` merges
conditional utilities and resolves conflicting Tailwind classes.

Pages use the feature-facing facade in `components/ui.tsx`:

- `Button`: outline (`default`), `primary`, `ghost`, `quiet` and inline (`text`)
  actions, default button type, loading state and disabled handling. `quiet` is a
  muted ghost for secondary row tools, such as edit, remove and restore. It
  turns to the foreground color on hover. Use `size="icon"` for a 36 px square
  icon button. Use `size="inline-icon"` (24 px, 14 px icon, 44 px
  on touch) for a tool under a line of body text, such as Copy under an answer. Give every icon button an accessible name and a `title`.
  `danger` is a filled red button (`--destructive-solid`, white text) for the
  one action that ends a live session, such as End meeting. It never shares
  the look of the reversible action beside it, such as Pause. Use at most one
  per group; delete and clear confirmations keep the outline `destructive`.
  An options menu trigger is a square `quiet` icon button with the vertical
  `MoreVertical` icon: 36 px (`size="icon"`) in headers and rows, 30 px
  (`history-icon`) in history rows. Never use horizontal dots for a menu.
- `Input` and `TextArea`: styled shells around native editable controls. Preserve
  native events, input type, refs, form submission and accessible descriptions.
- `Row` and `Field`: associated labels and help text, with aligned controls.
- `Switch` and `Toggle`: labeled binary state, using the shared switch primitive.
- `Section`: a quiet heading outside a grouped panel with internal dividers.
  Use `grouped={false}` for standalone multiline editors and their help or actions.
  These fields have no outer card. Their edges align with the edges of grouped
  cards, and buttons in them keep their content width. Keep the textarea's
  own input border and focus state. `TextArea` also supports `unstyled` when a
  surrounding composer owns the field border and focus state.
  Use one level of grouping. Never put a `Section`, card or bordered list inside
  another `Section` panel or a disclosure in one. A related list, such as paired
  phones, is a sibling `Section` with one `Row` per item and a `Notice` when it
  is empty. Nested cards repeat borders and padding and hide which surface owns
  the content.
  A detail view, such as an editor or a document, has no cards. Put its status
  on a line under the title, and show tab panel content directly on the page.
  Use a card only for a group of settings rows or a list; list pages keep their
  card. Why: each extra surface adds weight and hides what the view is about.
  <!-- 2026-12-06: "too many cards. Follow Emil's skills" -->
- `SettingsDisclosure`: the shared collapsible pattern for advanced rows inside
  a section, library entry, help text or history comparison. Use its full-width
  trigger, Lucide chevron and shared Base UI
  collapsible panel instead of the browser's native disclosure marker. The
  chevron rotates in 150 ms; panel height changes in 200 ms. Reduced motion
  removes both transitions. Keep the panel mounted while closed to preserve
  existing input and operation lifetimes. History comparisons mount on expansion
  and unmount after collapse, so closed entries do not fetch text. Enter and Space
  toggle the control. Do not use native `details` or separate disclosure buttons.
- `Notice`: a status sentence with its optional next step inside a `Section`.
  It uses the row padding and divider. The text is on the left and the action
  is on the right. Use it for missing setup, unavailable data, pending choices
  and a one-sentence explanation of a command, such as Clear history.
  Use a `text` Button for navigation and an outline Button for a retry.
  Do not put a bare `div` with a hint and a button inside a section.
- `EmptyState`: the shared empty, no-result and first-use state for lists and
  panels. Use a 52 px icon tile, an optional short title and one sentence
  of guidance. The optional `scene` replaces the tile with local artwork
  for first use. Omit the photo in short windows and search results. Use `bordered` when it replaces a whole list or panel. Use
  `SearchX` as the icon for a filtered list with no results. Do not repeat the
  page's primary action inside it.
- `Confirm`: controlled modal dialog with title, description and explicit actions.
- `Picker`: searchable combobox with stable option IDs, keyboard selection,
  selected state, refresh, empty state and focus return.

## Settings page composition

Use `SettingsPage.Root` and `Body` when a settings page needs to keep controls
outside the scrolling content. `Body` and the `SettingsTabs` panel scroll by
themselves. Their focus padding and scrollbar lane sit outside the column, so
their cards align with the page heading and the tab rule. When the tabs do not
fit, the edge that hides a tab fades; keyboard focus removes the fade. Keep the shell header and navigation. Use
`Intro` for a brief instruction only when it helps users complete the task.
Models and services lists the current model and status for each task. Open a
task to edit it. Back restores focus to that task. Local models opens the
speech picker and the speed check directly. Cloud services contains API keys and provider sign-in.
Local Whisper setup links go directly to Local models. If an API key is pending, the footer names the service and
offers validation. Closing the window never validates a key.

Put connection status, recovery and advanced options beside the control they
affect. Show a default or recommendation only when the product supplies one.
Keep local and cloud processing choices clear. Group related inputs in one
`Section` and reveal optional details when users need them.

The Settings dialog owns its save/discard footer and draft guards. A self-contained
form can use `SettingsPage.Actions` outside `Body` for pending changes. Show it
only while it has an action to offer. Do not repeat the current setup in a
persistent footer.

Controls in settings rows share one column edge. A dropdown is 224 px wide and
grows to the 288 px text-field width only when its value needs the space, so
model names do not truncate. Do not size a row control to its content.

Show a recovery action, such as Refresh actions in the action editor, only with
the problem it solves, next to the message that explains that problem. A
recovery action that is always visible competes with the task.

Help that belongs to one card stays inside that card behind a divider. Do not
draw a second bordered box inside a card.

Use the shared loading state for actions such as Refresh. Loading keeps
keyboard focus on the control, exposes its busy state, and blocks repeat
activation. Use native `disabled` when an action is unavailable. Verify the
actions and focus in the real shell at normal and compact sizes.

`components/settings-navigation.tsx` renders grouped page buttons from the shared
button styles. Navigation remains available while a preference, refresh, or
text save is pending. The sidebar starts with Home and uses direct task
navigation without a global search or search shortcuts. Actions and libraries remain visible for managed accounts. Dropdowns and libraries keep their local filters.
Dialogs and dropdowns retain their own keyboard handling.

`components/titlebar.tsx` owns the native drag region, identity and page context.
On macOS the window uses the native traffic lights at the system's default inset
(`titleBarStyle: hiddenInset`). The titlebar is 36 px so its controls center on the
lights, with 78 px reserved at the left. The meeting window hides its title bar
the same way: a 36 px drag strip in the page color keeps the traffic lights
clear, and the content starts 48 px from the top. A container that takes focus
only from code, to keep the place after an action, shows no focus ring; its
buttons and fields keep theirs. The chrome stays opaque: a translucent
sidebar material shows other windows through it and muddies the black-and-white
palette. Windows and Linux use
the drawn minimize, maximize and close controls. The Electron preload reports
`nativeTrafficLights`; browser fixtures do not, so they keep the drawn controls on
every host. Both close paths use the same unsaved-change guard. Page geometry belongs in
`styles/pages.css` and `styles/libraries.css`; window geometry belongs in
`styles/layout.css`. Reuse the facade instead of copying control styles.

## Settings organization

Name a choice for the user's situation, not for the mechanism behind it: write
"Virtual meeting", not "Microphone + system audio". Why: people know their
situation, not the audio routing.
<!-- 2026-12-06: "virtual meeting and in-person meeting" instead of the audio source options -->

Turn on a local quality improvement by default and show no option for it when it
degrades gracefully and keeps the original result, such as meeting overlap
recovery. Why: an option about a model detail asks for a decision the user
cannot judge.
<!-- 2026-12-06: "the recover overlapping speech should be the default, and not even display an option" -->

The sidebar shows task groups from `getNavigationGroups()`: Home, Library
(Dictionary and Snippets), Writing (Style and Actions) and Meetings. A group with
several pages shows them as tabs under its page header, and the sidebar reopens
the page last viewed in that group. Page IDs stay unchanged for preferences and
commands. Home retains the `history` PageId and the existing history owner. The
logo sits above the task groups. Settings and the dictation shortcut stay at
the bottom. The shortcut shows the current keys and opens the editor.
Account sits at the bottom of the Settings sidebar. The workspace sidebar can
collapse to a 60 px rail.

Home shows date-grouped history without shortcut, practice, microphone setup or
synchronization controls above it. The one exception is a problem that stops
dictation. Then Home shows a "Dictation needs attention" `Section` above the
history, with one `Row` per problem and the action that fixes it. Only the first
action is `primary`. After a repair, move focus to the next unresolved item.
The section stays still. Each problem disappears when it is fixed.
<!-- 2026-12-11: "if some settings are wrong, or not set up, should be extremely easy for the user to know what's up, and to fix it" -->
All workspace search controls use the shared PageSearch component. History
queries are debounced and keep cursor pagination; closing search clears its filter.
History search sits next to the page title. It stays open while the user
loads more results or inspects an entry. Clear transcript text lives in Settings → Data & Privacy and retains its
confirmation and account context. Each local calendar day has its own bordered list, with its date heading
above it and space between days. Date labels reuse the mobile formatter: localized
Today, then short month/day dates, with the year for older years. Use natural
capitalization, 15 px semibold type with a 22 px line height, and refresh Today at local midnight. Pagination extends the existing day list
instead of starting another one. When the list has at least 610 px of space, show time and device
in a separate column. In narrow lists and rows with audio controls, show both
below the transcript. Rows tint on hover only on devices that can hover.
Original text is muted; Result keeps the foreground color. A note above the
comparison, such as "The original and the result are the same", has a 12 px gap
before the Result heading. Correction follows the
comparison as a secondary action. Keep Copy visible. Show Delete
on hover or keyboard focus and always show it for coarse pointers. Both icons
share one toolbar and equal hit areas. Copy feedback changes the icon to a
checkmark for 1.8 seconds without adding visible text. Opening a
transcript uses the shared 200 ms accordion transition to reveal bounded Original
and Result previews and correction controls. Read more opens a scrollable full-text
view, which loads further text as the user scrolls. Do not add chunk-navigation
buttons, a copy-original action or a divider above these details. The main page
scrollbar sits next to the panel border; padding belongs inside the scroll area.
Never derive total usage
or WPM from a bounded history page.

Settings opens a 960 by 640 px dialog. Its 220 px sidebar contains the
title, search field and section buttons. Compact windows put the section
picker beside search. Each pane scrolls separately. Keep the dialog title
available to assistive technology and the close button at the top right.
Show the footer for pending changes or an unresolved close request.

Search matches translated control labels and section names. It ignores case
and accents. Enter opens the first result. Arrow Down moves to the result
list. Escape clears a search. Filtering keeps the current form mounted.
A model task shows its title and a link back to Models and services.

Dictation contains the microphone, recording controls and practice.
Shortcuts contains the recording and app shortcuts. App contains the interface
language, supported startup and update options, and version information.
Links to About open App. Devices contains iPhone pairing and download links.
Data & Privacy contains history controls and diagnostics.

Libraries and Actions share a title row with Info and a right-aligned Add button. Place the search field and
refresh button above the list. Search sits on the left and refresh on the right. Refresh
reloads stored rows and synchronizes account library changes without saving or
discarding library drafts. Actions uses
the existing catalog refresh and the same list card. A row whose name is a
button keeps the name text on the list's 16 px edge. The name and detail form one edit button in Dictionary and Snippets.
Keep the switch and removal button separate. Show up to three lines of a
snippet in the list. The editor shows the full text. Search shows a label
before activation. A click focuses the field without moving other controls.
An outside click or Escape clears the filter. Preserve the clicked action.
Escape returns focus to the search button. Keep one shared vertical
gap between the list and its help disclosure. Dictionary dialogs
use a 480 px inner content width; Snippets uses 640 px. Both use the dialog
title style and a 24 px gap between fields. Save term or Save snippet commits the current change once. Leave the editor
open on failure and preserve the typed text. Cancel makes no changes. Block
native close while the editor has unsaved changes. Keep recognition and
matching options in the editor.

Meetings use the same owners. `WorkspaceHeader` holds New meeting as the page's
primary action. Show setup first if needed. Keep prompts and AI app connections below the meeting list.
Place `PageSearch` above the meeting list. When meetings open in their own
windows, show the calendar date, start time, available duration and status in
each row. Use `EmptyState` for empty lists and searches with no results. The meeting editor, in the page
or in its own window, uses the Settings title style for the editable title and
`SettingsTabs` for Notes, Transcript and Generated notes. The editor has no
cards: the capture state is one status line under the title, with Pause and
Stop on the right, and the tab panels show their content directly on the page.
Notes use an unstyled `TextArea`; the transcript separates turns with subtle
dividers; generated notes are plain text. Use `Picker` for the notes template
and `Switch` for the original transcript. A new recording offers two outline
buttons beside the consent hint: Virtual meeting (microphone and computer
audio) and In-person meeting (microphone only). Selecting one starts the
recording. Virtual meeting appears only when the computer can capture its own
audio.

Actions use the saved-action catalog. Clicking an action opens its input,
output language, run, result and explicit Copy controls. Editing remains in a
separate dialog. Keep errors, cancellation and recovery visible when required.
All dialogs retain keyboard dismissal, focus return and dirty-state handling.

Style shows After dictation and Output language. After dictation offers Keep my
words, Improve clarity and Apply a saved action. Selecting a saved action
reveals the action picker. Choose an explicit output language to use a
translation action. The output language controls translation after dictation.
Cancel keeps the current editing choice. Show Tone when the selected editing
path supports it. Keep legacy cleanup levels and tones visible until the user
changes them. Keep my tone is an explicit natural style, distinct from an
unset override. Changing tone keeps the saved action.

If dictation review is off, show its effect next to After dictation. Configure
review opens the matching local or cloud context under Models and services.
The user enables review there. Show the Apple Intelligence pause message on
Style when automatic actions are unavailable for local review.

Edit a saved action's shortcut in Writing → Actions. Models and services contains service connections,
local model installation, audio transcription, dictation review and saved
action profiles. The pill keeps its output-language shortcut.

The action editor puts the test area beside the instructions at a content
width of 760 px or more. At smaller widths, it places the test area below them.
Use action opens a narrower dialog with the input and result in one column.
Action name, instructions, profile and shortcut remain local drafts until Save.
Cancel discards the dialog draft. Closing with unsaved edits asks whether to keep
editing or discard. A shortcut input receives focus only after the backend has
suspended native shortcuts. Restore failure keeps capture available for retry.
Duplicate starts a new draft with a new ID and no shortcut. Use action and editor preview share the saved-action execution owner with explicit input, output language, revision and account context. Use action focuses the input and shows a selectable result with a Copy result button. Copy uses the current native result and validates its account context and operation generation. Running an action does not copy automatically. Configuration stays in the separate editor.
Translation requires its own target language.

General tone applies across applications. Very casual, Informal and Organized
remain readable for older general preferences until the user changes them.
Tone changes save automatically and apply to the next operation. They do not
enable a disabled refinement route. There is no application-specific setup.

Keep action refresh available in the loaded catalog and the editor. Refresh
preserves the draft. If the saved definition changed, show its instructions and
let the user choose the saved version or retain the draft before saving again.
An incomplete write must show how to refresh and recover.

Settings Save includes transcription instructions, both review contexts and
recording limits. Library drafts use their workspace Save. Profile edits use an explicit profile command;
they do not select another global workflow. Native window close accounts for
all open dirty editors. Account or endpoint changes reject stale writes and
results. Opening a dialog must not enable cloud processing or upload personal
actions to an account.

## Page titles and feature guides

Use `WorkspaceHeader` for the workspace heading, main action and group tabs.
The workspace tabs use text labels. On pointer input, move the indicator from its
current position. Keyboard input and reduced motion change it immediately.
At 880 by 620 px and above, the first two setup steps show a glass waveform and the
Clarify mark next to the controls. Keep the wave static. The live meter is
reserved for recording.
Show History on Home. Put the shortcut example in the empty state. When
history is off, link to Data & Privacy. Show a short example in each empty
library. Keep animated examples inside the optional guide. Style shows a
local example of clarity editing when the user selects that mode. The service
status stays with the controls. An example never sends a request.

Dictionary, Snippets and Actions have an info button beside the page title.
Hover or keyboard focus shows “How it works” with a short fade and scale
transition. The button opens a shared three-step visual guide. The desktop and iPhone apps use the same local images in `shared/artwork`.
Green glass pages identify Dictionary, amber strips identify Snippets and a
violet curve identifies Actions. A dark overlay keeps text legible. Illustrated
cards have no border. Devices uses the blue waveform from setup. Examples keep the mobile CTA's restrained motion.
Side arrows and Left/Right keys change steps; Escape and Close dismiss the guide
and return focus to the info button. Reopening starts at the first step.
Reduced motion shows complete static examples. Examples never run providers,
change library data or access the clipboard. Short notes retain the relevant
rewriting and cloud-context limits. The existing library editors own all saves.

## New and changed pages

- Use the existing titlebar, sidebar and bounded content container.
  The shared page header shows a visible heading. Home uses date-grouped
  history rows. Compact layouts keep
  controls and text within the window.
  Add navigation entries through their existing owner. Keep an
  accessible page heading and use `Section`, `Row` and `Field` for grouped forms.
- Keep section titles outside their panels, labels beside their controls where
  space permits, and help text with its field. Associate labels and descriptions
  with controls; give icon-only actions an accessible name. Preserve full text
  and localization placeholders when labels wrap.
- Use the typography, spacing scale and control variants above. Put layout rules
  in the existing layout owners. Do not add arbitrary colors, font sizes,
  radii, shadows, spacing or per-page control overrides. If a reusable pattern
  is missing, extend the shared owner and record its rule here.
- Use shared menu, picker, select, dialog and scroll-area primitives for overlays
  and lists. Keep their portal, viewport bounds, keyboard navigation, Escape
  handling and focus return. Separate destructive menu items from ordinary
  actions. Preserve the native titlebar drag and control regions.
- Keep automatic preferences, text drafts, pending state and account visibility
  under the UX contracts below. A visual change must preserve those behaviors.

### Build a new screen

Compose a new screen from these parts, in this order. Each step names the owner.

1. **Shell.** Add the entry through `settings/navigation.ts`. The page renders
   inside the existing `.page` container with one level-one heading in
   `workspace-page-header`. A Settings section renders inside the Settings dialog.
2. **Header action.** Put at most one `primary` Button in the header, for the
   next useful step on this screen. Other actions are outline, `ghost` or `quiet`.
3. **Groups.** Put related controls in a `Section` with a short title. Each
   setting is a `Row`, `Field` or `Toggle`. Advanced options go in a
   `SettingsDisclosure` at the end of the section.
4. **State.** Show missing setup or unavailable data with a `Notice` beside the
   control it affects. Show empty and no-result lists with `EmptyState`. Show
   loading with the shared spinner or the Button `loading` state. Show errors in
   `.error` text with an icon, next to the affected control.
5. **Lists and libraries.** Reuse `LibraryPageHeader`, `LibraryToolbar` and the
   `.library-list` rows. Row tools are `quiet` icon buttons. Rows tint on hover
   only on devices that can hover.
6. **Overlays.** Use the shared `Dialog`, `Confirm`, `Menu` and `Picker`. They
   own the motion, focus return and Escape handling.
7. **Check.** Run `npm run lint:ui`. It rejects page-level restyling of shared
   controls. If a part is missing, extend the facade or primitive with a variant
   and record the rule in this guide.

## Action priority

Choose the primary action from the next useful step in the current screen and
state. Use at most one ink primary button in an action group. Secondary actions
use outline, ghost or inline variants according to the existing context. A
button's label or command name alone does not determine its color.

In `components/ui.tsx`, `Button` defaults to outline and `variant="primary"`
selects ink. The lower-level button primitive uses `variant="default"` for
ink; preserve this mapping when composing a menu trigger or another primitive.

| Context | Primary action | Secondary actions |
| --- | --- | --- |
| Initial sign-in method chooser | Ink Continue without an account | Provider and email choices retain their shared or brand styles |
| Email form | Ink Continue or Confirm code | Outlined guest access when available; inline Back |
| Account Settings sign-in chooser | No forced primary | Provider choices and outlined guest access |
| ChatGPT disconnected | Ink Connect with the ChatGPT mark | No connected-account usage action or menu |
| ChatGPT connected and authorized | Ink Manage usage | Outlined account-options menu |
| ChatGPT needs reconnection | Ink Reconnect with the ChatGPT mark | Outlined Manage usage and account-options menu |

Keep add-account, reconnect and model-refresh options in the connected-account
menu, with sign-out after a separator. Busy state keeps the existing Cancel
action and command gates. Contextual Save/Discard actions retain their position
and draft behavior; do not promote unrelated actions by matching their names.

## Desktop UX contracts

Python remains the only owner of configuration, accounts, secrets, audio,
history and workflow effects. UI components do not add a bridge command, data
migration or external service.

Page switches, selection lists and application shortcuts save automatically
through a targeted preference command. Action and profile dialogs keep their
controls in the dialog draft until Save. An automatic save must not commit unrelated text drafts.
Hosted Save and Delete remain pending until the complete backend job finishes.
The editor must not confirm or close on job acceptance. Keep failures visible
inside the affected dialog. Model profiles show the verified catalog and an
explicit refresh control. Do not require a user to type a ChatGPT model ID.
Existing library flags save only the selected flag under its account context.
New library entries remain drafts until explicitly saved.

Free text and numeric fields retain contextual Save/Discard actions in the page
flow. Navigation retains drafts by workflow and never stages them merely by
opening another page. Closing with pending text uses the unsaved-change
confirmation, including an explicit save-all action. Saving one page preserves
unsaved edits elsewhere and edits made after the save began.

Pending state belongs to the affected operation. The sidebar and unrelated
controls do not dim or become disabled for microphone tests, list refreshes,
saves or discards. A workflow page can show local loading while its route data
arrives. Async completions must not replace a later navigation or text edit.

The titlebar and sidebar stay fixed. The titlebar and the space around the
bounded content panel use the sidebar color. The content panel keeps its page
background. The current page appears in the header context; an accessible level-one heading remains in the page.
The content is centered and bounded. At 820 px, navigation remains labeled;
at 640 px, it becomes an icon rail with accessible names and hover titles.
The navigation uses
the shared scroll area with 12 px edge fades and hidden scrollbars; keyboard
focus removes the mask. Main content has no top fade, so headings retain full
contrast at the measured 40 px inset. It keeps a stable scrollbar lane. Controls stack when needed. Library and history text can wrap and remain
available in full; layout must not truncate persisted content.

Authentication keeps full-width forms through each step. Signed-in accounts retain
personal provider controls. Destructive operations keep their confirmation and account
context checks. Opening a screen does not acquire the microphone or submit an
authentication request.

The first screen shows the five app languages in a fixed order. A checkmark
shows the current choice. An underline shows keyboard focus. Scroll input
does not change the selection. Continue shows two unchecked boxes for
dictation and meetings. Select one or both to enable Continue. Use the shared
18 px checkbox with 5 px corners and an ink fill. Keep the row icons neutral.
Selecting a row only toggles its checkbox. Keep the selection when the user goes back
or returns from account setup.

Ask where the user will use Clarify. Select only this computer by default.
This path skips sign-in. Selecting iPhone with a pointer plays one five-second
keyboard demonstration. Keep the final frame for keyboard navigation and
reduced motion. Continue opens the iPhone download and account options.
The App Store code installs the app. It grants no access to the computer.
After setup, ask before enabling phone access. Show the private pairing
code only in the pairing dialog. The user can defer this step to Devices.

Before sign-in, explain that sync includes meetings saved while signed out.
Distinguish these from guest dictation history and audio, which stay on the
device. Use the shared account form.

For local dictation, the selected model opens the shared picker. Each option
has a short description of its main trade-off. Show the processing location,
installation status or required download, spoken language and editing choice
together. Model details contains the priority, hardware requirements and device
check. An installation runs a speed check with the built-in audio sample. Show
the measured time and sample length together. Compare installed models keeps
the current choice until the user applies another one. Start with Keep my words. Offer
editing as an option. Try dictation checks the model before practice. The
engine owns verification and completion. When a Mac needs a speech service,
open Audio transcription and resume practice once the engine reports readiness.
Allow Finish later. Meetings can start setup independently.

Use one heading for the current task. Show progress for actual downloads.
Back preserves previous choices. Each step moves focus to its heading.
Use shared controls and a centered column. In short windows keep the actions
visible and scroll the body. Reduced motion removes step transitions.

Rewriting setup offers separate choices for free models and a subscription.
The free path shows OpenCode. The subscription path shows ChatGPT. Personal
API services and compatible local endpoints have their own path. Keep raw
transcription available. In the provider group, show a selection control, the
provider mark and its connection state. Place More providers below the group
and open a searchable dialog. Use the primary action to connect the selected
provider or continue after model selection. Put the connected provider's
management action in its row. Offer the OpenCode download when
a verified runtime is missing. On Windows, a verified native OpenCode install
in the user Programs folder can supply the runtime. API keys and endpoint details use a connection
dialog. ChatGPT uses the supported browser
sign-in and cancellation flow. Do not show unsupported code-login methods.
Show model selection after connection and catalog discovery. Rewriting and speech
models have separate controls and saved routes. Changing a provider clears its
setup errors. An optional skip continues with the raw transcript.

The speech card shows the model, processing location and download. Put hardware
details and the refresh action in Model details. Installation
shows progress and supports cancel and retry. Provider preparation uses an
indeterminate status when byte progress is unavailable. Completion requires the
backend installation check. Opening setup does not request audio, install a
model or connect a provider. The user starts each action.
Live speech appears in a bounded panel above the pill while recording. Partials
are display-only and clear when capture ends.

**A composer row holds only its text field and the field's actions. Status
or route text, such as "Sends to" a provider, never sits in the input row; the
field keeps the full width.** Why: such a label squeezed the field and broke
the layout. The one-time consent already tells the user where text goes.
<!-- 2026-12-06: "remove this 'envia para opencode Zen' label from the composer. Broke everything" -->

The meeting assistant composer rests at the bottom of the meeting editor on
every tab. It holds only the question field and Send or Stop. The first
question to a cloud provider needs a confirmation that names the provider once,
in its title. Answers stream into a card above the composer. An answer's tools (Copy, Add to notes) sit right under its text and show on hover or focus; it shows no response time. In the meeting window a citation such as [12:40, Ana] is a quiet button: it closes the card, opens Transcript and marks the cited line, which then fades. The pill shows citations as text. The card
uses at most 60% of the window height and scrolls inside, with the newest
message at the bottom. Escape and the close button collapse the card to one question above the
composer and return focus to the field. New chat deletes the conversation only
after a confirmation. Generated notes and answers share one Markdown renderer
in `meetings/markdown.tsx`. It renders text nodes only, never HTML, and hides
an unclosed marker while text streams in. Tables and code scroll sideways in
their own box; citations and paragraphs set their own text direction.

Account Settings uses the shared sign-in method selector. Show Google, Microsoft
and GitHub when the configured server advertises their browser sign-in flows.
Keep email and guest access available if the provider list cannot load.
The shared sign-in form keeps full-width
controls with a 44 px minimum height, 8 px gaps between method choices and a
14 px form gap during onboarding. Email opens its own form; Back retains the
typed address and returns focus to the email choice. In Account Settings, a
centered 12 px muted separator introduces guest access in both the method
chooser and the email form, with a 12 px gap before the guest button.
When the user selects iPhone, check which sign-in methods the server supports.
Reuse the result on the account screen. Reserve one row for these methods so
email and “Continue without an account” stay in place while the check runs.
Show provider names side by side if several are available. Show the guest
meeting upload notice with the sign-in options. “What syncs?” opens the full
list of data that Clarify syncs.

Show the account choices beside the iPhone download. Users can connect on
the same Wi-Fi without an account. Sign in on both devices for remote access.
The email and code steps each show one field. State the code lifetime before
sending it. At confirmation, show the recipient, the code field, Back,
Confirm code and any error. Keep installation and network instructions on
the first screen so the next action stays clear.
In Account, the guest action returns to Dictation.

Practice uses a read-only sample email. With the model ready, show the
configured shortcut and a sentence to read. On Mac, request microphone access
first. Explain global shortcuts and insertion separately. Keep the shortcut
test when the engine requires it. Replay includes microphone selection, a
local test and output language. Stop any test before practice starts.
Recording shows how to stop the current gesture. Processing shows status.
Only a completed, nonempty transcript with no error counts as success.
Skip stops active practice safely. Finish leaves the transcript screen.
Offer optional editing and honor a request to set up meetings as well.
The titlebar keeps its drag region and window controls.

Devices shows paired devices first, then the connection controls. Label the
pairing QR for the Clarify app. Get the app opens the animated iPhone guide.
Its download QR is separate from the computer-pairing QR. The demo uses a 390 × 852 pt iPhone screen canvas with a thin metal frame,
Dynamic Island, system status bar and light iOS surfaces scoped to the illustration.
Its keyboard follows the native Clarify extension: 58 pt toolbar, 220 pt keys,
and a recording panel that replaces the keys. The black output capsule shows
the language flag and Keep my tone, using the current tone label shared with
Settings and the native keyboard.
The 12-second edit zooms toward
the keyboard, shows recording and processing, then inserts the complete unsent
phrase and restores the keys. The animation loops automatically, including on
hover. Reduced motion shows the completed text without motion.

An expired account session retains its explicit sign-out action.
Personal processing does not depend on that session.

Provider marks use local official assets. The Google button uses the current
gradient G and a bundled Google Sans Medium font, with its provider-specific
colors and spacing. Font and asset notices are in `desktop/licenses/`.
Reuse `components/provider-brand-icon.tsx`. Keep Google's font, colors and
spacing exception scoped to `styles/provider-brands.css`; other controls keep
the shared typography and semantic tokens. Do not fetch remote brand images
or fonts, redraw marks, or use text glyphs as provider logos.

The account and session owners remain django-allauth and the existing desktop
bridge. T3 uses Clerk's authentication service for its sign-in UI. Using the
[`SignIn` component](https://clerk.com/docs/react/reference/components/authentication/sign-in)
would require a Clerk authentication integration; local brand marks and shared
controls provide the requested presentation within Clarify's existing flow.

The ChatGPT account selector remains visible while connected. Reconnection
remains available after an uncertain refresh. All account, usage and model
actions use the existing ChatGPT session owner and command gates.

## Validation

For every new or changed page, compare the rendered result with the pinned
reference and an existing page of the same type. Check 640, 820 and 1040 px
widths, long localized labels, wrapping and scroll boundaries. Verify hover,
focus, selected, disabled, loading, empty and error states where applicable.
For account UI, also inspect guest, email, managed-session, connected and
reconnect states affected by the change. Check keyboard entry, menu dismissal
and focus return. Retain screenshots of the affected states and identify which
are fixture evidence and which are native Windows evidence.

Keep fixture and native screenshots in CI artifacts. Do not commit review
captures as application assets or present an older capture as the current UI.

Use `desktop/tests/settings.spec.ts` with `tests/web_settings_fixture.py` for
isolated controller-backed browser checks. Cover labels, help, keyboard, focus,
page navigation, local filters, automatic preferences, drafts, managed accounts
and 640/820/1040 px geometry. Run the TypeScript/production build and Settings
suite. Python behavior changes also require the Python suite. Native Windows checks cover the
Electron/QProcess boundary and the actual window.

Automated checks establish only the tested interactions. Manual Windows
acceptance of DPI, global hotkeys, tray, transparency and passive pill focus
remains a separate gate. See [desktop responsiveness](desktop-performance.md)
for state ownership, measurements and their limits.

## Native dock

The Electron dock stays visible above the taskbar. Its idle handle expands on
hover and collapses after the pointer leaves. Menus share the hover delay so the
pointer can cross the gap. Presses retain the current presentation until release.
The dock cannot be dragged. Alt+R and the tray command expand or collapse its
controls; recording, processing, feedback and result panels remain available.

During recording, the meeting dock shows an eight-bar wave and elapsed time.
The surface has 84% opacity at rest. Select the wave or time to open the
meeting. A pause icon replaces the wave while the timer is stopped.

Hover or use the keyboard to reveal the question field, if available,
and Stop. The wave and timer stay in place. Hover keeps focus on the call.
Click the field or tab to it and type. The field expands beside the wave
and hides the timer. Enter sends the question. Escape closes the assistant,
shows the current elapsed time and returns focus to the call. Stop ends
the recording and saves the meeting.

React owns this presentation state. Python owns workflow admission and results.
Electron owns the fixed monitor position, painted hit regions and passive focus.
Transparent surroundings remain click-through during transitions. The native
mouse activation handler retains real capture for buttons; it must not emulate
input or activate the dock. Qt/QML keeps its recovery presentation when the
Electron host fails.

Shortcut controls in Actions and General use one keycap button with a pencil
icon. The full control opens the existing editor or capture flow.

The Quiet dock has a 48 × 12 px handle. The four-button dock and the
button-initiated recorder both measure 140 × 36 px. The dock uses a flat
dark surface, 16 px icons and 28 px buttons. A short divider separates the
recording controls from language and options. The microphone tooltip shows
the configured shortcut. The language button shows a globe for the original
language. When you select an output language, the button shows the same
flag as the menu at 18 × 14 px.

The frame expands from the bottom center in 180 ms. Wide panels and feedback
take 220 ms. The handle returns in 120 ms. Only the frame changes size.
The native pointer region follows the painted edge. Buttons keep their final
size and position. Menus fade in over 160 ms and out over 100 ms. Closing a
menu releases input immediately. Reduced motion skips these transitions.

Arrow keys move through quick actions and languages. Escape restores focus
to the trigger. Microphone and Text Actions open adjacent menus on hover,
click or the right arrow key. Style controls tone. Quit stays in the tray.

While the microphone starts, the spinner appears between the disabled
controls. The first captured PCM frames enable the controls, start the wave
and trigger the start sound. The live transcript shows up to three lines
and keeps the most recent words in view.

The 17 dictation bars occupy a 66 × 20 px track. Each bar and gap starts
at 2 px. The renderer aligns the bars to device pixels. Samples are 50 ms
apart. Audio smoothing uses a 28 ms attack and a 65 ms release. Changes
below 0.015 are ignored, and small changes use 80 ms smoothing. The meter
stops requesting frames when the level settles. Silence leaves a row of
dots. Reduced motion shows the
current level without moving the audio history across the track.

Three dots indicate processing. A check and “Done” appear once per
operation for 1.2 seconds. They confirm that processing finished. The
target application may still reject a paste. Cancellation offers Undo.
Failures keep their recovery actions available.
