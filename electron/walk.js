// Frames rendered from the Tripo rig. No render loop while the pet rests.
const pet = document.querySelector("#opi");
const sprite = pet.firstElementChild;
const note = document.querySelector("#note");
const reduced = matchMedia("(prefers-reduced-motion: reduce)");
const messages = {
  done:"작업 완료!", ready:"키로가 여기 있어요", review:"검토했어요", briefing:"새 브리핑이 왔어요",
  mail:"새 메일이 왔어요", slack:"슬랙 메시지가 왔어요", calendar:"일정을 반영했어요",
  meeting:"회의록이 준비됐어요", sent:"보냈어요", draft:"초안이 준비됐어요"
};
const frames = {}, pad = n => String(n).padStart(2, "0");
for (const [prefix, first, last] of [
  ["idle",0,0], ["thumb",0,0], ["step",0,15], ["right",0,15],
  ["turn",1,4], ["back",1,4], ["nod",1,17], ["kick",0,11]
]) {
  for (let i = first; i <= last; i++) {
    const name = prefix + (last ? pad(i) : "");
    const img = new Image();
    img.src = "../static/pet/" + name + ".webp";
    frames[name] = img;
  }
}
const leftLimit = 17, rightLimit = 177;
let visible = false, paused = false, held = false, hover = false;
let x = rightLimit, dir = -1, facing = 0, step = 0;
let timer, grabbedAt = 0, notice = 0, restUntil = 0, laps = 0;
function frame(name) {
  if (sprite.src !== frames[name].src) sprite.src = frames[name].src;
  pet.style.left = x + "px";
}
function turn() {
  facing += Math.sign(dir * 5 - facing);
  if (!facing) frame("idle");
  else if (Math.abs(facing) < 5) frame((facing < 0 ? "turn" : "back") + pad(Math.abs(facing)));
  else step = 0;
}
function tick() {
  clearTimeout(timer);
  if (!visible) return;
  const now = performance.now();
  let delay = 48;
  note.hidden = held || notice <= now;
  if (held) {
    const j = reduced.matches ? 3 : Math.floor((now - grabbedAt) / 43) % 12;
    frame("kick" + pad(j));
    delay = 42;
  } else if (notice > now) {
    const j = Math.floor((now - (notice - 3800)) / 62);
    frame(!reduced.matches && j < 18 ? "nod" + pad(Math.max(j, 1)) : "thumb");
    delay = j >= 18 || reduced.matches ? Math.max(20, notice - now) : 60;
  } else if (paused || reduced.matches || now < restUntil || hover) {
    facing = 0;
    frame("idle");
    if (paused || reduced.matches || hover) return;
    delay = Math.max(30, restUntil - now);
  } else if (facing !== dir * 5) {
    turn();
  } else {
    x = Math.max(leftLimit, Math.min(rightLimit, x + dir * 2.5));
    frame((dir < 0 ? "step" : "right") + pad(step++ % 16));
    if (x === leftLimit || x === rightLimit) {
      dir *= -1;
      if (++laps % 2 === 0) restUntil = now + 3600;
    }
  }
  timer = setTimeout(tick, delay);
}
window.opi.listen((name, value) => {
  if (name === "visible") {
    visible = value;
    held = hover = false;
    pet.classList.remove("held");
    notice = 0;
    restUntil = performance.now() + 650;
    window.opi.hit(false);
  }
  if (name === "paused") paused = value;
  if (name === "reverse") {
    dir = x === leftLimit ? 1 : x === rightLimit ? -1 : -dir;
    paused = false;
    hover = false;
    window.opi.hit(false);
    restUntil = 0;
  }
  if (name === "signal" && messages[value]) {
    note.textContent = messages[value];
    note.style.left = Math.max(74, Math.min(200, x + 42)) + "px";
    notice = performance.now() + 3800;
    facing = 0;
  }
  tick();
});
reduced.addEventListener("change", tick);

// Forward movement over the transparent window. Receive clicks over the character only.
function hit(on) {
  if (hover === on) return;
  hover = on;
  window.opi.hit(on);
  tick();
}
window.addEventListener("mousemove", e => {
  if (held) {
    if (e.buttons & 1) window.opi.mouse("move");
    else if (performance.now() - grabbedAt > 120) release("cancel");
    return;
  }
  const dx = e.clientX - x - 42, dy = e.clientY - 96;
  hit(dy > -48 && dy < 49 && Math.abs(dx) < (dy < -26 ? 19 : dy < 20 ? 24 : 17));
});
document.addEventListener("mouseleave", () => { if (!held) hit(false); });
pet.onpointerdown = e => {
  if (e.button !== 0 || held) return;
  held = true;
  grabbedAt = performance.now();
  pet.classList.add("held");
  pet.setPointerCapture(e.pointerId);
  window.opi.mouse("down");
  tick();
};
function release(action) {
  if (!held) return;
  held = hover = false;
  facing = 0;
  pet.classList.remove("held");
  window.opi.mouse(action);
  window.opi.hit(false);
  restUntil = performance.now() + 420;
  if (notice > grabbedAt) notice = performance.now() + 3800;
  tick();
}
window.addEventListener("pointerup", () => release("up"));
pet.onlostpointercapture = pet.onpointercancel = () => release("cancel");
window.oncontextmenu = e => {
  e.preventDefault();
  release("cancel");
  window.opi.mouse("menu");
};
