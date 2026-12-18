// One orthographic camera keeps the feet fixed to the island at every aspect ratio.
const home = document.getElementById("viewAssistant");
const stage = document.getElementById("playground");
const target = document.getElementById("greetPet");
const motionMenu = document.getElementById("kiroMotions");
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
const seoul = [37.5665, 126.9780];
const clamp = (value) => Math.min(1, Math.max(0, value));

function daylight(now) {
  const { sunrise, sunset } = SunCalc.getTimes(now, ...seoul);
  const progress = clamp((now - sunrise) / (sunset - sunrise));
  const altitude = Math.sin(progress * Math.PI);
  const twilight = Math.min(now - sunrise, sunset - now) / 60000;
  const darkMode = document.documentElement.dataset.theme === "dark";
  const night = darkMode ? 1 : clamp((20 - twilight) / 45);
  return {
    night,
    warmth: darkMode ? 0 : clamp(1 - Math.abs(twilight) / 80),
    visible: !darkMode && twilight >= 0,
    x: .23 + progress * .54,
    y: .43 - .36 * Math.pow(altitude, .8),
    altitude,
    direction: -Math.cos(progress * Math.PI),
  };
}

const restMotions = [];
let world;
let active = false;
let minuteTimer;
let animation;
let restTimer;
let motion = "Idle";
let motionTime = 0;
let restIndex = 0;

function scheduleRest() {
  clearTimeout(restTimer);
  if (!world || !active || reducedMotion.matches || !restMotions.length) return;
  restTimer = setTimeout(() => {
    if (motionMenu.open || document.activeElement?.id === "aiInput") {
      scheduleRest();
      return;
    }
    const name = restMotions[restIndex++ % restMotions.length];
    react(name);
  }, restIndex === 0 ? 9500 : 29000);
}

function refresh() {
  clearTimeout(minuteTimer);
  const wasActive = active;
  active = !document.hidden && stage.clientWidth > 0 && stage.clientHeight > 0;
  if (!active) {
    cancelAnimationFrame(animation);
    clearTimeout(restTimer);
    motionMenu.open = false;
    motion = "Idle";
    motionTime = 0;
    return;
  }
  const now = new Date();
  const light = daylight(now);
  home.style.setProperty("--night", light.night);
  home.style.setProperty("--warmth", light.warmth);
  if (!world || !stage.classList.contains("is-rendered")) {
    stage.style.setProperty("--sun-x", light.x * 100 + "%");
    stage.style.setProperty("--sun-y", light.y * 100 + "%");
    stage.style.setProperty("--sun-visible", Number(light.visible));
  } else {
    world.update(light);
    world.draw(motion, motionTime);
  }
  if (!wasActive) {
    scheduleRest();
    startIdle();
  }
  minuteTimer = setTimeout(refresh, 60000 - now.getTime() % 60000);
}

// Idle loops at ~30fps so Kiro keeps breathing instead of standing like a statue.
function startIdle() {
  cancelAnimationFrame(animation);
  if (!world || !active || reducedMotion.matches) return;
  const begin = performance.now();
  let last = 0;
  const frame = (now) => {
    animation = requestAnimationFrame(frame);
    if (now - last < 33) return;
    last = now;
    motion = "Idle";
    motionTime = ((now - begin) / 1000) % world.duration("Idle");
    world.draw(motion, motionTime);
  };
  animation = requestAnimationFrame(frame);
}

function react(name) {
  if (!active || !world || !stage.classList.contains("is-rendered")) return;
  const duration = world.duration(name);
  if (!duration) {
    scheduleRest();
    return;
  }
  cancelAnimationFrame(animation);
  clearTimeout(restTimer);
  motion = name;
  if (reducedMotion.matches) {
    motionTime = name === "ThumbsUp" ? duration * .5 : duration * .47;
    world.draw(motion, motionTime);
    return;
  }
  const hold = 0;
  const start = performance.now();
  const frame = (now) => {
    const elapsed = (now - start) / 1000;
    if (elapsed >= duration + hold) {
      motion = "Idle";
      motionTime = 0;
      world.draw(motion, motionTime);
      scheduleRest();
      startIdle();
      return;
    }
    motionTime = Math.min(elapsed, duration);
    world.draw(motion, motionTime);
    animation = requestAnimationFrame(frame);
  };
  frame(start);
}

async function createWorld() {
  const [THREE, { GLTFLoader }] = await Promise.all([
    import("three"), import("/static/lake/three/examples/jsm/loaders/GLTFLoader.js"),
  ]);
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.6));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  const scene = new THREE.Scene();
  const camera = new THREE.OrthographicCamera(-1, 1, .5, -.5, .1, 10);
  camera.position.z = 3;

  // Tripo-rigged Kiro by default; add ?kiro=v2 to compare with the hand-keyed version.
  const legacy = new URLSearchParams(location.search).get("kiro") === "v2";
  const model = await new GLTFLoader().loadAsync(legacy ? "/static/lake/kiro_v2.glb" : "/static/lake/kiro_tripo.glb");
  const island = new THREE.Group();
  island.rotation.x = .135;
  island.position.y = -.11;
  island.add(model.scene);
  model.scene.rotation.y = legacy ? -.13 : -Math.PI / 2 - .13;
  model.scene.traverse((part) => {
    if (part.isMesh) {
      part.castShadow = true;
      part.receiveShadow = true;
    }
  });

  const ground = new THREE.Mesh(
    new THREE.CircleGeometry(.68, 64),
    new THREE.ShadowMaterial({ color: 0x163a24, opacity: .38 })
  );
  ground.rotation.x = -Math.PI / 2;
  ground.scale.y = .53;
  ground.receiveShadow = true;
  island.add(ground);
  const sunLight = new THREE.DirectionalLight(0xfff3d4, 2.4);
  sunLight.castShadow = true;
  sunLight.target.position.y = .29;
  sunLight.shadow.mapSize.set(768, 768);
  Object.assign(sunLight.shadow.camera, { left: -.85, right: .85, top: .85, bottom: -.85, near: .1, far: 12 });
  sunLight.shadow.normalBias = .009;
  sunLight.shadow.bias = -.0003;
  island.add(sunLight, sunLight.target);
  const fill = new THREE.HemisphereLight(0xfffaff, 0xd4eac8, 1.85);
  scene.add(island, fill);

  // The bright limb and halo travel with the sphere without illuminating the UI.
  const sun = new THREE.Mesh(new THREE.SphereGeometry(1, 48, 32), new THREE.ShaderMaterial({
    uniforms: { warmth: { value: 0 } },
    vertexShader: `
      varying vec3 surface;
      void main() {
        surface = normalMatrix * normal;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }`,
    fragmentShader: `
      varying vec3 surface;
      uniform float warmth;
      void main() {
        vec3 n = normalize(surface);
        float intensity = dot(n, normalize(vec3(-0.35, 0.6, 0.72))) * 0.5 + 0.5;
        vec3 base = mix(vec3(1.0, 0.68, 0.20), vec3(1.0, 0.32, 0.09), warmth);
        vec3 color = mix(base, vec3(1.0, 1.0, 0.86), pow(intensity, 1.45));
        gl_FragColor = vec4(mix(color, vec3(1.0, 0.99, 0.84), pow(1.0 - n.z, 3.0)), 1.0);
      }`
  }));
  const glow = document.createElement("canvas");
  glow.width = glow.height = 128;
  const ctx = glow.getContext("2d");
  const gradient = ctx.createRadialGradient(64,64,0,64,64,64);
  gradient.addColorStop(0, "#fff8b4");
  gradient.addColorStop(.28, "#fff7aed4");
  gradient.addColorStop(1, "#ffed9900");
  ctx.fillStyle = gradient;
  ctx.fillRect(0,0,128,128);
  const halo = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(glow), depthWrite: false }));
  halo.scale.setScalar(5);
  sun.add(halo);
  scene.add(sun);

  const mixer = new THREE.AnimationMixer(model.scene);
  const actions = new Map(model.animations.map(clip => [clip.name, mixer.clipAction(clip)]));
  // Menu names that the Tripo set does not ship map to the closest clip.
  for (const [name, from] of Object.entries({ Lie: "Sit", Dazed: "Surprised" })) {
    if (!actions.has(name) && actions.has(from)) actions.set(name, actions.get(from));
  }
  let current;
  let previous;
  let fadeStart = 0;
  function draw(name, seconds) {
    const action = actions.get(name);
    if (current !== action) {
      previous?.stop();
      previous = current;
      current = action;
      action.play();
      fadeStart = performance.now();
    }
    action.time = Math.min(seconds, action.getClip().duration - .001);
    if (previous) {
      const fade = clamp((performance.now() - fadeStart) / 200);
      if (fade >= 1) {
        previous.stop();
        previous = undefined;
        action.setEffectiveWeight(1);
      } else {
        action.setEffectiveWeight(fade);
        previous.setEffectiveWeight(1 - fade);
      }
    }
    mixer.update(0);
    renderer.render(scene, camera);
  }

  function update(light) {
    const w = stage.clientWidth;
    const h = stage.clientHeight;
    const aspect = w / h;
    renderer.setSize(w, h, false);
    camera.left = -aspect / 2;
    camera.right = aspect / 2;
    camera.updateProjectionMatrix();
    const size = target.clientHeight / h;
    island.scale.setScalar(size);
    sun.visible = light.visible;
    sun.position.set((light.x - .5) * aspect, .5 - light.y, -.6);
    sun.scale.setScalar(Math.min(.043, aspect * .056));
    sun.material.uniforms.warmth.value = light.warmth;
    const isNight = light.night > .65;
    const horizontal = isNight ? -.32 : light.direction * .51;
    sunLight.position.set(horizontal * 4, 4 + light.altitude * 1.7, -.55);
    sunLight.intensity = isNight ? 1.3 : 2.4;
    sunLight.color.set(isNight ? 0xb4dcff : 0xfff4db).lerp(new THREE.Color(0xffaa5b), light.warmth);
    fill.color.set(isNight ? 0xc8dcff : 0xfffaff);
    fill.intensity = isNight ? 1.35 : 1.95;
    ground.material.opacity = isNight ? .24 : .42;
  }
  renderer.domElement.setAttribute("aria-hidden", "true");
  renderer.domElement.addEventListener("webglcontextlost", (event) => {
    event.preventDefault();
    cancelAnimationFrame(animation);
    clearTimeout(restTimer);
    stage.classList.remove("is-rendered");
    motionMenu.open = false;
    motionMenu.hidden = true;
    refresh();
  });
  renderer.domElement.addEventListener("webglcontextrestored", () => {
    stage.classList.add("is-rendered");
    motionMenu.hidden = false;
    refresh();
    scheduleRest();
    startIdle();
  });
  stage.append(renderer.domElement);
  return { update, draw, duration: name => actions.get(name)?.getClip().duration };
}

new ResizeObserver(refresh).observe(stage);
new MutationObserver(refresh).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
document.addEventListener("visibilitychange", refresh);
document.addEventListener("officelang:pet", ({ detail }) => {
});
motionMenu.addEventListener("click", (event) => {
  const name = event.target.closest("[data-motion]")?.dataset.motion;
  if (!name) return;
  motionMenu.open = false;
  motionMenu.querySelector("summary").focus({ preventScroll: true });
  react(name);
});
document.addEventListener("click", (event) => {
  if (!motionMenu.contains(event.target)) motionMenu.open = false;
});
window.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || !motionMenu.open) return;
  motionMenu.open = false;
  event.preventDefault();
  motionMenu.querySelector("summary").focus({ preventScroll: true });
}, true);
reducedMotion.addEventListener("change", () => {
  cancelAnimationFrame(animation);
  motion = "Idle";
  motionTime = 0;
  refresh();
  scheduleRest();
});
refresh();
createWorld().then((result) => {
  world = result;
  stage.classList.add("is-rendered");
  motionMenu.hidden = false;
  refresh();
  scheduleRest();
  startIdle();
}).catch((error) => console.warn("3D 키로 대신 기본 이미지를 표시합니다.", error));
