/* 대화로 화면 꾸미기: 서버가 검증한 설정값만 적용한다 (저장은 이 브라우저의 localStorage) */
(() => {
  const KEY = "officelang_customize_v1";
  const THEME_KEY = "officelang_theme_v1";
  const DEFAULTS = {
    theme: "light", accent: "#167859", fontScale: 1, density: "comfortable",
    radius: "round", font: "sans", layout: "side", hiddenTabs: [], hidePresets: false, pet: true,
  };
  const root = document.documentElement;
  let settings = { ...DEFAULTS };

  const $ = (id) => document.getElementById(id);
  const fab = $("customizeFab"), panel = $("customizePanel"), log = $("customizeLog");
  const form = $("customizeForm"), input = $("customizeInput");

  function load() {
    try {
      return { ...DEFAULTS, ...JSON.parse(localStorage.getItem(KEY) || "{}") };
    } catch {
      return { ...DEFAULTS };
    }
  }

  function apply(s) {
    root.style.setProperty("--accent", s.accent);
    root.style.setProperty("--accent-hover", `color-mix(in srgb, ${s.accent} 82%, black)`);
    root.style.setProperty("--accent-soft", `color-mix(in srgb, ${s.accent} 12%, var(--bg-elevated))`);
    root.style.setProperty("--accent-border", `color-mix(in srgb, ${s.accent} 35%, var(--bg-elevated))`);
    root.style.setProperty("--ui-scale", String(s.fontScale));
    root.dataset.density = s.density;
    root.dataset.radius = s.radius;
    root.dataset.font = s.font;
    root.dataset.layout = s.layout;
    root.dataset.pet = s.pet === false ? "off" : "on";

    if (root.getAttribute("data-theme") !== s.theme) {
      root.setAttribute("data-theme", s.theme);
      localStorage.setItem(THEME_KEY, s.theme);
      const btn = $("themeToggleBtn");
      if (btn) btn.setAttribute("aria-label", s.theme === "dark" ? "라이트 모드 전환" : "다크 모드 전환");
    }

    document.querySelectorAll(".nav-pill").forEach((pill) => {
      pill.classList.toggle("hidden", s.hiddenTabs.includes(pill.dataset.view));
    });
    const presets = $("presetDetails");
    if (presets) presets.classList.toggle("hidden", s.hidePresets);
  }

  function save(s) {
    settings = s;
    localStorage.setItem(KEY, JSON.stringify(s));
    apply(s);
  }

  function say(text, who) {
    const row = document.createElement("div");
    row.className = `cz-msg ${who}`;
    row.textContent = text;
    log.appendChild(row);
    log.scrollTop = log.scrollHeight;
  }

  // 테마의 기준은 지금 화면(상단  버튼으로도 바뀜). 오래된 저장값으로 덮어쓰지 않는다.
  function current() {
    return { ...settings, theme: root.getAttribute("data-theme") || settings.theme };
  }

  async function send(message) {
    const text = message.trim();
    if (!text) return;
    say(text, "me");
    input.value = "";
    try {
      const res = await OfficeAPI.customize(text, current());
      save(res.settings);
      say(res.reply || "적용했어요.", "bot");
    } catch (err) {
      say(err.message || "지금은 바꿀 수 없어요.", "bot");
    }
  }

  function toggle(open) {
    panel.classList.toggle("hidden", !open);
    fab.classList.toggle("hidden", open);
    if (open) {
      if (!log.children.length) say("원하는 화면 모양을 말해 보세요. 색, 글씨 크기, 배치, 숨기고 싶은 탭을 바꿀 수 있어요.", "bot");
      input.focus();
    }
  }

  fab.addEventListener("click", () => toggle(true));
  $("customizeCloseBtn").addEventListener("click", () => toggle(false));
  $("customizeResetBtn").addEventListener("click", () => {
    save({ ...DEFAULTS });
    say("처음 모습으로 되돌렸어요.", "bot");
  });
  $("customizeChips").addEventListener("click", (e) => {
    const chip = e.target.closest(".chip");
    if (chip) send(chip.textContent);
  });
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    send(input.value);
  });

  settings = load();
  const savedTheme = localStorage.getItem(THEME_KEY);
  if (savedTheme === "dark" || savedTheme === "light") settings.theme = savedTheme;
  apply(settings);
  window.OfficeCustomize = { get: current, apply: (s) => save(s) };
})();
