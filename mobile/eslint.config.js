// `bun lint` reads this file. https://docs.expo.dev/guides/using-eslint/
const { defineConfig } = require('eslint/config');
const expoConfig = require("eslint-config-expo/flat");

module.exports = defineConfig([
  expoConfig,
  {
    ignores: ["dist/*"],
  },
  {
    // These files run in Node, not in the app bundle.
    files: ["scripts/**", "tests/**", "plugins/**", "*.config.js"],
    languageOptions: { globals: { Buffer: "readonly", __dirname: "readonly" } },
    rules: { "expo/no-dynamic-env-var": "off" },
  },
]);
