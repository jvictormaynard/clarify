import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {cp, mkdtemp, readFile, rm, writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';

const electronHeaderOrigin = 'https://electronjs.org/headers';

async function downloadElectronHeaders(version, destination) {
  const name = `node-v${version}-headers.tar.gz`;
  const source = `${electronHeaderOrigin}/v${version}`;
  const [tarball, checksums] = await Promise.all([
    fetch(`${source}/${name}`, {signal: AbortSignal.timeout(120_000)}),
    fetch(`${source}/SHASUMS256.txt`, {signal: AbortSignal.timeout(120_000)}),
  ]);
  if (!tarball.ok || !checksums.ok) {
    throw new Error(`Electron header download failed (${tarball.status}, ${checksums.status}).`);
  }
  const bytes = Buffer.from(await tarball.arrayBuffer());
  const entries = (await checksums.text()).split(/\r?\n/).map(line => line.trim().split(/\s+/));
  const expected = entries.find(([, filename]) => filename === name)?.[0];
  const actual = createHash('sha256').update(bytes).digest('hex');
  if (actual !== expected) throw new Error('Electron header checksum mismatch.');
  await writeFile(destination, bytes);
}

export async function buildNativeWindow(destination) {
  const mac = process.platform === 'darwin';
  if (!mac && process.platform !== 'win32') throw new Error('Native window builds require macOS or Windows.');
  const filename = mac ? 'mac_work_area.node' : 'passive_window.node';
  const root = fileURLToPath(new URL('..', import.meta.url));
  const pkg = JSON.parse(await readFile(join(root, 'package.json'), 'utf8'));
  const stage = await mkdtemp(join(tmpdir(), 'clarify-native-window-'));
  try {
    await cp(join(root, 'electron/native'), stage, {recursive: true});
    const version = pkg.devDependencies.electron;
    const tarball = join(stage, 'electron-headers.tar.gz');
    // node-gyp's streaming extractor uses a tar API removed in tar 8.
    await downloadElectronHeaders(version, tarball);
    const result = spawnSync(process.execPath, [join(root, 'node_modules/node-gyp/bin/node-gyp.js'), 'rebuild',
      '--directory', stage, '--target=' + version,
      '--dist-url=' + electronHeaderOrigin, '--tarball=' + tarball, '--devdir=' + join(stage, 'headers'),
      '--arch=' + (mac ? process.arch : 'x64')], {stdio: 'inherit', windowsHide: true});
    if (result.error) throw result.error;
    if (result.status !== 0) throw new Error('Native window helper build failed.');
    await cp(join(stage, 'build/Release', filename), join(destination, filename));
  } finally { await rm(stage, {recursive: true, force: true}); }
}
