const {contextBridge,ipcRenderer} = require("electron");
contextBridge.exposeInMainWorld("opi",{
  hit: on=>ipcRenderer.send("opi:hit",!!on),
  mouse: action=>ipcRenderer.send("opi:mouse",action),
  listen: callback=>{
    for(const name of ["visible","paused","signal","reverse"])
      ipcRenderer.on("opi:"+name,(_,value)=>callback(name,value));
  }
});
