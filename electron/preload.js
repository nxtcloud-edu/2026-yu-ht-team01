/* 오피스랭 Electron 프리로드 스크립트 (contextIsolation + sandbox 안전 브리지) */

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("officeDesktop", {
  isElectron: true,
  onFold: callback => ipcRenderer.on("opi:folded", (_, folded) => callback(Boolean(folded))),
  compact: () => ipcRenderer.send("opi:compact"),
  signal: (kind) => ipcRenderer.send("opi:signal",kind),
  platform: process.platform,
  isMac: process.platform === "darwin",
  openExternal: (url) => ipcRenderer.send("desktop:open-external", url),
  toggleAlwaysOnTop: () => ipcRenderer.invoke("desktop:toggle-pin"),
  getAlwaysOnTop: () => ipcRenderer.invoke("desktop:get-pin"),
  notify: (title, body) => ipcRenderer.send("desktop:notify", { title, body }),
  getOpenAtLogin: () => ipcRenderer.invoke("desktop:get-login"),
  setOpenAtLogin: (enabled) => ipcRenderer.invoke("desktop:set-login", Boolean(enabled)),
  onQuickAction: (callback) => {
    const handler = (_event, payload) => callback(payload);
    ipcRenderer.on("desktop:quick-action", handler);
    return () => ipcRenderer.removeListener("desktop:quick-action", handler);
  },
  onPinChanged: (callback) => {
    const handler = (_event, pinned) => callback(Boolean(pinned));
    ipcRenderer.on("desktop:pin-changed", handler);
    return () => ipcRenderer.removeListener("desktop:pin-changed", handler);
  },
});
