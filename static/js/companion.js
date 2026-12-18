(() => {
  const byId = id => document.getElementById(id);
  const desktop = window.officeDesktop;
  const solo = document.documentElement.classList.contains("solo");
  if (desktop?.compact && !solo) {
    const compact = byId("compactBtn");
    compact.classList.remove("hidden");
    compact.title = "펫으로 접기 (Esc) · 클릭하면 복귀, 드래그로 이동, 우클릭으로 설정";
    compact.setAttribute("aria-keyshortcuts", "Escape");
    compact.addEventListener("click", () => desktop.compact());
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape" || e.defaultPrevented || document.querySelector("dialog[open]") ||
          e.repeat || e.isComposing || e.keyCode === 229 ||
          e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
      // 열려 있는 패널부터 닫고, 기본 화면에서는 펫으로 접는다.
      const close = document.querySelector(".modal-backdrop.open .modal-head button[id^='close']") ||
        document.querySelector("#mistakeDrawer.open #closeDrawerBtn") ||
        document.querySelector("#pet:not(.away) #petPanel:not(.hidden) #petCloseBtn") ||
        document.querySelector("#customizePanel:not(.hidden) #customizeCloseBtn");
      e.preventDefault();
      (close || compact).click();
    });
  }
  const labels = {
    done:"작업을 마쳤어요", review:"검토를 마쳤어요", calendar:"일정을 반영했어요",
    meeting:"회의록이 준비됐어요", sent:"메시지를 보냈어요", draft:"초안이 준비됐어요",
    mail:"새 메일이 왔어요", slack:"새 슬랙 메시지가 왔어요", briefing:"새 브리핑이 왔어요",
  };
  let timeout;
  function signal(kind) {
    desktop?.signal?.(kind);
    if (document.hidden || document.documentElement.dataset.pet === "off") return;
    const notice = byId("petNotice");
    const home = !byId("viewAssistant").matches(".hidden,.chatting");
    document.body.classList.add("celebrate");
    byId("noticeText").textContent = labels[kind];
    notice.hidden = !byId("pet").classList.contains("away") || home;
    clearTimeout(timeout);
    timeout = setTimeout(() => {
      document.body.classList.remove("celebrate");
      notice.hidden = true;
    }, 3200);
  }
  document.addEventListener("officelang:pet", ({detail}) => {
    if (detail.state === "alert") signal("briefing");
  });
  const complete = {
    "/api/decode":"review","/api/check-draft":"review","/api/mail-coach":"review",
    "/api/calendar/events":"calendar","/api/calendar/events/update":"calendar",
    "/api/meetings/summarize":"meeting","/api/mail/draft":"draft",
    "/api/drive/organize/apply":"done","/api/engines/connect":"done"
  };
  let slackChannel, latest = 0;
  document.addEventListener("officelang:result", ({detail:{url,data}}) => {
    if (url === "/api/assistant") {
      if (!data.cards?.length || data.cards.some(c=>c.type==="reauth")) return;
      const kind = {add_event:"calendar",summarize_meeting:"meeting",draft_reply:"draft",
        decode_message:"review",check_draft:"review"}[data.tool];
      signal(kind || "done");
    } else if (url === "/api/mail/send" || url === "/api/slack/send") {
      if (data.sent && data.mode !== "demo") signal("sent");
    } else if (url.startsWith("/api/slack/messages?") && data.source === "live") {
      if (slackChannel !== data.channelId) latest = Date.now()/1000;
      slackChannel = data.channelId;
      const newest = Math.max(0,...data.messages.filter(m=>m.senderRole!=="self").map(m=>Number(m.ts)||0));
      if (newest>latest) signal("slack");
      latest=Math.max(latest,newest);
    } else if (complete[url]) signal(complete[url]);
  });
  if (!desktop?.compact || solo) return;
  // Snapshot the mailbox on entering pet mode. Fetch identifiers only while folded.
  let generation = 0, pollTimer;
  desktop.onFold?.(folded => {
    const run = ++generation;
    clearTimeout(pollTimer);
    if (!folded) return;
    let inbox;
    async function watch() {
      try {
        const response = await fetch("/api/pet/inbox", {cache:"no-store"});
        if (response.ok) {
          const next = await response.json();
          if (run !== generation) return;
          if (next.account && inbox?.account === next.account && next.ids.length &&
              !inbox.ids.includes(next.ids[0])) signal("mail");
          inbox = next;
        }
      } catch { /* Retain the baseline across a network failure. */ }
      if (run !== generation) return;
      try {
        if (slackChannel) await OfficeAPI.slackMessages(slackChannel);
      } catch { /* Recheck only the last channel the user opened. */ }
      if (run === generation) pollTimer = setTimeout(watch, 65000);
    }
    watch();
  });
})();
