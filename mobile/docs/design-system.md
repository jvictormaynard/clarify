# Mobile design system

This guide is the visual specification for the Clarify iOS app screens in
`mobile/src/app/` and the shared parts in `mobile/src/components/`. Read it before
you add or change a screen, sheet, row or state. The native keyboard extension
keeps its own UIKit design and is not part of this guide.

Follow the [Emil workflows in Clarify UI](../../.agents/skills/clarify-ui/SKILL.md#emil-workflows)
and [`animate-expo`](../../.agents/skills/animate-expo/SKILL.md) for motion.
This guide records how those rules apply in this app.

## Owners

| Owner | Contents |
| --- | --- |
| [`shared/ui-colors.json`](../../shared/ui-colors.json) | Semantic colors for light and dark mode. Do not copy hex values into screens. |
| [`src/components/design-system.ts`](../src/components/design-system.ts) | Spacing, radii, sizes, type scale and motion values. |
| [`src/components/ui.tsx`](../src/components/ui.tsx) | `usePalette()`, `useReducedMotion()` and the shared components. It re-exports the tokens. |

Screens compose the parts in `ui.tsx`. A screen does not define its own font
sizes, radii, press feedback or animation timing. If a screen needs a new
pattern, add it to `ui.tsx` (or a sibling module that `ui.tsx` re-exports),
use the tokens, and update this guide in the same change.

## Tokens

Spacing uses a 4-point scale: `space.xxs` 4, `xs` 8, `sm` 12, `md` 16, `lg` 20,
`xl` 24 and `xxl` 32. Page content has 20 points of side padding and a maximum
width of 640 points (`ui.content`).

Radii get smaller as shapes nest: `radius.icon` 8 for icon tiles,
`radius.control` 12 for buttons, fields and notices, `radius.card` 16 for cards
and groups, and `radius.hero` 20 for image cards. `radius.round` makes circles.

Sizes: every touch target is at least `size.touch` (44 points). Buttons and
fields are `size.control` (50 points) high. Rows are at least `size.row`
(52 points) high. Row icon tiles are `size.iconTile` (30 points).

The type scale uses the system font. Weight and size set hierarchy. Large text
has negative tracking. All text follows Dynamic Type. Page and sheet titles stop growing at
`titleMaxScale` (1.6) so that they wrap instead of truncating. Do not set
`numberOfLines` on titles.

| Style | Size / line height | Use |
| --- | --- | --- |
| `type.largeTitle` | 32 / 38, bold | Page title (`Title`, tab headers). |
| `type.title` | 22 / 28, semibold | Sheet title, image card title, account email. |
| `type.headline` | 17 / 22, semibold | Card titles, list item names, empty-state titles. |
| `type.row` | 17 / 22 | Row titles. |
| `type.body` | 16 / 22 | Paragraphs and field text. |
| `type.callout` | 15 / 20 | Secondary paragraphs. |
| `type.footnote` | 13 / 18 | Details, captions, timestamps. |
| `type.label` | 13 / 18, semibold | Section labels above a group. |

Use `c.text` for primary text and `c.muted` for secondary text. Use `c.danger`
only for errors and destructive actions. Use `c.warning` and `c.warningSoft`
only for warnings. `c.accentSoft` fills quiet buttons, icon tiles, search
fields, notices and the pressed row highlight.

The palette is black and white, like the desktop app. Primary actions use the
text color (black in light mode, white in dark mode). `c.brand` is the Clarify
blue from `shared/ui-colors.json`; use it only as a signal, such as the selected
checkmark. `c.success` marks a working connection, such as the dot of a ready
computer. Do not use either color for a button background or a large surface.

## Components

| Component | Use |
| --- | --- |
| `Title`, `ScreenHeader` | Large page title with an optional subtitle. `ScreenHeader` puts its action above the title. |
| `WorkspaceHeader` | Tab page header: menu control, optional accessory and large title. |
| `Card` | A surface for mixed content (text, fields, buttons). |
| `Group` | An inset grouped list. It draws separators between rows and pads other content. |
| `Section` | A `type.label` heading above a `Group`, with an optional footnote below it. |
| `NavigationRow` | Opens another screen. Icon tile, title, optional detail, chevron. |
| `ChoiceRow` | One choice in a list. A checkmark shows the selected value. Set `opens` when the choice needs a value from a list (see [choices that need a value](#choices-that-need-a-value)). |
| `ToggleRow` | A setting with a native iOS switch. |
| `ActionRow` | A text action in a group, such as Copy or Delete. Set `destructive` for deletion. |
| `ValueRow` | A read-only fact in a group: a title and its value on the trailing side, such as an action and its state. |
| `Button` | Primary (filled foreground) or quiet (filled `accentSoft`) action. `destructive` colors the label. |
| `TextButton` | A low-emphasis action such as Close or More options. |
| `IconButton` | A 44-point icon control. `filled` draws the round close/back style. |
| `IconTile` | A glyph in a rounded square. |
| `Notice` | Status, warning or error text with an optional recovery action next to it. |
| `EmptyState` | Icon, title and explanation when a list has no items. |
| `Field`, `SearchField` | Labeled text field and filled search field. Both keep native drafts (see [native text drafts](../README.md#native-text-drafts)). |
| `NativeSheet` | A page sheet with a title and a close button. |
| `EditorSheet`, `ModalHeader` | A page sheet for an editor, with Cancel and Save in the header. |
| `TableRow` | One item in a long, virtualized list (history, dictionary, snippets). |
| `StepContent` | Animates the change between onboarding and guide steps. |
| `StatusPill` | A short state label with a colored dot: `ok`, `idle`, `warning` or `danger`. The text carries the meaning; the dot is a signal. |
| `Steps` | Numbered steps for a short setup task, one sentence each. Use it instead of a long path written in one paragraph. |
| `NatureCard` | The image card for onboarding and guides. Do not use it as a page introduction; tab pages use the `WorkspaceHeader` subtitle. |

### Space between stacked controls

Fields, buttons and help text that stack must never touch. `Group` (and so
`Section`) spaces only its direct children, and `Card` uses its own `gap`. A
component that renders several controls must return one `View` with
`gap: space.sm`, not a bare fragment, so it keeps its spacing in any container.
`AccountSignIn` is the example. A separator between two ways to continue, such
as "Ou continue com seu e-mail", is a short line on each side of the text.

Keep a multi-step form (email, then code) on its own screen. Another page shows
the step it needs as one sentence and one button that opens that screen.

### Large text

Check every new or changed screen at the largest accessibility text size (AX5)
as well as at the default size.

- At the accessibility sizes, a row that puts text beside a control stacks
  them. The text gets the full width and the control moves under it.
  `useLargeText()` reports these sizes (multiplier `largeTextScale`, AX1 and
  up). `ToggleRow`, `MicrophoneSwitch` and `HistoryItem` are the examples.
- Never put padding on a `Text`. At large sizes React Native can measure padded
  text narrower than it draws it, and the last line is clipped. Put the padding
  on a wrapping `View`.
- A badge or tile that holds text grows with its text (`minWidth` and
  `minHeight`, not a fixed size) and stops at `titleMaxScale`.
- Size a full-bleed image in points from `useWindowDimensions()`. A percentage
  width can leave the image at its own pixel width.

## Navigation

The tab bar has four tabs: Home, Library, Style and Actions. Library holds the
dictionary and snippets. Saved actions belong to the Actions tab. In computer mode the
dictionary and snippets live on the paired computer. Library shows their counts
and the computer name, and each list says once where it is saved
(`ComputerLibraryLocation`). A failed read or save uses `ComputerLibraryProblem`:
a `Notice` with Try again for an offline computer, and the reloaded list with
the edit still open for a conflict. The side menu leads with the
paired computer and its state; How to use, Settings and Account sit at the
bottom. Home shows the paired computer as a chip in its header.

Give each destination one entry point per surface. Do not repeat a tab or the
computer card as a row on another tab. A tab's large title and subtitle scroll
with its content (put the `WorkspaceHeader` inside the scroll view), so rows
never slide under a fixed header. Put the page's task first: on Actions, the
text and the action come before where it runs and Manage actions. A page never
ends in a dead end: in computer mode, Manage actions lists the computer's
actions with `ValueRow` states and says where to change them. A setting's
default is a selectable choice with a short detail, never a disabled checked row.

Pairing (first run and Processing) uses one picture of the iPhone and the
computer, three `Steps` and one primary Scan action. A paired computer shows the
same picture, its name and a `StatusPill`. Check connection and Connect another
computer are rows; Disconnect is a destructive row in its own group. An offline
computer makes Check connection the primary button in the status card. Do not
hide connection actions behind an expand toggle.

The connection has no Wi-Fi and internet modes. The status card says where it
works in one line: on any network, or only on the same Wi-Fi network. When the
phone cannot work on any network, one "Usar em qualquer rede" section gives the
single next step (sign in with the computer's account, sign in on the computer,
or update). Show nothing when there is no step to take.

## Compose a new screen

1. Start from the closest existing screen and its parts. Put the primary action
   where the user expects it: in the status card, at the bottom of a flow, or in
   the sheet header. Give a tab page a `WorkspaceHeader` title and one subtitle
   sentence instead of an image card.
2. Put a list of choices, settings or links in a `Section` or `Group`, not in
   separate cards. Put rows next to each other so that `Group` draws the
   separators. Do not add `Divider` between rows by hand.
3. Use one primary `Button` per view. Other actions are quiet buttons,
   `TextButton` or `ActionRow`. Put a destructive action last, in its own `Group`.
4. Show errors with `Notice tone="danger"` next to the control that failed, and
   give the recovery action in the notice or next to it. Use `EmptyState` for
   empty lists and a short `ActivityIndicator` for loading.
5. Use native iOS parts: the Expo Router stack header for pushed screens,
   `formSheet` or page sheets for modal tasks, native tabs, native switches and
   system alerts for destructive confirmation.
6. Keep labels short and specific. Give every icon-only control an
   `accessibilityLabel`. Keep test IDs stable.
7. Check the screen in light and dark mode, with the largest text size, with
   long translated text, and with empty, loading and error data.

## Choices that need a value

Some choices need a second value, such as "Aplicar ação de texto", which needs
an action. Use one picker pattern for them:

1. Put the choice in the same group as the other choices, as a `ChoiceRow` with
   `opens` and an accessibility `hint`. The row shows a chevron. When the choice
   is saved, its `detail` shows the selected value.
2. A tap on the row opens a `NativeSheet`. Do not expand a nested list in the page.
   The sheet lists the values as `ChoiceRow`s and the saved value has the checkmark.
3. A tap on a value saves at once and closes the sheet. Closing the sheet without
   a choice changes nothing. Never show the choice as selected before the save.
   While the save runs, the tapped value shows the checkmark and the rows are disabled.
4. An unavailable value stays in the list, disabled, with a short reason in its
   `detail`. An empty list shows an `EmptyState` with the one action that creates
   values. A failed load shows a `Notice` with a retry action, not the empty state.
5. If the saved value is no longer in the list, show a `Notice` below the group
   with an action that opens the sheet.

## Motion

Motion must have a purpose: feedback, state indication, spatial consistency or
the prevention of a sudden change. If you cannot name the purpose, do not
animate. All values come from `motion` in `design-system.ts`.

| Interaction | Rule | Value |
| --- | --- | --- |
| Tab switch, settings toggle, scrolling | No custom animation. Use the platform default. | |
| Button and icon press | Scale on touch-down; release fast. | `pressScale` 0.97, `press` 120 ms, `cssEase.out` |
| Row press | Tint appears at once on touch-down and fades on release. | `accentSoft`, fade `state` 180 ms |
| Step change (onboarding, guide) | Fade in and move up a short distance. | `enter` 240 ms, `enterOffset` 8, `easeOut` |
| Side menu | Slide from the leading edge; leave faster than it enters. | `drawerEnter` 320 ms on `easeSheet`, `drawerExit` 220 ms on `easeOut`, scrim `scrimOpacity` 0.4 |
| Screen push, sheets | Native stack and native sheet animation. Do not rebuild them in JavaScript. | |

Rules:

- Use Reanimated, not React Native `Animated`, for new motion. Use a CSS
  transition (`transitionProperty`) for a two-state change and a shared value
  for continuous or interruptible motion.
- Animate only `transform` and `opacity` (and `backgroundColor` for the row
  highlight). Do not animate height, width, margin or padding.
- Never use ease-in on interface motion. Never start from `scale(0)`.
- Interface motion stays under 300 ms. The side menu and sheets are the
  exceptions.
- Exits are faster than entries. Press feedback shows on touch-down.
- Motion must be interruptible. Use `withTiming` or a spring that starts from
  the current value.
- Pass only plain values into worklets. `cssEase` curves cannot be copied into
  a worklet, so keep them out of `useAnimatedStyle` and `withTiming` callbacks.
- Reduce Motion is part of the first version of an animation. With Reduce
  Motion on, keep opacity changes and remove movement and scale: press feedback
  changes opacity to `reducedPressOpacity`, steps only fade, and the side menu
  only fades. Read the setting with `useReducedMotion()` from `ui.tsx`.
- Haptics are not part of the system yet. If you add `expo-haptics`, use one
  haptic for each committed event, at the same moment as the visual change.
