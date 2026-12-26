// Let one native run at a time use the simulators of this Mac. The keyboard scripts
// select the same device, so two runs disturb each other's results as well as
// compete for memory. CI runners have one run each and skip this.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');

const LIMIT_SECONDS = 2 * 60 * 60;

function lockSimulator(env = process.env) {
  if (process.platform !== 'darwin' || env.CI) return;
  const cache = path.join(os.homedir(), 'Library/Caches');
  fs.mkdirSync(cache, { recursive: true });
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'clarify-simulator-lock-'));
  const held = path.join(temporary, 'held');
  // The kernel owns the lock. It ends when this process ends, also after a crash:
  // the pipe closes, cat stops, and lockf exits. No stale lock can remain.
  const holder = spawn('/usr/bin/lockf', ['-k', '-t', String(LIMIT_SECONDS), path.join(cache, 'clarify-simulator.lock'),
    '/bin/sh', '-c', ': > "$0"; exec cat > /dev/null', held], { stdio: ['pipe', 'ignore', 'inherit'] });
  holder.on('error', error => console.error(`The simulator lock is unavailable: ${error.message}`));
  holder.unref();
  holder.stdin.unref();
  const started = Date.now();
  let reported = false;
  try {
    // The scripts are synchronous, so wait without the event loop.
    while (!fs.existsSync(held)) {
      const waited = (Date.now() - started) / 1000;
      if (holder.pid === undefined || waited > LIMIT_SECONDS + 5) throw new Error('Could not get the simulator lock.');
      if (!reported && waited > 1) {
        console.log('Another Clarify simulator run is active. This run starts when it ends.');
        reported = true;
      }
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 100);
    }
  } finally { fs.rmSync(temporary, { recursive: true, force: true }); }
}

module.exports = { lockSimulator };
