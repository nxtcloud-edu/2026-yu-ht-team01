// A tiny non-activating surface. The main renderer keeps the conversation and jobs alive.
const { BrowserWindow, ipcMain, Menu, screen } = require("electron");
const path = require("path");

module.exports = function desktopPet(getMain, restore) {
  let win, drag, area, pending, active = false, paused = false, saved;
  const width = 274, height = 148;
  const fromPet = e => win && !win.isDestroyed() && e.sender === win.webContents && e.senderFrame === win.webContents.mainFrame;
  const send = (name, value) => {
    if (win && !win.isDestroyed()) win.webContents.send("opi:" + name, value);
  };
  function place(x, y) {
    const clamp = (v, a, b) => Math.max(a, Math.min(b, Math.round(v)));
    saved = {x:clamp(x,area.x,area.x+area.width-width), y:clamp(y,area.y,area.y+area.height-height)};
    win.setPosition(saved.x, saved.y, false);
  }
  function hide() {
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
    win.showInactive();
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
      place(saved.x,saved.y);
      reveal();
      return;
    }
    win = new BrowserWindow({
      width, height, show:false, frame:false, transparent:true, backgroundColor:"#00000000",
      skipTaskbar:true, focusable:false, resizable:false, minimizable:false, maximizable:false,
      fullscreenable:false, hasShadow:false, alwaysOnTop:true, title:"키로",
      webPreferences:{backgroundThrottling:false,preload:path.join(__dirname,"pet-preload.js"),sandbox:true,contextIsolation:true,nodeIntegration:false}
    });
    place(area.x+area.width-width-10,area.y+area.height-height-4);
    win.setAlwaysOnTop(true,"floating");
    win.setIgnoreMouseEvents(true,{forward:true});
    win.webContents.setWindowOpenHandler(()=>({action:"deny"}));
    win.webContents.on("will-navigate",e=>e.preventDefault());
    win.once("closed",()=>{win=null; active=false;});
    win.loadFile(path.join(__dirname,"pet.html")).then(reveal).catch(()=>{hide();restore();});
  }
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
    if(action==="down") drag={...point,time:Date.now(),start:win.getPosition(),moved:false};
    if(action==="move" && drag){
      const dx=point.x-drag.x,dy=point.y-drag.y;
      if(Math.hypot(dx,dy)>4)drag.moved=true;
      if(drag.moved){
        area=screen.getDisplayNearestPoint(point).workArea;
        place(drag.start[0]+dx,drag.start[1]+dy);
      }
    }
    if(action==="up" && drag){
      const open=!drag.moved && Date.now()-drag.time<300;
      drag=null;
      if(open)restore();
    }
    if(action==="cancel")drag=null;
    if(action==="menu"){
      drag=null;
      Menu.buildFromTemplate([
        {label:"오피스랭 열기",click:restore},
        {label:"방향 바꾸기",click:()=>{paused=false;send("reverse",true);}},
        {label:paused?"다시 걷기":"걷기 멈추기", click:()=>{paused=!paused;send("paused",paused);}},
        {label:"따봉 미리보기",click:()=>send("signal","ready")},
        {label:"펫 숨기기",click:hide},
      ]).popup({window:win});
    }
  });
  return {enter,hide,isActive:()=>active};
};
