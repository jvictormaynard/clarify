// iOS 27.2 also ships a Duo-only runtime with the same version prefix.
// The app and keyboard tests need the general runtime for standard iPhones.
function matchesIOSRuntime(identifier, requested) {
  const prefix = 'com.apple.CoreSimulator.SimRuntime.';
  if (!identifier.startsWith(prefix)) return false;
  const runtime = identifier.slice(prefix.length);
  if (runtime === requested) return true;
  if (!/^iOS-\d+(?:-\d+)+$/.test(runtime)) return false;
  return !requested || runtime.startsWith(requested.endsWith('-') ? requested : `${requested}-`);
}

module.exports = { matchesIOSRuntime };
