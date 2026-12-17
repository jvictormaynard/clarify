'use strict';
const {existsSync, writeFileSync, rmSync} = require('node:fs');
const path = require('node:path');
const {pathToFileURL, fileURLToPath} = require('node:url');
const {Bridge, validateRequest} = require('./bridge.cjs');
const traceFocus = require('node:util').debuglog('clarify-focus');

const meetingSize = {width: 540, height: 820};
const meetingMinimum = {width: 440, height: 480};

// Electron work areas and window bounds both use device-independent pixels.
function fitMeeting(area, bounds = meetingSize, alignRight = false) {
  const width = Math.min(area.width, Math.max(bounds.width, meetingMinimum.width));
  const height = Math.min(area.height, Math.max(bounds.height, meetingMinimum.height));
  const right = area.x + area.width - width;
  const bottom = area.y + area.height - height;
  return {
    x: alignRight ? right : Math.max(area.x, Math.min(bounds.x, right)),
    y: alignRight ? area.y : Math.max(area.y, Math.min(bounds.y, bottom)),
    width, height,
  };
}

async function startHost(
  {app, BrowserWindow, ipcMain, screen, session, Tray, Menu, nativeImage, powerMonitor, nativeTheme, shell},
  input = process.stdin,
  output = process.stdout,
  passiveWindow = process.platform === 'win32' ? require('./passive_window.node') : null,
  platform = process.platform,
  macWorkArea = process.platform === 'darwin' && platform === 'darwin' ? require('./mac_work_area.node').getWorkArea : null,
  systemSettingsBounds = process.platform === 'darwin' && platform === 'darwin' ? require('./mac_work_area.node').getSystemSettingsBounds : null,
) {
  const isMac = platform === 'darwin';
  const isWindows = platform === 'win32';
  const separateMeeting = isMac || isWindows;
  if (isMac || isWindows) {
    // Cover every window before it loads, including the on-demand meeting
    // editor and permission guide. macOS ScreenCaptureKit can ignore this.
    app.on('browser-window-created', (_event, win) => win.setContentProtection(true));
  }
  await app.whenReady();
  let stopping = false, settingsPatch = {}, workflowState = null, ready = false;
  const windows = {}, loaded = new Set(), wantsVisible = {settings: false, meeting: false};
  let windowsHidden = process.env.CLARIFY_WINDOWS_HIDDEN === '1';
  let tray, trayState, pillShown = false, pillFocusable = false, hitTimer, interactive = false, regions = [];
  // The meeting assistant in the pill: focus only while the user types, and
  // extra height above the pill only while its card is open.
  let assistantFocus = false, assistantHeight = 0;
  let meetingState, meetingAdmission, meetingMedia, meetingReleaseTimer;
  let meetingDraft = false, quitPending = false, meetingOpenPending = false, meetingTarget, meetingCreation;
  let activationPolicy, lastUserSurface = 'settings';
  const captureSurface = separateMeeting ? 'meeting' : 'settings';
  const captureWindow = () => windows[captureSurface];
  const meetingStatus = () => meetingState?.active?.status || (meetingState?.interruptedId ? 'interrupted' : undefined);
  const meetingIndicator = () => ({
    status: meetingStatus(), id: meetingState?.active?.id, level: meetingState?.level ?? 0,
    duration: Math.floor(meetingState?.active?.duration ?? 0),
    ...(meetingState?.active && meetingState.assistant ? {assistant: meetingState.assistant} : {}),
  });
  let placementTimer;
  const index = path.resolve(__dirname, '../dist/index.html');
  const icon = path.resolve(__dirname, '../icon.png');
  let draggableApp;
  if (isMac && app.isPackaged) {
    const executable = app.getPath('exe');
    const bundle = path.resolve(path.dirname(executable), '../../../../..');
    const helper = path.join('Contents', 'Helpers', 'Clarify Desktop.app', 'Contents', 'MacOS', 'Clarify Desktop');
    if (bundle.endsWith('.app') && path.relative(bundle, executable) === helper
        && existsSync(path.join(bundle, 'Contents/MacOS/Clarify'))) {
      const image = nativeImage.createFromPath(icon).resize({width: 64, height: 64});
      if (!image.isEmpty()) draggableApp = {file: bundle, icon: image};
    }
  }
  const pageUrl = pathToFileURL(index).href;
  const urls = {settings: pageUrl, pill: pageUrl + '?surface=pill', meeting: pageUrl + '?surface=meeting'};
  let permissionGuide, permissionGuideTimer, permissionGuideUrl, guidedPermission;
  const closePermissionGuide = () => {
    clearInterval(permissionGuideTimer);
    permissionGuideTimer = undefined;
    const panel = permissionGuide;
    permissionGuide = permissionGuideUrl = guidedPermission = undefined;
    if (panel && !panel.isDestroyed()) panel.destroy();
  };
  const showPermissionGuide = (permission, locale) => {
    const access = permission === 'accessibility' ? settingsPatch.dictationPermissions?.accessibility
      : settingsPatch.inputMonitoringStatus;
    if (windowsHidden || !draggableApp || !systemSettingsBounds || access === 'allowed') return;
    closePermissionGuide();
    const width = 352, height = 164, gap = 16;
    const panel = new BrowserWindow({
      width, height, show: false, type: 'panel', acceptFirstMouse: true,
      frame: false, transparent: true, focusable: false, resizable: false,
      skipTaskbar: true, hasShadow: true, title: 'Clarify',
      webPreferences: {preload: path.join(__dirname, 'preload.cjs'), contextIsolation: true, sandbox: true, nodeIntegration: false, webSecurity: true, devTools: false},
    });
    permissionGuide = panel;
    guidedPermission = permission;
    const params = new URLSearchParams({surface: 'permission-guide', locale});
    permissionGuideUrl = pageUrl + '?' + params;
    panel.webContents.setWindowOpenHandler(() => ({action: 'deny'}));
    panel.webContents.on('will-navigate', event => event.preventDefault());
    panel.webContents.on('will-attach-webview', event => event.preventDefault());
    panel.webContents.once('render-process-gone', () => {
      if (permissionGuide === panel) closePermissionGuide();
    });
    panel.once('closed', () => {
      if (permissionGuide === panel) closePermissionGuide();
    });
    panel.setAlwaysOnTop(true, 'floating');
    panel.setVisibleOnAllWorkspaces(true, {visibleOnFullScreen: true, skipTransformProcessType: true});
    const expires = Date.now() + 120000;
    const place = () => {
      if (permissionGuide !== panel) return;
      // A covered Settings window still owns the guide.
      if (Date.now() >= expires || !wantsVisible.settings || windows.settings.isMinimized()) {
        closePermissionGuide();
        return;
      }
      const bounds = systemSettingsBounds();
      if (!bounds) {
        if (panel.isVisible()) panel.hide();
        return;
      }
      const area = screen.getDisplayMatching(bounds).workArea;
      const maxX = area.x + area.width - width;
      const maxY = area.y + area.height - height;
      const right = bounds.x + bounds.width + gap, left = bounds.x - width - gap;
      const anchor = right <= maxX ? right : left >= area.x ? left : bounds.x + (bounds.width - width) / 2;
      const x = Math.round(Math.min(maxX, Math.max(area.x, anchor)));
      const y = Math.round(Math.min(maxY, Math.max(area.y, bounds.y + bounds.height - height - gap)));
      const current = panel.getBounds();
      if (x !== current.x || y !== current.y) panel.setPosition(x, y);
      if (!panel.isVisible()) {
        panel.showInactive();
        panel.webContents.send('clarify:permission-guide-presented');
      }
    };
    panel.once('ready-to-show', () => {
      if (permissionGuide !== panel) return;
      permissionGuideTimer = setInterval(place, 200).unref();
      place();
    });
    void panel.loadURL(permissionGuideUrl).catch(() => {
      if (permissionGuide === panel) closePermissionGuide();
    });
  };
  const guideSender = event => permissionGuide && event.sender === permissionGuide.webContents
    && event.senderFrame === event.sender.mainFrame && event.senderFrame?.url === permissionGuideUrl;
  const rtc = require('./webrtc-main.cjs').computerWebRTCPipe({BrowserWindow, ipcMain, session}, message => bridge.send(message));
  const stop = () => {
    if (stopping) return;
    stopping = true;
    closePermissionGuide();
    rtc.stop();
    app.quit();
  };
  const emit = (win, topic, ...args) => { if (loaded.has(win) && !win.isDestroyed()) win.webContents.send(topic, ...args); };
  const hitTest = () => {
    const point = screen.getCursorScreenPoint(), bounds = windows.pill.getContentBounds();
    const x = point.x - bounds.x, y = point.y - bounds.y;
    const hit = regions.some(rect => x >= rect.x && y >= rect.y && x < rect.x + rect.width && y < rect.y + rect.height);
    if (hit !== interactive) {
      interactive = hit; windows.pill.setIgnoreMouseEvents(!hit, {forward: true});
      emit(windows.pill, 'clarify:window-event', hit ? 'pointer-enter' : 'pointer-leave');
    }
  };
  const syncPill = () => {
    const win = windows.pill;
    if (windowsHidden || !loaded.has(win) || pillShown) return;
    pillShown = true;
    if (isMac) {
      clampPill();
      // Space and Dock changes can leave Electron's display work area cached.
      placementTimer ??= setInterval(clampPill, 250).unref();
    }
    win.showInactive();
    clearInterval(hitTimer);
    hitTimer = setInterval(hitTest, 25); hitTimer.unref();
  };
  const setPassive = passive => {
    if (!passiveWindow) return;
    const status = passiveWindow.setPassive(windows.pill.getNativeWindowHandle(), passive);
    traceFocus('%s: %s', passive ? 'close' : 'open', status);
  };
  const syncPillFocus = () => {
    const panel = (!meetingState?.active && (
      ['translation_picker', 'result', 'voice_result', 'voice_error'].includes(workflowState?.surface)
      || (workflowState?.recordingSetupFeedback === true && workflowState?.feedbackVisible === true)
    )) || (assistantFocus && !!meetingState?.active);
    const release = pillFocusable && !panel;
    if (panel !== pillFocusable) {
      // Disabling a visible Chromium window can activate its Z-order neighbor.
      if (release) { windows.pill.hide(); pillShown = false; clearInterval(hitTimer); hitTimer = undefined; }
      if (panel) setPassive(false);
      pillFocusable = panel;
      windows.pill.setFocusable(panel);
    }
    syncPill();
    // Complete the native handoff last. Re-showing the pill can otherwise
    // undo the foreground change even though it is already non-focusable.
    if (release) setPassive(true);
  };
  const clampPill = (display) => {
    const win = windows.pill, bounds = win.getBounds();
    display ??= screen.getDisplayNearestPoint({
      x: Math.round(bounds.x + bounds.width / 2),
      y: Math.round(bounds.y + bounds.height / 2),
    });
    const area = macWorkArea?.(display.id) ?? display.workArea;
    // The assistant card grows the window upward, to at most 40% of the screen.
    const height = 272 + Math.min(assistantHeight, Math.round(area.height * 0.4));
    const x = Math.round(area.x + (area.width - 660) / 2);
    const y = Math.round(area.y + area.height - height);
    if (x !== bounds.x || y !== bounds.y || bounds.width !== 660 || bounds.height !== height) {
      win.setBounds({x, y, width: 660, height});
    }
  };
  // The presence of this empty file is the preference. Creation and removal
  // are atomic and scoped to the current desktop profile.
  const menuPreference = isMac && Tray && Menu && path.join(app.getPath('userData'), 'hide-menu-during-meetings');
  let hideMeetingMenu = !!menuPreference && existsSync(menuPreference);
  const meetingMenuHidden = () => hideMeetingMenu && !windowsHidden && !!meetingState?.active;
  const syncActivationPolicy = () => {
    if (!isMac) return;
    const policy = !windowsHidden && !meetingMenuHidden() && ['settings', 'meeting'].some(surface => wantsVisible[surface] && loaded.has(windows[surface]))
      ? 'regular' : 'accessory';
    if (policy === activationPolicy) return;
    activationPolicy = policy;
    app.setActivationPolicy(policy);
  };
  const resizeMeeting = (win, area, alignRight = false) => {
    const bounds = fitMeeting(area, win.getNormalBounds(), alignRight);
    win.setMinimumSize(Math.min(area.width, meetingMinimum.width), Math.min(area.height, meetingMinimum.height));
    win.setBounds(bounds);
  };
  const showUserWindow = (surface, meetingArea) => {
    wantsVisible[surface] = true;
    const win = windows[surface];
    if (windowsHidden || !loaded.has(win)) return;
    lastUserSurface = surface;
    syncActivationPolicy();
    const currentArea = meetingArea && screen.getDisplayMatching(win.getNormalBounds()).workArea;
    const placeMeeting = currentArea && (!win.isVisible() || win.isMinimized()
      || currentArea.x !== meetingArea.x || currentArea.y !== meetingArea.y);
    win.restore();
    if (placeMeeting && !win.isMaximized()) resizeMeeting(win, meetingArea, true);
    win.show();
    win.focus();
  };
  const hideUserWindow = surface => {
    wantsVisible[surface] = false;
    if (surface === 'settings') closePermissionGuide();
    windows[surface].hide();
    syncActivationPolicy();
  };
  const deliverMeetingTarget = () => {
    emit(windows.meeting, 'clarify:window-event', 'meeting-editor', meetingTarget);
  };
  const acknowledgeMeetingInterruption = id => {
    if (id && id === meetingState?.interruptedId) {
      bridge.send({event: 'meetings-interruption-opened', meetingId: id});
    }
  };
  const showMeeting = (id, opener) => {
    if (windowsHidden) return;
    meetingTarget = meetingState?.active?.id || meetingAdmission || id;
    const area = isWindows && (opener ? screen.getDisplayMatching(opener.getBounds())
      : screen.getDisplayNearestPoint(screen.getCursorScreenPoint())).workArea;
    if (!windows.meeting) createWindow('meeting', area);
    showUserWindow('meeting', area);
    deliverMeetingTarget();
    acknowledgeMeetingInterruption(meetingTarget);
  };
  let initialPillExpanded = false;
  const applyWindow = (action) => {
    if (action === 'settings-show' || action === 'meetings-show') {
      // Python replays open windows when the desktop helper restarts. Keep
      // those requests without creating a meeting editor until restoration.
      if (windowsHidden) {
        if (action === 'settings-show') wantsVisible.settings = true;
        else meetingOpenPending = true;
        return;
      }
      if (action === 'meetings-show') {
        meetingOpenPending = true;
        if (!loaded.has(windows.settings)) return;
        if (separateMeeting && (meetingState?.active?.id || (meetingState?.setupReady && meetingState.interruptedId))) {
          meetingOpenPending = false;
          showMeeting(meetingState.active?.id || meetingState.interruptedId);
          return;
        }
      }
      showUserWindow('settings');
      emit(windows.settings, 'clarify:window-event', 'reopen');
      if (loaded.has(windows.settings) && meetingOpenPending) {
        meetingOpenPending = false;
        const target = meetingState?.active?.id || meetingState?.interruptedId;
        emit(windows.settings, 'clarify:window-event', 'meetings', target);
        if (!separateMeeting) acknowledgeMeetingInterruption(target);
      }
    } else if (action === 'settings-hide') {
      // Workflow transitions hide presentation and retain local form drafts.
      // Only a user-confirmed close sends settings-hidden and permits updates.
      hideUserWindow('settings');
    } else if (['pill-show', 'pill-hide', 'pill-toggle'].includes(action)) {
      if (!loaded.has(windows.pill)) {
        initialPillExpanded = action === 'pill-toggle' ? !initialPillExpanded : action === 'pill-show';
        return;
      }
      const presentation = {'pill-show': 'dock-expand', 'pill-hide': 'dock-collapse', 'pill-toggle': 'dock-toggle'};
      emit(windows.pill, 'clarify:window-event', presentation[action]);
      syncPill();
    }
  };
  let quitOnRestore = false;
  const requestQuit = () => {
    if (stopping || quitPending) return;
    if (!meetingDraft) { bridge.send({event: 'quit'}); return; }
    // Keep unsaved notes private until the user explicitly restores the windows.
    if (windowsHidden) { quitOnRestore = true; return; }
    quitPending = true;
    if (separateMeeting) showMeeting(meetingTarget);
    else applyWindow('settings-show');
    emit(captureWindow(), 'clarify:window-event', 'meetings-before-quit');
  };
  const bridge = new Bridge(input, output, message => {
    if (rtc.receive(message)) return;
    if (message.event === 'shutdown') { stop(); return; }
    if (message.event === 'settings-audio-stop' && typeof message.lease === 'string') {
      emit(windows.settings, 'clarify:stop-audio', message.lease);
      return;
    }
    if (message.window) { applyWindow(message.window); return; }
    if (message.event === 'recording-setup') {
      emit(windows.settings, 'clarify:window-event', 'recording-setup', message.page);
      return;
    }
    if (message.event === 'meetings' && message.state && typeof message.state === 'object') {
      const previous = meetingIndicator();
      const wasActive = !!meetingState?.active;
      meetingState = message.state;
      if (meetingMedia && (meetingState.captureId !== meetingMedia.captureId || meetingState.active?.status !== 'starting')) {
        meetingMedia.expires = 0;
      }
      emit(windows.settings, 'clarify:state', message);
      emit(windows.meeting, 'clarify:state', message);
      if (meetingMedia && !meetingReleaseTimer && (meetingState.captureId !== meetingMedia.captureId || !['starting', 'recording'].includes(meetingState.active?.status))) {
        // A renderer that cannot release its input must not keep the devices open.
        meetingReleaseTimer = setTimeout(() => captureWindow().webContents.forcefullyCrashRenderer(), 3000);
        meetingReleaseTimer.unref();
      }
      const indicator = meetingIndicator();
      if (windowsHidden || (hideMeetingMenu && wasActive !== !!meetingState.active)) refreshTray();
      if (previous.status !== indicator.status || previous.id !== indicator.id || previous.level !== indicator.level
          || previous.duration !== indicator.duration || JSON.stringify(previous.assistant) !== JSON.stringify(indicator.assistant)) {
        emit(windows.pill, 'clarify:state', {event: 'meeting-status', state: indicator});
      }
      if (!meetingState.active && (assistantFocus || assistantHeight)) {
        assistantFocus = false;
        assistantHeight = 0;
        clampPill();
      }
      if (wasActive !== !!meetingState.active) syncPillFocus();
      return;
    }
    if (message.event === 'settings' && message.state && typeof message.state === 'object') settingsPatch = {...settingsPatch, ...message.state};
    else if (message.event === 'workflow' && message.state && typeof message.state === 'object') {
      const previous = workflowState?.surface;
      workflowState = message.state;
      syncPillFocus();
      if (!windowsHidden && pillFocusable && loaded.has(windows.pill) && workflowState.surface === 'translation_picker' && previous !== workflowState.surface) {
        windows.pill.show(); windows.pill.focus();
      }
    }
    else return;
    if (message.event === 'settings') {
      const confirmed = guidedPermission === 'accessibility' ? message.state.dictationPermissions?.accessibility === 'allowed'
        : guidedPermission === 'shortcuts' && message.state.inputMonitoringStatus === 'allowed';
      if (confirmed) {
        const returnToSettings = permissionGuide?.isVisible() && systemSettingsBounds();
        closePermissionGuide();
        if (returnToSettings) showUserWindow('settings');
      } else if (message.state.practiceState?.open === false) closePermissionGuide();
      if (message.state.audioPlaybackStopRequest) emit(windows.settings, 'clarify:stop-audio', message.state.audioPlaybackStopRequest);
      emit(windows.settings, 'clarify:state', message);
    }
    else {
      emit(windows.pill, 'clarify:state', message);
      emit(windows.meeting, 'clarify:window-event', 'meeting-locale', workflowState.uiLanguage);
      refreshTray();
    }
  }, stop);
  const ownsMeetingMedia = (frame, id, captureId, status) => Boolean(meetingMedia
    && frame === meetingMedia.frame && id === meetingMedia.id && captureId === meetingMedia.captureId
    && meetingState?.captureId === captureId && meetingState.active?.id === id && meetingState.active.status === status);
  const canCapture = frame => Boolean(frame && frame === captureWindow()?.webContents.mainFrame
    && frame.url === urls[captureSurface] && Date.now() < (meetingMedia?.expires ?? 0)
    && ownsMeetingMedia(frame, meetingMedia.id, meetingMedia.captureId, 'starting'));
  const canCaptureDisplay = frame => isWindows && canCapture(frame)
    && meetingMedia.source === 'system' && !meetingMedia.displayGranted;
  session.defaultSession.setPermissionRequestHandler((wc, permission, callback, details) => {
    if (!wc || wc !== captureWindow()?.webContents || !details.isMainFrame
        || details.requestingUrl !== urls[captureSurface]) {
      callback(false); return;
    }
    // Electron requests display permission before calling the source handler.
    if (permission === 'display-capture') {
      callback(canCaptureDisplay(wc.mainFrame)); return;
    }
    const allowed = permission === 'media' && details.mediaTypes?.length === 1
      && details.mediaTypes[0] === 'audio' && canCapture(wc.mainFrame);
    callback(Boolean(allowed));
  });
  session.defaultSession.setPermissionCheckHandler((wc, permission, _origin, details) => {
    const allowed = wc === captureWindow()?.webContents && permission === 'media' && details.isMainFrame
      && details.mediaType === 'audio' && canCapture(wc.mainFrame);
    return Boolean(allowed);
  });
  session.defaultSession.setDisplayMediaRequestHandler?.((request, callback) => {
    if (!canCaptureDisplay(request.frame) || !request.userGesture || !request.audioRequested || !request.videoRequested) {
      callback(null); return;
    }
    meetingMedia.displayGranted = true;
    // Chromium requires a video track. Restrict it to our own frame and discard
    // that track in the renderer. Only the Windows loopback audio enters ASR.
    callback({video: request.frame, audio: 'loopback'});
  });
  powerMonitor?.on('suspend', () => {
    if (meetingMedia) meetingMedia.expires = 0;
    if (!stopping && !bridge.closed && (meetingState?.active || meetingAdmission)) bridge.send({event: 'meetings-suspended'});
  });
  session.defaultSession.webRequest.onBeforeRequest((details, callback) => {
    // Packaged assets and Settings-owned audio blobs. No network or arbitrary files.
    let allowed = false;
    try {
      const url = new URL(details.url);
      if (url.protocol === 'blob:' && Number.isInteger(details.webContentsId) && details.webContentsId === windows.settings?.webContents.id) {
        allowed = true;
      } else {
        const relative = path.relative(path.resolve(__dirname, '../dist'), fileURLToPath(url));
        allowed = url.protocol === 'file:' && relative !== '..' && !relative.startsWith('..' + path.sep) && !path.isAbsolute(relative);
      }
    } catch {}
    if (!allowed) process.stderr.write('Blocked content: ' + details.url + '\n');
    callback({cancel: !allowed});
  });
  const createWindow = (surface, meetingArea) => {
    const pill = surface === 'pill';
    const meeting = surface === 'meeting';
    const bounds = meeting ? fitMeeting(meetingArea || screen.getDisplayNearestPoint(screen.getCursorScreenPoint()).workArea, meetingSize, true)
      : {width: pill ? 660 : 1040, height: pill ? 272 : 760};
    const title = meeting ? 'Clarify Meeting' : isMac && !pill ? 'Clarify Settings' : 'Clarify';
    const win = new BrowserWindow({
      title, ...bounds,
      minWidth: Math.min(bounds.width, meeting ? meetingMinimum.width : pill ? 100 : 640),
      minHeight: Math.min(bounds.height, meeting ? meetingMinimum.height : pill ? 50 : 480),
      show: false, frame: meeting || (isMac && !pill), transparent: pill, backgroundColor: pill ? '#00000000' : meeting ? (nativeTheme?.shouldUseDarkColors ? '#0c0c0d' : '#ffffff')
        : nativeTheme?.shouldUseDarkColors ? '#000000' : '#f4f4f5',
      alwaysOnTop: pill, skipTaskbar: pill, focusable: !pill, resizable: !pill,
      thickFrame: !pill, hasShadow: !pill,
      icon,
      // A macOS panel can take key focus without activating the app. The
      // passive pill also needs to receive the first click while inactive.
      ...(isMac && pill ? {type: 'panel', acceptFirstMouse: true, enableLargerThanScreen: true} : {}),
      // macOS keeps the system traffic lights at their default inset over the app's
      // opaque chrome; the renderer draws window controls only on Windows and Linux.
      // The meeting window draws its own drag strip in the page color.
      ...(isMac && !pill ? {titleBarStyle: 'hiddenInset'} : {}),
      webPreferences: {preload: path.join(__dirname, 'preload.cjs'), contextIsolation: true, sandbox: true, nodeIntegration: false, webSecurity: true, backgroundThrottling: false, devTools: false},
    });
    windows[surface] = win;
    if (windowsHidden && (isMac || isWindows)) win.setOpacity(0);
    if (!isMac) win.removeMenu();
    if (surface === 'settings') for (const event of ['maximize', 'unmaximize']) win.on(event, () => emit(win, 'clarify:window-event', 'resized'));
    if (isMac && !pill) {
      win.on('page-title-updated', event => event.preventDefault());
      win.webContents.on('before-input-event', (event, input) => {
        if (input.type === 'keyDown' && input.meta && !input.control && !input.alt && !input.shift && input.key.toLowerCase() === 'w') {
          event.preventDefault();
          win.close();
        }
      });
    }
    if (pill) {
      if (isMac) {
        // The packaged presentation app is already an LSUIElement.
        win.setVisibleOnAllWorkspaces(true, {visibleOnFullScreen: true, skipTransformProcessType: true});
      }
      clampPill(screen.getPrimaryDisplay());
      win.setIgnoreMouseEvents(true, {forward: true});
      // Keep native mouse capture while preventing activation from stealing the target app.
      passiveWindow?.setPassive(win.getNativeWindowHandle(), true);
      win.setAlwaysOnTop(true, 'pop-up-menu');
    }
    win.webContents.setWindowOpenHandler(() => ({action: 'deny'}));
    win.webContents.on('will-navigate', event => event.preventDefault());
    win.webContents.on('will-attach-webview', event => event.preventDefault());
    win.webContents.on('render-process-gone', (_event, details) => {
      if (stopping) return;
      process.stderr.write('Renderer exited: ' + JSON.stringify(details) + '\n');
      stop();
    });
    win.on('close', event => {
      if (stopping) return;
      event.preventDefault();
      if (meeting) hideUserWindow(surface);
      else if (!pill) emit(win, 'clarify:window-event', 'close');
    });
    void win.loadURL(urls[surface]).catch(error => { process.stderr.write(String(error) + '\n'); stop(); });
  };
  createWindow('settings');
  createWindow('pill');
  syncActivationPolicy();
  // ScreenCaptureKit can include protected windows. While presenting, keep
  // renderers alive for audio and unsaved edits, but never map their windows.
  const setWindowsHidden = hidden => {
    if (hidden === windowsHidden) return;
    windowsHidden = hidden;
    bridge.send({event: 'windows-hidden', hidden});
    if (hidden) {
      closePermissionGuide();
      assistantFocus = false;
      clearInterval(hitTimer);
      clearInterval(placementTimer);
      hitTimer = placementTimer = undefined;
      pillShown = false;
      for (const win of Object.values(windows)) {
        emit(win, 'clarify:windows-hidden', true);
        if (isMac || isWindows) win.setOpacity(0);
        win.hide();
      }
      syncActivationPolicy();
    } else {
      for (const win of Object.values(windows)) {
        emit(win, 'clarify:windows-hidden', false);
        if (isMac || isWindows) win.setOpacity(1);
      }
      syncPillFocus();
      for (const surface of ['settings', 'meeting']) {
        if (wantsVisible[surface]) showUserWindow(surface);
      }
      if (wantsVisible.settings) emit(windows.settings, 'clarify:window-event', 'reopen');
      if (meetingOpenPending) applyWindow('meetings-show');
      if (quitOnRestore) {
        quitOnRestore = false;
        requestQuit();
      }
    }
    refreshTray();
  };
  const refreshTray = () => {
    if (!Tray || !Menu || stopping) return;
    syncActivationPolicy();
    if (meetingMenuHidden()) {
      // Let the native menu finish handling its click before removing the icon.
      if (tray) setImmediate(() => {
        if (stopping || !tray || !meetingMenuHidden()) return;
        tray.destroy();
        tray = trayState = undefined;
      });
      return;
    }
    const command = method => { void bridge.call('workflow', method, []).catch(error => process.stderr.write(String(error) + '\n')); };
    if (!tray) {
      const trayIcon = isMac ? nativeImage.createFromPath(icon).resize({width: 18, height: 18}) : icon;
      tray = new Tray(trayIcon);
      tray.setToolTip('Clarify');
      tray.on('double-click', () => { if (!windowsHidden) command('openSettings'); });
    }
    const locale = workflowState?.uiLanguage;
    const stopId = windowsHidden && ['recording', 'paused'].includes(meetingStatus()) && meetingState.active.id;
    const state = [locale || 'en', windowsHidden, stopId, hideMeetingMenu].join('/');
    if (trayState === state) return;
    trayState = state;
    const [hide, show, stopMeeting] = {
      de: ['Fenster für die Bildschirmfreigabe ausblenden', 'Clarify-Fenster einblenden', 'Besprechung beenden'],
      es: ['Ocultar ventanas para compartir pantalla', 'Mostrar ventanas de Clarify', 'Detener reunión'],
      pt: ['Ocultar janelas para compartilhar a tela', 'Mostrar janelas do Clarify', 'Parar reunião'],
      ru: ['Скрыть окна для демонстрации экрана', 'Показать окна Clarify', 'Остановить встречу'],
    }[locale] ?? ['Hide windows for screen sharing', 'Show Clarify windows', 'Stop meeting'];
    if (windowsHidden) {
      const items = [{label: show, click: () => setWindowsHidden(false)}];
      if (stopId) items.push({label: stopMeeting, click: () => {
        if (windowsHidden && meetingState?.active?.id === stopId && ['recording', 'paused'].includes(meetingStatus())) {
          emit(captureWindow(), 'clarify:window-event', 'meeting-stop', stopId);
        }
      }});
      tray.setContextMenu(Menu.buildFromTemplate(items));
      return;
    }
    const text = locale === 'de' ? {settings: 'Einstellungen', dock: 'Dock ein-/ausklappen', quit: 'Beenden', meetings: 'Besprechungen'}
      : locale === 'ru' ? {settings: 'Настройки', dock: 'Развернуть или свернуть панель', quit: 'Выйти', meetings: 'Встречи'}
      : workflowState?.trayLabels ?? {settings: 'Settings', dock: 'Expand / collapse dock', quit: 'Quit', meetings: 'Open Meetings'};
    const meetingMenuOption = {
      de: 'Clarify während Besprechungen aus der Menüleiste ausblenden',
      es: 'Ocultar Clarify en la barra de menús durante las reuniones',
      pt: 'Ocultar o Clarify da barra de menus durante reuniões',
      ru: 'Скрывать Clarify в строке меню во время встреч',
    }[locale] ?? 'Hide Clarify from the menu bar during meetings';
    tray.setContextMenu(Menu.buildFromTemplate([
      {label: text.settings, click: () => command('openSettings')},
      {label: text.meetings, click: () => bridge.send({event: 'meetings-open'})},
      {label: text.dock, click: () => command('toggleWindow')},
      {type: 'separator'},
      ...(isMac ? [{
        label: meetingMenuOption, type: 'checkbox', checked: hideMeetingMenu,
        click: item => {
          try {
            if (item.checked) writeFileSync(menuPreference, '', {flag: 'a', mode: 0o600});
            else rmSync(menuPreference, {force: true});
            hideMeetingMenu = item.checked;
          } catch (error) {
            item.checked = hideMeetingMenu;
            process.stderr.write('Could not save menu bar preference: ' + error.code + '\n');
            return;
          }
          refreshTray();
        },
      }] : []),
      {label: hide, click: () => setWindowsHidden(true)},
      {label: text.quit, click: requestQuit},
    ]));
  };
  refreshTray();
  for (const event of ['display-metrics-changed', 'display-removed', 'display-added']) screen.on?.(event, () => {
    clampPill();
    const win = windows.meeting;
    if (isWindows && win && !win.isMinimized() && !win.isMaximized()) {
      resizeMeeting(win, screen.getDisplayMatching(win.getNormalBounds()).workArea);
    }
  });
  const sender = event => {
    const surface = Object.keys(windows).find(key => windows[key].webContents === event.sender);
    if (!surface || event.senderFrame !== event.sender.mainFrame || event.senderFrame.url !== urls[surface]) throw new Error('Untrusted renderer');
    return surface;
  };
  ipcMain.handle('clarify:call', (event, channel, method, args) => {
    const surface = sender(event);
    if (channel === 'meetings' && method === 'open' && surface === 'pill' && Array.isArray(args) && !args.length) {
      bridge.send({event: 'meetings-open'});
      return null;
    }
    const pillPreference = surface === 'pill' && channel === 'settings' && method === 'savePreference'
      && Array.isArray(args) && args.length === 2 && Array.isArray(args[1]) && args[1].length === 1
      && ((args[0] === 'setLanguage' && ['auto', 'en', 'pt', 'es', 'de', 'ru'].includes(args[1][0]))
        || (args[0] === 'setDictationWritingStyle' && ['', 'natural', 'formal', 'casual', 'very_casual', 'informal', 'organized'].includes(args[1][0])));
    // The pill's assistant reaches only the active meeting, its current answer and the route on screen.
    const active = meetingState?.active?.id, assistant = meetingState?.assistant;
    const pillAssistant = surface === 'pill' && channel === 'meetings' && !!active && Array.isArray(args) && (
      (['assistantAsk', 'assistantHistory', 'assistantPrompt'].includes(method) && args[0] === active)
      || (method === 'assistantDismiss' && args.length === 0)
      || (method === 'assistantStop' && args.length === 1 && args[0] === assistant?.job?.requestId)
      || (method === 'assistantConsent' && args.length === 1 && (args[0] === assistant?.route?.key
        || (assistant?.notice?.code === 'assistant_screen_consent' && args[0] === `screen|${assistant.route?.key}`)))
      || (method === 'copy' && args.length === 1));
    if (!pillPreference && !pillAssistant && (surface === 'pill') !== (channel === 'workflow')) throw new Error('Invalid renderer channel');
    if (surface === 'meeting' && channel !== 'meetings') throw new Error('Invalid renderer channel');
    if (channel === 'meetings' && (
      (surface === 'meeting' && ['install', 'cancelInstall', 'copyMcpSetup'].includes(method))
      || (separateMeeting && surface === 'settings' && !['state', 'list', 'create', 'install', 'cancelInstall', 'copyMcpSetup'].includes(method))
    )) {
      throw new Error('Invalid renderer channel');
    }
    validateRequest(channel, method, args);
    if (channel === 'workflow' && method === 'quit') { requestQuit(); return null; }
    if (channel === 'meetings' && ['start', 'startWithOverlap', 'resume'].includes(method)) {
      const owner = captureWindow();
      const id = args[0], frame = event.senderFrame;
      if (typeof id !== 'string' || !id || meetingAdmission || meetingMedia
          || owner.isMinimized() || !owner.isVisible() || !owner.isFocused() || (separateMeeting && id !== meetingTarget)
          || (method === 'resume' && (meetingState?.active?.id !== id || meetingState.active.status !== 'paused'))) {
        throw new Error('capture_unavailable');
      }
      const source = method === 'resume' ? meetingState?.active?.source : args[1];
      meetingAdmission = id;
      return bridge.call(channel, method, args).then(result => {
        const captureId = result?.captureId;
        const admitted = captureId && meetingState?.captureId === captureId
          && meetingState.active?.id === id && meetingState.active.status === 'starting';
        if (!admitted || owner.webContents.mainFrame !== frame || frame.url !== urls[captureSurface]) {
          if (admitted) void bridge.call('meetings', 'interrupt', [id, 'capture_interrupted', captureId]).catch(() => {});
          if (captureId) bridge.send({event: 'meetings-media-released', captureId});
          throw new Error('capture_unavailable');
        }
        meetingMedia = {id, captureId, frame, source, expires: Date.now() + 55000};
        return result;
      }).finally(() => { meetingAdmission = undefined; });
    }
    if (channel === 'meetings' && ['mediaReady', 'feed', 'feedChannels'].includes(method)) {
      const [id, captureId, status] = method === 'mediaReady' ? [args[0], args[2], 'starting'] : [args[0], args[3], 'recording'];
      if (!ownsMeetingMedia(event.senderFrame, id, captureId, status)) throw new Error('capture_unavailable');
      const media = meetingMedia;
      const separate = platform === 'win32' && media.source === 'system';
      if (method !== 'mediaReady' && (method === 'feedChannels') !== separate) throw new Error('capture_unavailable');
      if (method === 'feedChannels') {
        const boundedPcm = value => typeof value === 'string' && value.length > 0 && value.length <= 13656;
        if (args.length !== 4 || !boundedPcm(args[1]) || !boundedPcm(args[2])) throw new Error('invalid_audio');
        if (media.feeding) throw new Error('capture_overload');
        media.feeding = true;
        return bridge.call(channel, method, args).finally(() => { media.feeding = false; });
      }
    }
    return bridge.call(channel, method, args);
  });
  ipcMain.handle('clarify:renderer-ready', event => {
    const surface = sender(event), win = windows[surface]; loaded.add(win);
    if (windowsHidden) emit(win, 'clarify:windows-hidden', true);
    if (surface === 'settings' && Object.keys(settingsPatch).length) emit(win, 'clarify:state', {event: 'settings', state: settingsPatch});
    if (surface === 'pill' && workflowState) emit(win, 'clarify:state', {event: 'workflow', state: workflowState});
    if (surface !== 'pill' && meetingState) emit(win, 'clarify:state', {event: 'meetings', state: meetingState});
    if (surface === 'pill' && meetingStatus()) emit(win, 'clarify:state', {event: 'meeting-status', state: meetingIndicator()});
    if (surface === 'settings' && meetingOpenPending) applyWindow('meetings-show');
    else if (surface === 'meeting') {
      emit(win, 'clarify:window-event', 'meeting-locale', workflowState?.uiLanguage);
      if (wantsVisible.meeting) showUserWindow('meeting');
      deliverMeetingTarget();
    }
    else if (wantsVisible[surface]) applyWindow(surface + '-show');
    if (surface === 'pill') {
      if (initialPillExpanded) emit(win, 'clarify:window-event', 'dock-expand');
      initialPillExpanded = false;
      syncPill();
    }
    if (loaded.has(windows.settings) && loaded.has(windows.pill) && !ready) { ready = true; bridge.send({event: 'ready'}); }
  });
  ipcMain.handle('clarify:window', (event, method, value) => {
    if (method === 'dismissPermissionGuide' && guideSender(event)) {
      closePermissionGuide();
      return;
    }
    const surface = sender(event), win = windows[surface];
    if (surface === 'settings' && method === 'openIPhoneApp' && value === undefined) {
      return shell.openExternal('https://apps.apple.com/app/id6820869157');
    }
    if (surface === 'settings' && method === 'canDragInstalledApp') return !!draggableApp;
    if (surface === 'settings' && method === 'showPermissionGuide' && ['accessibility', 'shortcuts'].includes(value?.permission)
        && ['pt', 'en', 'es', 'de', 'ru'].includes(value.locale)
        && wantsVisible.settings) {
      showPermissionGuide(value.permission, value.locale);
      return;
    }
    if (surface === 'settings' && method === 'dismissPermissionGuide') {
      closePermissionGuide();
      return;
    }
    if (surface === 'pill') {
      if (separateMeeting && method === 'newMeeting' && value === undefined) {
        if (meetingCreation) return meetingCreation;
        const existing = meetingState?.active?.id || meetingAdmission
          || (meetingState?.setupReady && meetingState.interruptedId);
        if (existing) {
          showMeeting(existing, win);
          return;
        }
        if (!meetingState?.setupReady) {
          bridge.send({event: 'meetings-open'});
          return;
        }
        meetingCreation = bridge.call('meetings', 'create', []).then(meeting => {
          if (typeof meeting?.id !== 'string' || !meeting.id) throw new Error('meeting_missing');
          if (!meetingState?.setupReady && !meetingState?.active) {
            bridge.send({event: 'meetings-open'});
            return;
          }
          showMeeting(meetingState?.interruptedId || meeting.id, win);
        }).finally(() => { meetingCreation = undefined; });
        return meetingCreation;
      }
      if (method === 'stopMeeting' && typeof value === 'string' && value === meetingState?.active?.id
          && ['recording', 'paused'].includes(meetingState.active.status) && loaded.has(captureWindow())) {
        emit(captureWindow(), 'clarify:window-event', 'meeting-stop', value);
        return;
      }
      if (method === 'assistantFocus' && typeof value === 'boolean') {
        assistantFocus = !windowsHidden && value && !!meetingState?.active;
        syncPillFocus();
        if (assistantFocus) { win.show(); win.focus(); }
        return;
      }
      if (method === 'assistantHeight' && Number.isSafeInteger(value) && value >= 0 && value <= 4096) {
        assistantHeight = meetingState?.active ? value : 0;
        clampPill();
        return;
      }
      if (method === 'regions' && Array.isArray(value) && value.length <= 16 && value.every(rect => rect && ['x', 'y', 'width', 'height'].every(key => typeof rect[key] === 'number' && Number.isFinite(rect[key]) && Math.abs(rect[key]) <= 4096))) {
        regions = value; if (pillShown) hitTest(); return;
      }
      throw new Error('Invalid pill control');
    }
    if (separateMeeting && surface === 'settings' && method === 'openMeeting'
        && typeof value === 'string' && value.length > 0 && value.length <= 80) {
      showMeeting(value, win);
      return;
    }
    if (surface === 'meeting' && method === 'closeMeeting' && typeof value === 'string') {
      if (value === meetingTarget) {
        meetingTarget = undefined;
        win.close();
      }
      return;
    }
    if (surface === 'meeting' && method === 'meetingSetup') {
      return bridge.call('workflow', 'openSettings', []).then(() => applyWindow('meetings-show'));
    }
    if (surface === 'meeting' && method === 'meetingModels') {
      return bridge.call('workflow', 'openSettings', []).then(() => {
        applyWindow('settings-show');
        emit(windows.settings, 'clarify:window-event', 'meeting-models', value === 'assistant' ? 'assistant' : 'services');
      });
    }
    if (surface !== captureSurface && ['meetingDraft', 'meetingQuitAccepted', 'meetingQuitCancelled', 'meetingAudioReleased'].includes(method)) {
      throw new Error('Invalid window control');
    }
    if (method === 'meetingDraft' && typeof value === 'boolean') {
      if (meetingDraft !== value) bridge.send({event: 'meetings-drafts', pending: value});
      meetingDraft = value;
    }
    else if (method === 'meetingQuitAccepted' && typeof value === 'boolean' && quitPending) {
      if (!value && meetingDraft) throw new Error('Unsaved meeting edits');
      quitPending = false;
      bridge.send({event: 'quit'});
    }
    else if (method === 'meetingQuitCancelled') quitPending = false;
    else if (method === 'meetingAudioReleased' && typeof value === 'string') {
      if (meetingMedia?.captureId === value && meetingMedia.frame === event.senderFrame) {
        meetingMedia = undefined;
        clearTimeout(meetingReleaseTimer);
        meetingReleaseTimer = undefined;
        bridge.send({event: 'meetings-media-released', captureId: value});
      }
    }
    else if (windowsHidden && ['minimize', 'toggleMaximize'].includes(method)) return false;
    else if (method === 'minimize') win.minimize();
    else if (method === 'toggleMaximize') { win.isMaximized() ? win.unmaximize() : win.maximize(); return win.isMaximized(); }
    else if (method === 'isMaximized') return win.isMaximized();
    else if (method === 'closeAccepted' && surface === 'settings') {
      hideUserWindow('settings');
      bridge.send({event: 'settings-hidden'});
    }
    else throw new Error('Invalid window control');
  });
  ipcMain.on('clarify:drag-installed-app', event => {
    if (!draggableApp) return;
    const win = windows.settings;
    const fromSettings = event.sender === win?.webContents && event.senderFrame === event.sender.mainFrame
        && event.senderFrame?.url === urls.settings;
    if (!fromSettings && !guideSender(event)) return;
    try {
      event.sender.startDrag(draggableApp);
    } catch {
      process.stderr.write('Could not start the Clarify app drag.\n');
    }
  });
  if (isMac) app.on('activate', () => {
    if (windowsHidden || stopping || bridge.closed) return;
    if (wantsVisible[lastUserSurface]) showUserWindow(lastUserSurface);
    else if (meetingState?.active) showMeeting(meetingState.active.id);
    else void bridge.call('workflow', 'openSettings', []).catch(error => process.stderr.write(String(error) + '\n'));
  });
  app.on('before-quit', event => {
    if (isMac && !stopping) {
      event.preventDefault();
      requestQuit();
      return;
    }
    stopping = true;
    rtc.stop();
    clearInterval(hitTimer);
    clearTimeout(meetingReleaseTimer);
    clearInterval(placementTimer);
    tray?.destroy();
    bridge.end();
  });
  app.on('window-all-closed', stop);
  return {windows, bridge};
}
module.exports = {startHost};
