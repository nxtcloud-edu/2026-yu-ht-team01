/* 링크 자료함: 링크를 붙여넣으면 내용을 읽고 요약·카테고리·태그를 붙여 정리한다 */
(() => {
  const $ = (id) => document.getElementById(id);
  const toast = (m) => window.OfficeCoachBridge && window.OfficeCoachBridge.showToast(m);
  const KIND = { pdf: "PDF", image: "이미지", media: "영상·음성" };
  const state = { category: "", q: "", categories: [], timer: null };

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }
  function openUrl(url) {
    if (!/^https?:\/\//i.test(url)) return;
    if (window.officeDesktop?.openExternal) window.officeDesktop.openExternal(url);
    else window.open(url, "_blank", "noopener");
  }
  function when(iso) {
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? "" : `${d.getMonth() + 1}/${d.getDate()}`;
  }

  /* 링크 카드 하나 (자료함 화면과 AI 대화 카드가 같이 쓴다) */
  function card(item, { compact = false, onChange } = {}) {
    const box = el("article", "link-card");
    const head = el("div", "link-head");
    const cat = el("span", "link-cat", item.category);
    const title = el("button", "link-title", item.title);
    title.type = "button";
    title.title = item.url;
    title.addEventListener("click", () => openUrl(item.url));
    head.append(cat, title);
    box.appendChild(head);

    const meta = [item.site, KIND[item.kind], when(item.addedAt), item.usedAI ? "AI 분류" : "규칙 분류"].filter(Boolean).join(" · ");
    box.appendChild(el("span", "link-meta", meta));
    if (item.summary) box.appendChild(el("p", "link-summary", item.summary));
    if (!compact && (item.points || []).length) {
      const ul = el("ul", "link-points");
      item.points.forEach((p) => ul.appendChild(el("li", "", p)));
      box.appendChild(ul);
    }
    if (item.memo) box.appendChild(el("p", "link-memo", `메모: ${item.memo}`));
    if ((item.tags || []).length) {
      const tags = el("div", "link-tags");
      item.tags.forEach((t) => {
        const b = el("button", "link-tag", `#${t}`);
        b.type = "button";
        b.addEventListener("click", () => { go(); setQuery(t); });
        tags.appendChild(b);
      });
      box.appendChild(tags);
    }
    if (item.readError) box.appendChild(el("p", "link-warn", `본문을 읽지 못했어요: ${item.readError}`));

    const actions = el("div", "link-actions");
    const open = el("button", "mini-btn solid", "열기");
    open.type = "button";
    open.addEventListener("click", () => openUrl(item.url));
    actions.appendChild(open);
    if (!compact) {
      const sel = el("select", "wd-input link-move");
      sel.setAttribute("aria-label", "카테고리 바꾸기");
      const names = [...new Set([item.category, ...state.categories.map((c) => c.name), ...DEFAULTS])];
      names.forEach((n) => { const o = el("option", "", n); o.value = n; if (n === item.category) o.selected = true; sel.appendChild(o); });
      const add = el("option", "", "+ 새 카테고리"); add.value = "__new"; sel.appendChild(add);
      sel.addEventListener("change", async () => {
        let name = sel.value;
        if (name === "__new") {
          name = (prompt("새 카테고리 이름 (15자 이내)") || "").trim();
          if (!name) { sel.value = item.category; return; }
        }
        try {
          await OfficeAPI.linksUpdate({ id: item.id, category: name });
          toast(`‘${name}’(으)로 옮겼어요.`);
          onChange?.();
        } catch (err) { toast(err.message); sel.value = item.category; }
      });
      const memo = el("button", "mini-btn", "메모");
      memo.type = "button";
      memo.addEventListener("click", async () => {
        const text = prompt("메모", item.memo || "");
        if (text === null) return;
        try { await OfficeAPI.linksUpdate({ id: item.id, memo: text }); onChange?.(); } catch (err) { toast(err.message); }
      });
      const copy = el("button", "mini-btn", "주소 복사");
      copy.type = "button";
      copy.addEventListener("click", () => navigator.clipboard.writeText(item.url).then(() => toast("주소를 복사했어요.")));
      const del = el("button", "mini-btn danger", "삭제");
      del.type = "button";
      del.addEventListener("click", async () => {
        if (!confirm(`‘${item.title}’을(를) 자료함에서 지울까요? (원래 사이트에는 영향이 없어요)`)) return;
        try { await OfficeAPI.linksDelete(item.id); onChange?.(); } catch (err) { toast(err.message); }
      });
      actions.append(sel, memo, copy, del);
    } else {
      const more = el("button", "mini-btn", "자료함에서 보기");
      more.type = "button";
      more.addEventListener("click", () => go());
      actions.appendChild(more);
    }
    box.appendChild(actions);
    return box;
  }

  const DEFAULTS = ["업무 참고", "개발·기술", "디자인", "기획·마케팅", "뉴스·업계 동향", "교육·자기계발", "채용·커리어", "도구·서비스", "영상", "기타"];

  function go() {
    document.querySelector('.nav-pill[data-view="links"]')?.click();
  }

  function renderCats(categories, total) {
    const host = $("linkCats");
    host.textContent = "";
    const mk = (name, label, count) => {
      const b = el("button", `chip${state.category === name ? " active" : ""}`, `${label} ${count}`);
      b.type = "button";
      b.setAttribute("role", "tab");
      b.setAttribute("aria-selected", state.category === name ? "true" : "false");
      b.addEventListener("click", () => { state.category = name; load(); });
      host.appendChild(b);
    };
    mk("", "전체", total);
    categories.forEach((c) => mk(c.name, c.name, c.count));

    const pick = $("linkCategoryPick");
    const keep = pick.value;
    pick.textContent = "";
    const auto = el("option", "", "카테고리: 자동 분류"); auto.value = ""; pick.appendChild(auto);
    [...new Set([...categories.map((c) => c.name), ...DEFAULTS])].forEach((n) => {
      const o = el("option", "", n); o.value = n; pick.appendChild(o);
    });
    pick.value = keep;
  }

  async function load() {
    try {
      const res = await OfficeAPI.links(state.category, state.q);
      state.categories = res.categories;
      if (state.category && !res.categories.some((c) => c.name === state.category)) {
        state.category = "";
        return load();
      }
      renderCats(res.categories, res.total);
      $("linkUndoBtn").classList.toggle("hidden", !res.canUndo);
      $("linkRegroupBtn").disabled = res.total < 2;
      const list = $("linkList");
      list.textContent = "";
      if (!res.total) {
        const empty = el("div", "wd-empty");
        empty.append(el("strong", "", "아직 저장한 링크가 없어요."), el("p", "", "기사·문서·영상 링크를 위 칸에 붙여넣거나, 키로에게 “이 링크 정리해줘 https://…”라고 말해 보세요."));
        list.appendChild(empty);
        return;
      }
      if (!res.items.length) {
        list.appendChild(el("div", "wd-empty", "조건에 맞는 링크가 없어요."));
        return;
      }
      // 전체 보기에서는 카테고리별로 묶어 보여 준다
      if (!state.category && !state.q) {
        res.categories.forEach((c) => {
          const items = res.items.filter((i) => i.category === c.name);
          if (!items.length) return;
          const sec = el("section", "link-group");
          sec.appendChild(el("h3", "", `${c.name} · ${items.length}`));
          const grid = el("div", "link-grid");
          items.forEach((i) => grid.appendChild(card(i, { onChange: load })));
          sec.appendChild(grid);
          list.appendChild(sec);
        });
      } else {
        const grid = el("div", "link-grid");
        res.items.forEach((i) => grid.appendChild(card(i, { onChange: load })));
        list.appendChild(grid);
      }
    } catch (err) {
      toast(err.message);
    }
  }

  function setQuery(q) {
    state.q = q;
    state.category = "";
    $("linkSearch").value = q;
    load();
  }

  async function add() {
    const text = $("linkInput").value.trim();
    if (!/https?:\/\//i.test(text)) {
      $("linkStatus").textContent = "https://로 시작하는 링크를 붙여넣어 주세요.";
      return;
    }
    const btn = $("linkAddBtn");
    btn.disabled = true;
    const count = (text.match(/https?:\/\//gi) || []).length;
    $("linkStatus").textContent = `링크 ${count}개를 읽고 분류하는 중이에요...`;
    try {
      const res = await OfficeAPI.linksAdd({ text, memo: $("linkMemo").value, category: $("linkCategoryPick").value });
      const cats = [...new Set(res.added.map((i) => i.category))];
      let msg = res.added.length ? `${res.added.length}개를 정리했어요 → ${cats.join(", ")}` : "저장한 링크가 없어요.";
      if (res.failed.length) msg += ` · ${res.failed.length}개 제외: ${res.failed[0].error}`;
      if (res.added.length && !res.usedAI) msg += " (AI 엔진이 연결돼 있지 않아 규칙으로 분류했어요)";
      $("linkStatus").textContent = msg;
      if (res.added.length) {
        $("linkInput").value = "";
        $("linkMemo").value = "";
        state.category = "";
        state.q = "";
        $("linkSearch").value = "";
      }
      load();
    } catch (err) {
      $("linkStatus").textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  }

  function init() {
    if (!$("viewLinks")) return;
    $("linkAddBtn").addEventListener("click", add);
    $("linkInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) add();
    });
    $("linkSearch").addEventListener("input", () => {
      clearTimeout(state.timer);
      state.timer = setTimeout(() => { state.q = $("linkSearch").value.trim(); load(); }, 250);
    });
    $("linkRegroupBtn").addEventListener("click", async () => {
      const btn = $("linkRegroupBtn");
      btn.disabled = true;
      $("linkStatus").textContent = "저장한 링크 전체를 비슷한 것끼리 다시 묶는 중이에요...";
      try {
        const res = await OfficeAPI.linksRegroup();
        $("linkStatus").textContent = `${res.summary} (${res.changed}개 이동${res.usedAI ? "" : ", 규칙 분류"})`;
        state.category = "";
        load();
      } catch (err) {
        $("linkStatus").textContent = err.message;
      } finally {
        btn.disabled = false;
      }
    });
    $("linkUndoBtn").addEventListener("click", async () => {
      try {
        const res = await OfficeAPI.linksUndo();
        $("linkStatus").textContent = `분류를 되돌렸어요. (${res.restored}개)`;
        load();
      } catch (err) { toast(err.message); }
    });
    document.addEventListener("officelang:viewchange", (e) => { if (e.detail === "links") load(); });
    document.addEventListener("officelang:links-changed", () => {
      if (!$("viewLinks").classList.contains("hidden")) load();
    });
    // ?view=links나 '새 창으로'로 바로 열면 이 스크립트보다 화면 전환이 먼저 일어나므로 여기서 한 번 불러온다
    if (!$("viewLinks").classList.contains("hidden")) load();
  }

  init();
  window.OfficeLinks = { card, load, open: go };
})();
