# Mobile agent guide

This is the iOS app: Expo/React Native with a Swift module, a keyboard and a
Live Activity extension. There is no Android app, and Expo Go cannot load the
native parts.

- Read the installed Expo version in `package.json` and its versioned docs
  before you change an Expo or React Native API. Add packages with
  `npx expo install <package>`.
- `src/app/` holds Expo Router screens only. Screens compose the parts in
  `src/components/ui.tsx` and take colors from `usePalette()`. Read the
  [mobile design system](docs/design-system.md) before UI work.
- `modules/clarify-core/ios/` owns account processing, audio and storage;
  `native/keyboard/` owns keyboard interaction and insertion. Use
  [write-swift](../.agents/skills/write-swift/SKILL.md) for Swift and
  [animate-expo](../.agents/skills/animate-expo/SKILL.md) for motion.
- `app.json` and `plugins/` generate the Xcode project. Do not hand-edit
  generated output.
- Run `npm run check` for JavaScript or TypeScript changes. Native changes also
  need the Swift, simulator and unsigned build checks in CI.
- Follow [direct TestFlight delivery](README.md#direct-testflight-delivery) for
  releases. Use `mode=validate` without signing. An upload does not prove Apple
  processing, tester availability or physical-iPhone acceptance.
