// One orthographic camera keeps the feet fixed to the island at every aspect ratio.
const home = document.getElementById("viewAssistant");
const stage = document.getElementById("playground");
const target = document.getElementById("greetPet");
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

let world;
let active = false;
let minuteTimer;
let animation;
let poseStart = 0;
let pose = "Idle";

function refresh() {
  clearTimeout(minuteTimer);
  active = !document.hidden && stage.clientWidth > 0 && stage.clientHeight > 0;
  if (!active) {
    cancelAnimationFrame(animation);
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
  }
  world?.update(light);
  minuteTimer = setTimeout(refresh, 60000 - now.getTime() % 60000);
}

function react(name) {
  if (!active || !world) return;
  cancelAnimationFrame(animation);
  pose = name;
  poseStart = performance.now();
  const frame = (time) => {
    if (!active) return;
    const elapsed = (time - poseStart) / 1000;
    const finished = elapsed > (pose === "ThumbsUp" ? 2.6 : 1.3);
    if (finished) pose = "Idle";
    world.draw(pose, reducedMotion.matches ? 1.24 : elapsed);
    if (!finished) animation = requestAnimationFrame(frame);
  };
  frame(poseStart);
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

  const model = await new GLTFLoader().loadAsync("/static/lake/kiro.glb");
  const island = new THREE.Group();
  island.rotation.x = .135;
  island.position.y = -.11;
  island.add(model.scene);
  model.scene.rotation.y = -.13;
  model.scene.traverse((part) => {
    if (part.isMesh) {
      part.castShadow = true;
      part.receiveShadow = true;
    }
  });

  const ground = new THREE.Mesh(
    new THREE.CircleGeometry(.6, 64),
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
  let current;
  function draw(name, seconds) {
    const action = actions.get(name);
    if (current !== action) {
      current?.stop();
      current = action;
      action.play();
    }
    action.time = Math.min(seconds, action.getClip().duration - .001);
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
    draw("Idle", 0);
  }
  renderer.domElement.setAttribute("aria-hidden", "true");
  renderer.domElement.addEventListener("webglcontextlost", () => { stage.classList.remove("is-rendered"); refresh(); });
  renderer.domElement.addEventListener("webglcontextrestored", () => {
    refresh();
    stage.classList.add("is-rendered");
  });
  stage.append(renderer.domElement);
  return { update, draw };
}

new ResizeObserver(refresh).observe(stage);
new MutationObserver(refresh).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
document.addEventListener("visibilitychange", refresh);
document.addEventListener("officelang:pet", ({ detail }) => {
  if (detail.state === "happy") react("ThumbsUp");
});
document.addEventListener("officelang:result", () => {
  if (document.body.classList.contains("celebrate")) react("ThumbsUp");
});
target.addEventListener("pointerenter", () => {
  if (!reducedMotion.matches && pose !== "ThumbsUp") react("Idle");
});
refresh();
createWorld().then((result) => {
  world = result;
  refresh();
  stage.classList.add("is-rendered");
}).catch((error) => console.warn("3D 키로 대신 기본 이미지를 표시합니다.", error));
