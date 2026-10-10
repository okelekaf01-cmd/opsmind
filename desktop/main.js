"use strict";

const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { app, BrowserWindow, dialog, ipcMain, shell } = require("electron");
const { DesktopSupervisor, FRONTEND_ORIGIN } = require("./lib/supervisor");
const { isFrontendUrl, isApprovedIpcSender, isAllowedExternalUrl } = require("./lib/security");

const repoRoot = path.resolve(__dirname, "..");
let mainWindow;
let taskRunning = false;
let cleanupComplete = false;
let closeConfirmationOpen = false;
let quitRequested = false;
let prepareQuitDone = null;
const supervisor = new DesktopSupervisor({ repoRoot });
const startupUrl = pathToFileURL(path.join(__dirname, "renderer", "startup.html")).href;

function isApprovedSender(event) {
  return isApprovedIpcSender(event, FRONTEND_ORIGIN, startupUrl, mainWindow?.webContents);
}

function sendStatus(status) {
  mainWindow?.webContents.send("opsmind-desktop:status", status);
  if (status.phase === "ready") mainWindow?.loadURL(`${FRONTEND_ORIGIN}/chat`);
}

function waitForRendererPrepareQuit() {
  if (!mainWindow || mainWindow.isDestroyed()) return Promise.resolve();
  return new Promise((resolve) => {
    const timeout = setTimeout(() => resolve(), 1_500);
    prepareQuitDone = () => { clearTimeout(timeout); resolve(); };
    mainWindow.webContents.send("opsmind-desktop:prepare-quit");
  }).finally(() => { prepareQuitDone = null; });
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1024,
    minHeight: 680,
    show: false,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
    },
  });
  mainWindow.loadURL(startupUrl);
  mainWindow.once("ready-to-show", () => mainWindow.show());
  mainWindow.webContents.on("will-navigate", (event, url) => {
    if (!isFrontendUrl(url, FRONTEND_ORIGIN)) event.preventDefault();
  });
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (isAllowedExternalUrl(url)) void shell.openExternal(url);
    return { action: "deny" };
  });
  mainWindow.on("close", async (event) => {
    if (!taskRunning || closeConfirmationOpen) { if (closeConfirmationOpen) event.preventDefault(); return; }
    event.preventDefault();
    closeConfirmationOpen = true;
    const { response } = await dialog.showMessageBox(mainWindow, {
      type: "warning",
      message: "当前任务仍在运行",
      detail: "停止并退出会取消本桌面应用启动的服务。",
      buttons: ["继续等待", "停止并退出"],
      defaultId: 0,
      cancelId: 0,
    });
    closeConfirmationOpen = false;
    if (response === 1) {
      await waitForRendererPrepareQuit();
      taskRunning = false;
      quitRequested = true;
      app.quit();
    }
  });
  mainWindow.on("closed", () => { mainWindow = undefined; });
}

ipcMain.handle("opsmind-desktop:get-status", (event) => isApprovedSender(event) ? supervisor.status : null);
ipcMain.handle("opsmind-desktop:retry", async (event) => isApprovedSender(event) ? supervisor.retry() : null);
ipcMain.handle("opsmind-desktop:set-task-running", (event, running) => {
  if (!isApprovedSender(event)) return false;
  taskRunning = Boolean(running);
  return true;
});
ipcMain.on("opsmind-desktop:prepare-quit-complete", (event) => {
  if (isApprovedSender(event)) prepareQuitDone?.();
});

supervisor.on("status", sendStatus);
const hasInstanceLock = app.requestSingleInstanceLock();
if (hasInstanceLock) {
app.on("second-instance", () => { mainWindow?.show(); mainWindow?.focus(); });
app.whenReady().then(async () => { createWindow(); await supervisor.start(); });
app.on("window-all-closed", () => app.quit());
app.on("before-quit", (event) => {
  if (taskRunning && !quitRequested) {
    event.preventDefault();
    mainWindow?.close();
    return;
  }
  if (cleanupComplete) return;
  // Electron does not await `will-quit` listeners. Keep the event loop alive
  // until the owned process trees have received their shutdown request.
  event.preventDefault();
  void supervisor.stop().finally(() => {
    cleanupComplete = true;
    app.quit();
  });
});
} else {
  app.quit();
}
