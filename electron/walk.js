// Frames rendered from the Tripo rig. No render loop while the pet rests.
const pet = document.querySelector("#opi");
const sprite = pet.firstElementChild;
const note = document.querySelector("#note");
const motionSprite = document.querySelector("#motion");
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
const poses = {
  fall: {frames: 9, ms: 660},
  dazed: {frames: 32, ms: 2600, still: 12},
  sit: {frames: 30, ms: 4200, still: 14},
  lie: {frames: 36, ms: 5400, still: 16},
};
for (const [name, pose] of Object.entries(poses)) {
  pose.url = "../static/pet/motion-" + name + ".webp";
  pose.image = new Image();
  pose.image.src = pose.url;
}
const leftLimit = 17, rightLimit = 177;
let visible = false, paused = false, held = false, hover = false;
let x = rightLimit, dir = -1, facing = 0, step = 0;
let timer, grabbedAt = 0, notice = 0, restUntil = 0, laps = 0;
let motion, beganAt, signalKind;

function frame(name) {
  delete pet.dataset.motion;
  if (sprite.src !== frames[name].src) sprite.src = frames[name].src;
  pet.style.left = x + "px";
}
function poseFrame(name, number) {
  const pose = poses[name];
  if (!pose.image.complete || !pose.image.naturalWidth) {
    frame("idle");
    return;
  }
  pet.dataset.motion = name;
  motionSprite.style.backgroundImage = 'url("' + pose.url + '")';
  motionSprite.style.backgroundSize = "100% " + (pose.frames * 100) + "%";
  motionSprite.style.backgroundPosition = "center " + (number / (pose.frames - 1) * 100) + "%";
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
  const elapsed = now - beganAt;
  if (motion && motion !== "fall" && elapsed >= poses[motion].ms) {
    motion = null;
    restUntil = now + 350;
    if (signalKind && notice > now) notice = now + 3800;
  }
  const impact = !held && motion === "dazed";
  note.toggleAttribute("data-impact", impact);
  note.hidden = held || motion === "fall" || (!impact && notice <= now);
  if (!note.hidden) {
    note.textContent = impact ? (elapsed < 420 ? "꽈당!" : "어질어질…") : messages[signalKind];
    note.style.left = Math.max(74, Math.min(200, x + 42)) + "px";
  }
  if (held) {
    const j = reduced.matches ? 3 : Math.floor((now - grabbedAt) / 43) % 12;
    frame("kick" + pad(j));
    delay = 42;
  } else if (motion) {
    const pose = poses[motion];
    const frameNumber = Math.max(0, Math.floor(elapsed * pose.frames / pose.ms));
    const number = reduced.matches ? (pose.still || 1) :
      motion === "fall" ? frameNumber % pose.frames : Math.min(pose.frames - 1, frameNumber);
    poseFrame(motion, number);
    delay = pose.ms / pose.frames;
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
      if (++laps % 5 === 0) {
        motion = laps % 10 === 0 ? "lie" : "sit";
        beganAt = now + delay;
      } else if (laps % 2 === 0) {
        restUntil = now + 2000;
      }
    }
  }
  timer = setTimeout(tick, delay);
}
window.opi.listen((name, value) => {
  if (name === "visible") {
    visible = value;
    held = hover = false;
    pet.classList.remove("held");
    motion = null;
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
    if (motion === "sit" || motion === "lie") motion = null;
  }
  if (name === "motion") {
    motion = Object.hasOwn(poses, value) ? value : null;
    beganAt = performance.now();
    facing = 0;
  }
  if (name === "signal" && Object.hasOwn(messages, value)) {
    signalKind = value;
    if (motion === "sit" || motion === "lie") motion = null;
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
  if (motion === "lie") {
    hit(e.clientX >= x && e.clientX <= x + 84 && e.clientY >= 89);
    return;
  }
  const dx = e.clientX - x - 42, dy = e.clientY - 96;
  hit(dy > -48 && dy < 49 && Math.abs(dx) < (dy < -26 ? 19 : dy < 20 ? 24 : 17));
});
document.addEventListener("mouseleave", () => { if (!held) hit(false); });
pet.onpointerdown = e => {
  if (e.button !== 0 || held) return;
  held = true;
  motion = null;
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
