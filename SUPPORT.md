# Support

## Usage questions

Before opening an issue, try these checks.

1. Read the installation and provider sections in [README.md](README.md).
2. Check [docs/development.md](docs/development.md) if running from source.
3. Search [existing issues](https://github.com/jvictormaynard/clarify/issues) for the error or model ID.
4. When using a personal key, confirm it validates in **Models and services**.

If the problem persists, [open a bug report](https://github.com/jvictormaynard/clarify/issues/new?template=bug_report.yml).
Include the app version, installation method, device and operating system.
For desktop builds, include the release tag or source commit when available.
For TestFlight, include the build number. If you paired an iPhone with a
computer, describe both devices and which one showed the error.

For provider errors, give the provider, model ID, official or custom endpoint,
HTTP status and sanitized error. Omit private URLs and request bodies.

## Opening and updating the Windows app

Check the installed version in **Settings → About** and compare it with the
[latest published release](https://github.com/jvictormaynard/clarify/releases/latest).
The source version can differ from the published download.

Closing or minimizing can leave Clarify in the system tray. Use the tray icon
or the configured visibility shortcut (default **Alt+R**) to restore it. A
PyInstaller launcher and child process are one logical app instance.

When an update is downloaded, save or discard drafts, finish recording and
close the Clarify Settings window. Hiding or minimizing can retain unsaved edits
and prevent the restart. Do not delete your profile or keys to troubleshoot an
update. Include the update status message in a bug report.

## Keep secrets out of support requests

Remove personal paths, API keys, authorization headers, selected text,
transcripts and private service responses from screenshots and logs.
Never attach configuration files, credentials or personal audio.
Use the smallest synthetic example that reproduces the problem.

## Desktop diagnostic report

In **Data and privacy**, select **Generate diagnostics**. Review the report,
then select **Save diagnostics** to save a JSON file on your computer. Share it
only after review. Clarify does not send the report automatically.

The report contains the application version, environment, and technical error
metadata. It does not include your configuration, dictation history, or provider
request and response bodies.

## What belongs elsewhere

- [Report vulnerabilities privately](SECURITY.md).
- [Request a feature](https://github.com/jvictormaynard/clarify/issues/new?template=feature_request.yml).
- [Contribute a change](CONTRIBUTING.md).
- Contact your provider for billing, quota or account access questions.
