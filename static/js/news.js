/* 오늘 브리핑: 관심 뉴스 — 관심사(직접 등록 + 링크 자료함에서 자동)별 최신 뉴스와 한 줄 흐름, 원문으로 이동 */
(() => {
  const $ = (id) => document.getElementById(id);
  if (!$("newsPanel")) return;
  const toast = (m) => window.OfficeCoachBridge && window.OfficeCoachBridge.showToast(m);
  let busy = false;

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }
  function openUrl(url) {
    if (!/^https:\/\//i.test(url)) return;
    if (window.officeDesktop?.openExternal) window.officeDesktop.openExternal(url);
    else window.open(url, "_blank", "noopener");
  }
  function ago(iso) {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    const min = Math.round((Date.now() - d.getTime()) / 60000);
    if (min < 60) return `${Math.max(1, min)}분 전`;
    if (min < 60 * 24) return `${Math.round(min / 60)}시간 전`;
    return `${d.getMonth() + 1}/${d.getDate()}`;
  }

  function render(res) {
    const chips = $("newsChips");
    chips.textContent = "";
    res.interests.forEach((it) => {
      const chip = el("span", `news-chip ${it.source === "links" ? "auto" : ""}`);
      chip.appendChild(el("span", "", it.keyword));
      if (it.source === "links") chip.appendChild(el("small", "", "자료함"));
      const x = el("button", "news-chip-x", "×");
      x.type = "button";
      x.setAttribute("aria-label", `${it.keyword} 관심사 빼기`);
      x.title = it.source === "links" ? "링크 자료함에서 뽑은 관심사예요. 빼면 다시 뽑지 않아요." : "관심사 빼기";
      x.addEventListener("click", async () => {
        try { render(await OfficeAPI.newsRemove(it.keyword)); } catch (err) { toast(err.message); }
      });
      chip.appendChild(x);
      chips.appendChild(chip);
    });

    const box = $("newsGroups");
    box.textContent = "";
    if (!res.interests.length) {
      box.appendChild(el("p", "news-empty", "아직 관심사가 없어요. 위에 관심사를 적거나, 링크 자료함에 관심 있는 링크를 몇 개 모아 두면 알아서 골라 드려요."));
    } else if (!res.groups.length) {
      box.appendChild(el("p", "news-empty", "아직 받은 뉴스가 없어요. ‘새 뉴스 받기’를 누르거나 아침 브리핑을 기다려 주세요."));
    }
    res.groups.forEach((g) => {
      const sec = el("section", "news-group");
      const head = el("div", "news-group-head");
      head.append(el("h3", "", g.interest));
      if (g.source === "links") head.appendChild(el("span", "news-badge", "자료함에서 찾은 관심사"));
      sec.appendChild(head);
      if (g.summary) sec.appendChild(el("p", "news-digest", g.summary));
      const list = el("ul", "news-list");
      g.items.forEach((n) => {
        const li = el("li", "news-item");
        const main = el("div", "news-main");
        const title = el("button", "news-title", n.title);
        title.type = "button";
        title.addEventListener("click", () => openUrl(n.url));
        main.append(title, el("span", "news-meta", [n.source, ago(n.publishedAt)].filter(Boolean).join(" · ")));
        if (n.summary) main.appendChild(el("span", "news-desc", n.summary));
        const more = el("button", "mini-btn news-more", "자세히 보기 →");
        more.type = "button";
        more.title = "원문 사이트에서 기사 전체를 봐요";
        more.addEventListener("click", () => openUrl(n.url));
        const save = el("button", "mini-btn news-save", "자료함에 저장");
        save.type = "button";
        save.title = "링크 자료함에 담아 두면 관심사를 더 정확히 골라요";
        save.addEventListener("click", async () => {
          save.disabled = true;
          save.textContent = "저장 중...";
          try {
            const r = await OfficeAPI.linksAdd({ text: n.url, memo: `관심 뉴스 · ${g.interest}`,
              hint: { title: n.title, source: n.source, description: g.summary || "" } });
            const item = r.added?.[0];
            save.textContent = "저장됨";
            toast(item ? `‘${item.category}’에 저장했어요.` : "저장했어요.");
          } catch (err) {
            save.disabled = false;
            save.textContent = "자료함에 저장";
            toast(err.message);
          }
        });
        const acts = el("div", "news-acts");
        acts.append(more, save);
        li.append(main, acts);
        list.appendChild(li);
      });
      sec.appendChild(list);
      box.appendChild(sec);
    });
    const when = res.updatedAt ? new Date(res.updatedAt) : null;
    $("newsInfo").textContent = when
      ? `${when.getMonth() + 1}/${when.getDate()} ${String(when.getHours()).padStart(2, "0")}:${String(when.getMinutes()).padStart(2, "0")}에 받은 뉴스예요. 제목이나 ‘자세히 보기’를 누르면 기사 원문으로 가요.`
      : "관심사를 등록하거나 링크 자료함에 링크를 모아 두면, 아침 브리핑 때 관련 뉴스를 모아 짧게 정리해 드려요.";
  }

  async function refresh(force) {
    if (busy) return;
    busy = true;
    const btn = $("newsRefreshBtn");
    btn.disabled = true;
    btn.textContent = "뉴스 받는 중...";
    try {
      const res = await OfficeAPI.newsRefresh(force);
      render(res);
      if (res.errors?.length) toast(`일부 관심사는 뉴스를 받지 못했어요 (${res.errors.length}개).`);
    } catch (err) { toast(err.message); }
    finally {
      busy = false;
      btn.disabled = false;
      btn.textContent = "새 뉴스 받기";
    }
  }

  async function load() {
    try {
      const res = await OfficeAPI.news();
      render(res);
      // 3시간이 지났거나 아직 없으면 알아서 새로 받는다
      if (res.stale && res.interests.length) refresh(false);
      else if (!res.interests.length && !res.groups.length) refresh(false); // 자료함에서 관심사를 뽑아 본다
    } catch (err) { toast(err.message); }
  }

  $("newsRefreshBtn").addEventListener("click", () => refresh(true));
  $("newsAddForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const kw = $("newsAddInput").value.trim();
    if (!kw) return;
    try {
      render(await OfficeAPI.newsAdd(kw));
      $("newsAddInput").value = "";
      refresh(true);
    } catch (err) { toast(err.message); }
  });
  // 오늘 화면 '주간 보고 초안' 버튼: 키로에게 맡긴다
  $("weeklyReportBtn")?.addEventListener("click", () => window.OfficeAssistant?.send("이번 주 주간 보고 써줘"));
  document.addEventListener("officelang:viewchange", (e) => { if (e.detail === "today") load(); });
  if (!$("viewToday").classList.contains("hidden")) load();
})();
