# Keyboard design

This guide holds the visual rules for the UIKit keyboard extension in
`mobile/native/keyboard/`. The [mobile design system](design-system.md) does not
apply to the keyboard. Read this guide before you change the keyboard toolbar,
keys or icons.

## System keyboard

- **The keyboard must feel the same as the system keyboard, or better. Always
  measure the system keyboard before you change a time, distance or color.**
  Why: the system keyboard feels extremely nice to use. The earlier Clarify
  keyboard felt sluggish and lost key strokes.
  <!-- 2026-12-25: "make the clarify keyboard usability and UX to be EXACTLY the same as the native apple keyboard" … "exactly the same UX quality as that (or even better)" -->

## Layout

- **While the user types, the top row shows only the correction options.** Use
  3 equal slots with centered plain text and no background. The only exception
  is a light box behind the word that Space inserts, as on the system keyboard.
  Put a thin vertical line between the slots, about half the row height. Hide
  the output-language pill and the microphone until typing stops.
  Why: the pill and the microphone compete with the corrections for space and
  make the bar look cluttered.
  <!-- 2026-12-15: "while you’re typing, the microphone button and the button for changing the output language shouldn’t be visible. Only the correction options should appear" … "the buttons compete for space and make the interface look terrible and cluttered" -->
  <!-- 2026-12-25: "yes to both", for a box behind the word that Space inserts, as Apple has -->

## Icons

- **Keyboard icons are SF Symbols that match the other keyboard buttons. Never
  use text arrows such as `↶` as icons.** The undo action uses
  `arrow.uturn.backward`, the same symbol as the dictation undo button.
  Why: text arrows do not match the look of the keyboard.
  <!-- 2026-12-15: "This back icon is really ugly and doesn’t fit our aesthetic at all." -->
