import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createRequire } from 'node:module';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
const require = createRequire(import.meta.url);
const withSceneLifecycle = require('../plugins/with-scene-lifecycle.cjs');
const { protectComputerLinks } = require('../plugins/with-computer-link-privacy.cjs');
const { adoptScenes } = withSceneLifecycle;
const template = path.join(path.dirname(require.resolve('expo/package.json')), 'template.tgz');
const read = (file: string) => execFileSync('tar', ['-xOzf', template, `package/ios/${file}`], { encoding: 'utf8' });

test('the scene owns the window in either plugin order', () => {
  const source = read('HelloWorld/AppDelegate.swift');
  const result = adoptScenes(protectComputerLinks(source));
  assert.equal(protectComputerLinks(adoptScenes(source)), result);
  assert.match(result, /class AppDelegate: ExpoAppDelegate, ExpoReactNativeFactoryProvider \{/);
  assert.match(result, /reactNativeFactory = factory/);
  assert.doesNotMatch(result, /UIScreen\.main|startReactNative/);
  assert.equal(adoptScenes(result), result);
  assert.throws(() => adoptScenes('class AppDelegate {}'), /Unsupported Expo/);
});

test('an unreviewed scene delegate cannot replace the pairing link filter', async () => {
  const config = withSceneLifecycle(structuredClone(require('../app.json').expo));
  await assert.rejects(async () => config.mods.ios.infoPlist({ ...config, modRequest: {}, modResults: {
    UIApplicationSceneManifest: { UISceneConfigurations: {} },
  } }), /reviewed Clarify scene delegate/);
});

test('the app target compiles the scene delegate once', async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'clarify-scene-'));
  try {
    const projectFile = path.join(root, 'project.pbxproj');
    fs.writeFileSync(projectFile, read('HelloWorld.xcodeproj/project.pbxproj'));
    const project = require('xcode').project(projectFile);
    project.parseSync();
    const config = withSceneLifecycle(structuredClone(require('../app.json').expo));
    const modRequest = { projectRoot: process.cwd(), platformProjectRoot: root, projectName: 'HelloWorld' };
    await config.mods.ios.dangerous({ ...config, modRequest });
    for (let i = 0; i < 2; i++) await config.mods.ios.xcodeproj({ ...config, modRequest, modResults: project });
    const sources = project.pbxSourcesBuildPhaseObj(project.getFirstTarget().uuid).files;
    assert.equal(sources.filter((file: { comment: string }) => file.comment === 'SceneDelegate.swift in Sources').length, 1);
    assert.deepEqual(fs.readFileSync(path.join(root, 'HelloWorld/SceneDelegate.swift')), fs.readFileSync('native/app/SceneDelegate.swift'));
  } finally { fs.rmSync(root, { recursive: true, force: true }); }
});
