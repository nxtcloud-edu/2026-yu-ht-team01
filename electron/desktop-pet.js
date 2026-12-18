// A tiny non-activating surface. The main renderer keeps the conversation and jobs alive.
const { app, BrowserWindow, ipcMain, Menu, screen } = require("electron");
const path = require("path");

module.exports = function desktopPet(getMain, restore) {
  let win, drag, area, pending, active = false, paused = false, saved;
  let fallTimer;
  const width = 274, height = 148;
  const floor = () => area.y + Math.max(0, area.height - height);
  const fromPet = e => win && !win.isDestroyed() && e.sender === win.webContents && e.senderFrame === win.webContents.mainFrame;
  const send = (name, value) => {
    if (win && !win.isDestroyed()) win.webContents.send("opi:" + name, value);
  };
  function place(x, y) {
    const clamp = (v, a, b) => Math.max(a, Math.min(b, Math.round(v)));
    saved = {x:clamp(x,area.x,area.x+area.width-width), y:clamp(y,area.y,floor())};
    win.setPosition(saved.x, saved.y, false);
  }
  function stopFall() {
    clearTimeout(fallTimer);
    fallTimer = null;
  }
  function drop() {
    stopFall();
    const start = saved.y;
    const distance = floor() - start;
    if (distance <= 2) {
      place(saved.x, floor());
      send("motion", "idle");
      return;
    }
    const gravity = 2900;
    const startedAt = performance.now();
    send("motion", "fall");
    function step() {
      if (!active || !win || win.isDestroyed() || drag) {
        stopFall();
        return;
      }
      const elapsed = (performance.now() - startedAt) / 1000;
      const next = start + gravity * elapsed ** 2 / 2;
      place(saved.x, next);
      if (next >= floor()) {
        stopFall();
        send("motion", distance >= 30 ? "dazed" : "idle");
      } else {
        fallTimer = setTimeout(step, 16);
      }
    }
    step();
  }
  function hide() {
    stopFall();
    if (active && getMain() && !getMain().isDestroyed()) getMain().webContents.send("opi:folded", false);
    active = false;
    drag = pending = null;
    if (win && !win.isDestroyed()) {
      win.hide();
      send("visible", false);
    }
  }
  function reveal() {
    if (!active || !win || win.isDestroyed()) return;
    const main = getMain();
    if (main && !main.isDestroyed() && !main.isMinimized()) main.hide();
    main?.webContents.send("opi:folded", true);
    // 접자마자 펫이 키보드 포커스를 받아 Esc를 한 번 더 누르면 바로 펼쳐진다.
    // 다른 앱을 누르면 포커스가 넘어가므로 다른 앱의 Esc는 가로채지 않는다.
    win.show();
    win.focus();
    send("visible", true);
    send("paused", paused);
    if (pending) send("signal", pending);
    pending = null;
  }
  function enter() {
    const main = getMain();
    if (!main || main.isDestroyed() || active) return;
    active = true;
    area = screen.getDisplayMatching(main.getBounds()).workArea;
    if (win && !win.isDestroyed()) {
      place(saved.x, floor());
      reveal();
      return;
    }
    win = new BrowserWindow({
      width, height, show:false, frame:false, transparent:true, backgroundColor:"#00000000",
      skipTaskbar:true, focusable:true, resizable:false, minimizable:false, maximizable:false,
      fullscreenable:false, hasShadow:false, alwaysOnTop:true, title:"키로",
      webPreferences:{backgroundThrottling:false,preload:path.join(__dirname,"pet-preload.js"),sandbox:true,contextIsolation:true,nodeIntegration:false}
    });
    place(area.x + area.width - width - 10, floor());
    win.setAlwaysOnTop(true,"floating");
    win.setIgnoreMouseEvents(true,{forward:true});
    win.webContents.setWindowOpenHandler(()=>({action:"deny"}));
    win.webContents.on("will-navigate",e=>e.preventDefault());
    win.webContents.on("before-input-event",(e,input)=>{
      if (input.type === "keyDown" && input.key === "Escape" && active) {
        e.preventDefault();
        restore();
      }
    });
    win.once("closed", () => {
      stopFall();
      win = null;
      active = false;
    });
    win.loadFile(path.join(__dirname,"pet.html")).then(reveal).catch(()=>{hide();restore();});
  }
  const updateFloor = () => {
    if (!active || !win || win.isDestroyed()) return;
    area = screen.getDisplayMatching(win.getBounds()).workArea;
    if (drag) {
      place(saved.x, saved.y);
    } else {
      stopFall();
      place(saved.x, floor());
      send("motion", "idle");
    }
  };
  app.whenReady().then(() => {
    screen.on("display-metrics-changed", updateFloor);
    screen.on("display-removed", updateFloor);
  });
  ipcMain.on("opi:compact",e=>{ if(e.sender===getMain()?.webContents) enter(); });
  const signals = new Set(["done","briefing","mail","slack","calendar","meeting","sent","draft","review","ready"]);
  ipcMain.on("opi:signal",(e,kind)=>{
    const main=getMain();
    if (!main || !active || !signals.has(kind)) return;
    const source=BrowserWindow.fromWebContents(e.sender);
    if (!source || new URL(e.sender.getURL()).origin!==new URL(main.webContents.getURL()).origin) return;
    if (!win?.isVisible()) pending=kind;
    else send("signal",kind);
  });
  ipcMain.on("opi:hit",(e,hit)=>{
    if(fromPet(e)&&!drag) win.setIgnoreMouseEvents(!hit, {forward:true});
  });
  ipcMain.on("opi:mouse",(e,action)=>{
    if(!fromPet(e)||!active) return;
    const point=screen.getCursorScreenPoint();
    if (action === "down") {
      stopFall();
      drag = { ...point, time:Date.now(), start:win.getPosition(), moved:false };
    }
    if(action==="move" && drag){
      const dx=point.x-drag.x,dy=point.y-drag.y;
      if(Math.hypot(dx,dy)>4)drag.moved=true;
      if(drag.moved){
        area=screen.getDisplayNearestPoint(point).workArea;
        place(drag.start[0]+dx,drag.start[1]+dy);
      }
    }
    if ((action === "up" || action === "cancel") && drag) {
      const open = action === "up" && !drag.moved && Date.now() - drag.time < 300;
      drag = null;
      if (open) restore();
      else drop();
    }
    if (action === "menu") {
      if (drag) {
        drag = null;
        drop();
      }
      Menu.buildFromTemplate([
        {label:"카에루 열기",click:restore},
        {label:"방향 바꾸기",click:()=>{paused=false;send("reverse",true);}},
        {label:paused?"다시 걷기":"걷기 멈추기", click:()=>{paused=!paused;send("paused",paused);}},
        {label:"앉기",click:()=>{if (!fallTimer) send("motion","sit");}},
        {label:"눕기",click:()=>{if (!fallTimer) send("motion","lie");}},
        {label:"따봉 미리보기",click:()=>send("signal","ready")},
        {label:"펫 숨기기",click:hide},
      ]).popup({window:win});
    }
  });
  return {enter,hide,isActive:()=>active};
};
