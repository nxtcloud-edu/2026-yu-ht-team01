/* 카에루 업무 보조: 오늘(브리핑) · 회의 녹음/요약 · 캘린더 · 새 메일 쓰기 코치 */
(() => {
  const $ = (id) => document.getElementById(id);
  const toast = (m) => window.OfficeCoachBridge && window.OfficeCoachBridge.showToast(m);

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function go(view) {
    const pill = document.querySelector(`.nav-pill[data-view="${view}"]`);
    if (pill) pill.click();
  }
  function pad(n) { return String(n).padStart(2, "0"); }
  function ymd(d) { return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; }
  const KIND = { meeting: "회의", deadline: "마감", task: "할 일", personal: "개인" };

  /* ---------- 일정 후보 (대화·메일·회의에서 찾은 것) ---------- */
  function eventLabel(ev) {
    const d = new Date(`${ev.date}T00:00:00`);
    const wd = "일월화수목금토"[d.getDay()];
    return `${d.getMonth() + 1}/${d.getDate()}(${wd})${ev.start ? " " + ev.start : ""}`;
  }

  function renderSuggestions(container, events, onChange) {
    container.textContent = "";
    for (const ev of events) {
      const row = el("div", "wd-row suggest");
      const info = el("div", "wd-row-main");
      info.append(el("strong", "", ev.title), el("span", "wd-sub", `${eventLabel(ev)} · ${KIND[ev.kind] || "일정"}`));
      if (ev.sourceText) info.append(el("span", "wd-quote", `“${ev.sourceText}”`));
      const btn = el("button", "mini-btn solid", "캘린더에 추가");
      btn.type = "button";
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        try {
          await OfficeAPI.calendarAdd(ev);
          btn.textContent = "추가됨 ✓";
          toast("캘린더에 추가했어요.");
          if (onChange) onChange();
          calendar.refresh();
        } catch (err) {
          btn.disabled = false;
          toast(err.message);
        }
      });
      row.append(info, btn);
      container.appendChild(row);
    }
  }

  /* 답장 코치 결과 아래에 "이 메시지 속 일정" 표시 */
  async function suggestEventsFor(text, host) {
    try {
      const res = await OfficeAPI.calendarExtract(text, "chat");
      if (!res.events.length) return;
      const block = el("div", "section-block");
      block.appendChild(el("div", "section-heading", "이 메시지 속 일정"));
      const list = el("div", "wd-list");
      block.appendChild(list);
      renderSuggestions(list, res.events);
      host.appendChild(block);
    } catch (_) {}
  }

  /* ---------- 오늘 (브리핑) ---------- */
  const today = (() => {
    const SEEN_KEY = "officelang_briefing_seen_v1";
    let current = null;
    let pollTimer = null;
    let liveAgenda;
    let agendaKey = "";

    function renderAgenda(todayEvents, tomorrowEvents) {
      const key = JSON.stringify([todayEvents, tomorrowEvents]);
      if (key === agendaKey) return;
      agendaKey = key;
      const events = $("todayEvents");
      events.textContent = "";
      if (!todayEvents.length) events.appendChild(el("div", "wd-empty", "오늘 등록된 일정이 없어요."));
      todayEvents.forEach((ev) => events.appendChild(eventRow(ev, () => refreshAgenda())));
      if (tomorrowEvents.length) {
        events.appendChild(el("div", "wd-subhead", "내일"));
        tomorrowEvents.forEach((ev) => events.appendChild(eventRow(ev, () => refreshAgenda())));
      }
    }

    function notify(b) {
      const text = b.summary;
      $("briefingBannerText").textContent = `${b.greeting} ${text}`;
      $("briefingBanner").classList.remove("hidden");
      $("todayNavDot").classList.remove("hidden");
      document.dispatchEvent(new CustomEvent("officelang:pet", { detail: { state: "alert", text: `새 브리핑이 왔어요. ${text}`, badge: "1" } }));
      if (window.officeDesktop && window.officeDesktop.notify) {
        window.officeDesktop.notify("카에루 아침 브리핑", text);
      } else if ("Notification" in window && Notification.permission === "granted") {
        try { new Notification("카에루 아침 브리핑", { body: text }); } catch (_) {}
      }
    }

    function render(b, settings) {
      current = b;
      if (settings) {
        $("briefingEnabled").checked = !!settings.enabled;
        $("briefingTime").value = settings.time;
      }
      if (!b) return;
      $("todayGreeting").textContent = b.greeting;
      $("todaySummary").textContent = b.summary;

      const list = $("briefingItems");
      list.textContent = "";
      if (!b.items.length) list.appendChild(el("div", "wd-empty", "확인할 새 연락이 없어요. 좋은 하루 보내세요!"));
      for (const it of b.items) {
        const row = el("div", `wd-row urg-${it.urgency}`);
        const main = el("div", "wd-row-main");
        const top = el("div", "wd-row-top");
        top.append(
          el("span", "wd-kind", it.kind === "mail" ? "메일" : "슬랙"),
          el("strong", "", it.title || "(제목 없음)"),
          el("span", `wd-urg ${it.urgency}`, { high: "급함", medium: "확인", low: "여유" }[it.urgency])
        );
        main.append(top, el("span", "wd-sub", `${it.from} · ${it.receivedAt}`), el("span", "wd-preview", it.preview));
        if (it.reasons.length) main.append(el("span", "wd-reasons", `숨은 뜻: ${it.reasons.join(", ")}`));
        const actions = el("div", "wd-row-actions");
        const decode = el("button", "mini-btn", "속뜻 보기");
        decode.type = "button";
        decode.addEventListener("click", () => {
          go("coach");
          window.OfficeCoachBridge.openInCoach({
            mode: "decode", text: it.preview, sender: it.senderRole || "boss",
            channel: it.kind === "mail" ? "email" : "slack", autoRun: true,
          });
        });
        const reply = el("button", "mini-btn solid", it.kind === "mail" ? "답장 초안 보기" : "슬랙 열기");
        reply.type = "button";
        reply.addEventListener("click", () => go(it.kind === "mail" ? "mail" : "slack"));
        actions.append(decode, reply);
        row.append(main, actions);
        list.appendChild(row);
      }

      if (liveAgenda?.date === ymd(new Date())) renderAgenda(liveAgenda.events, liveAgenda.tomorrowEvents);
      else renderAgenda(b.todayEvents, b.tomorrowEvents);

      const sp = $("suggestedPanel");
      sp.classList.toggle("hidden", !b.suggestedEvents.length);
      if (b.suggestedEvents.length) renderSuggestions($("suggestedEvents"), b.suggestedEvents, () => load(true));
    }

    async function load(quiet = false) {
      try {
        let res = await OfficeAPI.briefingLatest();
        let b = res.briefing;
        if (!b) {
          res = await OfficeAPI.briefingGenerate();
          b = res.briefing;
          await OfficeAPI.briefingAck(b.id);
          b.ack = true;
        }
        render(b, res.settings);
        if (!quiet && b && !b.ack && localStorage.getItem(SEEN_KEY) !== b.id) {
          localStorage.setItem(SEEN_KEY, b.id);
          notify(b);
        }
      } catch (err) {
        if (!quiet) toast(err.message);
      }
    }

    async function poll() {
      try {
        const res = await OfficeAPI.briefingLatest();
        const b = res.briefing;
        if (b && !b.ack && localStorage.getItem(SEEN_KEY) !== b.id) {
          localStorage.setItem(SEEN_KEY, b.id);
          render(b, res.settings);
          notify(b);
        }
      } catch (_) {}
    }

    function init() {
      document.addEventListener("officelang:agenda", (e) => {
        if (!e.detail.tomorrowEvents) return;
        liveAgenda = e.detail;
        renderAgenda(liveAgenda.events, liveAgenda.tomorrowEvents);
      });
      $("briefingBannerBtn").addEventListener("click", async () => {
        $("briefingBanner").classList.add("hidden");
        $("todayNavDot").classList.add("hidden");
        if (current) await OfficeAPI.briefingAck(current.id).catch(() => {});
        go("today");
      });
      $("briefingRunBtn").addEventListener("click", async () => {
        try {
          const res = await OfficeAPI.briefingGenerate();
          await OfficeAPI.briefingAck(res.briefing.id);
          render(res.briefing, res.settings);
          toast("브리핑을 새로 만들었어요.");
        } catch (err) { toast(err.message); }
      });
      const saveSettings = async () => {
        try {
          await OfficeAPI.briefingSettings({ enabled: $("briefingEnabled").checked, time: $("briefingTime").value });
          toast("브리핑 설정을 저장했어요.");
        } catch (err) { toast(err.message); }
      };
      $("briefingEnabled").addEventListener("change", saveSettings);
      $("briefingTime").addEventListener("change", saveSettings);
      $("notifyPermBtn").addEventListener("click", async () => {
        if (!("Notification" in window)) return toast("이 환경은 알림을 지원하지 않아요.");
        const p = await Notification.requestPermission();
        toast(p === "granted" ? "알림을 허용했어요." : "알림이 차단되어 있어요. 앱 안 배너로만 알려 드려요.");
      });
      document.querySelectorAll("[data-goto]").forEach((b) => b.addEventListener("click", () => go(b.dataset.goto)));
      const desktop = window.officeDesktop;
      if (desktop && desktop.getOpenAtLogin) {
        $("loginItemRow").classList.remove("hidden");
        desktop.getOpenAtLogin().then((on) => { $("loginItemToggle").checked = on; }).catch(() => {});
        $("loginItemToggle").addEventListener("change", async (e) => {
          const on = await desktop.setOpenAtLogin(e.target.checked).catch(() => false);
          e.target.checked = on;
          toast(on ? "컴퓨터를 켜면 카에루가 메뉴바에서 조용히 시작돼요." : "자동 실행을 껐어요.");
        });
      }
      load();
      pollTimer = setInterval(poll, 30000);
    }
    return { init, load };
  })();

  /* 일정 한 줄 (오늘·캘린더 공용) */
  function openLink(url) {
    if (!url) return;
    if (window.officeDesktop && window.officeDesktop.openExternal) window.officeDesktop.openExternal(url);
    else window.open(url, "_blank", "noopener");
  }

  function googleEventContext(ev) {
    if (!ev.googleId) return undefined;
    return { googleAccount: ev.googleAccount, googleEtag: ev.googleEtag };
  }

  const calendarEditor = (() => {
    const dialog = $("calEditDialog");
    const form = $("calEditForm");
    const cancel = $("calEditCancel");
    const save = form.querySelector('button[type="submit"]');
    const error = $("calEditError");
    const fields = ["title", "date", "start", "end", "place"];
    let editing;
    let onSave;

    cancel.addEventListener("click", () => dialog.close());
    dialog.addEventListener("cancel", (e) => {
      if (save.disabled) e.preventDefault();
    });
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (save.disabled) return;
      const data = Object.fromEntries(fields.map((field) => [field, form.elements[field].value]));
      const context = googleEventContext(editing);
      if (context) data.endDate = form.elements.endDate.value || data.date;
      error.classList.add("hidden");
      const { start, end } = data;
      const endDate = data.endDate || data.date;
      let invalidField;
      if (endDate < data.date) {
        error.textContent = "종료 날짜는 시작 날짜보다 빠를 수 없어요.";
        invalidField = "endDate";
      } else if (end && !start) {
        error.textContent = "종료 시간을 쓰려면 시작 시간도 입력해 주세요.";
        invalidField = "start";
      } else if (start && end && endDate === data.date && end <= start) {
        error.textContent = "종료 시간은 시작 시간보다 늦어야 해요.";
        invalidField = "end";
      }
      if (invalidField) {
        error.classList.remove("hidden");
        form.elements[invalidField].focus();
        return;
      }
      save.disabled = cancel.disabled = true;
      let updated;
      try {
        ({ event: updated } = await OfficeAPI.calendarUpdate({ id: editing.id, ...data, ...context }));
      } catch (err) {
        error.textContent = err.message;
        error.classList.remove("hidden");
      } finally {
        save.disabled = cancel.disabled = false;
      }
      if (!updated) { save.focus(); return; }
      dialog.close();
      toast(updated.googleId ? "카에루와 Google 캘린더에 수정 내용을 저장했어요." : "일정을 수정했어요.");
      onSave(updated);
    });

    return (ev, callback) => {
      editing = ev;
      onSave = callback;
      fields.forEach((field) => { form.elements[field].value = ev[field] || ""; });
      form.elements.endDate.value = ev.endDate && ev.endDate !== ev.date ? ev.endDate : "";
      $("calEditEndDateRow").classList.toggle("hidden", !ev.googleId);
      error.classList.add("hidden");
      const hint = $("calEditSync");
      hint.classList.toggle("hidden", !ev.googleId);
      hint.textContent = ev.recurring ? "선택한 회차만 Google 캘린더에서 수정돼요." : "저장하면 Google 캘린더에도 반영돼요.";
      dialog.showModal();
    };
  })();

  function eventRow(ev, onChange) {
    const fromGoogle = ev.source === "google";
    const row = el("div", `wd-row event ${fromGoogle ? "google" : `kind-${ev.kind}`}${ev.done ? " done" : ""}`);
    const time = el("span", "wd-time", ev.start ? (ev.end ? `${ev.start}~${ev.end}` : ev.start) : "종일");
    const main = el("div", "wd-row-main");
    main.append(el("strong", "", ev.title));
    const origin = fromGoogle ? "Google 캘린더" : KIND[ev.kind] || "일정";
    const dateRange = ev.endDate && ev.endDate !== ev.date ? `${ev.date} – ${ev.endDate}` : "";
    const sub = [origin, dateRange, ev.place, ev.recurring ? "반복" : "",
      !fromGoogle && ev.googleId ? "Google 캘린더 연동" : ""].filter(Boolean).join(" · ");
    main.append(el("span", "wd-sub", sub));
    const actions = el("div", "wd-row-actions");
    row.append(time, main, actions);
    if (ev.link) {
      const open = el("button", "mini-btn", "Google에서 열기");
      open.type = "button";
      open.addEventListener("click", () => openLink(ev.link));
      actions.appendChild(open);
    }
    if (ev.readOnly) return row;

    const done = el("button", "mini-btn", ev.done ? "되돌리기" : "완료");
    done.type = "button";
    done.addEventListener("click", async () => {
      done.disabled = true;
      try {
        const { event } = await OfficeAPI.calendarUpdate({ id: ev.id, done: !ev.done });
        row.replaceWith(eventRow({ ...ev, done: event.done }, onChange));
        onChange?.();
      } catch (e) { toast(e.message); }
      finally { done.disabled = false; }
    });
    const edit = el("button", "mini-btn", "수정");
    edit.type = "button";
    edit.addEventListener("click", () => {
      calendarEditor(ev, (updated) => {
        row.replaceWith(eventRow(updated, onChange));
        onChange?.(updated);
      });
    });
    const del = el("button", "mini-btn", "삭제");
    del.type = "button";
    del.addEventListener("click", async () => {
      const target = ev.recurring ? `“${ev.title}”의 ${ev.date} 회차만` : `“${ev.title}” 일정을`;
      const question = ev.googleId ? `${target} 카에루와 Google 캘린더에서 삭제할까요?` : `${target} 삭제할까요?`;
      if (!window.confirm(question)) return;
      del.disabled = edit.disabled = done.disabled = true;
      try {
        await OfficeAPI.calendarDelete(ev.id, googleEventContext(ev));
        row.remove();
        toast(ev.googleId ? "카에루와 Google 캘린더에서 삭제했어요." : "일정을 삭제했어요.");
        onChange?.();
      } catch (e) { toast(e.message); }
      finally { del.disabled = edit.disabled = done.disabled = false; }
    });
    if (!fromGoogle) actions.appendChild(done);
    actions.append(edit, del);
    return row;
  }

  /* ---------- 캘린더 ---------- */
  const calendar = (() => {
    const POLL_MS = 3000;
    const RETRY_MS = 15000;
    let cursor = new Date();
    cursor.setDate(1);
    let selected = ymd(new Date());
    let events = [];
    let renderedMonth = "";
    let googleStateKey = "";
    let requestId = 0;
    let pollTimer;

    function isOpen() {
      return !document.hidden && !$("viewCalendar").classList.contains("hidden");
    }

    function renderGoogle(g) {
      const bar = $("calGoogleBar");
      bar.textContent = "";
      if (!g) { bar.classList.add("hidden"); return; }
      bar.classList.remove("hidden");
      $("calSyncRow").classList.toggle("hidden", !(g.connected && g.access));
      if (g.connected && g.access) {
        bar.dataset.state = g.error ? "warn" : "ok";
        bar.appendChild(el("span", "", g.error ? `Google 캘린더를 불러오지 못했어요: ${g.error}` : "Google 캘린더와 자동으로 동기화해요. 내가 만든 일정은 여기서 수정하거나 삭제할 수 있어요."));
        return;
      }
      bar.dataset.state = "info";
      bar.appendChild(el("span", "", g.connected ? "Google 캘린더도 같이 보려면 캘린더 권한을 추가해야 해요." : "Google에 로그인하면 Google 캘린더 일정도 여기서 함께 볼 수 있어요."));
      const btn = el("button", "mini-btn solid", g.connected ? "권한 추가하고 다시 로그인" : "Google로 로그인");
      btn.type = "button";
      btn.addEventListener("click", async () => {
        try {
          const res = await OfficeAPI.googleStartAuth();
          openLink(res.url);
          toast("브라우저에서 로그인을 마치면 캘린더가 연결돼요. 캘린더 권한을 꼭 체크해 주세요.");
        } catch (err) { toast(err.message); }
      });
      bar.appendChild(btn);
    }

    async function refresh({ silent = false } = {}) {
      clearTimeout(pollTimer);
      const id = ++requestId;
      const month = `${cursor.getFullYear()}-${pad(cursor.getMonth() + 1)}`;
      const live = isOpen();
      let delay = POLL_MS;
      try {
        const res = await OfficeAPI.calendarEvents(`?month=${month}${live ? "&refresh=1" : ""}`);
        if (id !== requestId) return;
        delay = res.google?.connected && res.google?.access && !res.google?.error ? POLL_MS : RETRY_MS;
        const state = JSON.stringify(res.google);
        if (state !== googleStateKey) {
          renderGoogle(res.google);
          googleStateKey = state;
        }
        if (!silent || renderedMonth !== month || JSON.stringify(res.events) !== JSON.stringify(events)) {
          events = res.events;
          renderedMonth = month;
          renderMonth();
          renderDay();
        }
      } catch (err) {
        if (id !== requestId) return;
        delay = RETRY_MS;
        if (!silent) toast(err.message);
      } finally {
        if (id === requestId && isOpen()) {
          pollTimer = setTimeout(() => refresh({ silent: true }), delay);
        }
      }
      if (!silent && !$("viewToday").classList.contains("hidden")) today.load(true);
    }

    function stopRefresh() {
      clearTimeout(pollTimer);
    }

    function refreshOnVisibility() {
      if (isOpen()) refresh({ silent: true });
      else stopRefresh();
    }

    function eventsOn(date) {
      return events.filter((ev) => ev.date === date || (ev.date < date && ev.endDate &&
        (date < ev.endDate || (date === ev.endDate && ev.end !== "00:00"))));
    }

    // 할 일 마감도 달력에 보여 준다
    let todoDue = [];
    async function loadTodos() {
      try {
        todoDue = ((await OfficeAPI.todos()).open || []).filter((t) => t.dueDate);
      } catch (_) { todoDue = []; }
      if (isOpen()) { renderMonth(); renderDay(); }
    }
    document.addEventListener("officelang:todos-changed", loadTodos);

    function renderMonth() {
      $("calTitle").textContent = `${cursor.getFullYear()}년 ${cursor.getMonth() + 1}월`;
      const cells = $("calCells");
      cells.textContent = "";
      const first = new Date(cursor.getFullYear(), cursor.getMonth(), 1);
      const lead = (first.getDay() + 6) % 7;
      const days = new Date(cursor.getFullYear(), cursor.getMonth() + 1, 0).getDate();
      const todayStr = ymd(new Date());
      for (let i = 0; i < lead; i++) cells.appendChild(el("div", "cal-cell empty"));
      for (let d = 1; d <= days; d++) {
        const date = `${cursor.getFullYear()}-${pad(cursor.getMonth() + 1)}-${pad(d)}`;
        const dayEvents = eventsOn(date);
        const cell = el("button", "cal-cell");
        cell.type = "button";
        if (date === todayStr) cell.classList.add("today");
        if (date === selected) cell.classList.add("selected");
        cell.appendChild(el("span", "cal-num", String(d)));
        const dots = el("span", "cal-dots");
        dayEvents.slice(0, 3).forEach((e) => dots.appendChild(el("i", `dot kind-${e.kind}`)));
        if (dayEvents.length > 3) dots.appendChild(el("small", "", `+${dayEvents.length - 3}`));
        cell.appendChild(dots);
        const dueCount = todoDue.filter((t) => t.dueDate === date).length;
        if (dueCount) {
          const tag = el("span", `cal-todo${date < todayStr ? " late" : ""}`, `할 일 ${dueCount}`);
          tag.title = todoDue.filter((t) => t.dueDate === date).map((t) => t.text).join(", ");
          cell.appendChild(tag);
        }
        cell.addEventListener("click", () => {
          selected = date;
          $("calAddDate").value = date;
          renderMonth();
          renderDay();
        });
        cells.appendChild(cell);
      }
    }

    function renderDay() {
      const d = new Date(`${selected}T00:00:00`);
      $("calDayTitle").textContent = `${d.getMonth() + 1}월 ${d.getDate()}일 (${"일월화수목금토"[d.getDay()]})`;
      const list = $("calDayEvents");
      list.textContent = "";
      const day = eventsOn(selected);
      const dueToday = todoDue.filter((t) => t.dueDate === selected);
      if (dueToday.length && window.OfficeTodos) {
        list.appendChild(el("h4", "cal-todo-head", `이 날 마감인 할 일 ${dueToday.length}건`));
        const ul = el("ul", "todo-list");
        dueToday.forEach((t) => ul.appendChild(window.OfficeTodos.row(t, { compact: true })));
        list.appendChild(ul);
      }
      if (!day.length) list.appendChild(el("div", "wd-empty", dueToday.length ? "등록된 일정은 없어요." : "이 날은 일정이 없어요."));
      day.forEach((ev) => list.appendChild(eventRow(ev, (updated) => {
        if (updated && !eventsOn(selected).some((ev) => ev.id === updated.id && ev.date === updated.date)) {
          selected = updated.date;
          cursor = new Date(`${selected.slice(0, 7)}-01T00:00:00`);
          $("calAddDate").value = selected;
        }
        refresh();
      })));
    }

    function init() {
      document.addEventListener("visibilitychange", refreshOnVisibility);
      document.addEventListener("officelang:viewchange", (e) => { if (e.detail === "calendar") loadTodos(); });
      loadTodos();
      $("calAddDate").value = selected;
      $("calPrev").addEventListener("click", () => { cursor.setMonth(cursor.getMonth() - 1); refresh(); });
      $("calNext").addEventListener("click", () => { cursor.setMonth(cursor.getMonth() + 1); refresh(); });
      $("calToday").addEventListener("click", () => {
        cursor = new Date(); cursor.setDate(1); selected = ymd(new Date()); $("calAddDate").value = selected; refresh();
      });
      $("calAddForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          await OfficeAPI.calendarAdd({
            title: $("calAddTitle").value, date: $("calAddDate").value,
            start: $("calAddStart").value, end: $("calAddEnd").value, place: $("calAddPlace").value, source: "manual",
            syncGoogle: $("calSyncGoogle").checked,
          }).then((r) => { if (r.event && r.event.googleSyncError) toast(r.event.googleSyncError); return r; });
          $("calAddTitle").value = ""; $("calAddStart").value = ""; $("calAddEnd").value = ""; $("calAddPlace").value = "";
          selected = $("calAddDate").value;
          toast("일정을 추가했어요.");
          refresh();
        } catch (err) { toast(err.message); }
      });
      $("calExtractBtn").addEventListener("click", async () => {
        const text = $("calExtractInput").value.trim();
        if (!text) return toast("대화나 메일 내용을 붙여넣어 주세요.");
        try {
          const res = await OfficeAPI.calendarExtract(text, "chat");
          const box = $("calExtractResult");
          if (!res.events.length) { box.textContent = ""; box.appendChild(el("div", "wd-empty", "날짜나 시간이 들어간 일정을 찾지 못했어요.")); return; }
          renderSuggestions(box, res.events);
        } catch (err) { toast(err.message); }
      });
      refresh();
    }
    return { init, refresh, stopRefresh };
  })();

  // The server keeps Google up to date even while the Electron renderer is hidden.
  // These views just read the local snapshot and leave their other content alone.
  let agendaTimer;
  let agendaRequest = 0;
  let agendaFolded = false;

  function agendaView() {
    if (agendaFolded) return "";
    if (!$("viewToday").classList.contains("hidden")) return "today";
    if (!$("viewAssistant").matches(".hidden, .chatting")) return "assistant";
    return "";
  }

  async function refreshAgenda({ restoring = false } = {}) {
    clearTimeout(agendaTimer);
    const request = ++agendaRequest;
    const target = agendaView();
    if (!target || (document.hidden && !restoring)) return;
    const now = new Date();
    const date = ymd(now);
    const tomorrow = new Date(now);
    tomorrow.setDate(now.getDate() + 1);
    try {
      const [todayResult, tomorrowResult] = await Promise.all([
        OfficeAPI.calendarEvents(`?date=${date}&cached=1`),
        target === "today" ? OfficeAPI.calendarEvents(`?date=${ymd(tomorrow)}&cached=1`) : null,
      ]);
      if (request !== agendaRequest || agendaView() !== target) return;
      document.dispatchEvent(new CustomEvent("officelang:agenda", {
        detail: { date, events: todayResult.events, tomorrowEvents: tomorrowResult?.events },
      }));
    } catch (_) {
      // Leave the last rendered agenda in place if the local request fails.
    } finally {
      if (request === agendaRequest && !document.hidden && agendaView()) agendaTimer = setTimeout(refreshAgenda, 3000);
    }
  }

  /* ---------- 회의 녹음 · 요약 ---------- */
  const meeting = (() => {
    let recognizer = null;
    let recorder = null;
    let stream = null;
    let chunks = [];
    let recording = false;
    let startedAt = 0;
    let timer = null;
    let baseText = "";
    let finalText = "";
    let audioUrl = "";
    let lastBlob = null;
    let converting = false;
    const isDesktop = Boolean(window.officeDesktop && window.officeDesktop.isElectron);

    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;

    let audioCtx = null;
    let meterRaf = 0;
    const bars = [];
    const meter = $("recMeter");
    for (let i = 0; i < 24; i++) { const b = el("i"); meter.appendChild(b); bars.push(b); }

    function setStatus(msg) { $("recStatus").textContent = msg || ""; }
    function setLive(state, label) {
      const node = $("liveState");
      node.dataset.state = state;
      node.textContent = label;
    }
    function startMeter() {
      try {
        audioCtx = new (window.AudioContext || window.webkitAudioContext)();
        const analyser = audioCtx.createAnalyser();
        analyser.fftSize = 64;
        audioCtx.createMediaStreamSource(stream).connect(analyser);
        const data = new Uint8Array(analyser.frequencyBinCount);
        const draw = () => {
          analyser.getByteFrequencyData(data);
          bars.forEach((b, i) => { b.style.height = `${6 + Math.round((data[i % data.length] / 255) * 34)}px`; });
          meterRaf = requestAnimationFrame(draw);
        };
        draw();
      } catch (_) {}
    }
    function stopMeter() {
      cancelAnimationFrame(meterRaf);
      if (audioCtx) { audioCtx.close().catch(() => {}); audioCtx = null; }
      bars.forEach((b) => { b.style.height = "6px"; });
    }
    function tick() {
      const sec = Math.floor((Date.now() - startedAt) / 1000);
      $("recTimer").textContent = `${pad(Math.floor(sec / 60))}:${pad(sec % 60)}`;
    }
    function elapsed() { return startedAt ? Math.floor((Date.now() - startedAt) / 1000) : 0; }

    function startRecognition() {
      if (isDesktop) {
        setLive("off", "녹음 중");
        setStatus("녹음하고 있어요. 끝내면 녹음 파일을 글자로 바꿔 드려요.");
        return;
      }
      if (!SR) {
        setLive("off", "받아쓰기 불가");
        setStatus("이 브라우저는 자동 받아쓰기를 지원하지 않아요. Chrome이나 Edge에서 열면 글자로 적혀요. 녹음은 되고 있어요. 내용은 직접 입력할 수도 있어요.");
        return;
      }
      recognizer = new SR();
      recognizer.lang = "ko-KR";
      recognizer.continuous = true;
      recognizer.interimResults = true;
      recognizer.onresult = (e) => {
        let interim = "";
        for (let i = e.resultIndex; i < e.results.length; i++) {
          const t = e.results[i][0].transcript;
          if (e.results[i].isFinal) finalText += t.trim() + ". ";
          else interim += t;
        }
        const ta = $("meetingTranscript");
        ta.value = baseText + finalText;
        ta.scrollTop = ta.scrollHeight;
        $("liveInterim").textContent = interim;
        setLive("on", "받아쓰는 중");
      };
      recognizer.onspeechstart = () => setLive("on", "듣는 중");
      recognizer.onspeechend = () => setLive("wait", "말을 기다리는 중");
      recognizer.onerror = (e) => {
        if (e.error === "no-speech" || e.error === "aborted") return;
        if (e.error === "not-allowed" || e.error === "service-not-allowed") {
          setLive("off", "마이크 권한 필요");
          setStatus("마이크 권한이 필요해요. 주소창 왼쪽 자물쇠에서 마이크를 허용한 뒤 다시 시작해 주세요.");
        } else {
          setLive("off", "받아쓰기 불가");
          setStatus("받아쓰기 서버에 연결하지 못했어요. 인터넷 연결을 확인하고 Chrome이나 Edge로 열어 주세요. 녹음은 계속되고 있어요.");
        }
      };
      recognizer.onend = () => {
        if (recording) { try { recognizer.start(); } catch (_) {} }  // 침묵 후 자동 종료되면 이어서 듣기
      };
      try { recognizer.start(); setLive("wait", "말을 기다리는 중"); setStatus("듣고 있어요. 말하면 오른쪽에 글자로 적혀요."); } catch (_) {}
    }

    async function start() {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      } catch (_) {
        setStatus("마이크를 사용할 수 없어요. 권한을 확인하거나 내용을 직접 입력해 주세요.");
        return;
      }
      baseText = $("meetingTranscript").value ? $("meetingTranscript").value.trim() + "\n" : "";
      finalText = "";
      chunks = [];
      try {
        recorder = new MediaRecorder(stream);
        recorder.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
        recorder.onstop = () => {
          if (!chunks.length) return;
          if (audioUrl) URL.revokeObjectURL(audioUrl);
          lastBlob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
          audioUrl = URL.createObjectURL(lastBlob);
          $("sttConvertRecBtn").classList.remove("hidden");
          // 실시간 받아쓰기로 적힌 글이 없으면(데스크톱 앱·지원 안 되는 브라우저) 자동으로 변환
          if (!finalText.trim()) convertAudio(lastBlob, "방금 녹음");
          const area = $("audioArea");
          area.textContent = "";
          const audio = el("audio");
          audio.controls = true;
          audio.src = audioUrl;
          const link = el("a", "mini-btn", "녹음 파일 저장");
          link.href = audioUrl;
          link.download = `회의녹음-${new Date().toISOString().slice(0, 16).replace(/[:T]/g, "")}.webm`;
          area.append(audio, link);
          area.classList.remove("hidden");
        };
        recorder.start();
      } catch (_) { recorder = null; }
      recording = true;
      startedAt = Date.now();
      timer = setInterval(tick, 500);
      $("recBtn").classList.add("on");
      $("recBtnText").textContent = "녹음 끝내기";
      startMeter();
      startRecognition();
    }

    /* ----- 녹음 파일 → 글자 (컴퓨터 안의 Whisper) ----- */
    function wavFrom(pcm) {
      const out = new ArrayBuffer(44 + pcm.length * 2);
      const v = new DataView(out);
      const str = (o, t) => { for (let i = 0; i < t.length; i++) v.setUint8(o + i, t.charCodeAt(i)); };
      str(0, "RIFF"); v.setUint32(4, 36 + pcm.length * 2, true); str(8, "WAVE"); str(12, "fmt ");
      v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, 16000, true);
      v.setUint32(28, 32000, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); str(36, "data"); v.setUint32(40, pcm.length * 2, true);
      for (let i = 0; i < pcm.length; i++) {
        const x = Math.max(-1, Math.min(1, pcm[i]));
        v.setInt16(44 + i * 2, x < 0 ? x * 0x8000 : x * 0x7fff, true);
      }
      return new Blob([out], { type: "audio/wav" });
    }

    // 어떤 녹음 형식이든(webm·m4a·mp3·wav) 16kHz 모노 WAV로 바꾼다
    async function toWav16k(blob) {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      let decoded;
      try { decoded = await ctx.decodeAudioData(await blob.arrayBuffer()); } finally { ctx.close().catch(() => {}); }
      const off = new OfflineAudioContext(1, Math.max(1, Math.ceil(decoded.duration * 16000)), 16000);
      const src = off.createBufferSource();
      src.buffer = decoded;
      src.connect(off.destination);
      src.start();
      const rendered = await off.startRendering();
      return { wav: wavFrom(rendered.getChannelData(0)), seconds: decoded.duration };
    }

    function setProgress(ratio, text) {
      $("sttProgress").classList.remove("hidden");
      $("sttProgressFill").style.width = `${Math.round(ratio * 100)}%`;
      $("sttProgressText").textContent = text;
    }

    async function convertAudio(blob, label) {
      if (converting || !blob) return;
      converting = true;
      const ta = $("meetingTranscript");
      const before = ta.value.trim() ? ta.value.trim() + "\n" : "";
      $("sttConvertRecBtn").disabled = true;
      setLive("wait", "글자로 바꾸는 중");
      try {
        const st = await OfficeAPI.sttStatus();
        if (!st.ready) throw new Error(st.reason);
        setProgress(0.02, `${label}을 준비하는 중...`);
        const { wav, seconds } = await toWav16k(blob);
        const span = seconds < 60 ? `${Math.max(1, Math.round(seconds))}초` : `${Math.round(seconds / 60)}분`;
        setProgress(0.05, `${label} ${span} 분량을 글자로 바꾸는 중... (처음 한 번은 준비에 시간이 걸려요)`);
        const job = await OfficeAPI.transcribeUpload(wav);
        let state = job;
        while (state.state === "queued" || state.state === "running") {
          await new Promise((r) => setTimeout(r, 1000));
          state = await OfficeAPI.transcribeStatus(job.id);
          if (state.text) { ta.value = before + state.text; ta.scrollTop = ta.scrollHeight; }
          setProgress(Math.max(0.05, state.progress), `글자로 바꾸는 중 ${Math.round(Math.max(0.05, state.progress) * 100)}%`);
        }
        if (state.state === "error") throw new Error(state.error || "변환하지 못했어요.");
        ta.value = before + state.text;
        setProgress(1, state.text ? `완료! ${span} 분량을 글자로 바꿨어요. 확인하고 '회의 요약하기'를 눌러 주세요.` : "말소리를 찾지 못했어요. 녹음이 잘 됐는지 확인해 주세요.");
        setLive("idle", "변환 완료");
        if (!startedAt) startedAt = Date.now() - seconds * 1000;
      } catch (err) {
        setProgress(0, `변환하지 못했어요: ${err.message}`);
        setLive("off", "변환 실패");
      } finally {
        converting = false;
        $("sttConvertRecBtn").disabled = false;
      }
    }

    function stop() {
      recording = false;
      clearInterval(timer);
      if (recognizer) { try { recognizer.stop(); } catch (_) {} }
      if (recorder && recorder.state !== "inactive") recorder.stop();
      if (stream) stream.getTracks().forEach((t) => t.stop());
      stopMeter();
      $("liveInterim").textContent = "";
      setLive("idle", "녹음 끝");
      $("recBtn").classList.remove("on");
      $("recBtnText").textContent = "다시 녹음";
      setStatus("녹음을 마쳤어요. 받아쓴 내용을 확인하고 필요하면 고친 뒤 '회의 요약하기'를 눌러 주세요.");
    }

    function list(title, items) {
      const box = el("div", "mt-block");
      box.appendChild(el("h3", "", title));
      const ul = el("ul", "mt-list");
      items.forEach((t) => ul.appendChild(el("li", "", t)));
      box.appendChild(ul);
      return box;
    }

    function renderResult(m) {
      const root = $("meetingResult");
      root.className = "mt-result";
      root.textContent = "";
      const head = el("div", "wd-head");
      head.append(el("h2", "", m.title), el("span", "engine-tag", m.usedFallback ? "기본 요약 엔진" : `${String(m.provider).toUpperCase()} 요약`));
      root.appendChild(head);
      if (m.summary.length) root.appendChild(list("핵심 요약", m.summary));
      if (m.decisions.length) root.appendChild(list("결정된 사항", m.decisions));
      if (m.actionItems.length) {
        const box = el("div", "mt-block");
        box.appendChild(el("h3", "", "해야 할 일"));
        const ul = el("ul", "mt-list actions");
        m.actionItems.forEach((a) => {
          const li = el("li");
          li.append(el("span", `owner${a.owner === "나" ? " me" : ""}`, a.owner), el("span", "", a.task));
          if (a.due) li.append(el("em", "", a.due));
          const one = el("button", "mini-btn todo-pick", "할 일로 담기");
          one.type = "button";
          one.addEventListener("click", async () => {
            try {
              const added = await window.OfficeTodos.addMany([a], "meeting", m.title);
              one.disabled = true;
              one.textContent = added.length ? "담음" : "이미 있음";
            } catch (err) { toast(err.message); }
          });
          li.append(one);
          ul.appendChild(li);
        });
        box.appendChild(ul);
        const all = el("button", "mini-btn solid", "해야 할 일 모두 할 일 목록에 담기");
        all.type = "button";
        all.addEventListener("click", async () => {
          try {
            const added = await window.OfficeTodos.addMany(m.actionItems, "meeting", m.title);
            toast(added.length ? `할 일 ${added.length}건을 담았어요. 오늘 브리핑에서 볼 수 있어요.` : "이미 모두 담겨 있어요.");
            all.disabled = true;
          } catch (err) { toast(err.message); }
        });
        const actRow = el("div", "reply-actions");
        actRow.appendChild(all);
        box.appendChild(actRow);
        root.appendChild(box);
      }
      if (m.events.length) {
        const box = el("div", "mt-block");
        box.appendChild(el("h3", "", "일정으로 등록할까요?"));
        const holder = el("div", "wd-list");
        box.appendChild(holder);
        renderSuggestions(holder, m.events);
        root.appendChild(box);
      }
      if (m.followUp) {
        const box = el("div", "mt-block");
        box.appendChild(el("h3", "", "회의 후 팀장님께 보낼 확인 메시지"));
        const text = el("div", "mt-follow", m.followUp);
        const copy = el("button", "mini-btn", "복사");
        copy.type = "button";
        copy.addEventListener("click", () => navigator.clipboard.writeText(m.followUp).then(() => toast("복사했어요.")));
        const check = el("button", "mini-btn", "지뢰 검수");
        check.type = "button";
        check.addEventListener("click", () => {
          go("coach");
          window.OfficeCoachBridge.openInCoach({ mode: "check_draft", text: m.followUp, sender: "boss", channel: "slack", autoRun: true });
        });
        const row = el("div", "reply-actions");
        row.append(copy, check);
        box.append(text, row);
        root.appendChild(box);
      }
    }

    async function loadHistory() {
      try {
        const { meetings } = await OfficeAPI.meetings();
        const host = $("meetingHistory");
        host.textContent = "";
        if (!meetings.length) host.appendChild(el("div", "wd-empty", "아직 저장된 회의가 없어요."));
        meetings.forEach((m) => {
          const row = el("div", "wd-row");
          const main = el("div", "wd-row-main");
          const mins = m.durationSec ? ` · ${Math.max(1, Math.round(m.durationSec / 60))}분` : "";
          main.append(el("strong", "", m.title), el("span", "wd-sub", `${m.createdAt.replace("T", " ")}${mins}`), el("span", "wd-preview", (m.summary[0] || "")));
          const open = el("button", "mini-btn", "열기");
          open.type = "button";
          open.addEventListener("click", () => { renderResult(m); $("meetingTranscript").value = m.transcript; window.scrollTo({ top: 0, behavior: "smooth" }); });
          const del = el("button", "mini-btn", "삭제");
          del.type = "button";
          del.addEventListener("click", async () => { await OfficeAPI.meetingDelete(m.id).catch(() => {}); loadHistory(); });
          const actions = el("div", "wd-row-actions");
          actions.append(open, del);
          row.append(main, actions);
          host.appendChild(row);
        });
      } catch (_) {}
    }

    async function summarize() {
      const transcript = $("meetingTranscript").value.trim();
      if (transcript.length < 10) return toast("요약할 회의 내용이 너무 짧아요. 녹음하거나 내용을 붙여넣어 주세요.");
      const btn = $("meetingSummarizeBtn");
      btn.disabled = true;
      btn.textContent = "요약하는 중...";
      try {
        const { meeting: m } = await OfficeAPI.meetingSummarize({
          transcript, title: $("meetingTitle").value, durationSec: elapsed(),
        });
        renderResult(m);
        loadHistory();
      } catch (err) { toast(err.message); }
      finally { btn.disabled = false; btn.textContent = "회의 요약하기"; }
    }

    function showSttHelp() {
      const desktop = window.officeDesktop;
      if (!desktop || !desktop.isElectron) return;
      $("sttHelp").classList.remove("hidden");
    }

    function init() {
      // 데스크톱 앱(Electron)은 브라우저 음성 인식이 동작하지 않으므로 처음부터 대안을 안내한다
      showSttHelp();
      $("sttOpenBrowserBtn").addEventListener("click", () => {
        const url = `${location.origin}/?view=meeting&solo=1`;
        if (window.officeDesktop && window.officeDesktop.openExternal) window.officeDesktop.openExternal(url);
        else window.open(url, "_blank", "noopener");
      });
      $("recBtn").addEventListener("click", () => (recording ? stop() : start()));
      $("sttConvertRecBtn").addEventListener("click", () => convertAudio(lastBlob, "방금 녹음"));
      $("sttFileInput").addEventListener("change", (e) => {
        const f = e.target.files && e.target.files[0];
        e.target.value = "";
        if (!f) return;
        if (f.size > 500 * 1024 * 1024) return setProgress(0, "파일이 너무 커요. 500MB 이하로 올려 주세요.");
        if (!$("meetingTitle").value.trim()) $("meetingTitle").value = f.name.replace(/\.[^.]+$/, "").slice(0, 30);
        convertAudio(f, `'${f.name}'`);
      });
      $("meetingSummarizeBtn").addEventListener("click", summarize);
      if (!navigator.mediaDevices || !window.MediaRecorder) setStatus("이 환경은 녹음을 지원하지 않아요. 내용을 직접 붙여넣어 요약할 수 있어요.");
    }
    return { init, loadHistory };
  })();

  /* ---------- 새 메일 쓰기 코치 ---------- */
  const compose = (() => {
    const KEY = "officelang_compose_prefs_v1";
    const MAX_BYTES = 18 * 1024 * 1024;
    let lastResult = null;
    let files = [];

    function fmtSize(n) {
      return n >= 1048576 ? `${(n / 1048576).toFixed(1)}MB` : `${Math.max(1, Math.round(n / 1024))}KB`;
    }
    function renderFiles() {
      const box = $("cmFileList");
      box.textContent = "";
      files.forEach((f, i) => {
        const row = el("div", "file-row");
        const rm = el("button", "mini-btn", "빼기");
        rm.type = "button";
        rm.addEventListener("click", () => { files.splice(i, 1); renderFiles(); });
        row.append(el("span", "", f.name), el("span", "wd-sub", fmtSize(f.size)), rm);
        box.appendChild(row);
      });
      $("cmAttach").value = String(files.length);
    }
    function readBase64(file) {
      return new Promise((resolve, reject) => {
        const r = new FileReader();
        r.onload = () => resolve(String(r.result).split(",")[1] || "");
        r.onerror = () => reject(new Error(`'${file.name}' 파일을 읽지 못했어요.`));
        r.readAsDataURL(file);
      });
    }

    function prefs() { try { return JSON.parse(localStorage.getItem(KEY) || "{}"); } catch { return {}; } }
    function payload() {
      return {
        to: $("cmTo").value, cc: $("cmCc").value, bcc: $("cmBcc").value, subject: $("cmSubject").value,
        body: $("cmBody").value, attachments: Number($("cmAttach").value) || 0,
        bosses: $("cmBosses").value, myDomain: $("cmDomain").value.trim(),
        signature: { name: $("cmSigName").value.trim(), team: $("cmSigTeam").value.trim(), phone: $("cmSigPhone").value.trim() },
      };
    }
    function applySuggestion(s) {
      $("cmTo").value = s.to; $("cmCc").value = s.cc; $("cmBcc").value = s.bcc;
      $("cmSubject").value = s.subject; $("cmBody").value = s.body;
    }

    function recipientRow(label, value) {
      const row = el("div", "cm-sug-row");
      row.append(el("span", "cm-sug-label", label), el("span", "", value || "(없음)"));
      return row;
    }

    function render(r) {
      lastResult = r;
      const root = $("cmResult");
      root.className = "cm-result";
      root.textContent = "";
      const cls = r.score >= 80 ? "safe" : r.score >= 50 ? "warn" : "danger";
      const head = el("div", "cm-score");
      head.append(el("span", `score-big ${cls}`, `${r.score}점`), el("span", "wd-sub", r.issues.length ? `고칠 점 ${r.issues.length}개` : "이대로 보내도 좋아요"));
      root.appendChild(head);

      r.issues.forEach((i) => {
        const card = el("div", `cm-issue sev-${i.severity}`);
        const top = el("div", "cm-issue-top");
        top.append(el("span", `sev-pill ${i.severity}`, { high: "꼭 고치기", medium: "권장", low: "참고" }[i.severity]), el("strong", "", i.title));
        card.append(top, el("p", "", i.detail));
        if (i.fix) card.appendChild(el("div", "cm-fix", i.fix));
        root.appendChild(card);
      });

      if (r.changed) {
        const box = el("div", "cm-suggest");
        box.appendChild(el("h3", "", "이렇게 바꿔 보세요"));
        const s = r.suggestion;
        box.append(recipientRow("받는 사람", s.to), recipientRow("참조", s.cc), recipientRow("숨은참조", s.bcc), recipientRow(r.subjectByAI ? "제목 (AI)" : "제목", s.subject));
        if (s.body && s.body !== $("cmBody").value.trim()) {
          box.appendChild(el("div", "cm-sug-title", r.bodyImproved ? "본문 (표현까지 고쳤어요)" : "본문"));
          box.appendChild(el("div", "cm-sug-body", s.body));
        }
        const apply = el("button", "mini-btn solid", "추천대로 적용");
        apply.type = "button";
        apply.addEventListener("click", () => { applySuggestion(s); toast("추천 내용을 적용했어요. 다시 검수해 보세요."); check(); });
        box.appendChild(apply);
        root.appendChild(box);
      }

      const send = el("div", "reply-actions");
      const sendBtn = el("button", "mini-btn safe-solid", "Gmail로 보내기");
      sendBtn.type = "button";
      sendBtn.addEventListener("click", sendMail);
      const coachBtn = el("button", "mini-btn", "본문 지뢰 검수");
      coachBtn.type = "button";
      coachBtn.addEventListener("click", () => {
        if (!$("cmBody").value.trim()) return toast("본문을 입력해 주세요.");
        go("coach");
        window.OfficeCoachBridge.openInCoach({ mode: "check_draft", text: $("cmBody").value, sender: "boss", channel: "email", autoRun: true });
      });
      send.append(coachBtn, sendBtn);
      root.appendChild(send);
    }

    async function check() {
      const p = payload();
      if (!p.to.trim() && !p.bcc.trim() && !p.subject.trim() && !p.body.trim()) return toast("받는 사람이나 본문을 입력해 주세요.");
      localStorage.setItem(KEY, JSON.stringify({ bosses: p.bosses, myDomain: p.myDomain, signature: p.signature }));
      try { render(await OfficeAPI.mailCoach(p)); } catch (err) { toast(err.message); }
    }

    async function sendMail() {
      const p = payload();
      if (lastResult && lastResult.issues.some((i) => i.severity === "high")) {
        if (!window.confirm("꼭 고쳐야 할 항목이 남아 있어요. 그래도 보낼까요?")) return;
      } else if (!window.confirm(`받는 사람: ${p.to || "(숨은참조만)"}\n제목: ${p.subject}\n\n이 메일을 보낼까요?`)) return;
      try {
        const attachments = [];
        for (const f of files) {
          attachments.push({ name: f.name, mimeType: f.type || "application/octet-stream", data: await readBase64(f) });
        }
        const res = await OfficeAPI.mailSend({ to: p.to, cc: p.cc, bcc: p.bcc, subject: p.subject, body: p.body, attachments });
        toast(res.message);
      } catch (err) { toast(err.message); }
    }

    function init() {
      const saved = prefs();
      $("cmBosses").value = saved.bosses || "";
      $("cmDomain").value = saved.myDomain || "";
      const sig = saved.signature || {};
      $("cmSigName").value = sig.name || "";
      $("cmSigTeam").value = sig.team || "";
      $("cmSigPhone").value = sig.phone || "";
      $("cmCheckBtn").addEventListener("click", check);
      $("cmFiles").addEventListener("change", (e) => {
        const picked = Array.from(e.target.files || []);
        const total = [...files, ...picked].reduce((a, f) => a + f.size, 0);
        if (files.length + picked.length > 10) toast("첨부파일은 10개까지 보낼 수 있어요.");
        else if (total > MAX_BYTES) toast("첨부파일 합계가 18MB를 넘어요.");
        else files = files.concat(picked);
        e.target.value = "";
        renderFiles();
      });
    }
    return { init };
  })();

  /* ---------- 초기화 ---------- */
  const VIEW_TITLES = {
    today: "오늘", coach: "답장 코치", meeting: "회의 녹음", calendar: "캘린더", compose: "새 메일 쓰기",
    glossary: "회사어 사전", slack: "슬랙", mail: "받은 메일", drive: "드라이브", links: "링크 자료함",
  };
  let currentView = "assistant";
  function popout(view) {
    const url = `${location.origin}/?view=${encodeURIComponent(view)}&solo=1`;
    const w = window.open(url, `officelang-${view}`, "popup=yes,width=1100,height=820");
    if (!w) toast("팝업이 차단됐어요. 주소창 오른쪽에서 팝업을 허용해 주세요.");
  }
  window.OfficePopout = popout;
  $("viewBackBtn").addEventListener("click", () => go("assistant"));
  $("viewPopoutBtn").addEventListener("click", () => {
    popout(currentView);
    go("assistant");
  });
  $("brandLink").addEventListener("click", (e) => { e.preventDefault(); go("assistant"); });

  document.addEventListener("officelang:viewchange", (e) => {
    const v = e.detail;
    currentView = v;
    $("viewBar").classList.toggle("hidden", v === "assistant");
    $("viewBarTitle").textContent = VIEW_TITLES[v] || "";
    window.scrollTo({ top: 0 });
    if (v === "today") today.load(true);
    if (v === "calendar") calendar.refresh();
    else calendar.stopRefresh();
    if (v === "meeting") meeting.loadHistory();
    refreshAgenda({ restoring: true });
    if (v === "today" || v === "calendar") {
      $("todayNavDot").classList.add("hidden");
    }
  });

  today.init();
  calendar.init();
  meeting.init();
  compose.init();
  document.addEventListener("visibilitychange", refreshAgenda);
  window.addEventListener("focus", () => refreshAgenda({ restoring: true }));
  window.officeDesktop?.onFold?.((folded) => {
    agendaFolded = folded;
    refreshAgenda({ restoring: !folded });
    if (!folded && currentView === "calendar") calendar.refresh({ silent: true });
  });
  refreshAgenda();

  // 따로 연 창(?view=calendar&solo=1): 해당 화면을 바로 보여 준다
  const params = new URLSearchParams(location.search);
  const soloView = params.get("view");
  if (soloView && VIEW_TITLES[soloView]) {
    if (params.get("solo") === "1") {
      document.documentElement.classList.add("solo");
      document.title = `${VIEW_TITLES[soloView]} · 카에루`;
    }
    go(soloView);
  }

  window.OfficeWorkday = { suggestEventsFor, renderSuggestions, eventRow, eventLabel };
})();
