const { IOSConfig, withAppDelegate, withDangerousMod, withInfoPlist, withXcodeProject } = require('expo/config-plugins');
const fs = require('node:fs');
const path = require('node:path');

// SceneDelegate filters computer pairing links. Another delegate would pass
// their tokens to React Native, so a different manifest must stop the build.
const manifest = {
  UIApplicationSupportsMultipleScenes: false,
  UISceneConfigurations: { UIWindowSceneSessionRoleApplication: [{
    UISceneConfigurationName: 'Default Configuration',
    UISceneDelegateClassName: '$(PRODUCT_MODULE_NAME).SceneDelegate',
  }] },
};

// The scene owns the window. AppDelegate only creates the React Native factory.
function adoptScenes(source) {
  if (source.includes('ExpoReactNativeFactoryProvider')) return source;
  const declaration = 'class AppDelegate: ExpoAppDelegate {';
  const start = /\n#if os\(iOS\) \|\| os\(tvOS\)\n    window = UIWindow\(frame: UIScreen\.main\.bounds\)\n    factory\.startReactNative\(\n      withModuleName: "main",\n      in: window,\n      launchOptions: (?:launchOptions|clarifyLaunchOptions)\)\n#endif\n/;
  if (!source.includes(declaration) || !start.test(source)) throw new Error('Unsupported Expo AppDelegate template for the scene lifecycle');
  return source.replace(declaration, 'class AppDelegate: ExpoAppDelegate, ExpoReactNativeFactoryProvider {').replace(start, '');
}

module.exports = function withSceneLifecycle(config) {
  config = withInfoPlist(config, mod => {
    const current = mod.modResults.UIApplicationSceneManifest;
    if (current && JSON.stringify(current) !== JSON.stringify(manifest)) {
      throw new Error('Computer link privacy requires the reviewed Clarify scene delegate');
    }
    mod.modResults.UIApplicationSceneManifest = structuredClone(manifest);
    return mod;
  });
  config = withAppDelegate(config, mod => {
    if (mod.modResults.language !== 'swift') throw new Error('The scene lifecycle requires the pinned Swift AppDelegate');
    mod.modResults.contents = adoptScenes(mod.modResults.contents);
    return mod;
  });
  config = withDangerousMod(config, ['ios', async mod => {
    const { projectRoot, platformProjectRoot, projectName } = mod.modRequest;
    const output = path.join(platformProjectRoot, projectName);
    fs.mkdirSync(output, { recursive: true });
    fs.copyFileSync(path.join(projectRoot, 'native/app/SceneDelegate.swift'), path.join(output, 'SceneDelegate.swift'));
    return mod;
  }]);
  return withXcodeProject(config, mod => {
    const { projectName } = mod.modRequest;
    mod.modResults = IOSConfig.XcodeUtils.addBuildSourceFileToGroup({
      filepath: `${projectName}/SceneDelegate.swift`, groupName: projectName, project: mod.modResults,
    });
    return mod;
  });
};
module.exports.adoptScenes = adoptScenes;
