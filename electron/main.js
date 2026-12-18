/* 카에루(Kaeru) Electron 메인 프로세스
 * - 로컬 Python 서버(server.py --no-browser --port 0)를 127.0.0.1 빈 포트로 자동 실행/종료
 * - macOS 메뉴바 트레이, 창 위치/크기 복원, 항상 위에 고정, 전역 단축키(⌘⇧O) 지원
 * - 클립보드 복사 내용을 즉시 속뜻 해독 / 지뢰 탐지로 넘기는 빠른 실행 지원
 */

const {
  app,
  BrowserWindow,
  Menu,
  Notification,
  Tray,
  clipboard,
  dialog,
  globalShortcut,
  ipcMain,
  nativeImage,
  shell,
} = require("electron");

// 앱 아이콘: electron/assets/icon.png 가 있으면 Dock·창 아이콘으로 쓴다 (없으면 Electron 기본 아이콘)
let cachedIcon;
function appIcon() {
  if (cachedIcon !== undefined) return cachedIcon;
  const file = require("path").join(__dirname, "assets", "icon.png");
  const image = require("fs").existsSync(file) ? nativeImage.createFromPath(file) : null;
  cachedIcon = image && !image.isEmpty() ? image : null;
  return cachedIcon;
}
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");

const PROJECT_ROOT = path.resolve(__dirname, "..");
const READY_RE = /^READY\s+(http:\/\/127\.0\.0\.1:\d+)$/;

let mainWindow = null;
let tray = null;
let backend = null;
let backendUrl = null;
let quitting = false;
let alwaysOnTop = false;
const pet = require("./desktop-pet")(() => mainWindow, () => showWindow());

/* ---- 창 상태 저장·복원 ---- */

function statePath() {
  return path.join(app.getPath("userData"), "window-state.json");
}

function loadWindowState() {
  try {
    const raw = JSON.parse(fs.readFileSync(statePath(), "utf-8"));
    if (raw && Number.isFinite(raw.width) && Number.isFinite(raw.height)) {
      return raw;
    }
  } catch (_) {}
  return { width: 1280, height: 840 };
}

function saveWindowState(win) {
  if (!win || win.isDestroyed()) return;
  try {
    fs.writeFileSync(statePath(), JSON.stringify(win.getBounds(), null, 2), "utf-8");
  } catch (_) {}
}

/* ---- Python 백엔드 실행·종료 ---- */

function pythonCommand() {
  if (process.env.OFFICELANG_PYTHON) return process.env.OFFICELANG_PYTHON;
  return process.platform === "win32" ? "python" : "python3";
}

function startBackend() {
  return new Promise((resolve, reject) => {
    const py = pythonCommand();
    const child = spawn(py, ["server.py", "--no-browser", "--port", "0"], {
      cwd: PROJECT_ROOT,
      env: { ...process.env, PYTHONUNBUFFERED: "1" },
      stdio: ["ignore", "pipe", "pipe"],
    });
    backend = child;

    let settled = false;
    let stdoutBuf = "";
    let stderrBuf = "";

    const timer = setTimeout(() => {
      if (!settled) {
        settled = true;
        reject(new Error(`로컬 백엔드 시작 시간이 초과되었습니다.\n${stderrBuf}`));
      }
    }, 15000);

    child.stdout.on("data", (chunk) => {
      stdoutBuf += chunk.toString("utf-8");
      const lines = stdoutBuf.split(/\r?\n/);
      stdoutBuf = lines.pop() || "";
      for (const line of lines) {
        const match = READY_RE.exec(line.trim());
        if (match && !settled) {
          settled = true;
          clearTimeout(timer);
          backendUrl = match[1];
          resolve(backendUrl);
        }
      }
    });

    child.stderr.on("data", (chunk) => {
      stderrBuf = (stderrBuf + chunk.toString("utf-8")).slice(-2000);
    });

    child.on("error", (err) => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(new Error(`Python(${py})을 실행하지 못했습니다: ${err.message}`));
      }
    });

    child.on("exit", (code) => {
      backend = null;
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(new Error(`로컬 백엔드가 종료되었습니다 (코드 ${code}).\n${stderrBuf}`));
      }
    });
  });
}

function stopBackend() {
  if (!backend) return;
  const child = backend;
  backend = null;
  try {
    child.kill("SIGTERM");
    setTimeout(() => {
      try {
        if (!child.killed) child.kill("SIGKILL");
      } catch (_) {}
    }, 1500);
  } catch (_) {}
}

/* ---- 창 관리 ---- */

function isSafeExternal(url) {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:";
  } catch (_) {
    return false;
  }
}

function setAlwaysOnTop(flag) {
  alwaysOnTop = Boolean(flag);
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.setAlwaysOnTop(alwaysOnTop, "floating");
    mainWindow.webContents.send("desktop:pin-changed", alwaysOnTop);
  }
  refreshTrayMenu();
}

function createWindow(url) {
  const bounds = loadWindowState();
  const isMac = process.platform === "darwin";

  const win = new BrowserWindow({
    ...(appIcon() ? { icon: appIcon() } : {}),
    width: bounds.width,
    height: bounds.height,
    x: bounds.x,
    y: bounds.y,
    minWidth: 820,
    minHeight: 600,
    title: "카에루 (Kaeru)",
    backgroundColor: "#f5f7fb",
    titleBarStyle: isMac ? "hiddenInset" : "default",
    trafficLightPosition: isMac ? { x: 16, y: 18 } : undefined,
    show: false,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
    },
  });

  // 기능 화면을 따로 창으로 띄우는 경우(?solo=1)만 허용하고, 그 외 주소는 기본 브라우저로 보낸다.
  const handleOpen = ({ url: target }) => {
    if (backendUrl && target.startsWith(backendUrl) && target.includes("solo=1")) {
      return {
        action: "allow",
        overrideBrowserWindowOptions: {
          width: 1100,
          height: 820,
          minWidth: 640,
          minHeight: 480,
          title: "카에루",
          backgroundColor: "#faf8f5",
          webPreferences: {
            preload: path.join(__dirname, "preload.js"),
            contextIsolation: true,
            nodeIntegration: false,
            sandbox: true,
            webSecurity: true,
          },
        },
      };
    }
    if (isSafeExternal(target)) shell.openExternal(target);
    return { action: "deny" };
  };
  win.webContents.setWindowOpenHandler(handleOpen);
  win.webContents.on("did-create-window", (child) => {
    child.webContents.setWindowOpenHandler(({ url: target }) => {
      if (isSafeExternal(target)) shell.openExternal(target);
      return { action: "deny" };
    });
  });

  win.webContents.on("will-navigate", (event, target) => {
    if (!backendUrl || !target.startsWith(backendUrl)) {
      event.preventDefault();
      if (isSafeExternal(target)) shell.openExternal(target);
    }
  });

  win.once("ready-to-show", () => {
    win.setAlwaysOnTop(alwaysOnTop, "floating");
    // 로그인 시 자동 실행으로 켜진 경우에는 창을 띄우지 않고 메뉴바에서 대기한다
    const startedHidden = process.platform === "darwin" && app.getLoginItemSettings().wasOpenedAsHidden;
    if (!startedHidden) win.show();
  });
  win.on("minimize", () => { if (!quitting) pet.enter(); });
  win.on("restore", pet.hide);
  win.on("show", pet.hide);
  win.on("resize", () => saveWindowState(win));
  win.on("move", () => saveWindowState(win));

  win.on("close", (event) => {
    saveWindowState(win);
    if (isMac && !quitting) {
      event.preventDefault();
      win.hide();
    }
  });

  win.on("closed", () => {
    mainWindow = null;
  });

  win.loadURL(url);
  mainWindow = win;
}

function showWindow(routePath = null, quickPayload = null) {
  if (!mainWindow || mainWindow.isDestroyed()) {
    if (backendUrl) {
      const targetUrl = routePath ? `${backendUrl}${routePath}` : backendUrl;
      createWindow(targetUrl);
      if (quickPayload) {
        mainWindow.webContents.once("did-finish-load", () => {
          mainWindow.webContents.send("desktop:quick-action", quickPayload);
        });
      }
    }
    return;
  }

  pet.hide();
  if (mainWindow.isMinimized()) mainWindow.restore();
  mainWindow.show();
  mainWindow.focus();

  if (routePath && backendUrl) {
    const targetUrl = `${backendUrl}${routePath}`;
    if (mainWindow.webContents.getURL() !== targetUrl) {
      mainWindow.loadURL(targetUrl);
      if (quickPayload) {
        mainWindow.webContents.once("did-finish-load", () => {
          mainWindow.webContents.send("desktop:quick-action", quickPayload);
        });
      }
      return;
    }
  }

  if (quickPayload) {
    mainWindow.webContents.send("desktop:quick-action", quickPayload);
  }
}

function runClipboardAction(mode) {
  const clipText = (clipboard.readText() || "").trim();
  showWindow("/", {
    mode,
    text: clipText,
    autoRun: Boolean(clipText),
    fromClipboard: true,
  });
}

/* ---- 트레이 & 앱 메뉴 ---- */

function refreshTrayMenu() {
  if (!tray) return;
  tray.setContextMenu(
    Menu.buildFromTemplate([
      { label: "카에루 열기 (⌘⇧O)", click: () => showWindow() },
      { label: "펫으로 접기", click: pet.enter },
      { type: "separator" },
      { label: "🔍 클립보드 메시지 속뜻 해독", click: () => runClipboardAction("decode") },
      { label: "💣 클립보드 답장 지뢰 탐지", click: () => runClipboardAction("check_draft") },
      { type: "separator" },
      {
        label: alwaysOnTop ? "📌 항상 위에 고정 (켜짐)" : "📌 항상 위에 고정",
        type: "checkbox",
        checked: alwaysOnTop,
        click: () => setAlwaysOnTop(!alwaysOnTop),
      },
      { label: "🌐 서비스 소개 페이지 보기", click: () => showWindow("/landing") },
      { type: "separator" },
      {
        label: "종료",
        click: () => {
          quitting = true;
          app.quit();
        },
      },
    ])
  );
}

function createTray() {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 18 18">
    <rect x="1.5" y="2.5" width="15" height="11.5" rx="3.2" fill="none" stroke="#000000" stroke-width="1.8"/>
    <path d="M5.2 8.2h7.6M5.2 11h4.6" stroke="#000000" stroke-width="1.6" stroke-linecap="round"/>
    <path d="M6.5 14l-2 2.4V14" fill="#000000"/>
  </svg>`;
  const icon = nativeImage.createFromDataURL(
    `data:image/svg+xml;base64,${Buffer.from(svg).toString("base64")}`
  );
  if (process.platform === "darwin") icon.setTemplateImage(true);

  tray = new Tray(icon);
  tray.setToolTip("카에루 (Kaeru) — 인턴·신입 답장 코치");
  refreshTrayMenu();
  tray.on("click", () => showWindow("/"));
}

function createAppMenu() {
  const isMac = process.platform === "darwin";
  const template = [
    ...(isMac
      ? [
          {
            label: "카에루",
            submenu: [
              { role: "about", label: "카에루 정보" },
              { type: "separator" },
              { role: "hide", label: "가리기" },
              { role: "hideOthers", label: "기타 가리기" },
              { role: "unhide", label: "모두 보기" },
              { type: "separator" },
              {
                label: "종료",
                accelerator: "Command+Q",
                click: () => {
                  quitting = true;
                  app.quit();
                },
              },
            ],
          },
        ]
      : []),
    {
      label: "편집",
      submenu: [
        { role: "undo", label: "실행 취소" },
        { role: "redo", label: "다시 실행" },
        { type: "separator" },
        { role: "cut", label: "오려두기" },
        { role: "copy", label: "복사" },
        { role: "paste", label: "붙여넣기" },
        { role: "selectAll", label: "모두 선택" },
      ],
    },
    {
      label: "빠른 실행",
      submenu: [
        {
          label: "🔍 속뜻 해독 탭",
          accelerator: "CmdOrCtrl+1",
          click: () => showWindow("/", { mode: "decode", focus: true }),
        },
        {
          label: "💣 지뢰 탐지 탭",
          accelerator: "CmdOrCtrl+2",
          click: () => showWindow("/", { mode: "check_draft", focus: true }),
        },
        { type: "separator" },
        {
          label: "클립보드 속뜻 해독",
          accelerator: "CmdOrCtrl+Shift+D",
          click: () => runClipboardAction("decode"),
        },
        {
          label: "클립보드 지뢰 탐지",
          accelerator: "CmdOrCtrl+Shift+M",
          click: () => runClipboardAction("check_draft"),
        },
        { type: "separator" },
        {
          label: "서비스 소개 페이지",
          accelerator: "CmdOrCtrl+L",
          click: () => showWindow("/landing"),
        },
        {
          label: "항상 위에 고정 전환",
          accelerator: "CmdOrCtrl+Shift+P",
          click: () => setAlwaysOnTop(!alwaysOnTop),
        },
      ],
    },
    {
      label: "보기",
      submenu: [
        {label:"펫으로 접기", accelerator:"CmdOrCtrl+M", click:pet.enter},
        { role: "reload", label: "새로 고침" },
        { role: "toggleDevTools", label: "개발자 도구" },
        { type: "separator" },
        { role: "resetZoom", label: "기본 크기" },
        { role: "zoomIn", label: "확대" },
        { role: "zoomOut", label: "축소" },
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

/* ---- IPC ---- */

ipcMain.on("desktop:open-external", (_event, url) => {
  if (isSafeExternal(url)) shell.openExternal(url);
});

ipcMain.handle("desktop:toggle-pin", () => {
  setAlwaysOnTop(!alwaysOnTop);
  return alwaysOnTop;
});

ipcMain.handle("desktop:get-pin", () => alwaysOnTop);

// 컴퓨터를 켤 때 자동 실행 (창은 숨긴 채 메뉴바에서 대기 → 아침 브리핑을 놓치지 않음)
ipcMain.handle("desktop:get-login", () => Boolean(app.getLoginItemSettings().openAtLogin));
ipcMain.handle("desktop:set-login", (_event, enabled) => {
  app.setLoginItemSettings({ openAtLogin: Boolean(enabled), openAsHidden: true });
  return Boolean(app.getLoginItemSettings().openAtLogin);
});

ipcMain.on("desktop:notify", (_event, payload) => {
  if (pet.isActive() || !Notification.isSupported() || !payload || !payload.title) return;
  const note = new Notification({
    title: String(payload.title),
    body: String(payload.body || ""),
  });
  note.on("click", () => showWindow("/"));
  note.show();
});

/* ---- 생명주기 ---- */

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", () => showWindow("/"));

  app.whenReady().then(async () => {
    if (process.platform === "darwin" && appIcon()) app.dock.setIcon(appIcon());
    try {
      const url = await startBackend();
      createAppMenu();
      createTray();
      createWindow(url);
      globalShortcut.register("CommandOrControl+Shift+O", () => showWindow("/", { focus: true }));
    } catch (error) {
      dialog.showErrorBox("카에루를 시작하지 못했습니다", error.message);
      quitting = true;
      app.quit();
    }
  });

  app.on("activate", () => showWindow("/"));

  app.on("before-quit", () => {
    quitting = true;
    globalShortcut.unregisterAll();
    stopBackend();
  });

  app.on("window-all-closed", () => {
    if (process.platform !== "darwin") {
      quitting = true;
      app.quit();
    }
  });
}
