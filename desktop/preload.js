"use strict";

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("opsmindDesktop", Object.freeze({
  getStatus: () => ipcRenderer.invoke("opsmind-desktop:get-status"),
  onStatus: (listener) => {
    if (typeof listener !== "function") throw new TypeError("onStatus requires a function");
    const handler = (_event, status) => listener(status);
    ipcRenderer.on("opsmind-desktop:status", handler);
    return () => ipcRenderer.removeListener("opsmind-desktop:status", handler);
  },
  retry: () => ipcRenderer.invoke("opsmind-desktop:retry"),
  setTaskRunning: (running) => ipcRenderer.invoke("opsmind-desktop:set-task-running", Boolean(running)),
  onPrepareQuit: (listener) => {
    if (typeof listener !== "function") throw new TypeError("onPrepareQuit requires a function");
    const handler = async () => {
      try { await listener(); } finally { ipcRenderer.send("opsmind-desktop:prepare-quit-complete"); }
    };
    ipcRenderer.on("opsmind-desktop:prepare-quit", handler);
    return () => ipcRenderer.removeListener("opsmind-desktop:prepare-quit", handler);
  },
}));
