/* 메일 작성: 자주 보내는 사람(주소록) — 내 메일 분석으로 자동 등록, 직접 추가·수정, 눌러서 받는 사람 칸에 넣기 */
(() => {
  const $ = (id) => document.getElementById(id);
  if (!$("cmContacts")) return;
  const toast = (m) => window.OfficeCoachBridge && window.OfficeCoachBridge.showToast(m);
  const FIELDS = ["cmTo", "cmCc", "cmBcc"];
  const FIELD_NAME = { cmTo: "받는 사람", cmCc: "참조", cmBcc: "숨은참조" };
  let target = "cmTo";
  let contacts = [];
  let showAll = false;

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }

  // 마지막으로 누른 칸을 기억했다가 사람을 그 칸에 넣는다
  function pick(id) {
    target = id;
    FIELDS.forEach((f) => $(f).classList.toggle("ct-target", f === id));
  }
  FIELDS.forEach((id) => ["focusin", "pointerdown"].forEach((ev) => $(id).addEventListener(ev, () => pick(id))));

  function emailsIn(value) {
    return (value.match(/[^\s<>,;]+@[^\s<>,;]+/g) || []).map((e) => e.toLowerCase());
  }

  function insert(c) {
    const used = FIELDS.flatMap((f) => emailsIn($(f).value));
    if (used.includes(c.email)) {
      toast(`${c.name || c.email}님은 이미 들어가 있어요.`);
      return;
    }
    const field = $(target);
    const cur = field.value.trim().replace(/,\s*$/, "");
    field.value = cur ? `${cur}, ${c.display}` : c.display;
    field.dispatchEvent(new Event("input", { bubbles: true }));
    toast(`${FIELD_NAME[target]}에 ${c.name || c.email}님을 넣었어요.`);
  }

  /* ---------- 받는 사람 칸 자동완성: 쉼표 뒤 지금 쓰는 말로 주소록을 찾는다 ---------- */
  const menu = el("ul", "ct-suggest");
  menu.setAttribute("role", "listbox");
  menu.hidden = true;
  document.body.appendChild(menu);
  let sugField = null, sugItems = [], sugIndex = 0;

  function currentToken(field) {
    const v = field.value.slice(0, field.selectionStart ?? field.value.length);
    return v.split(/[,;]/).pop().trim();
  }
  function closeSuggest() { menu.hidden = true; sugItems = []; sugField?.removeAttribute("aria-activedescendant"); }
  function choose(c) {
    const field = sugField;
    const pos = field.selectionStart ?? field.value.length;
    const before = field.value.slice(0, pos);
    const after = field.value.slice(pos).replace(/^[^,;]*/, "");
    const head = before.replace(/[^,;]*$/, "");
    field.value = `${head}${head ? " " : ""}${c.display}, ${after.replace(/^[,;\s]*/, "")}`.replace(/,\s*$/, ", ");
    field.focus();
    closeSuggest();
    field.dispatchEvent(new Event("input", { bubbles: true }));
  }
  function showSuggest(field) {
    const q = currentToken(field).toLowerCase();
    if (!q || q.includes("@") && q.endsWith(">")) return closeSuggest();
    const used = FIELDS.flatMap((f) => emailsIn($(f).value));
    sugItems = contacts.filter((c) => !used.includes(c.email) &&
      `${c.name} ${c.title} ${c.email} ${c.org} ${c.roleLabel}`.toLowerCase().includes(q)).slice(0, 6);
    if (!sugItems.length) return closeSuggest();
    sugField = field;
    sugIndex = 0;
    menu.textContent = "";
    sugItems.forEach((c, i) => {
      const li = el("li", `ct-suggest-item${i === 0 ? " active" : ""}`);
      li.id = `ctSug${i}`;
      li.setAttribute("role", "option");
      li.append(el("strong", "", c.name ? `${c.name}${c.title && !c.name.includes(c.title) ? " " + c.title : ""}` : c.email),
        el("span", "ct-suggest-role", c.roleLabel), el("span", "ct-suggest-mail", c.email));
      li.addEventListener("mousedown", (e) => { e.preventDefault(); choose(c); });
      menu.appendChild(li);
    });
    const r = field.getBoundingClientRect();
    Object.assign(menu.style, { left: `${r.left}px`, top: `${r.bottom + 4}px`, width: `${r.width}px` });
    menu.hidden = false;
    field.setAttribute("aria-activedescendant", "ctSug0");
  }
  function move(d) {
    sugIndex = (sugIndex + d + sugItems.length) % sugItems.length;
    [...menu.children].forEach((li, i) => li.classList.toggle("active", i === sugIndex));
    sugField.setAttribute("aria-activedescendant", `ctSug${sugIndex}`);
  }
  FIELDS.forEach((id) => {
    const f = $(id);
    f.setAttribute("autocomplete", "off");
    f.setAttribute("aria-autocomplete", "list");
    f.addEventListener("input", (e) => { if (e.isTrusted !== false) showSuggest(f); });
    f.addEventListener("keydown", (e) => {
      if (menu.hidden) return;
      if (e.key === "ArrowDown") { e.preventDefault(); move(1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); move(-1); }
      else if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); choose(sugItems[sugIndex]); }
      else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeSuggest(); }
    });
    f.addEventListener("blur", () => setTimeout(closeSuggest, 120));
  });
  window.addEventListener("scroll", closeSuggest, true);

  function render() {
    const box = $("cmContactChips");
    box.textContent = "";
    if (!contacts.length) {
      box.appendChild(el("p", "contacts-empty", "아직 등록된 사람이 없어요. ‘내 메일 분석해서 자동 등록’을 누르거나 직접 추가해 보세요."));
      return;
    }
    const list = showAll ? contacts : contacts.slice(0, 12);
    list.forEach((c) => {
      const chip = el("div", `contact-chip role-${c.role}`);
      const add = el("button", "contact-add");
      add.type = "button";
      add.title = `${c.display} — 눌러서 ${FIELD_NAME[target]} 칸에 넣기`;
      const label = c.name ? (c.title && !c.name.includes(c.title) ? `${c.name} ${c.title}` : c.name) : c.email;
      const who = el("span", "contact-name", label);
      const tag = el("span", "contact-role", c.roleLabel);
      add.append(who, tag);
      if (c.org) add.appendChild(el("span", "contact-org", c.org));
      add.addEventListener("click", () => insert(c));
      const edit = el("button", "contact-edit", "✎");
      edit.type = "button";
      edit.setAttribute("aria-label", `${c.name || c.email} 수정`);
      edit.addEventListener("click", () => openForm(c));
      chip.append(add, edit);
      if (c.pinned) chip.classList.add("pinned");
      if (c.source === "ai" || c.source === "auto") chip.title = `메일 분석으로 등록 · 보냄 ${c.sent} · 받음 ${c.received}`;
      box.appendChild(chip);
    });
    if (contacts.length > 12) {
      const more = el("button", "mini-btn contact-more", showAll ? "접기" : `${contacts.length - 12}명 더 보기`);
      more.type = "button";
      more.addEventListener("click", () => { showAll = !showAll; render(); });
      box.appendChild(more);
    }
  }

  async function load() {
    try {
      const res = await OfficeAPI.contacts();
      contacts = res.contacts || [];
      const when = res.analyzedAt ? new Date(res.analyzedAt) : null;
      $("cmContactsInfo").textContent = contacts.length
        ? `${contacts.length}명 · 칸을 먼저 누르고 사람을 누르면 그 칸에 들어가요.${when ? ` (메일 분석: ${when.getMonth() + 1}/${when.getDate()})` : ""}`
        : "받는 사람·참조·숨은참조 칸을 먼저 누르고 사람을 누르면 그 칸에 들어가요.";
      // 회사 도메인을 아직 안 적었으면 로그인한 계정 도메인으로 채워 둔다
      if (res.myDomain && !$("cmDomain").value) $("cmDomain").value = res.myDomain;
      render();
    } catch (err) { toast(err.message); }
  }

  function openForm(c) {
    const f = $("cmContactForm");
    f.classList.remove("hidden");
    $("ctOriginal").value = c ? c.email : "";
    $("ctName").value = c?.name || "";
    $("ctTitle").value = c?.title || "";
    $("ctEmail").value = c?.email || "";
    $("ctRole").value = c?.role || "boss";
    $("ctOrg").value = c?.org || "";
    $("ctPinned").checked = Boolean(c?.pinned);
    $("ctDelete").classList.toggle("hidden", !c);
    $(c ? "ctName" : "ctName").focus();
  }
  function closeForm() { $("cmContactForm").classList.add("hidden"); }

  $("cmAddContactBtn").addEventListener("click", () => openForm(null));
  $("ctCancel").addEventListener("click", closeForm);
  $("ctDelete").addEventListener("click", async () => {
    const email = $("ctOriginal").value;
    if (!email || !confirm(`${email}을(를) 주소록에서 지울까요? 다음 자동 분석에서도 다시 넣지 않아요.`)) return;
    try { await OfficeAPI.contactDelete(email); closeForm(); load(); } catch (err) { toast(err.message); }
  });
  $("cmContactForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await OfficeAPI.contactSave({
        originalEmail: $("ctOriginal").value, email: $("ctEmail").value, name: $("ctName").value,
        title: $("ctTitle").value, role: $("ctRole").value, org: $("ctOrg").value, pinned: $("ctPinned").checked,
      });
      toast("저장했어요.");
      closeForm();
      load();
    } catch (err) { toast(err.message); }
  });

  $("cmAnalyzeBtn").addEventListener("click", async () => {
    const btn = $("cmAnalyzeBtn");
    btn.disabled = true;
    const old = btn.textContent;
    btn.textContent = "메일을 분석하는 중...";
    $("cmContactsInfo").textContent = "보낸 메일과 받은 메일의 주소만 읽어서 자주 주고받는 사람을 찾고 있어요. (본문은 읽지 않아요)";
    try {
      const res = await OfficeAPI.contactsAnalyze();
      contacts = res.contacts || [];
      render();
      const how = res.usedAI ? "AI가 관계와 직함을 추정했어요" : "직함과 도메인으로 분류했어요";
      $("cmContactsInfo").textContent = res.demo
        ? `체험 메일함으로 ${res.added + res.updated}명을 찾았어요. Google로 로그인하면 내 메일로 분석해요.`
        : `메일 ${res.scanned}통을 보고 ${res.added}명 추가, ${res.updated}명 갱신 · ${how}. 틀린 건 ✎로 고쳐 주세요.`;
      if (res.myDomain && !$("cmDomain").value) $("cmDomain").value = res.myDomain;
    } catch (err) {
      $("cmContactsInfo").textContent = err.message;
    } finally {
      btn.disabled = false;
      btn.textContent = old;
    }
  });

  document.addEventListener("officelang:viewchange", (e) => { if (e.detail === "compose") load(); });
  if (!$("viewCompose").classList.contains("hidden")) load();
})();
