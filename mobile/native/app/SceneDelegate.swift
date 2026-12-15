internal import Expo
import UIKit

// UIKit creates this class by name from UIApplicationSceneManifest. Apps linked
// with the iOS 27 SDK stop at launch without the scene lifecycle.
class SceneDelegate: ExpoAppSceneDelegate {
  override func scene(
    _ scene: UIScene,
    willConnectTo session: UISceneSession,
    options connectionOptions: UIScene.ConnectionOptions
  ) {
    let contexts = connectionOptions.urlContexts
    guard let windowScene = scene as? UIWindowScene,
      let app = UIApplication.shared.delegate as? AppDelegate else { return }

    // Background audio can keep the process alive after UIKit releases the
    // scene. Keep the same window so drafts and screens survive the return.
    if let window = app.window {
      self.window = window
      window.windowScene = windowScene
      window.makeKeyAndVisible()
      self.scene(scene, openURLContexts: contexts)
      return
    }

    guard contexts.contains(where: { Self.isComputerLink($0.url) }) else {
      super.scene(scene, willConnectTo: session, options: connectionOptions)
      return
    }
    // Connection options are read-only and Expo would copy the pairing token
    // into Linking, so start React Native without any URL.
    let window = UIWindow(windowScene: windowScene)
    self.window = window
    app.window = window
    app.reactNativeFactory?.startReactNative(
      withModuleName: app.reactNativeFactoryModuleName, in: window, launchOptions: nil)
  }

  // Expo's forwarder notifies React Native when AppDelegate does not, so the
  // AppDelegate filter alone cannot stop a pairing link here.
  override func scene(_ scene: UIScene, openURLContexts URLContexts: Set<UIOpenURLContext>) {
    let allowed = URLContexts.filter { !Self.isComputerLink($0.url) }
    if !allowed.isEmpty { super.scene(scene, openURLContexts: allowed) }
  }

  private static func isComputerLink(_ url: URL) -> Bool {
    url.scheme?.lowercased() == "clarify" && url.host?.lowercased() == "computer"
  }
}
