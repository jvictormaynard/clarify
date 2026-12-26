import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';

const script = fileURLToPath(new URL('../scripts/simulator-lock.cjs', import.meta.url));

// A fake home isolates the lock file. No simulator is accessed.
test('one native run waits for the other and a killed run releases the lock',
  { skip: process.platform !== 'darwin' && 'lockf is a macOS command' }, async t => {
    const home = fs.mkdtempSync(path.join(os.tmpdir(), 'clarify-lock-test-'));
    t.after(() => fs.rmSync(home, { recursive: true, force: true }));
    const start = () => {
      const child = spawn(process.execPath, ['-e',
        `require(${JSON.stringify(script)}).lockSimulator({}); console.log('HELD'); setInterval(() => {}, 1000)`],
      { env: { ...process.env, HOME: home }, stdio: ['ignore', 'pipe', 'inherit'] });
      t.after(() => child.kill('SIGKILL'));
      let output = '';
      child.stdout.on('data', data => { output += data; });
      const wait = async (text: string) => {
        for (const end = Date.now() + 10_000; !output.includes(text);) {
          assert.ok(Date.now() < end, `No ${text} in: ${output}`);
          await new Promise(resolve => setTimeout(resolve, 20));
        }
      };
      return { child, wait, output: () => output };
    };
    const first = start();
    await first.wait('HELD');
    const second = start();
    await second.wait('Another Clarify simulator run is active');
    assert.ok(!second.output().includes('HELD'));
    first.child.kill('SIGKILL');
    await second.wait('HELD');
  });
