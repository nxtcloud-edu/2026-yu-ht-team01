/* 할 일 목록: 오늘 브리핑의 '할 일' 칸, 회의 요약·키로 대화에서 담기 */
(() => {
  const $ = (id) => document.getElementById(id);
  const toast = (m) => window.OfficeCoachBridge && window.OfficeCoachBridge.showToast(m);
  const changed = () => document.dispatchEvent(new CustomEvent("officelang:todos-changed"));

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }
  function dueLabel(t) {
    if (!t.dueDate) return t.due || "";
    const d = new Date(`${t.dueDate}T00:00`);
    const label = `${d.getMonth() + 1}/${d.getDate()}(${"일월화수목금토"[d.getDay()]})`;
    return t.dueState === "overdue" ? `${label} 지남` : t.dueState === "today" ? "오늘까지" : `${label}까지`;
  }

  /* 할 일 한 줄 (오늘 화면과 대화 카드가 같이 쓴다) */
  function row(t, { compact = false } = {}) {
    const li = el("li", `todo-item ${t.done ? "is-done" : ""} ${t.dueState ? "due-" + t.dueState : ""}`);
    const box = el("input");
    box.type = "checkbox";
    box.checked = Boolean(t.done);
    box.setAttribute("aria-label", `${t.text} ${t.done ? "다시 열기" : "끝냄"}`);
    box.addEventListener("change", async () => {
      try {
        await OfficeAPI.todoUpdate({ id: t.id, done: box.checked });
        if (box.checked) toast("잘했어요! 끝낸 일로 옮겼어요.");
        document.dispatchEvent(new CustomEvent("officelang:pet", { detail: { state: box.checked ? "happy" : "idle" } }));
        changed();
      } catch (err) { box.checked = !box.checked; toast(err.message); }
    });
    const main = el("div", "todo-main");
    main.appendChild(el("span", "todo-text", t.text));
    const meta = el("span", "todo-meta");
    const due = dueLabel(t);
    if (due) meta.appendChild(el("span", "todo-due", due));
    if (t.source && t.source !== "manual") meta.appendChild(el("span", "todo-src", t.ref ? `${t.sourceLabel} · ${t.ref}` : t.sourceLabel));
    if (meta.childNodes.length) main.appendChild(meta);
    li.append(box, main);
    if (!compact) {
      const del = el("button", "todo-del", "×");
      del.type = "button";
      del.setAttribute("aria-label", `${t.text} 지우기`);
      del.addEventListener("click", async () => {
        try { await OfficeAPI.todoDelete(t.id); changed(); } catch (err) { toast(err.message); }
      });
      li.appendChild(del);
    }
    return li;
  }

  async function addMany(items, source, ref) {
    const res = await OfficeAPI.todoAdd({ items, source, ref });
    changed();
    return res.added || [];
  }

  /* 오늘 브리핑 화면의 '할 일' 칸 */
  async function load() {
    if (!$("todoPanel")) return;
    try {
      const res = await OfficeAPI.todos();
      const list = $("todoList");
      list.textContent = "";
      if (!res.open.length) list.appendChild(el("li", "todo-empty", "남은 할 일이 없어요. 회의 요약의 ‘할 일로 담기’나 키로에게 “○○ 할 일에 추가해줘”라고 말해 보세요."));
      res.open.forEach((t) => list.appendChild(row(t)));
      const c = res.counts;
      $("todoCount").textContent = c.open ? `${c.open}건${c.overdue ? ` · 마감 지남 ${c.overdue}` : ""}${c.today ? ` · 오늘까지 ${c.today}` : ""}` : "";
      $("todoCount").classList.toggle("warn", Boolean(c.overdue));
      const doneBox = $("todoDoneBox");
      doneBox.hidden = !res.done.length;
      $("todoDoneSummary").textContent = `끝낸 일 ${res.done.length}개`;
      $("todoDoneList").textContent = "";
      res.done.forEach((t) => $("todoDoneList").appendChild(row(t)));
    } catch (err) { toast(err.message); }
  }

  if ($("todoAddForm")) {
    $("todoAddForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const text = $("todoText").value.trim();
      if (!text) return;
      try {
        const res = await OfficeAPI.todoAdd({ text, due: $("todoDue").value, source: "manual" });
        if (!res.added.length) toast("이미 목록에 있는 일이에요.");
        $("todoText").value = "";
        $("todoDue").value = "";
        changed();
      } catch (err) { toast(err.message); }
    });
    document.addEventListener("officelang:viewchange", (e) => { if (e.detail === "today") load(); });
    document.addEventListener("officelang:todos-changed", () => { if (!$("viewToday").classList.contains("hidden")) load(); });
    if (!$("viewToday").classList.contains("hidden")) load();
  }

  window.OfficeTodos = { row, addMany, load };
})();
