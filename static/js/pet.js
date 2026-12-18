/* AI 펫 '키로': 화면 구석의 작은 봇. 누르면 작은 대화창이 열리고, 알림을 표정과 말풍선으로 알려 준다 */
(() => {
  const $ = (id) => document.getElementById(id);
  const pet = $("pet");
  const body = $("petBody");
  const panel = $("petPanel");
  const bubble = $("petBubble");
  const badge = $("petBadge");
  const log = $("petLog");
  // 지금 보이는 화면에서 시작한다 (?view=... 로 바로 열린 경우 viewchange를 놓칠 수 있음)
  const activeId = document.querySelector(".workspace-view:not(.hidden)")?.id || "viewAssistant";
  let view = activeId.replace(/^view/, "").toLowerCase();
  let stateTimer = null;
  let bubbleTimer = null;

  function setState(state, ms = 0) {
    pet.dataset.state = state;
    clearTimeout(stateTimer);
    if (ms) stateTimer = setTimeout(() => { pet.dataset.state = "idle"; }, ms);
  }

  function say(text, ms = 6000) {
    if (!text || !panel.classList.contains("hidden")) return;
    bubble.textContent = text.length > 70 ? `${text.slice(0, 68)}…` : text;
    bubble.classList.remove("hidden");
    clearTimeout(bubbleTimer);
    bubbleTimer = setTimeout(() => bubble.classList.add("hidden"), ms);
  }

  function togglePanel(open) {
    panel.classList.toggle("hidden", !open);
    bubble.classList.add("hidden");
    badge.classList.add("hidden");
    if (open) {
      if (!log.children.length) {
        window.OfficeAssistant.bubble("bot", "안녕하세요, 키로예요! 시키실 일을 말해 주세요.", log);
      }
      $("petInput").focus();
      if (pet.dataset.state === "alert") setState("idle");
    }
  }

  body.addEventListener("click", () => togglePanel(panel.classList.contains("hidden")));
  $("petCloseBtn").addEventListener("click", () => togglePanel(false));
  $("petExpandBtn").addEventListener("click", () => {
    togglePanel(false);
    document.querySelector('.nav-pill[data-view="assistant"]')?.click();
  });
  $("petForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const v = $("petInput").value;
    $("petInput").value = "";
    window.OfficeAssistant.send(v, { log, stay: true });
  });

  // 앱 안의 사건에 반응
  document.addEventListener("officelang:pet", (e) => {
    const { state, text, badge: b } = e.detail || {};
    if (state === "idle") return setState("idle");
    if (state === "thinking") return setState("thinking");
    if (state === "happy") return setState("happy", 1800);
    if (state === "sad") return setState("sad", 2200);
    if (state === "alert") {
      setState("alert");
      say(text, 9000);
      if (b) { badge.textContent = b; badge.classList.remove("hidden"); }
    }
  });

  // AI 비서 화면에서는 큰 대화창이 있으니 펫을 숨긴다
  document.addEventListener("officelang:viewchange", (e) => {
    view = e.detail;
    pet.classList.toggle("away", view === "assistant");
    if (view === "assistant") togglePanel(false);
  });
  pet.classList.toggle("away", view === "assistant");

  // 가끔 말 걸기 (너무 자주 거슬리지 않게 몇 번만)
  const tips = ["‘캘린더 켜줘’처럼 말하면 화면을 열어 드려요.", "받은 메일에 답장 초안이 필요하면 불러 주세요.", "회의가 있으면 ‘회의 녹음 켜줘’ 해 주세요."];
  let tipIdx = 0;
  const tipTimer = setInterval(() => {
    if (tipIdx >= tips.length) return clearInterval(tipTimer);
    if (view !== "assistant" && panel.classList.contains("hidden")) say(tips[tipIdx++], 5000);
  }, 120000);
})();
