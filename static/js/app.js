/* 오피스랭(OfficeLang) 메인 앱 컨트롤러 */

(() => {
  const HISTORY_KEY = "officelang_mistake_history_v1";
  const THEME_KEY = "officelang_theme_v1";

  const state = {
    mode: "decode", // "decode" | "check_draft"
    sender: "boss",
    channel: "slack",
    targetTone: "safe",
    activePresetId: null,
    loading: false,
    lastResult: null,
    diffView: "diff", // "diff" | "clean"
    convertedText: null,
    convertedChannel: null,
    referenceDoc: "",
    presets: [],
  };

  const els = {
    statusDot: document.getElementById("statusDot"),
    statusText: document.getElementById("statusText"),
    presetGrid: document.getElementById("presetGrid"),
    tabDecode: document.getElementById("tabDecode"),
    tabCheck: document.getElementById("tabCheck"),
    senderFieldLabel: document.getElementById("senderFieldLabel"),
    senderChips: document.getElementById("senderChips"),
    channelChips: document.getElementById("channelChips"),
    toneFieldGroup: document.getElementById("toneFieldGroup"),
    toneChips: document.getElementById("toneChips"),
    receivedContextGroup: document.getElementById("receivedContextGroup"),
    receivedContextInput: document.getElementById("receivedContextInput"),
    textareaLabel: document.getElementById("textareaLabel"),
    mainTextarea: document.getElementById("mainTextarea"),
    inputGuideText: document.getElementById("inputGuideText"),
    charCount: document.getElementById("charCount"),
    livePreview: document.getElementById("livePreview"),
    liveSummary: document.getElementById("liveSummary"),
    liveHighlight: document.getElementById("liveHighlight"),
    clearInputBtn: document.getElementById("clearInputBtn"),
    analyzeBtn: document.getElementById("analyzeBtn"),
    analyzeBtnText: document.getElementById("analyzeBtnText"),
    resultPanel: document.getElementById("resultPanel"),
    toast: document.getElementById("toast"),
    themeToggleBtn: document.getElementById("themeToggleBtn"),
    pinWindowBtn: document.getElementById("pinWindowBtn"),
    openMistakeNoteBtn: document.getElementById("openMistakeNoteBtn"),
    historyCount: document.getElementById("historyCount"),
    drawerBackdrop: document.getElementById("drawerBackdrop"),
    mistakeDrawer: document.getElementById("mistakeDrawer"),
    drawerBody: document.getElementById("drawerBody"),
    closeDrawerBtn: document.getElementById("closeDrawerBtn"),
    clearHistoryBtn: document.getElementById("clearHistoryBtn"),
  };

  let toastTimer = null;

  function showToast(message) {
    els.toast.textContent = message;
    els.toast.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => els.toast.classList.remove("show"), 2400);
  }

  async function copyText(text, label = "클립보드에 복사했습니다.") {
    try {
      await navigator.clipboard.writeText(text);
      showToast(label);
    } catch {
      const temp = document.createElement("textarea");
      temp.value = text;
      document.body.appendChild(temp);
      temp.select();
      document.execCommand("copy");
      temp.remove();
      showToast(label);
    }
  }

  /* 테마 관리 */
  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    els.themeToggleBtn.setAttribute("aria-label", theme === "dark" ? "라이트 모드 전환" : "다크 모드 전환");
    localStorage.setItem(THEME_KEY, theme);
  }

  function initTheme() {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved === "dark" || saved === "light") {
      applyTheme(saved);
    } else {
      applyTheme("light");
    }
  }

  /* 내 실수 노트 (localStorage) */
  function loadHistory() {
    try {
      const raw = localStorage.getItem(HISTORY_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  function saveMistakeRecord(result) {
    if (!result || !Array.isArray(result.mines) || result.mines.length === 0) return;
    const list = loadHistory();
    list.unshift({
      time: new Date().toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit" }),
      scoreBefore: result.safetyScore,
      scoreAfter: result.improvedScore,
      original: result.originalText,
      improved: result.improvedText,
      categories: result.mines.map((m) => m.category),
    });
    localStorage.setItem(HISTORY_KEY, JSON.stringify(list.slice(0, 20)));
    updateHistoryBadge();
  }

  function updateHistoryBadge() {
    els.historyCount.textContent = String(loadHistory().length);
  }

  function renderDrawer() {
    const list = loadHistory();
    els.drawerBody.textContent = "";

    if (list.length === 0) {
      const p = document.createElement("p");
      p.style.color = "var(--text-muted)";
      p.style.fontSize = "13.5px";
      p.textContent =
        "아직 기록된 실수 노트가 없습니다. '답장 지뢰 탐지' 탭에서 초안을 검수하면 내가 자주 밟는 지뢰가 여기에 자동으로 쌓입니다.";
      els.drawerBody.appendChild(p);
      return;
    }

    // 자주 밟는 지뢰 TOP 3
    const counts = {};
    for (const item of list) {
      for (const cat of item.categories || []) {
        counts[cat] = (counts[cat] || 0) + 1;
      }
    }
    const top = Object.entries(counts)
      .sort((a, b) => b[1] - a[1])
      .slice(0, 4);

    const hTop = document.createElement("div");
    hTop.className = "section-heading";
    hTop.textContent = "내가 자주 밟는 지뢰 TOP";
    els.drawerBody.appendChild(hTop);

    const chipList = document.createElement("div");
    chipList.className = "stat-chip-list";
    for (const [cat, cnt] of top) {
      const chip = document.createElement("span");
      chip.className = "stat-chip";
      chip.textContent = `${cat} · ${cnt}회`;
      chipList.appendChild(chip);
    }
    els.drawerBody.appendChild(chipList);

    const hRecent = document.createElement("div");
    hRecent.className = "section-heading";
    hRecent.textContent = "최근 교정 기록";
    els.drawerBody.appendChild(hRecent);

    for (const item of list) {
      const card = document.createElement("div");
      card.className = "history-card";

      const meta = document.createElement("div");
      meta.className = "history-meta";
      const scoreSpan = document.createElement("strong");
      scoreSpan.style.color = "var(--safe)";
      scoreSpan.textContent = `${item.scoreBefore}점 → ${item.scoreAfter}점`;
      const timeSpan = document.createElement("span");
      timeSpan.textContent = item.time;
      meta.append(scoreSpan, timeSpan);

      const text = document.createElement("p");
      text.className = "history-text";
      text.textContent = item.improved;

      card.append(meta, text);
      els.drawerBody.appendChild(card);
    }
  }

  function setDrawerOpen(open) {
    els.drawerBackdrop.classList.toggle("open", open);
    els.mistakeDrawer.classList.toggle("open", open);
    if (open) renderDrawer();
  }

  /* 칩 & 탭 상태 동기화 */
  function setActiveChip(container, value) {
    container.querySelectorAll(".chip").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.value === value);
    });
  }

  function setMode(mode) {
    state.mode = mode;
    const isDecode = mode === "decode";

    els.tabDecode.classList.toggle("active", isDecode);
    els.tabDecode.setAttribute("aria-selected", String(isDecode));
    els.tabCheck.classList.toggle("active", !isDecode);
    els.tabCheck.setAttribute("aria-selected", String(!isDecode));

    els.senderFieldLabel.textContent = isDecode ? "누가 보낸 메시지인가요?" : "누구에게 보내는 답장인가요?";
    els.textareaLabel.textContent = isDecode ? "받은 메시지를 붙여넣으세요" : "내가 쓴 답장을 붙여넣으세요";
    els.mainTextarea.placeholder = isDecode
      ? "예: 혹시 바쁘실 텐데 오늘 중으로 자료 한번만 봐주실 수 있을까요?^^ 급한 건 아니에요~"
      : "예: 넵 팀장님 확인했습니다! 제가 오늘 좀 바빠서 내일 드릴게요~ 수고하세요!";
    els.inputGuideText.textContent = isDecode
      ? "애매하게 느껴지는 메시지를 그대로 붙여넣으세요."
      : "보내기 전에 넣어 보세요. 위험한 표현에 빨간 줄을 그어 드려요.";

    els.toneFieldGroup.classList.toggle("hidden", isDecode);
    els.receivedContextGroup.classList.toggle("hidden", isDecode);
    els.analyzeBtn.classList.toggle("danger-theme", !isDecode);
    els.analyzeBtnText.textContent = isDecode ? "속뜻 해독하기" : "답장 검사하기";
    scheduleLiveScan();
  }

  function updateCharCount() {
    els.charCount.textContent = `${els.mainTextarea.value.length}자`;
    scheduleLiveScan();
  }

  /* 입력 중 실시간 지뢰 검사 (룰 엔진만 사용, AI 호출 없음) */
  let liveTimer = null;
  let liveSeq = 0;

  function scheduleLiveScan() {
    clearTimeout(liveTimer);
    const seq = ++liveSeq;
    const draft = els.mainTextarea.value.trim();
    if (state.mode !== "check_draft" || !draft) {
      els.livePreview.classList.add("hidden");
      return;
    }
    liveTimer = setTimeout(async () => {
      try {
        const res = await OfficeAPI.scan({ draft, sender: state.sender, channel: state.channel });
        if (seq !== liveSeq) return;
        els.livePreview.classList.toggle("hidden", res.mines.length === 0);
        els.liveSummary.textContent = `입력 중 지뢰 ${res.mines.length}건 · 밑줄에 마우스를 올리면 이유가 보입니다`;
        OfficeHighlight.renderMinefieldText(els.liveHighlight, res.originalText, res.mines);
      } catch {
        els.livePreview.classList.add("hidden");
      }
    }, 300);
  }

  function setLoading(loading) {
    state.loading = loading;
    els.analyzeBtn.disabled = loading;
    if (loading) {
      els.analyzeBtn.innerHTML = `<span class="spinner"></span><span>분석하고 있습니다...</span>`;
    } else {
      els.analyzeBtn.textContent = "";
      const span = document.createElement("span");
      span.id = "analyzeBtnText";
      span.textContent =
        state.mode === "decode" ? "속뜻 해독하기" : "답장 검사하기";
      els.analyzeBtn.appendChild(span);
      els.analyzeBtnText = span;
    }
  }

  /* 프리셋 렌더링 */
  function renderPresets() {
    els.presetGrid.textContent = "";
    for (const preset of state.presets) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "preset-btn";
      if (preset.mode === "check_draft") btn.classList.add("mine-preset");
      if (state.activePresetId === preset.id) btn.classList.add("active");

      const top = document.createElement("div");
      top.className = "preset-top";
      const title = document.createElement("span");
      title.className = "preset-title";
      title.textContent = `${preset.title}`;
      const badge = document.createElement("span");
      badge.className = "preset-badge";
      badge.textContent = preset.badge;
      top.append(title, badge);

      const preview = document.createElement("span");
      preview.className = "preset-preview";
      preview.textContent = `"${preset.text}"`;

      btn.append(top, preview);
      btn.addEventListener("click", () => runPreset(preset));
      els.presetGrid.appendChild(btn);
    }
  }

  async function runPreset(preset) {
    state.activePresetId = preset.id;
    state.sender = preset.sender;
    state.channel = preset.channel;
    setMode(preset.mode);
    setActiveChip(els.senderChips, state.sender);
    setActiveChip(els.channelChips, state.channel);
    els.mainTextarea.value = preset.text;
    els.receivedContextInput.value = preset.receivedMessage || "";
    updateCharCount();
    renderPresets();
    await runAnalyze();
  }

  /* 분석 실행 */
  async function runAnalyze() {
    const text = els.mainTextarea.value.trim();
    if (!text) {
      showToast(
        state.mode === "decode" ? "해독할 메시지를 입력해 주세요." : "검수할 답장 초안을 입력해 주세요."
      );
      els.mainTextarea.focus();
      return;
    }
    if (state.loading) return;

    setLoading(true);
    state.convertedText = null;
    state.convertedChannel = null;

    try {
      if (state.mode === "decode") {
        const res = await OfficeAPI.decode({
          text,
          sender: state.sender,
          channel: state.channel,
          context: state.referenceDoc,
        });
        state.lastResult = res;
        renderDecodeResult(res, text);
      } else {
        const res = await OfficeAPI.checkDraft({
          draft: text,
          sender: state.sender,
          channel: state.channel,
          targetTone: state.targetTone,
          receivedMessage: els.receivedContextInput.value.trim(),
          referenceDoc: state.referenceDoc,
        });
        state.lastResult = res;
        state.diffView = "diff";
        saveMistakeRecord(res);
        renderCheckResult(res);
      }
    } catch (err) {
      showToast(err.message || "분석에 실패했습니다.");
    } finally {
      setLoading(false);
    }
  }

  /* 메시지 속 회사어 카드 */
  function buildPhraseBlock(phrases) {
    const block = document.createElement("div");
    block.className = "section-block";
    const h = document.createElement("div");
    h.className = "section-heading";
    h.textContent = "이 메시지 속 회사어";
    block.appendChild(h);
    const list = document.createElement("div");
    list.className = "phrase-list";
    for (const p of phrases) {
      const card = document.createElement("div");
      card.className = `phrase-card urg-${p.urgency}`;
      const top = document.createElement("div");
      top.className = "phrase-top";
      const term = document.createElement("strong");
      term.textContent = `“${p.matched || p.term}”`;
      const lv = document.createElement("span");
      lv.className = "phrase-level";
      lv.textContent = { high: "서둘러요", medium: "신경 쓰세요", low: "가볍게" }[p.urgency] || "";
      top.append(term, lv);
      const meaning = document.createElement("p");
      meaning.textContent = p.meaning;
      const tip = document.createElement("div");
      tip.className = "phrase-tip";
      tip.textContent = `대응: ${p.tip}`;
      card.append(top, meaning, tip);
      list.appendChild(card);
    }
    block.appendChild(list);
    return block;
  }

  /* 구조 점검 체크리스트 */
  function buildStructureBlock(checks) {
    const block = document.createElement("div");
    block.className = "section-block";
    const h = document.createElement("div");
    h.className = "section-heading";
    const okCount = checks.filter((c) => c.ok).length;
    h.textContent = `글 구조 점검 (${okCount}/${checks.length})`;
    block.appendChild(h);
    const ul = document.createElement("ul");
    ul.className = "struct-list";
    for (const c of checks) {
      const li = document.createElement("li");
      li.className = c.ok ? "ok" : "ng";
      const mark = document.createElement("span");
      mark.className = "struct-mark";
      mark.textContent = c.ok ? "✓" : "!";
      const body = document.createElement("div");
      const label = document.createElement("strong");
      label.textContent = c.label;
      body.appendChild(label);
      if (!c.ok && c.hint) {
        const hint = document.createElement("p");
        hint.textContent = c.hint;
        body.appendChild(hint);
      }
      li.append(mark, body);
      ul.appendChild(li);
    }
    block.appendChild(ul);
    return block;
  }

  /* 회사어 사전 */
  let glossaryLoaded = false;
  let glossaryTimer = null;
  async function loadGlossary(query = "") {
    const list = document.getElementById("glossaryList");
    if (!list) return;
    try {
      const res = await OfficeAPI.glossary(query);
      list.textContent = "";
      if (!res.items.length) {
        const empty = document.createElement("p");
        empty.className = "glossary-empty";
        empty.textContent = "검색 결과가 없어요. 다른 단어로 찾아보세요.";
        list.appendChild(empty);
      }
      for (const item of res.items) {
        const card = document.createElement("article");
        card.className = `phrase-card urg-${item.urgency}`;
        const top = document.createElement("div");
        top.className = "phrase-top";
        const term = document.createElement("strong");
        term.textContent = `“${item.term}”`;
        const lv = document.createElement("span");
        lv.className = "phrase-level";
        lv.textContent = { high: "서둘러요", medium: "신경 쓰세요", low: "가볍게" }[item.urgency] || "";
        top.append(term, lv);
        const meaning = document.createElement("p");
        meaning.textContent = item.meaning;
        const tip = document.createElement("div");
        tip.className = "phrase-tip";
        tip.textContent = `대응: ${item.tip}`;
        const tryBtn = document.createElement("button");
        tryBtn.type = "button";
        tryBtn.className = "mini-btn";
        tryBtn.textContent = "이 표현으로 해독해 보기";
        tryBtn.addEventListener("click", () => {
          document.querySelector('.nav-pill[data-view="coach"]').click();
          OfficeCoachBridge.openInCoach({ mode: "decode", text: item.term.split(" / ")[0], autoRun: true });
        });
        card.append(top, meaning, tip, tryBtn);
        list.appendChild(card);
      }
      glossaryLoaded = true;
    } catch (err) {
      showToast(err.message || "사전을 불러오지 못했어요.");
    }
  }

  function bindGlossary() {
    const input = document.getElementById("glossarySearchInput");
    if (!input) return;
    input.addEventListener("input", () => {
      clearTimeout(glossaryTimer);
      glossaryTimer = setTimeout(() => loadGlossary(input.value), 200);
    });
  }

  /* 속뜻 해독 결과 렌더링 */
  function renderDecodeResult(data, originalMsg) {
    const root = els.resultPanel;
    root.textContent = "";

    const head = document.createElement("div");
    head.className = "result-head";
    const h2 = document.createElement("h2");
    h2.className = "result-title";
    h2.textContent = "속뜻 해독 결과";
    const tag = document.createElement("span");
    tag.className = "engine-tag";
    tag.textContent = data.usedFallback
      ? "스마트 룰·데모 엔진"
      : `${String(data.provider || "AI").toUpperCase()} 실시간 분석`;
    head.append(h2, tag);
    root.appendChild(head);

    // 듀얼 게이지
    const gaugeGrid = document.createElement("div");
    gaugeGrid.className = "gauge-grid";

    const surfaceCard = document.createElement("div");
    surfaceCard.className = "gauge-card";
    surfaceCard.innerHTML = `
      <div class="gauge-meta">
        <span class="gauge-kicker">겉으로 보이는 톤</span>
        <span class="gauge-score"></span>
      </div>
      <div class="gauge-label"></div>
      <div class="bar-track"><div class="bar-fill" style="width: 0%"></div></div>
    `;
    surfaceCard.querySelector(".gauge-score").textContent = `${data.surfaceTone.score}점`;
    surfaceCard.querySelector(".gauge-label").textContent = data.surfaceTone.label;

    const urgLevel = data.realUrgency.level || "medium";
    const urgCard = document.createElement("div");
    urgCard.className = `gauge-card urgency-${urgLevel}`;
    urgCard.innerHTML = `
      <div class="gauge-meta">
        <span class="gauge-kicker">실제 업무 긴급도</span>
        <span class="gauge-score"></span>
      </div>
      <div class="gauge-label"></div>
      <div class="bar-track"><div class="bar-fill ${urgLevel === "low" ? "safe" : urgLevel}"style="width: 0%"></div></div>
    `;
    urgCard.querySelector(".gauge-score").textContent = `${data.realUrgency.score}점`;
    urgCard.querySelector(".gauge-label").textContent = data.realUrgency.label;

    gaugeGrid.append(surfaceCard, urgCard);
    root.appendChild(gaugeGrid);

    requestAnimationFrame(() => {
      surfaceCard.querySelector(".bar-fill").style.width = `${data.surfaceTone.score}%`;
      urgCard.querySelector(".bar-fill").style.width = `${data.realUrgency.score}%`;
    });

    // 속뜻 콜아웃
    const meaningBox = document.createElement("div");
    meaningBox.className = "meaning-box";
    const mKicker = document.createElement("div");
    mKicker.className = "meaning-kicker";
    mKicker.textContent = "진짜 속뜻 번역";
    const mText = document.createElement("p");
    mText.className = "meaning-text";
    mText.textContent = data.hiddenMeaning;
    const mTip = document.createElement("div");
    mTip.className = "warning-tip";
    mTip.textContent = `주의 포인트: ${data.warningTip}`;
    meaningBox.append(mKicker, mText, mTip);
    root.appendChild(meaningBox);
    if (Array.isArray(data.phrases) && data.phrases.length) {
      root.appendChild(buildPhraseBlock(data.phrases));
    }
    if (window.OfficeWorkday) {
      const eventHost = document.createElement("div");
      root.appendChild(eventHost);
      window.OfficeWorkday.suggestEventsFor(originalMsg, eventHost);
    }

    // 할 일 체크리스트
    const actBlock = document.createElement("div");
    actBlock.className = "section-block";
    const actHead = document.createElement("div");
    actHead.className = "section-heading";
    actHead.textContent = "지금 당장 해야 할 일 (Action Items)";
    const actList = document.createElement("ul");
    actList.className = "action-list";

    for (const item of data.actionItems || []) {
      const li = document.createElement("li");
      li.className = "action-item";
      const label = document.createElement("label");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.addEventListener("change", () => li.classList.toggle("done", cb.checked));
      const span = document.createElement("span");
      span.textContent = item.task;
      label.append(cb, span);

      const dl = document.createElement("span");
      dl.className = "deadline-pill";
      dl.textContent = item.deadline;
      li.append(label, dl);
      actList.appendChild(li);
    }
    actBlock.append(actHead, actList);
    root.appendChild(actBlock);

    // 톤별 추천 답장 3종
    const repBlock = document.createElement("div");
    repBlock.className = "section-block";
    const repHead = document.createElement("div");
    repHead.className = "section-heading";
    repHead.textContent = "상황별 추천 답장 3종";
    const repStack = document.createElement("div");
    repStack.className = "reply-stack";

    for (const reply of data.replies || []) {
      const card = document.createElement("div");
      card.className = "reply-card";

      const rHead = document.createElement("div");
      rHead.className = "reply-card-head";
      const rTone = document.createElement("span");
      rTone.className = "reply-tone";
      rTone.textContent = reply.label;
      const rSum = document.createElement("span");
      rSum.className = "reply-summary";
      rSum.textContent = reply.summary;
      rHead.append(rTone, rSum);

      const rBody = document.createElement("div");
      rBody.className = "reply-body";
      rBody.textContent = reply.text;

      const rAct = document.createElement("div");
      rAct.className = "reply-actions";

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "mini-btn solid";
      copyBtn.textContent = "답장 복사";
      copyBtn.addEventListener("click", () => copyText(reply.text, `${reply.label} 답장을 복사했습니다.`));

      const testMineBtn = document.createElement("button");
      testMineBtn.type = "button";
      testMineBtn.className = "mini-btn";
      testMineBtn.textContent = "지뢰 검수 →";
      testMineBtn.addEventListener("click", () => {
        state.activePresetId = null;
        renderPresets();
        setMode("check_draft");
        els.receivedContextInput.value = originalMsg;
        els.mainTextarea.value = reply.text;
        updateCharCount();
        els.mainTextarea.focus();
        showToast("초안을 옮겼습니다. 말투를 바꿔 보고 지뢰 검수를 눌러 보세요!");
      });

      const sendSlackBtn = document.createElement("button");
      sendSlackBtn.type = "button";
      sendSlackBtn.className = "mini-btn";
      sendSlackBtn.textContent = "슬랙 보내기";
      sendSlackBtn.addEventListener("click", () => {
        window.OfficeHubBridge?.sendTextToSlack(reply.text);
      });

      const sendMailBtn = document.createElement("button");
      sendMailBtn.type = "button";
      sendMailBtn.className = "mini-btn";
      sendMailBtn.textContent = "메일 답장에 넣기";
      sendMailBtn.addEventListener("click", () => {
        window.OfficeHubBridge?.openMailWithDraft(reply.text);
      });

      rAct.append(copyBtn, testMineBtn, sendSlackBtn, sendMailBtn);
      card.append(rHead, rBody, rAct);
      repStack.appendChild(card);
    }

    repBlock.append(repHead, repStack);
    root.appendChild(repBlock);
  }

  /* 지뢰 탐지 결과 렌더링 */
  function renderCheckResult(data) {
    const root = els.resultPanel;
    root.textContent = "";

    const head = document.createElement("div");
    head.className = "result-head";
    const h2 = document.createElement("h2");
    h2.className = "result-title";
    h2.textContent =
      data.mines.length > 0
        ? `보내기 전에 고칠 표현이 ${data.mines.length}건 있어요`
        : "이대로 보내도 좋은 답장이에요";
    const tag = document.createElement("span");
    tag.className = "engine-tag";
    tag.textContent = data.usedFallback
      ? "하이브리드 룰 엔진"
      : `룰 + ${String(data.provider || "AI").toUpperCase()} 정밀 검수`;
    head.append(h2, tag);
    root.appendChild(head);

    // 안전 점수 비교 배너
    const beforeClass =
      data.safetyScore < 50 ? "danger" : data.safetyScore < 80 ? "warn" : "safe";
    const delta = Math.max(0, data.improvedScore - data.safetyScore);

    const banner = document.createElement("div");
    banner.className = "score-banner";

    const compare = document.createElement("div");
    compare.className = "score-compare";

    const beforeBox = document.createElement("div");
    beforeBox.className = "score-box";
    beforeBox.innerHTML = `<span class="score-box-label">교정 전 (${data.safetyGrade})</span><span class="score-big ${beforeClass}">${data.safetyScore}점</span>`;

    const arrow = document.createElement("span");
    arrow.className = "score-arrow";
    arrow.textContent = "━━";

    const afterBox = document.createElement("div");
    afterBox.className = "score-box";
    afterBox.innerHTML = `<span class="score-box-label">프로 교정 후 (${data.improvedGrade})</span><span class="score-big safe">${data.improvedScore}점</span>`;

    compare.append(beforeBox, arrow, afterBox);
    banner.appendChild(compare);

    if (delta > 0) {
      const deltaBadge = document.createElement("span");
      deltaBadge.className = "score-delta";
      deltaBadge.textContent = `+${delta}점 상승`;
      banner.appendChild(deltaBadge);
    }
    root.appendChild(banner);
    if (Array.isArray(data.structureChecks) && data.structureChecks.length) {
      root.appendChild(buildStructureBlock(data.structureChecks));
    }

    // 원문 인라인 지뢰 하이라이트
    const hlBlock = document.createElement("div");
    hlBlock.className = "section-block";
    const hlHead = document.createElement("div");
    hlHead.className = "section-heading";
    hlHead.innerHTML = `<span>내 답장에서 걸린 부분</span><span style="font-weight: 500; font-size: 12px; color: var(--text-muted);">밑줄을 누르면 이유를 볼 수 있어요</span>`;

    const hlSurface = document.createElement("div");
    hlSurface.className = "highlight-surface";

    function focusMine(mineId) {
      root.querySelectorAll(".mine-mark, .mine-card").forEach((el) => {
        el.classList.toggle("focused", el.dataset.mineId === mineId);
      });
      const targetCard = root.querySelector(`.mine-card[data-mine-id="${mineId}"]`);
      if (targetCard) targetCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }

    OfficeHighlight.renderMinefieldText(hlSurface, data.originalText, data.mines, focusMine);
    hlBlock.append(hlHead, hlSurface);
    root.appendChild(hlBlock);

    // 지뢰 상세 카드 리스트
    const listBlock = document.createElement("div");
    listBlock.className = "section-block";
    const listHead = document.createElement("div");
    listHead.className = "section-heading";
    listHead.textContent = "왜 문제인가요?";

    if (data.mines.length === 0) {
      const okCard = document.createElement("div");
      okCard.className = "safe-empty-card";
      okCard.textContent = "금지 표현이나 무례한 어조가 발견되지 않았습니다. 안심하고 보내셔도 됩니다!";
      listBlock.append(listHead, okCard);
    } else {
      const cardList = document.createElement("div");
      cardList.className = "mine-card-list";

      for (const mine of data.mines) {
        const sev = mine.severity === "high" ? "high" : "medium";
        const card = document.createElement("div");
        card.className = `mine-card ${sev}`;
        card.dataset.mineId = mine.id;
        card.addEventListener("click", () => focusMine(mine.id));

        const top = document.createElement("div");
        top.className = "mine-card-top";
        const sevPill = document.createElement("span");
        sevPill.className = `sev-pill ${sev}`;
        sevPill.textContent = sev === "high" ? "치명 지뢰" : "주의 표현";
        const cat = document.createElement("span");
        cat.className = "mine-cat";
        cat.textContent = mine.category;
        const phraseTag = document.createElement("span");
        phraseTag.className = "mine-phrase-tag";
        phraseTag.textContent = `"${mine.phrase}"`;
        top.append(sevPill, cat, phraseTag);

        const reason = document.createElement("p");
        reason.className = "mine-reason";
        reason.textContent = mine.reason;

        const fix = document.createElement("div");
        fix.className = "mine-fix";
        fix.textContent = `추천 표현: ${mine.suggestion}`;

        card.append(top, reason, fix);
        cardList.appendChild(card);
      }
      listBlock.append(listHead, cardList);
    }
    root.appendChild(listBlock);

    // 교정 완성본 & Diff 카드
    const impCard = document.createElement("div");
    impCard.className = "improved-card";

    const impHead = document.createElement("div");
    impHead.className = "improved-head";
    const impTitle = document.createElement("span");
    impTitle.className = "improved-title";
    impTitle.textContent = "프로 직장인 자동 교정본";

    const viewSwitch = document.createElement("div");
    viewSwitch.className = "view-switch";
    const btnDiff = document.createElement("button");
    btnDiff.type = "button";
    btnDiff.textContent = "Diff 비교";
    btnDiff.classList.toggle("active", state.diffView === "diff");
    const btnClean = document.createElement("button");
    btnClean.type = "button";
    btnClean.textContent = "완성본만";
    btnClean.classList.toggle("active", state.diffView === "clean");
    viewSwitch.append(btnDiff, btnClean);
    impHead.append(impTitle, viewSwitch);

    const impBox = document.createElement("div");
    impBox.className = "improved-text-box";

    function renderImprovedBody() {
      btnDiff.classList.toggle("active", state.diffView === "diff");
      btnClean.classList.toggle("active", state.diffView === "clean");
      const activeText = state.convertedText || data.improvedText;
      if (state.diffView === "diff" && !state.convertedText) {
        OfficeHighlight.renderDiff(impBox, data.diffSegments);
      } else {
        impBox.textContent = activeText;
      }
    }

    btnDiff.addEventListener("click", () => {
      state.diffView = "diff";
      state.convertedText = null;
      state.convertedChannel = null;
      renderImprovedBody();
    });
    btnClean.addEventListener("click", () => {
      state.diffView = "clean";
      renderImprovedBody();
    });
    renderImprovedBody();

    const coachP = document.createElement("p");
    coachP.className = "coach-comment";
    coachP.textContent = `코치 요약: ${data.coachComment}`;

    const actionRow = document.createElement("div");
    actionRow.className = "reply-actions";

    const copyImpBtn = document.createElement("button");
    copyImpBtn.type = "button";
    copyImpBtn.className = "mini-btn safe-solid";
    copyImpBtn.textContent = "프로 답장 복사하기";
    copyImpBtn.addEventListener("click", () => {
      copyText(state.convertedText || data.improvedText, "프로 직장인 답장을 복사했습니다!");
    });

    const otherChannel = state.channel === "email" ? "slack" : "email";
    const convertBtn = document.createElement("button");
    convertBtn.type = "button";
    convertBtn.className = "mini-btn";
    convertBtn.textContent =
      otherChannel === "email" ? "이메일 형식으로 변환" : "슬랙 형식으로 변환";
    convertBtn.addEventListener("click", async () => {
      try {
        const target = state.convertedChannel === otherChannel ? state.channel : otherChannel;
        const conv = await OfficeAPI.convertChannel({
          text: data.improvedText,
          sender: state.sender,
          targetChannel: target,
        });
        state.convertedText = conv.convertedText;
        state.convertedChannel = target;
        state.diffView = "clean";
        renderImprovedBody();
        convertBtn.textContent =
          target === "email" ? "슬랙 형식으로 되돌리기" : "이메일 형식으로 변환";
        showToast(target === "email" ? "이메일 형식으로 변환했습니다." : "슬랙 형식으로 변환했습니다.");
      } catch (err) {
        showToast(err.message);
      }
    });

    const sendSlackImpBtn = document.createElement("button");
    sendSlackImpBtn.type = "button";
    sendSlackImpBtn.className = "mini-btn";
    sendSlackImpBtn.textContent = "슬랙 보내기";
    sendSlackImpBtn.addEventListener("click", () => {
      window.OfficeHubBridge?.sendTextToSlack(state.convertedText || data.improvedText);
    });

    const sendMailImpBtn = document.createElement("button");
    sendMailImpBtn.type = "button";
    sendMailImpBtn.className = "mini-btn";
    sendMailImpBtn.textContent = "메일 답장에 넣기";
    sendMailImpBtn.addEventListener("click", () => {
      window.OfficeHubBridge?.openMailWithDraft(state.convertedText || data.improvedText);
    });

    actionRow.append(copyImpBtn, convertBtn, sendSlackImpBtn, sendMailImpBtn);
    impCard.append(impHead, impBox, coachP, actionRow);
    root.appendChild(impCard);
  }

  /* 이벤트 바인딩 */
  function bindEvents() {
    els.tabDecode.addEventListener("click", () => setMode("decode"));
    els.tabCheck.addEventListener("click", () => setMode("check_draft"));

    els.senderChips.addEventListener("click", (e) => {
      const btn = e.target.closest(".chip");
      if (!btn) return;
      state.sender = btn.dataset.value;
      setActiveChip(els.senderChips, state.sender);
      scheduleLiveScan();
    });

    els.channelChips.addEventListener("click", (e) => {
      const btn = e.target.closest(".chip");
      if (!btn) return;
      state.channel = btn.dataset.value;
      setActiveChip(els.channelChips, state.channel);
      scheduleLiveScan();
    });

    els.toneChips.addEventListener("click", (e) => {
      const btn = e.target.closest(".chip");
      if (!btn) return;
      state.targetTone = btn.dataset.value;
      setActiveChip(els.toneChips, state.targetTone);
    });

    els.mainTextarea.addEventListener("input", () => {
      updateCharCount();
      if (state.activePresetId) {
        state.activePresetId = null;
        renderPresets();
      }
    });

    els.mainTextarea.addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
        e.preventDefault();
        runAnalyze();
      }
    });

    els.clearInputBtn.addEventListener("click", () => {
      els.mainTextarea.value = "";
      els.receivedContextInput.value = "";
      state.activePresetId = null;
      updateCharCount();
      renderPresets();
      els.mainTextarea.focus();
    });

    els.analyzeBtn.addEventListener("click", runAnalyze);

    els.themeToggleBtn.addEventListener("click", () => {
      const cur = document.documentElement.getAttribute("data-theme") || "light";
      applyTheme(cur === "dark" ? "light" : "dark");
    });

    els.openMistakeNoteBtn.addEventListener("click", () => setDrawerOpen(true));
    els.closeDrawerBtn.addEventListener("click", () => setDrawerOpen(false));
    els.drawerBackdrop.addEventListener("click", () => setDrawerOpen(false));
    els.clearHistoryBtn.addEventListener("click", () => {
      localStorage.removeItem(HISTORY_KEY);
      updateHistoryBadge();
      renderDrawer();
      showToast("실수 노트 기록을 비웠습니다.");
    });

    // Electron 데스크톱 앱 전용 기능 (macOS 타이틀바, 항상 위 고정, 클립보드 빠른 실행)
    const desktop = window.officeDesktop;
    if (desktop && desktop.isElectron) {
      if (desktop.isMac) {
        document.documentElement.classList.add("desktop-mac");
      }
      if (els.pinWindowBtn) {
        els.pinWindowBtn.classList.remove("hidden");
        const syncPinUI = (pinned) => {
          els.pinWindowBtn.classList.toggle("pinned", Boolean(pinned));
          els.pinWindowBtn.setAttribute("aria-pressed", String(pinned));
        };
        desktop.getAlwaysOnTop().then(syncPinUI).catch(() => {});
        desktop.onPinChanged(syncPinUI);
        els.pinWindowBtn.addEventListener("click", async () => {
          const pinned = await desktop.toggleAlwaysOnTop();
          syncPinUI(pinned);
          showToast(pinned ? "창을 항상 위에 고정했습니다." : "항상 위 고정을 해제했습니다.");
        });
      }
      desktop.onQuickAction(async (payload) => {
        if (!payload) return;
        document.querySelector('.nav-pill[data-view="coach"]')?.click();
        if (payload.mode === "decode" || payload.mode === "check_draft") {
          setMode(payload.mode);
        }
        if (typeof payload.text === "string" && payload.text.trim()) {
          state.activePresetId = null;
          renderPresets();
          els.mainTextarea.value = payload.text.trim();
          updateCharCount();
          if (payload.autoRun) {
            showToast(
              payload.fromClipboard
                ? "클립보드 내용을 불러와 바로 분석합니다."
                : "바로 분석을 시작합니다."
            );
            await runAnalyze();
          }
        } else if (payload.fromClipboard) {
          showToast("클립보드에 복사된 텍스트가 비어 있습니다.");
          els.mainTextarea.focus();
        } else if (payload.focus) {
          els.mainTextarea.focus();
        }
      });
    }
  }

  let healthTimer;
  function applyHealthStatus(health) {
    if (!health) return;
    clearTimeout(healthTimer);
    // The desktop server restores the saved engine asynchronously on startup.
    if (health.acp?.state === "starting") {
      els.statusDot.className = "status-dot fallback";
      els.statusText.textContent = "AI 연결 중…";
      healthTimer = setTimeout(checkHealth, 1500);
    } else if (health.subscriptionEngine) {
      els.statusDot.className = "status-dot";
      els.statusText.textContent = `AI 연결됨 · ${String(health.subscriptionEngine).toUpperCase()}`;
    } else if (health.aiConnected) {
      els.statusDot.className = "status-dot";
      els.statusText.textContent = `AI 연결됨 · ${String(health.provider).toUpperCase()}`;
    } else {
      els.statusDot.className = "status-dot fallback";
      els.statusText.textContent = "AI 연결하기";
    }
  }

  window.OfficeCoachBridge = {
    showToast,
    refreshHealth: applyHealthStatus,
    setReferenceDoc: (docText) => {
      state.referenceDoc = docText || "";
    },
    openInCoach: async (opts) => {
      if (!opts) return;
      state.activePresetId = null;
      if (opts.sender) {
        state.sender = opts.sender;
        setActiveChip(els.senderChips, state.sender);
      }
      if (opts.channel) {
        state.channel = opts.channel;
        setActiveChip(els.channelChips, state.channel);
      }
      setMode(opts.mode === "check_draft" ? "check_draft" : "decode");
      els.mainTextarea.value = opts.text || "";
      els.receivedContextInput.value = opts.receivedMessage || "";
      updateCharCount();
      renderPresets();
      if (opts.autoRun && (opts.text || "").trim()) {
        await runAnalyze();
      }
    },
  };

  async function checkHealth() {
    try {
      applyHealthStatus(await OfficeAPI.health());
    } catch {
      els.statusDot.className = "status-dot fallback";
      els.statusText.textContent = "오프라인 확인 필요";
    }
  }

  /* 초기화 */
  async function init() {
    initTheme();
    bindEvents();
    updateHistoryBadge();
    setMode("decode");

    await checkHealth();

    try {
      const res = await OfficeAPI.presets();
      state.presets = res.presets || [];
      renderPresets();

      // URL 파라미터(?demo=minefield 등)가 있으면 바로 실행
      const params = new URLSearchParams(window.location.search);
      const demoId = params.get("demo");
      if (demoId) {
        const match = state.presets.find((p) => p.id === demoId);
        if (match) {
          document.querySelector('.nav-pill[data-view="coach"]')?.click();
          runPreset(match);
        }
      }
    } catch {
      showToast("프리셋을 불러오지 못했습니다.");
    }
  }

  bindGlossary();
  window.OfficeCoachBridge.loadGlossary = () => (glossaryLoaded ? null : loadGlossary());
  init();
})();
