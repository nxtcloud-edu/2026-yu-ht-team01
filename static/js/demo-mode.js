/* 시연 모드: 심사·발표 때 실제 계정 데이터를 가리고 체험 데이터로 보여 준다 (서버가 데이터 묶음을 바꿈) */
(() => {
  const $ = (id) => document.getElementById(id);
  const btn = $("demoModeBtn");
  if (!btn) return;
  const toast = (m) => window.OfficeCoachBridge && window.OfficeCoachBridge.showToast(m);

  function show(on) {
    btn.classList.toggle("is-on", on);
    btn.setAttribute("aria-pressed", String(on));
    btn.lastChild.textContent = on ? "시연 중" : "시연 모드";
    $("demoBanner").hidden = !on;
    document.documentElement.classList.toggle("demo-mode", on);
  }

  async function toggle(on) {
    btn.disabled = true;
    try {
      await OfficeAPI.setDemo(on);
      toast(on ? "시연 모드를 켰어요. 체험 데이터로 다시 불러올게요." : "시연 모드를 껐어요. 내 데이터로 다시 불러올게요.");
      setTimeout(() => location.reload(), 500);
    } catch (err) {
      toast(err.message);
      btn.disabled = false;
    }
  }

  btn.addEventListener("click", () => toggle(!btn.classList.contains("is-on")));
  $("demoOffBtn").addEventListener("click", () => toggle(false));
  OfficeAPI.health().then((h) => show(Boolean(h.demoMode))).catch(() => {});
})();
