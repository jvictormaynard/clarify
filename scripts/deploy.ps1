[CmdletBinding()]
param(
    [string]$InstallPath = $env:CLARIFY_INSTALL_PATH,
    [string]$DesktopShellDirectory,
    # Use the physical profile of the installed app, not the build host's AppData.
    [string]$ProfilePath,
    [string]$ProfileBackupRoot,
    # Confirms no other installation/source run writes this profile and no writer
    # will start until deployment finishes. This script cannot enforce that lock.
    [switch]$ExclusiveProfileAccess,
    [switch]$BuildOnly
)

$ErrorActionPreference = "Stop"
if (-not $BuildOnly) {
    if (-not $ProfilePath -or -not $ProfileBackupRoot -or -not $ExclusiveProfileAccess) {
        throw 'Deployment requires -ProfilePath, -ProfileBackupRoot and -ExclusiveProfileAccess. Confirm the physical profile used by the installed app (CLARIFY_DATA_DIR override, otherwise AppData\Clarify), stop all other profile writers, and prevent concurrent launches until deployment finishes. BuildOnly does not need a profile.'
    }
    foreach ($profileDirectory in @($ProfilePath, $ProfileBackupRoot)) {
        if (-not [System.IO.Path]::IsPathRooted($profileDirectory) -or
            -not (Test-Path -LiteralPath $profileDirectory -PathType Container)) {
            throw 'Profile and backup root must be explicit existing absolute directories.'
        }
    }
}
$repoRoot = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'windows-build-paths.ps1')
$taskBuildPaths = Get-ClarifyWindowsBuildPaths -RepositoryPath $repoRoot
$repoVersion = Join-Path $repoRoot "version.py"
$repoExtra = Join-Path $repoRoot "extra"
$repoAssets = Join-Path $repoRoot "assets"
$repoDistribution = Join-Path $repoRoot "distribution"
$repoQmlPython = Join-Path $repoRoot "clarify\desktop"
$repoQml = Join-Path $repoQmlPython "qml"
$repoLocalAsrManifest = Join-Path $repoRoot "local_asr_manifest.json"
$repoLocalAsrLicenses = Join-Path $repoRoot "licenses"
$buildRoot = $taskBuildPaths.DeployRoot
$venvDir = Join-Path $buildRoot "venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"
$requirementsDir = Join-Path $buildRoot "requirements"
$requirementsFile = Join-Path $requirementsDir "requirements-dev.txt"
$lockFile = Join-Path $requirementsDir "requirements-lock-windows.txt"
$sourceDir = Join-Path $buildRoot "source"
$distDir = Join-Path $buildRoot "dist"
$workDir = Join-Path $buildRoot "work"
$specDir = Join-Path $buildRoot "spec"
$builtExe = Join-Path $distDir "Clarify.exe"
$pipOutLog = Join-Path $buildRoot "pip.stdout.log"
$pipErrLog = Join-Path $buildRoot "pip.stderr.log"
$versionsOutLog = Join-Path $buildRoot "versions.stdout.log"
$versionsErrLog = Join-Path $buildRoot "versions.stderr.log"
$buildOutLog = Join-Path $buildRoot "build.stdout.log"
$buildErrLog = Join-Path $buildRoot "build.stderr.log"

function ConvertTo-ProcessArgument {
    param([string]$Value)

    if ($Value -notmatch '[\s"]') {
        return $Value
    }
    return '"' + $Value.Replace('"', '\"') + '"'
}

function Invoke-LoggedProcess {
    param(
        [string]$FilePath,
        [string[]]$Arguments,
        [string]$StandardOutput,
        [string]$StandardError,
        [string]$FailureMessage
    )

    $argumentLine = ($Arguments | ForEach-Object {
        ConvertTo-ProcessArgument ([string]$_)
    }) -join " "
    $process = Start-Process -FilePath $FilePath -ArgumentList $argumentLine `
        -Wait -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput $StandardOutput `
        -RedirectStandardError $StandardError
    if ($process.ExitCode -ne 0) {
        Get-Content $StandardOutput, $StandardError -ErrorAction SilentlyContinue
        throw $FailureMessage
    }
}

function Get-IsolatedBuildPath {
    param([string]$PathValue)

    return (($PathValue -split ";") | Where-Object {
        $_ -and $_ -notmatch '[\\/]\.cache[\\/]codex-runtimes[\\/]'
    }) -join ";"
}

function Resolve-InstallPath {
    param([string]$ExplicitPath)

    if ($ExplicitPath) {
        return [Environment]::ExpandEnvironmentVariables($ExplicitPath)
    }

    $shortcut = Join-Path ([Environment]::GetFolderPath("Desktop")) "Clarify.lnk"
    if (Test-Path $shortcut) {
        $shell = New-Object -ComObject WScript.Shell
        $target = $shell.CreateShortcut($shortcut).TargetPath
        if ($target) {
            return $target
        }
    }

    return Join-Path $env:LOCALAPPDATA "Clarify\Clarify.exe"
}

function Resolve-Python {
    $commands = @("py.exe", "python.exe")
    foreach ($command in $commands) {
        $resolved = Get-Command $command -ErrorAction SilentlyContinue
        if ($resolved -and $resolved.Source -notlike "*\WindowsApps\*") {
            return $resolved.Source
        }
    }

    $installRoot = Join-Path $env:LOCALAPPDATA "Programs\Python"
    $installed = Get-ChildItem $installRoot -Filter "python.exe" -Recurse -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -notlike "*\WindowsApps\*" } |
        Sort-Object FullName -Descending |
        Select-Object -First 1
    if ($installed) {
        return $installed.FullName
    }

    throw "A Windows Python installation is required to build Clarify."
}

$targetExe = Resolve-InstallPath $InstallPath
$python = Resolve-Python
$targetDir = Split-Path -Parent $targetExe
# Reject unsafe data paths before setup, staging, build cleanup or process stops.
if (-not $BuildOnly) {
    $taskBackupRoot = [System.IO.Path]::GetFullPath($ProfileBackupRoot).TrimEnd('\', '/') + '\'
    $taskProfileRoot = [System.IO.Path]::GetFullPath($ProfilePath).TrimEnd('\', '/') + '\'
    $taskProtectedRoots = @($taskProfileRoot, $taskBackupRoot)
    $taskMutableRoots = @($repoRoot, $targetDir, $buildRoot)
    if ($DesktopShellDirectory) {
        $DesktopShellDirectory = (Resolve-Path -LiteralPath $DesktopShellDirectory -ErrorAction Stop).ProviderPath
        # Distribution notices are written beside a supplied shell, not inside it.
        $taskMutableRoots += @($DesktopShellDirectory, (Split-Path -Parent $DesktopShellDirectory))
    }
    foreach ($taskRoot in @($ProfilePath, $ProfileBackupRoot) + $taskMutableRoots) {
        $taskAncestor = [System.IO.Path]::GetFullPath($taskRoot)
        while ($taskAncestor) {
            if (Test-Path -LiteralPath $taskAncestor) {
                $taskItem = Get-Item -LiteralPath $taskAncestor -Force
                if ($taskItem.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
                    throw 'Deployment paths cannot traverse links or reparse points.'
                }
            }
            $taskAncestor = [System.IO.Path]::GetDirectoryName($taskAncestor)
        }
    }
    foreach ($taskProtectedRoot in $taskProtectedRoots) {
        foreach ($taskMutableRoot in $taskMutableRoots) {
            $taskMutablePrefix = [System.IO.Path]::GetFullPath($taskMutableRoot).TrimEnd('\', '/') + '\'
            if ($taskProtectedRoot.StartsWith($taskMutablePrefix, [System.StringComparison]::OrdinalIgnoreCase) -or
                $taskMutablePrefix.StartsWith($taskProtectedRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
                throw 'Profile and backup directories must not overlap source, installation or build trees.'
            }
        }
    }
    if ($taskProfileRoot.StartsWith($taskBackupRoot, [System.StringComparison]::OrdinalIgnoreCase) -or
        $taskBackupRoot.StartsWith($taskProfileRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw 'Profile and backup directories must be separate trees.'
    }
}

if (-not $DesktopShellDirectory) {
    & (Join-Path $PSScriptRoot 'setup.ps1') -Dev -SkipGitHooks
    & (Join-Path $PSScriptRoot 'build-desktop.ps1')
    if ($LASTEXITCODE -ne 0) { throw 'Desktop shell build failed.' }
    $DesktopShellDirectory = Join-Path $repoRoot 'dist\desktop-shell'
}
$DesktopShellDirectory = (Resolve-Path -LiteralPath $DesktopShellDirectory -ErrorAction Stop).ProviderPath
if (-not (Test-Path -LiteralPath (Join-Path $DesktopShellDirectory 'Clarify Desktop.exe') -PathType Leaf)) {
    throw 'The Electron desktop shell executable is missing.'
}
if (-not (Test-Path -LiteralPath (Join-Path $DesktopShellDirectory 'resources\app.asar') -PathType Leaf) -and
    -not (Test-Path -LiteralPath (Join-Path $DesktopShellDirectory 'resources\app\package.json') -PathType Leaf)) {
    throw 'The Electron desktop shell has no application payload.'
}
$presentationInput = $DesktopShellDirectory
$presentationInputs = Split-Path -Parent $presentationInput
$backupExe = "$targetExe.electron-backup-$([DateTime]::UtcNow.ToString('yyyyMMddHHmmss'))"

Write-Host "Building Clarify..."
New-Item $buildRoot, $requirementsDir -ItemType Directory -Force | Out-Null
Copy-Item (Join-Path $repoRoot "requirements.txt") $requirementsDir -Force
Copy-Item (Join-Path $repoRoot "requirements-dev.txt") $requirementsDir -Force
Copy-Item (Join-Path $repoRoot "requirements-lock-windows.txt") $requirementsDir -Force

if (-not (Test-Path $venvPython)) {
    Write-Host "Creating isolated build environment at $venvDir..."
    Invoke-LoggedProcess $python @("-m", "venv", $venvDir) `
        $pipOutLog $pipErrLog `
        "Could not create the isolated Windows build environment."
    if (-not (Test-Path $venvPython)) {
        throw "Could not create the isolated Windows build environment."
    }
}

Invoke-LoggedProcess $venvPython @(
    "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
    "-r", $requirementsFile, "-c", $lockFile
) $pipOutLog $pipErrLog "Could not install the Windows build dependencies."

$versionScript = (
    "from importlib.metadata import version; " +
    "names=('requests','sounddevice','PySide6-Essentials','Pillow','pyinstaller'); " +
    "print(', '.join(name + ' ' + version(name) for name in names))"
)
$versionArguments = @("-c", $versionScript)
Invoke-LoggedProcess $venvPython $versionArguments `
    $versionsOutLog $versionsErrLog `
    "Could not inspect the isolated Windows build dependencies."
$dependencyVersions = (Get-Content $versionsOutLog -Raw).Trim()
Write-Host "Build dependencies: $dependencyVersions"

# Keep PyInstaller's work directory so subsequent deployments can reuse its
# dependency-analysis cache. Only refresh source inputs and final output.
$resolvedBuildRoot = [System.IO.Path]::GetFullPath($buildRoot).TrimEnd('\')
foreach ($refreshPath in @($sourceDir, $distDir)) {
    $resolvedRefreshPath = [System.IO.Path]::GetFullPath($refreshPath)
    if ([System.IO.Path]::GetDirectoryName($resolvedRefreshPath) -ne $resolvedBuildRoot) {
        throw "Refusing to refresh a path outside the isolated build directory."
    }
    if (Test-Path -LiteralPath $resolvedRefreshPath) {
        Remove-Item -LiteralPath $resolvedRefreshPath -Recurse -Force
    }
}
New-Item $sourceDir, $distDir, $workDir, $specDir -ItemType Directory -Force | Out-Null

# PyInstaller cannot reliably analyze source files over a WSL UNC path, so
# stage the required inputs on the Windows filesystem before building.
$sourceQmlPython = Join-Path $sourceDir "clarify\desktop"
$source = Join-Path $sourceQmlPython "qml_app.py"
$qml = Join-Path $sourceDir "qml"
$extra = Join-Path $sourceDir "extra"
$assets = Join-Path $sourceDir "assets"
$distribution = Join-Path $sourceDir "distribution"
$localAsrManifest = Join-Path $sourceDir "local_asr_manifest.json"
$localAsrLicenses = Join-Path $sourceDir "licenses"
foreach ($requiredPath in @(
    $repoVersion, $repoExtra, $repoAssets, $repoDistribution,
    $repoQml, $repoLocalAsrManifest, $repoLocalAsrLicenses
)) {
    if (-not (Test-Path $requiredPath)) {
        throw "Required packaged input is missing: $requiredPath"
    }
}
New-Item $sourceQmlPython -ItemType Directory -Force | Out-Null
Copy-Item (Join-Path $repoRoot 'clarify\__init__.py') (Join-Path $sourceDir 'clarify') -Force
Copy-Item (Join-Path $repoQmlPython '__init__.py') $sourceQmlPython -Force
foreach ($qmlModule in @(Get-ChildItem $repoQmlPython -Filter "qml_*.py" -File)) {
    Copy-Item $qmlModule.FullName $sourceQmlPython -Force
}
Copy-Item (Join-Path $repoQmlPython "computer_webrtc.py") $sourceQmlPython -Force
Copy-Item (Join-Path $repoQmlPython "qt_shell.py") $sourceQmlPython -Force
Copy-Item (Join-Path $repoQmlPython "recording_shortcut.py") $sourceQmlPython -Force
Copy-Item (Join-Path $repoQmlPython "core_audio.py") $sourceQmlPython -Force
Copy-Item (Join-Path $repoQmlPython "macos_clipboard.py") $sourceQmlPython -Force
Copy-Item (Join-Path $repoQmlPython "macos_hotkeys.py") $sourceQmlPython -Force
Copy-Item (Join-Path $repoQmlPython "macos_keyboard.py") $sourceQmlPython -Force
Copy-Item (Join-Path $repoQmlPython "macos_microphone_permission.py") $sourceQmlPython -Force
Copy-Item (Join-Path $repoQmlPython "history_view.py") $sourceQmlPython -Force
Copy-Item (Join-Path $repoQmlPython "dictation_practice.py") $sourceQmlPython -Force
Copy-Item (Join-Path $repoQmlPython "dictation_sounds.py") $sourceQmlPython -Force
Copy-Item (Join-Path $repoQmlPython "practice_local_model.py") $sourceQmlPython -Force
foreach ($backendModule in @(
    "account_history.py",
    "apple_clarity_provider.py",
    "audio_file_batch.py",
    "audio_file_batch_ui.py",
    "chatgpt_auth.py",
    "chatgpt_provider.py",
    "clarify_account.py",
    "cloud_defaults.py",
    "computer_host.py",
    "computer_library.py",
    "computer_live.py",
    "computer_cloudflare.py",
    "computer_processing.py",
    "computer_relay_client.py",
    "computer_relay_protocol.py",
    "connect/webrtc/account.py",
    "connect/webrtc/bridge.py",
    "connect/webrtc/control.py",
    "connect/webrtc/live.py",
    "dictionary_settings.py",
    "dictionary_snippets.py",
    "experimental_audio_history.py",
    "recording_recovery.py",
    "history_corrections.py",
    "history_store.py",
    "hotkey_config.py",
    "local_asr.py",
    "local_asr_catalog.py",
    "local_asr_batch.py",
    "local_asr_batch_assets.py",
    "local_asr_live.py",
    "local_asr_live_assets.py",
    "local_asr_streaming.py",
    "transcription_performance.py",
    "local_asr_product.py",
    "meeting_prompts.py",
    "microphone_controls.py",
    "opencode_acp.py",
    "opencode_provider.py",
    "opencode_runtime.py",
    "provider_adapters.py",
    "provider_http.py",
    "provider_registry.py",
    "provider_types.py",
    "repositories.py",
    "portable_updates.py",
    "portable_update_windows.py",
    "secret_store.py",
    "text_actions.py",
    "text_action_service.py",
    "version.py",
    "voice_translation.py",
    "voice_translation_runtime.py",
    "windows_clipboard.py",
    "windows_hotkeys.py",
    "workflow_config.py",
    "workflow_provider.py",
    "workflow_settings.py",
    "writing_styles.py",
    "workflows.py"
)) {
    $backendTarget = Join-Path $sourceDir $backendModule
    New-Item (Split-Path -Parent $backendTarget) -ItemType Directory -Force | Out-Null
    Copy-Item (Join-Path $repoRoot $backendModule) $backendTarget -Force
}
New-Item (Join-Path $sourceDir "shared") -ItemType Directory -Force | Out-Null
foreach ($catalogFile in @("__init__.py", "localization.py", "ui_strings.json", "dictation_policy.py", "writing_style_policy.py", "output_preferences.py", "rewrite_prompts.py", "text_preservation.py", "processing_contract.py", "computer_connect.py", "computer_connect.json", "computer_cloudflare.json")) {
    Copy-Item (Join-Path $repoRoot "shared\$catalogFile") (Join-Path $sourceDir "shared") -Force
}
Copy-Item $repoQml $qml -Recurse -Force
Copy-Item $repoVersion $sourceDir -Force
Copy-Item $repoExtra $extra -Recurse -Force
Copy-Item $repoAssets $assets -Recurse -Force
Copy-Item $repoDistribution $distribution -Recurse -Force
Copy-Item $repoLocalAsrManifest $localAsrManifest -Force
Copy-Item (Join-Path $repoRoot "local_asr_manifests") (Join-Path $sourceDir "local_asr_manifests") -Recurse -Force
Copy-Item $repoLocalAsrLicenses $localAsrLicenses -Recurse -Force
# Copy-Item preserves repository timestamps. Refresh staged inputs so temporary
# file cleanup does not treat a new build's older assets as abandoned files.
$stagedAt = [DateTime]::UtcNow
Get-ChildItem -LiteralPath $sourceDir -Recurse -Force | ForEach-Object {
    $_.LastWriteTimeUtc = $stagedAt
    $_.LastAccessTimeUtc = $stagedAt
}
foreach ($stagedInput in @($source, $localAsrManifest, (Join-Path $assets 'branding\clarify.ico'))) {
    if (-not (Test-Path -LiteralPath $stagedInput -PathType Leaf)) {
        throw "Staged build input is missing: $stagedInput"
    }
}
# Keep the linked SoX runtime intact, but omit files unused by the app.
Remove-Item (Join-Path $extra "sox.zip") -Force -ErrorAction SilentlyContinue
$soxDir = Join-Path $extra "sox-14.4.2"
Remove-Item (Join-Path $soxDir "*.pdf"),
    (Join-Path $soxDir "ChangeLog.txt"),
    (Join-Path $soxDir "README.txt"),
    (Join-Path $soxDir "README.win32.txt"),
    (Join-Path $soxDir "batch-example.bat"),
    (Join-Path $soxDir "wget.exe"),
    (Join-Path $soxDir "wget.ini") -Force -ErrorAction SilentlyContinue

$pyinstallerArgs = @(
    "-m", "PyInstaller",
    "--noconfirm", "--onefile", "--windowed",
    "--add-data", "$(Join-Path $sourceDir 'local_asr_manifests');local_asr_manifests",
    "--name", "Clarify",
    "--icon", (Join-Path $assets "branding\clarify.ico"),
    "--distpath", $distDir,
    "--workpath", $workDir,
    "--specpath", $specDir,
    "--additional-hooks-dir", (Join-Path $PSScriptRoot 'pyinstaller-hooks'),
    "--paths", $sourceDir,
    "--paths", $sourceQmlPython,
    "--add-data", "${extra};extra",
    "--add-data", "${assets};assets",
    "--add-data", "${distribution};distribution",
    "--add-data", "${qml};qml",
    "--add-data", "$(Join-Path $sourceDir 'shared\ui_strings.json');shared",
    "--add-data", "$(Join-Path $sourceDir 'shared\computer_connect.json');shared",
    "--add-data", "$(Join-Path $sourceDir 'shared\computer_cloudflare.json');shared",
    "--add-data", "${localAsrManifest};.",
    "--add-data", "${localAsrLicenses};licenses",
    "--hidden-import", "version",
    "--hidden-import", "qml_bridge",
    "--hidden-import", "qml_runtime",
    "--hidden-import", "qml_settings",
    "--hidden-import", "qt_shell",
    "--hidden-import", "sounddevice",
    "--hidden-import", "_sounddevice_data",
    "--exclude-module", "numpy",
    # Windows hotkeys and Ctrl+C/V are implemented with Win32 APIs. Keep the
    # cross-platform source fallback out of the packaged Windows executable.
    "--exclude-module", "keyboard"
)
foreach ($qmlModule in @(Get-ChildItem $repoQmlPython -Filter "qml_*.py" -File)) {
    if ($qmlModule.BaseName -ne "qml_app") {
        $pyinstallerArgs += @("--hidden-import", $qmlModule.BaseName)
    }
}

# Never copy or bundle the repository .env. Public and local executables read
# provider credentials from the user's Clarify config directory instead.

    & $venvPython (Join-Path $PSScriptRoot 'qt_distribution.py') --output-dir $presentationInputs --cache-dir (Join-Path $buildRoot 'qt-sources')
    if ($LASTEXITCODE -ne 0) { throw 'Qt source and notice verification failed.' }
    & $venvPython (Join-Path $PSScriptRoot 'portable_crypto_inventory.py') --output-dir $presentationInputs
    if ($LASTEXITCODE -ne 0) { throw 'Crypto attribution verification failed.' }
        $pyinstallerArgs += @('--add-data', "${DesktopShellDirectory};desktop-shell")
        $pyinstallerArgs += @('--add-data', "$(Join-Path $presentationInputs 'Clarify-desktop-payload.json');.")
    foreach ($noticeName in @('Clarify-settings.sbom.json', 'Clarify-settings-NOTICES.txt', 'Clarify-qt-NOTICES.txt', 'Clarify-crypto-NOTICES.txt')) {
        $noticePath = Join-Path $presentationInputs $noticeName
        if (-not (Test-Path -LiteralPath $noticePath -PathType Leaf)) { throw "Missing Settings inventory: $noticeName" }
        $pyinstallerArgs += @('--add-data', "${noticePath};.")
    }

$pyinstallerArgs += $source

$inheritedPath = $env:PATH
$inheritedPyInstallerConfig = $env:PYINSTALLER_CONFIG_DIR
$env:PYINSTALLER_CONFIG_DIR = Join-Path $buildRoot 'pyinstaller-cache'
$env:PATH = Get-IsolatedBuildPath $inheritedPath
try {
    Invoke-LoggedProcess $venvPython $pyinstallerArgs $buildOutLog $buildErrLog `
        "Clarify build failed. The installed version was not changed."
} finally {
    $env:PATH = $inheritedPath
    $env:PYINSTALLER_CONFIG_DIR = $inheritedPyInstallerConfig
}
if (-not (Test-Path $builtExe)) {
    throw "Clarify build completed without producing an executable."
}

$smokeOutLog = Join-Path $buildRoot "smoke.stdout.log"
$smokeErrLog = Join-Path $buildRoot "smoke.stderr.log"
$previousSmokeTest = $env:CLARIFY_IMPORT_SMOKE_TEST
$env:CLARIFY_IMPORT_SMOKE_TEST = "1"
try {
    $smoke = Start-Process -FilePath $builtExe -Wait -PassThru `
        -WindowStyle Hidden -RedirectStandardOutput $smokeOutLog `
        -RedirectStandardError $smokeErrLog
} finally {
    $env:CLARIFY_IMPORT_SMOKE_TEST = $previousSmokeTest
}
if ($smoke.ExitCode -ne 0) {
    Get-Content $smokeOutLog, $smokeErrLog -ErrorAction SilentlyContinue
    throw "Clarify import smoke test failed. The installed version was not changed."
}

& $venvPython (Join-Path $repoRoot 'scripts\check_settings_payload.py') $builtExe $presentationInput
if ($LASTEXITCODE -ne 0) { throw 'Packaged Settings inventory verification failed.' }
if ($BuildOnly) {
    Write-Host "Validated portable build: $builtExe. The installed application was not changed."
    return
}

Write-Host "Updating $targetExe..."
# Match the installed path, including legacy ClarifyVoice.exe names.
$resolvedTargetExe = [System.IO.Path]::GetFullPath($targetExe)
$taskProcessSnapshot = @(Get-CimInstance Win32_Process)
$taskAppIds = @($taskProcessSnapshot | Where-Object {
    $_.ExecutablePath -eq $resolvedTargetExe
} | Select-Object -ExpandProperty ProcessId)
$taskChildren = @()
$taskParentIds = $taskAppIds
while ($taskParentIds.Count -gt 0) {
    $taskNextChildren = @($taskProcessSnapshot | Where-Object {
        $_.ParentProcessId -in $taskParentIds -and
        $_.Name -in @('sox.exe', 'whisper-server.exe', 'Clarify Desktop.exe')
    })
    $taskChildren += $taskNextChildren
    $taskParentIds = @($taskNextChildren | Select-Object -ExpandProperty ProcessId)
}
if ($taskChildren | Where-Object { $_.Name -eq 'sox.exe' }) {
    throw 'Finish or cancel the current recording before updating Clarify. The installed version was not changed.'
}
# Force-stopping only the main process leaves local servers running. Stop only
# children owned by this installed app, never another application's processes.
$taskStopIds = @($taskChildren | Select-Object -ExpandProperty ProcessId) + $taskAppIds
foreach ($taskStopId in $taskStopIds) {
    $taskProcess = Get-Process -Id $taskStopId -ErrorAction SilentlyContinue
    if ($taskProcess) {
        # Open and retain this process handle before checking its current identity.
        # Stop-Process then targets that object, not a later reuse of its PID.
        $null = $taskProcess.Handle
        if ($taskProcess.HasExited) { continue }
        $taskExpected = $taskProcessSnapshot | Where-Object { $_.ProcessId -eq $taskStopId }
        $taskCurrent = Get-CimInstance Win32_Process -Filter "ProcessId = $taskStopId"
        if (-not $taskCurrent) { continue }
        if (-not $taskExpected.CreationDate -or -not $taskExpected.ExecutablePath -or
            $taskCurrent.CreationDate -ne $taskExpected.CreationDate -or
            $taskCurrent.ExecutablePath -ne $taskExpected.ExecutablePath -or
            $taskCurrent.ParentProcessId -ne $taskExpected.ParentProcessId) {
            throw 'A process identity changed. Deployment was cancelled without stopping that process.'
        }
        $taskProcess | Stop-Process -Force -ErrorAction Stop
        if (-not $taskProcess.WaitForExit(10000)) {
            throw 'A profile writer did not stop. Deployment was cancelled.'
        }
    }
}
$taskRemaining = @(Get-CimInstance Win32_Process | Where-Object {
    $_.ExecutablePath -eq $resolvedTargetExe -or $_.ProcessId -in $taskStopIds
})
if ($taskRemaining.Count -gt 0) {
    throw 'An application process is still running. Deployment was cancelled.'
}
# Capture opaque profile bytes after the known writers stop, before replacement
# or startup can prune experimental-audio. No allowlist or retention changes.
& $venvPython (Join-Path $PSScriptRoot 'deployment_profile_backup.py') `
    --profile $ProfilePath --backup-root $ProfileBackupRoot --exclusive-access
if ($LASTEXITCODE -ne 0) {
    throw 'The profile backup failed. The installed files were not changed and the app was not restarted.'
}
New-Item $targetDir -ItemType Directory -Force | Out-Null

$desktopShellTarget = Join-Path $targetDir 'desktop-shell'
$desktopShellBackup = $null
$desktopShellCreated = $false
try {

        # Keep Chromium beside the engine to avoid extracting it on each launch.
        $resolvedTargetDir = [System.IO.Path]::GetFullPath($targetDir).TrimEnd('\')
        $resolvedShellTarget = [System.IO.Path]::GetFullPath($desktopShellTarget)
        if ([System.IO.Path]::GetDirectoryName($resolvedShellTarget) -ne $resolvedTargetDir) {
            throw 'The desktop shell must stay inside the installation directory.'
        }
        if (Test-Path -LiteralPath $desktopShellTarget) {
            $desktopShellBackup = Join-Path $targetDir ('desktop-shell.backup-' + [DateTime]::UtcNow.ToString('yyyyMMddHHmmss'))
            if ([System.IO.Path]::GetDirectoryName([System.IO.Path]::GetFullPath($desktopShellBackup)) -ne $resolvedTargetDir) {
                throw 'The desktop shell backup must stay inside the installation directory.'
            }
            Move-Item -LiteralPath $desktopShellTarget -Destination $desktopShellBackup
        }
        $desktopShellCreated = $true
        Copy-Item -LiteralPath $DesktopShellDirectory -Destination $desktopShellTarget -Recurse



    if (Test-Path $targetExe) {
        Move-Item $targetExe $backupExe -Force
    }
    Copy-Item $builtExe $targetExe -Force
} catch {
    if (Test-Path -LiteralPath $backupExe) {
        if (Test-Path -LiteralPath $targetExe) {
            Remove-Item -LiteralPath $targetExe -Force
        }
        Copy-Item -LiteralPath $backupExe -Destination $targetExe -Force
    }
    if (-not (Test-Path $targetExe) -and (Test-Path $backupExe)) {
        Move-Item $backupExe $targetExe -Force
    }
    if ($desktopShellCreated -and (Test-Path -LiteralPath $desktopShellTarget)) {
        # Containment was checked before creating this task-owned destination.
        Remove-Item -LiteralPath $desktopShellTarget -Recurse -Force
    }
    if ($desktopShellBackup -and (Test-Path -LiteralPath $desktopShellBackup)) {
        Move-Item -LiteralPath $desktopShellBackup -Destination $desktopShellTarget
    }
    throw
}

# Let the desktop shell launch the app outside a packaged build host's MSIX
# identity. A direct child of Codex can silently use LocalCache instead of the
# user's normal AppData, making settings and installed models seem missing.
Start-Process -FilePath (Join-Path $env:WINDIR 'explorer.exe') `
    -ArgumentList ('"' + $targetExe + '"') -WindowStyle Hidden
Write-Host "Clarify was updated and restarted successfully."
