'use strict';
const {contextBridge, ipcRenderer} = require('electron');
const subscribe = (topic, listener) => {
  const callback = (_event, ...args) => listener(...args);
  ipcRenderer.on(topic, callback);
  return () => ipcRenderer.removeListener(topic, callback);
};
contextBridge.exposeInMainWorld('clarifyDesktop', Object.freeze({
  separateMeetingWindow: process.platform === 'darwin' || process.platform === 'win32',
  // macOS windows use the system traffic lights instead of drawn window controls.
  nativeTrafficLights: process.platform === 'darwin',
  call: (channel, method, args) => ipcRenderer.invoke('clarify:call', channel, method, args),
  window: (method, value) => ipcRenderer.invoke('clarify:window', method, value),
  dragInstalledApp: () => ipcRenderer.send('clarify:drag-installed-app'),
  subscribe: (listener) => subscribe('clarify:state', listener),
  onWindow: (listener) => subscribe('clarify:window-event', listener),
  ready: () => ipcRenderer.invoke('clarify:renderer-ready'),
}));

ipcRenderer.on('clarify:permission-guide-presented', () => {
  document.documentElement.classList.add('permission-guide-presented');
});

ipcRenderer.on('clarify:stop-audio', (_event, lease) => {
  if (typeof lease !== 'string') return;
  // Revoke even a pending Play response before acknowledging capture admission.
  document.dispatchEvent(new CustomEvent('clarify-stop-audio', {detail: lease}));
  for (const audio of document.querySelectorAll('audio')) audio.pause();
  void ipcRenderer.invoke('clarify:call', 'settings', 'endRecordingPlayback', [lease]);
});

// A recorder targeting a window directly can keep reading its backing store
// after hide(). Blank the document without unmounting drafts or audio.
ipcRenderer.on('clarify:windows-hidden', (_event, hidden) => {
  document.documentElement.style.opacity = hidden ? '0' : '';
});
