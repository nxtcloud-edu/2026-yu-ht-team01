/* 카에루 — 구독 엔진, 슬랙, Gmail, Google 드라이브 통합 UI 컨트롤러 */

(() => {
  const hubState = {
    activeView: "assistant",
    slackChannels: [],
    activeSlackChannelId: "",
    slackMessages: [],
    mails: [],
    activeMailId: "",
    driveFiles: [],
    activeDriveDoc: null,
    attachedDoc: null, // { id, name, text }
    enginePollTimer: null,
    googlePollTimer: null,
    slackPollTimer: null,
    draftCache: {},
    showHiddenMails: false,
  };

  const els = {
    navPills: document.querySelectorAll(".nav-pill"),
    views: {
      assistant: document.getElementById("viewAssistant"),
      today: document.getElementById("viewToday"),
      meeting: document.getElementById("viewMeeting"),
      calendar: document.getElementById("viewCalendar"),
      compose: document.getElementById("viewCompose"),
      coach: document.getElementById("viewCoach"),
      glossary: document.getElementById("viewGlossary"),
      slack: document.getElementById("viewSlack"),
      mail: document.getElementById("viewMail"),
      drive: document.getElementById("viewDrive"),
      links: document.getElementById("viewLinks"),
    },
    slackNavDot: document.getElementById("slackNavDot"),
    mailNavDot: document.getElementById("mailNavDot"),
    driveNavDot: document.getElementById("driveNavDot"),

    attachedDocBar: document.getElementById("attachedDocBar"),
    attachedDocName: document.getElementById("attachedDocName"),
    clearAttachedDocBtn: document.getElementById("clearAttachedDocBtn"),

    // 엔진 모달
    openEngineModalBtn: document.getElementById("openEngineModalBtn"),
    engineModalBackdrop: document.getElementById("engineModalBackdrop"),
    closeEngineModalBtn: document.getElementById("closeEngineModalBtn"),
    refreshEnginesBtn: document.getElementById("refreshEnginesBtn"),
    engineCardList: document.getElementById("engineCardList"),

    // 연동 모달
    openIntegrationsModalBtn: document.getElementById("openIntegrationsModalBtn"),
    integrationsModalBackdrop: document.getElementById("integrationsModalBackdrop"),
    closeIntegrationsModalBtn: document.getElementById("closeIntegrationsModalBtn"),
    intTabSlack: document.getElementById("intTabSlack"),
    intTabGoogle: document.getElementById("intTabGoogle"),
    intPanelSlack: document.getElementById("intPanelSlack"),
    intPanelGoogle: document.getElementById("intPanelGoogle"),
    slackConnSummary: document.getElementById("slackConnSummary"),
    slackBotTokenInput: document.getElementById("slackBotTokenInput"),
    slackWebhookInput: document.getElementById("slackWebhookInput"),
    discordWebhookInput: document.getElementById("discordWebhookInput"),
    startSlackLoginBtn: document.getElementById("startSlackLoginBtn"),
    slackAuthFlowArea: document.getElementById("slackAuthFlowArea"),
    saveSlackConfigBtn: document.getElementById("saveSlackConfigBtn"),
    disconnectSlackBtn: document.getElementById("disconnectSlackBtn"),
    googleConnSummary: document.getElementById("googleConnSummary"),
    googleAccountsArea: document.getElementById("googleAccountsArea"),
    googleAuthFlowArea: document.getElementById("googleAuthFlowArea"),
    googleClientJsonInput: document.getElementById("googleClientJsonInput"),
    saveGoogleClientBtn: document.getElementById("saveGoogleClientBtn"),
    startGoogleLoginBtn: document.getElementById("startGoogleLoginBtn"),

    // 슬랙 뷰
    slackSourceBadge: document.getElementById("slackSourceBadge"),
    refreshSlackBtn: document.getElementById("refreshSlackBtn"),
    openSlackSetupBtn: document.getElementById("openSlackSetupBtn"),
    slackChannelList: document.getElementById("slackChannelList"),
    slackChannelTitle: document.getElementById("slackChannelTitle"),
    slackChannelTopic: document.getElementById("slackChannelTopic"),
    reloadSlackMsgsBtn: document.getElementById("reloadSlackMsgsBtn"),
    slackMessageFeed: document.getElementById("slackMessageFeed"),
    slackComposerInput: document.getElementById("slackComposerInput"),
    slackCheckBeforeSendBtn: document.getElementById("slackCheckBeforeSendBtn"),
    slackSendDirectBtn: document.getElementById("slackSendDirectBtn"),
    discordSendDirectBtn: document.getElementById("discordSendDirectBtn"),

    // 메일 뷰
    mailSourceBadge: document.getElementById("mailSourceBadge"),
    refreshMailBtn: document.getElementById("refreshMailBtn"),
    openGoogleSetupBtn: document.getElementById("openGoogleSetupBtn"),
    mailList: document.getElementById("mailList"),
    mailDetailArea: document.getElementById("mailDetailArea"),

    // 드라이브 뷰
    driveSourceBadge: document.getElementById("driveSourceBadge"),
    driveSearchInput: document.getElementById("driveSearchInput"),
    driveKindSelect: document.getElementById("driveKindSelect"),
    driveSearchBtn: document.getElementById("driveSearchBtn"),
    driveFileList: document.getElementById("driveFileList"),
    drivePreviewArea: document.getElementById("drivePreviewArea"),
  };

  function bridge() {
    return window.OfficeCoachBridge || {};
  }

  function toast(msg) {
    if (bridge().showToast) bridge().showToast(msg);
  }

  function openExternalUrl(url) {
    if (!url) return;
    if (window.officeDesktop && window.officeDesktop.openExternal) {
      window.officeDesktop.openExternal(url);
    } else {
      window.open(url, "_blank", "noopener");
    }
  }

  /* ---- 뷰 전환 ---- */
  function switchView(view) {
    hubState.activeView = view;
    if (view === "assistant") els.views.assistant.classList.remove("chatting");
    els.navPills.forEach((p) => p.classList.toggle("active", p.dataset.view === view));
    Object.entries(els.views).forEach(([key, el]) => {
      if (el) el.classList.toggle("hidden", key !== view);
    });
    document.dispatchEvent(new CustomEvent("officelang:viewchange", { detail: view }));
    if (view === "glossary" && bridge().loadGlossary) return bridge().loadGlossary();
    if (view === "slack") return loadSlackChannels();
    if (view === "mail") return loadMails();
    if (view === "drive") return loadDriveFiles();
  }

  /* ---- 첨부 참고 문서 ---- */
  function setAttachedDoc(doc) {
    hubState.attachedDoc = doc;
    if (bridge().setReferenceDoc) {
      bridge().setReferenceDoc(doc ? `[${doc.name}]\n${doc.text}` : "");
    }
    if (doc) {
      els.attachedDocBar.classList.remove("hidden");
      els.attachedDocName.textContent = `드라이브 참고 문서: ${doc.name}`;
    } else {
      els.attachedDocBar.classList.add("hidden");
    }
  }

  /* ---- 상단 상태 점 갱신 ---- */
  async function syncIntegrationBadges() {
    try {
      const h = await OfficeAPI.health();
      if (bridge().refreshHealth) bridge().refreshHealth(h);
      els.slackNavDot.className = `pill-dot ${h.slackConnected ? "" : "demo"}`;
      els.mailNavDot.className = `pill-dot ${h.googleConnected ? "" : "demo"}`;
      els.driveNavDot.className = `pill-dot ${h.googleConnected ? "" : "demo"}`;
    } catch (_) {}
  }

  /* ---- 구독제 ACP 엔진 모달 ---- */
  function setEngineModal(open) {
    els.engineModalBackdrop.classList.toggle("open", open);
    clearInterval(hubState.enginePollTimer);
    if (open) {
      loadEngines();
      hubState.enginePollTimer = setInterval(loadEngines, 3000);
    }
  }

  async function loadEngines() {
    try {
      const data = await OfficeAPI.engines();
      renderEngines(data);
    } catch (err) {
      els.engineCardList.textContent = err.message || "엔진 목록을 불러오지 못했습니다.";
    }
  }

  function renderEngines(data) {
    const list = els.engineCardList;
    // 인증 코드를 입력하는 동안에는 3초 주기 새로고침이 입력칸을 지우지 않게 한다.
    const typing = [...list.querySelectorAll("input")].some((i) => i.value || i === document.activeElement);
    if (typing) return;
    list.textContent = "";

    for (const eng of data.engines || []) {
      const card = document.createElement("div");
      card.className = `engine-card ${eng.connected ? "connected" : ""}`;

      const top = document.createElement("div");
      top.className = "engine-card-top";

      const left = document.createElement("div");
      const nameEl = document.createElement("span");
      nameEl.className = "engine-name";
      nameEl.textContent = eng.name;

      const statusSpan = document.createElement("span");
      statusSpan.style.marginLeft = "8px";
      statusSpan.style.fontSize = "12px";
      statusSpan.style.fontWeight = "700";
      if (!eng.installed) {
        statusSpan.style.color = "var(--text-muted)";
        statusSpan.textContent = "미설치";
      } else if (eng.connected) {
        statusSpan.style.color = "var(--safe)";
        statusSpan.textContent = "연결됨 (실시간 AI 사용 중)";
      } else if (eng.loggedIn === true) {
        statusSpan.style.color = "var(--accent)";
        statusSpan.textContent = "로그인됨 · 연결 가능";
      } else if (eng.loggedIn === false) {
        statusSpan.style.color = "var(--warn)";
        statusSpan.textContent = "로그인 필요";
      } else {
        statusSpan.style.color = "var(--text-muted)";
        statusSpan.textContent = "설치됨";
      }
      left.append(nameEl, statusSpan);

      const actions = document.createElement("div");
      actions.className = "reply-actions";

      if (eng.installed) {
        if (eng.connected) {
          const discBtn = document.createElement("button");
          discBtn.type = "button";
          discBtn.className = "mini-btn";
          discBtn.textContent = "연결 끊기";
          discBtn.addEventListener("click", async () => {
            try {
              await OfficeAPI.disconnectEngine();
              toast(`${eng.name} 연결을 해제했습니다.`);
              await loadEngines();
              await syncIntegrationBadges();
            } catch (e) {
              toast(e.message);
            }
          });
          actions.appendChild(discBtn);
        } else {
          const connBtn = document.createElement("button");
          connBtn.type = "button";
          connBtn.className = "mini-btn solid";
          connBtn.textContent = "연결";
          connBtn.addEventListener("click", async () => {
            connBtn.disabled = true;
            connBtn.textContent = "연결 중...";
            try {
              await OfficeAPI.connectEngine(eng.name);
              toast(`${eng.name} 구독 엔진에 연결되었습니다!`);
              await loadEngines();
              await syncIntegrationBadges();
            } catch (e) {
              toast(e.message);
              await loadEngines();
            }
          });
          actions.appendChild(connBtn);
        }

        if (eng.loggedIn !== true) {
          if (eng.loginMode === "terminal") {
            const termBtn = document.createElement("button");
            termBtn.type = "button";
            termBtn.className = "mini-btn";
            termBtn.textContent = "터미널 명령 복사";
            termBtn.addEventListener("click", () => {
              navigator.clipboard?.writeText(eng.loginCommand);
              toast(`터미널에서 실행하세요: ${eng.loginCommand}`);
            });
            actions.appendChild(termBtn);
          } else {
            const loginBtn = document.createElement("button");
            loginBtn.type = "button";
            loginBtn.className = "mini-btn";
            loginBtn.textContent = "로그인";
            loginBtn.addEventListener("click", async () => {
              try {
                await OfficeAPI.startEngineLogin(eng.name);
                toast(`${eng.name} 로그인을 시작했습니다.`);
                await loadEngines();
              } catch (e) {
                toast(e.message);
              }
            });
            actions.appendChild(loginBtn);
          }
        } else if (eng.canLogout) {
          const outBtn = document.createElement("button");
          outBtn.type = "button";
          outBtn.className = "mini-btn";
          outBtn.textContent = "로그아웃";
          outBtn.addEventListener("click", async () => {
            try {
              await OfficeAPI.logoutEngine(eng.name);
              toast(`${eng.name}에서 로그아웃했습니다.`);
              await loadEngines();
              await syncIntegrationBadges();
            } catch (e) {
              toast(e.message);
            }
          });
          actions.appendChild(outBtn);
        }
      }

      top.append(left, actions);
      card.appendChild(top);

      // 로그인 진행 상자 (기기 코드 / 인증 코드 입력)
      const flow = eng.loginFlow;
      if (flow && ["started", "waiting", "checking", "failed"].includes(flow.state)) {
        const box = document.createElement("div");
        box.className = "login-box";

        if (flow.state === "started") {
          box.textContent = "로그인 주소와 코드를 준비하고 있습니다...";
        } else if (flow.state === "checking") {
          box.textContent = "코드를 확인하고 있습니다...";
        } else if (flow.state === "failed") {
          box.style.color = "var(--danger)";
          box.textContent = `로그인 실패: ${flow.message || "다시 시도해 주세요."}`;
        } else if (flow.state === "waiting") {
          const p = document.createElement("div");
          p.textContent =
            flow.mode === "device"
              ? "아래 로그인 페이지를 열고 기기 코드를 입력하세요:"
              : "아래 로그인 페이지에서 받은 인증 코드를 붙여넣으세요:";
          box.appendChild(p);

          if (flow.url) {
            const openBtn = document.createElement("button");
            openBtn.type = "button";
            openBtn.className = "mini-btn solid";
            openBtn.style.marginTop = "8px";
            openBtn.textContent = "브라우저에서 로그인 열기";
            openBtn.addEventListener("click", () => openExternalUrl(flow.url));
            box.appendChild(openBtn);
          }
          if (flow.userCode) {
            const codeEl = document.createElement("div");
            codeEl.className = "code-badge";
            codeEl.textContent = flow.userCode;
            box.appendChild(codeEl);
          }
          if (flow.mode === "code") {
            const row = document.createElement("div");
            row.style.display = "flex";
            row.style.gap = "6px";
            row.style.marginTop = "8px";
            const input = document.createElement("input");
            input.type = "text";
            input.placeholder = "인증 코드 붙여넣기";
            input.style.flex = "1";
            input.style.padding = "7px 10px";
            input.style.borderRadius = "8px";
            input.style.border = "1px solid var(--border)";
            const subBtn = document.createElement("button");
            subBtn.type = "button";
            subBtn.className = "mini-btn solid";
            subBtn.textContent = "코드 제출";
            subBtn.addEventListener("click", async () => {
              try {
                await OfficeAPI.submitEngineCode(eng.name, input.value);
                input.value = "";
                input.blur();
                await loadEngines();
              } catch (e) {
                toast(e.message);
              }
            });
            row.append(input, subBtn);
            box.appendChild(row);
          }
          const cancelBtn = document.createElement("button");
          cancelBtn.type = "button";
          cancelBtn.className = "clear-link";
          cancelBtn.style.marginTop = "6px";
          cancelBtn.textContent = "로그인 취소";
          cancelBtn.addEventListener("click", async () => {
            try {
              await OfficeAPI.cancelEngineLogin(eng.name);
              await loadEngines();
            } catch (e) {
              toast(e.message);
            }
          });
          box.appendChild(cancelBtn);
        }
        card.appendChild(box);
      }

      list.appendChild(card);
    }
  }

  /* ---- 외부 연동 설정 모달 ---- */
  function setIntegrationsModal(open, initialTab = "slack") {
    els.integrationsModalBackdrop.classList.toggle("open", open);
    clearInterval(hubState.googlePollTimer);
    clearInterval(hubState.slackPollTimer);
    if (open) {
      setIntTab(initialTab);
      loadSlackStatusIntoModal();
      loadGoogleStatusIntoModal();
    }
  }

  function setIntTab(tab) {
    const isSlack = tab === "slack";
    els.intTabSlack.classList.toggle("active", isSlack);
    els.intTabGoogle.classList.toggle("active", !isSlack);
    els.intPanelSlack.classList.toggle("hidden", !isSlack);
    els.intPanelGoogle.classList.toggle("hidden", isSlack);
  }

  async function loadSlackStatusIntoModal() {
    try {
      const st = await OfficeAPI.slackStatus();
      if (st.botConnected) {
        els.slackConnSummary.textContent = `Slack 워크스페이스 '${st.teamName}'연결됨 (${st.botTokenHint})`;
      } else if (st.slackWebhookConfigured || st.discordWebhookConfigured) {
        els.slackConnSummary.textContent = `웹훅 전송 연결됨 (Slack: ${st.slackWebhookConfigured ? "ON" : "OFF"} · Discord: ${st.discordWebhookConfigured ? "ON" : "OFF"})`;
      } else if (st.oauthConfigured) {
        els.slackConnSummary.textContent = "아래 'Slack으로 로그인'을 누르면 워크스페이스가 연결돼요. (지금은 체험 데이터)";
      } else {
        els.slackConnSummary.textContent =
          "아직 이 앱에 Slack 로그인 설정이 없어요. 배포자가 Slack 앱을 한 번 등록하면 로그인만 하면 됩니다. (지금은 체험 데이터)";
      }
      els.startSlackLoginBtn.disabled = !st.oauthConfigured;
      const adv = document.getElementById("slackAdvanced");
      if (adv && !st.oauthConfigured && !st.botConnected) adv.open = true;

      els.slackAuthFlowArea.textContent = "";
      if (st.auth && st.auth.state === "waiting") {
        const box = document.createElement("div");
        box.className = "meaning-box";
        box.textContent = "브라우저에서 Slack 로그인을 마치면 자동으로 연결돼요...";
        els.slackAuthFlowArea.appendChild(box);
      } else if (st.auth && st.auth.state === "failed") {
        const box = document.createElement("div");
        box.className = "meaning-box";
        box.textContent = `${st.auth.error}`;
        els.slackAuthFlowArea.appendChild(box);
        clearInterval(hubState.slackPollTimer);
      } else if (st.auth && st.auth.state === "done") {
        clearInterval(hubState.slackPollTimer);
        await syncIntegrationBadges();
        if (hubState.activeView === "slack") loadSlackChannels();
      }
    } catch (_) {}
  }

  async function loadGoogleStatusIntoModal() {
    try {
      const st = await OfficeAPI.googleStatus();
      if (st.connected) {
        els.googleConnSummary.textContent = `Google 연결됨: ${st.activeEmail} (Gmail · 드라이브 실시간 동기화)`;
      } else if (st.configured) {
        els.googleConnSummary.textContent = "아래 'Google로 로그인'만 누르면 Gmail과 드라이브가 연결돼요.";
      } else {
        els.googleConnSummary.textContent =
          "아직 이 앱에 Google 로그인 설정이 없어요. 개발자 설정에서 OAuth 클라이언트를 한 번만 등록하면 이후부터는 로그인만 하면 됩니다. (지금은 체험 데이터로 동작)";
      }
      const adv = document.getElementById("googleAdvanced");
      if (adv && !st.configured) adv.open = true;
      els.startGoogleLoginBtn.disabled = !st.configured;

      // 연결된 계정 목록
      els.googleAccountsArea.textContent = "";
      if (st.accounts && st.accounts.length > 0) {
        for (const acc of st.accounts) {
          const row = document.createElement("div");
          row.className = "action-item";
          row.style.marginBottom = "6px";
          const label = document.createElement("span");
          label.style.fontSize = "13px";
          label.style.fontWeight = "700";
          label.textContent = `${acc.active ? " " : ""}${acc.email}`;
          const btns = document.createElement("div");
          btns.className = "reply-actions";
          if (!acc.active) {
            const sel = document.createElement("button");
            sel.type = "button";
            sel.className = "mini-btn solid";
            sel.textContent = "선택";
            sel.addEventListener("click", async () => {
              await OfficeAPI.googleSelectAccount(acc.email);
              await loadGoogleStatusIntoModal();
              await syncIntegrationBadges();
              toast(`${acc.email} 계정으로 전환했습니다.`);
            });
            btns.appendChild(sel);
          }
          const disc = document.createElement("button");
          disc.type = "button";
          disc.className = "mini-btn";
          disc.textContent = "해제";
          disc.addEventListener("click", async () => {
            await OfficeAPI.googleDisconnect(acc.email);
            await loadGoogleStatusIntoModal();
            await syncIntegrationBadges();
            toast("Google 계정 연결을 해제했습니다.");
          });
          btns.appendChild(disc);
          row.append(label, btns);
          els.googleAccountsArea.appendChild(row);
        }
      }

      // 진행 중인 OAuth 상태
      els.googleAuthFlowArea.textContent = "";
      if (st.auth && st.auth.state === "waiting") {
        const box = document.createElement("div");
        box.className = "login-box";
        box.textContent = "브라우저에서 Google 로그인을 완료해 주세요...";
        const openBtn = document.createElement("button");
        openBtn.type = "button";
        openBtn.className = "mini-btn solid";
        openBtn.style.marginLeft = "8px";
        openBtn.textContent = "로그인 페이지 다시 열기";
        openBtn.addEventListener("click", () => openExternalUrl(st.auth.url));
        box.appendChild(openBtn);
        els.googleAuthFlowArea.appendChild(box);
      } else if (st.auth && st.auth.state === "done") {
        clearInterval(hubState.googlePollTimer);
        await syncIntegrationBadges();
      }
    } catch (_) {}
  }

  /* ---- VIEW 2: 슬랙 워크스페이스 ---- */
  async function loadSlackChannels() {
    try {
      const data = await OfficeAPI.slackChannels();
      hubState.slackChannels = data.channels || [];
      const isLive = data.source === "live";
      els.slackSourceBadge.textContent = isLive ? "실시간 Slack" : "체험 데이터";
      els.slackSourceBadge.className = `source-badge ${isLive ? "" : "demo"}`;

      const stillThere = hubState.slackChannels.some((c) => c.id === hubState.activeSlackChannelId);
      if (!stillThere && hubState.slackChannels.length > 0) {
        hubState.activeSlackChannelId = hubState.slackChannels[0].id;
      }
      renderSlackChannels();
      if (hubState.activeSlackChannelId) {
        await loadSlackMessages(hubState.activeSlackChannelId);
      }
    } catch (err) {
      toast(err.message);
    }
  }

  function renderSlackChannels() {
    els.slackChannelList.textContent = "";
    for (const ch of hubState.slackChannels) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `list-row ${ch.id === hubState.activeSlackChannelId ? "active" : ""}`;
      const top = document.createElement("div");
      top.className = "list-row-top";
      top.textContent = `${ch.kind === "dm" ? " " : "# "}${ch.name}`;
      const sub = document.createElement("div");
      sub.className = "list-row-sub";
      sub.textContent = ch.topic || "채널 메시지 보기";
      btn.append(top, sub);
      btn.addEventListener("click", () => {
        hubState.activeSlackChannelId = ch.id;
        renderSlackChannels();
        loadSlackMessages(ch.id);
      });
      els.slackChannelList.appendChild(btn);
    }
  }

  async function loadSlackMessages(channelId) {
    const ch = hubState.slackChannels.find((c) => c.id === channelId);
    els.slackChannelTitle.textContent = ch ? `${ch.kind === "dm" ? " " : "# "}${ch.name}` : channelId;
    els.slackChannelTopic.textContent = ch?.topic || "";

    try {
      const data = await OfficeAPI.slackMessages(channelId);
      hubState.slackMessages = data.messages || [];
      renderSlackMessages(ch);
    } catch (err) {
      toast(err.message);
    }
  }

  function renderSlackMessages(ch) {
    els.slackMessageFeed.textContent = "";
    if (hubState.slackMessages.length === 0) {
      els.slackMessageFeed.textContent = "최근 메시지가 없습니다.";
      return;
    }
    for (const msg of hubState.slackMessages) {
      const card = document.createElement("div");
      card.className = `slack-msg ${msg.senderRole === "self" ? "self" : ""}`;

      const head = document.createElement("div");
      head.className = "slack-msg-head";
      const who = document.createElement("strong");
      who.textContent = msg.user;
      const time = document.createElement("span");
      time.style.color = "var(--text-muted)";
      time.textContent = msg.time;
      head.append(who, time);

      const body = document.createElement("div");
      body.className = "slack-msg-body";
      body.textContent = msg.text;

      card.append(head, body);

      if (msg.senderRole !== "self") {
        const actions = document.createElement("div");
        actions.className = "reply-actions";
        const decodeBtn = document.createElement("button");
        decodeBtn.type = "button";
        decodeBtn.className = "mini-btn solid";
        decodeBtn.textContent = "이 메시지 속뜻 해독하기";
        decodeBtn.addEventListener("click", () => {
          switchView("coach");
          bridge().openInCoach?.({
            mode: "decode",
            text: msg.text,
            sender: msg.senderRole || ch?.senderRole || "senior",
            channel: "slack",
            autoRun: true,
          });
        });
        actions.appendChild(decodeBtn);
        card.appendChild(actions);
      }
      els.slackMessageFeed.appendChild(card);
    }
    els.slackMessageFeed.scrollTop = els.slackMessageFeed.scrollHeight;
  }

  /* ---- VIEW 3: Gmail 메일 관리 ---- */
  /* 체험 데이터일 때: 진짜 계정 연결을 안내하는 배너 */
  function setConnectBanner(listEl, live, what) {
    const host = listEl.parentElement;
    let banner = host.querySelector(".connect-banner");
    if (live) {
      if (banner) banner.remove();
      return;
    }
    if (!banner) {
      banner = document.createElement("div");
      banner.className = "connect-banner";
      const text = document.createElement("p");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "mini-btn solid";
      btn.textContent = "Google로 로그인";
      btn.addEventListener("click", () => els.openGoogleSetupBtn.click());
      banner.append(text, btn);
      host.insertBefore(banner, listEl);
    }
    banner.querySelector("p").textContent = `지금은 체험용 ${what}이에요. Google로 로그인하면 내 진짜 ${what}이 보여요.`;
  }

  async function loadMails(refresh = false) {
    try {
      const data = await OfficeAPI.mailList(refresh === true);
      hubState.mails = data.mails || [];
      const isLive = data.source === "gmail";
      els.mailSourceBadge.textContent = isLive ? data.account : "체험 데이터";
      els.mailSourceBadge.className = `source-badge ${isLive ? "" : "demo"}`;
      setConnectBanner(els.mailList, isLive, "메일함");

      if (!hubState.activeMailId && hubState.mails.length > 0) {
        const firstNormal = hubState.mails.find((m) => !m.kind || m.kind === "normal");
        hubState.activeMailId = (firstNormal || hubState.mails[0]).id;
      }
      renderMailList();
      renderMailDetail();
    } catch (err) {
      toast(err.message);
    }
  }

  function renderMailList() {
    els.mailList.textContent = "";
    const hidden = hubState.mails.filter((m) => m.kind && m.kind !== "normal");
    const visible = hubState.showHiddenMails ? hubState.mails : hubState.mails.filter((m) => !m.kind || m.kind === "normal");
    if (hidden.length) {
      const bar = document.createElement("button");
      bar.type = "button";
      bar.className = "hidden-mails-bar";
      bar.textContent = hubState.showHiddenMails
        ? `광고·자동 메일 ${hidden.length}개 숨기기`
        : `광고·자동 메일 ${hidden.length}개를 숨겼어요. 보기`;
      bar.addEventListener("click", () => { hubState.showHiddenMails = !hubState.showHiddenMails; renderMailList(); });
      els.mailList.appendChild(bar);
    }
    for (const m of visible) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `list-row ${m.id === hubState.activeMailId ? "active" : ""}${m.kind && m.kind !== "normal" ? " muted-mail" : ""}`;

      const top = document.createElement("div");
      top.className = "list-row-top";
      const left = document.createElement("span");
      if (!m.read) {
        const dot = document.createElement("span");
        dot.className = "unread-dot";
        left.appendChild(dot);
      }
      left.appendChild(document.createTextNode(m.sender.split("<")[0].trim()));
      const time = document.createElement("span");
      time.style.fontSize = "11px";
      time.style.color = "var(--text-muted)";
      time.textContent = m.receivedAt;
      top.append(left, time);

      const subj = document.createElement("div");
      subj.className = "list-row-sub";
      subj.style.color = "var(--text)";
      subj.style.fontWeight = m.read ? "500" : "700";
      subj.textContent = m.subject;

      const sum = document.createElement("div");
      sum.className = "list-row-sub";
      sum.textContent = m.summary;

      btn.append(top, subj, sum);
      btn.addEventListener("click", async () => {
        hubState.activeMailId = m.id;
        if (!m.read) {
          m.read = true;
          OfficeAPI.mailMarkRead(m.threadId).catch(() => {});
        }
        renderMailList();
        renderMailDetail();
      });
      els.mailList.appendChild(btn);
    }
  }

  function renderMailDetail() {
    const area = els.mailDetailArea;
    area.textContent = "";
    const mail = hubState.mails.find((m) => m.id === hubState.activeMailId);
    if (!mail) return;

    const meta = document.createElement("div");
    meta.className = "mail-meta-box";
    const h2 = document.createElement("h2");
    h2.className = "mail-subject";
    h2.textContent = mail.subject;
    const from = document.createElement("div");
    from.style.fontSize = "12.5px";
    from.style.color = "var(--text-secondary)";
    from.textContent = `보낸 사람: ${mail.sender} · ${mail.receivedAt}`;
    const tags = document.createElement("div");
    tags.className = "tag-row";
    for (const t of mail.tags || []) {
      const sp = document.createElement("span");
      sp.className = "small-tag";
      sp.textContent = t;
      tags.appendChild(sp);
    }
    if (mail.relation) {
      const rel = document.createElement("span");
      rel.className = `small-tag relation-tag ${mail.relation.from === "주소록" ? "known" : ""}`;
      rel.textContent = mail.relation.from === "주소록"
        ? `주소록: ${mail.relation.name ? mail.relation.name + " · " : ""}${mail.relation.label}`
        : `관계 추정: ${mail.relation.label}`;
      rel.title = "답장 말투를 이 관계에 맞춰요. 메일 작성 화면의 '자주 보내는 사람'에서 바꿀 수 있어요.";
      tags.prepend(rel);
    }
    meta.append(h2, from, tags);

    const bodyBox = document.createElement("div");
    bodyBox.className = "mail-body-box";
    bodyBox.textContent = mail.body;

    const kindBar = document.createElement("div");
    kindBar.className = "mail-kind-bar";
    const ruleBtn = (label, action) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "mini-btn";
      b.textContent = label;
      b.addEventListener("click", async () => {
        try {
          await OfficeAPI.mailRule(mail.replyTo || mail.sender, action);
          delete hubState.draftCache[mail.id];
          toast(action === "block" ? "이 보낸 사람의 메일을 앞으로 숨길게요." : "이 보낸 사람의 메일은 숨기지 않을게요.");
          await loadMails();
        } catch (err) { toast(err.message); }
      });
      return b;
    };
    if (mail.kind && mail.kind !== "normal") {
      const note = document.createElement("span");
      note.textContent = `${mail.kind === "ad" ? "광고로 분류" : "자동 발송으로 분류"}: ${mail.kindReason}`;
      kindBar.append(note, ruleBtn("광고 아님 (허용)", "allow"));
    } else {
      kindBar.append(ruleBtn("이 보낸 사람 차단", "block"));
    }

    const topActions = document.createElement("div");
    topActions.className = "reply-actions";
    topActions.style.marginBottom = "14px";

    const decodeMailBtn = document.createElement("button");
    decodeMailBtn.type = "button";
    decodeMailBtn.className = "mini-btn solid";
    decodeMailBtn.textContent = "이 메일 속뜻 해독 & 3종 답장 추천";
    decodeMailBtn.addEventListener("click", () => {
      switchView("coach");
      bridge().openInCoach?.({
        mode: "decode",
        text: mail.body,
        sender: mail.senderRole || "boss",
        channel: "email",
        autoRun: true,
      });
    });
    topActions.appendChild(decodeMailBtn);

    // 답장 작성기
    const composer = document.createElement("div");
    composer.className = "composer-box";
    const label = document.createElement("div");
    label.style.fontSize = "13px";
    label.style.fontWeight = "800";
    label.textContent = `답장 작성 (받는 사람: ${mail.replyTo})`;

    const textarea = document.createElement("textarea");
    textarea.placeholder = "답장 초안을 쓰고 먼저 '지뢰 검수'를 돌려 본 뒤 발송하세요.";

    const sendRow = document.createElement("div");
    sendRow.className = "reply-actions";

    const checkBtn = document.createElement("button");
    checkBtn.type = "button";
    checkBtn.className = "mini-btn";
    checkBtn.textContent = "답장 지뢰 검수하기";
    checkBtn.addEventListener("click", () => {
      const draft = textarea.value.trim();
      if (!draft) {
        toast("검수할 답장 초안을 입력해 주세요.");
        return;
      }
      switchView("coach");
      bridge().openInCoach?.({
        mode: "check_draft",
        text: draft,
        receivedMessage: mail.body.slice(0, 260),
        sender: mail.senderRole || "boss",
        channel: "email",
        autoRun: true,
      });
    });

    const sendBtn = document.createElement("button");
    sendBtn.type = "button";
    sendBtn.className = "mini-btn safe-solid";
    sendBtn.textContent = "확인 후 Gmail 발송";
    sendBtn.addEventListener("click", async () => {
      const body = textarea.value.trim();
      if (!body) {
        toast("발송할 답장 내용을 입력해 주세요.");
        return;
      }
      const subject = mail.subject.toLowerCase().startsWith("re:") ? mail.subject : `Re: ${mail.subject}`;
      if (!(await confirmSend(body, "email", `받는 사람: ${mail.replyTo}\n제목: ${subject}\n\n이 내용으로 메일을 발송할까요?`))) {
        return;
      }
      try {
        const res = await OfficeAPI.mailSend({
          to: mail.replyTo,
          subject,
          body,
          threadId: mail.threadId,
        });
        toast(res.message);
        textarea.value = "";
        await loadMails();
      } catch (err) {
        toast(err.message);
      }
    });

    sendRow.append(checkBtn, sendBtn);

    // AI 답장 초안: 메일을 열면 3가지 톤의 초안을 만들어 답장 칸에 미리 채워 준다
    const draftBar = document.createElement("div");
    draftBar.className = "draft-bar";
    const draftNote = document.createElement("span");
    draftNote.className = "draft-note";
    draftNote.textContent = "AI가 초안을 쓰는 중이에요...";
    const draftTones = document.createElement("div");
    draftTones.className = "draft-tones";
    draftBar.append(draftNote, draftTones);

    const refBox = document.createElement("div");
    refBox.className = "draft-refs hidden";
    const SRC = { drive: "드라이브", mail: "이전 메일", calendar: "캘린더" };

    function showRefs(res) {
      refBox.textContent = "";
      const sources = res.sources || [];
      if (!sources.length) { refBox.classList.add("hidden"); return; }
      refBox.classList.remove("hidden");
      const head = document.createElement("strong");
      head.textContent = "초안을 쓰며 참고한 자료";
      refBox.appendChild(head);
      sources.forEach((src) => {
        const row = document.createElement("div");
        row.className = `draft-ref ${src.type}`;
        const tag = document.createElement("span");
        tag.className = "draft-ref-tag";
        tag.textContent = SRC[src.type] || "자료";
        const text = document.createElement("span");
        text.textContent = src.snippet ? `${src.title}: ${src.snippet}` : src.title;
        row.append(tag, text);
        refBox.appendChild(row);
      });
    }

    function showDrafts(res) {
      const replies = res.replies || [];
      draftTones.textContent = "";
      draftNote.textContent = (res.conflicts && res.conflicts.length)
        ? "일정이 겹쳐요. '일정 조율형' 초안을 확인해 보세요."
        : "AI가 메일을 읽고 쓴 초안이에요. 확인하고 필요한 부분만 고쳐서 보내세요.";
      replies.forEach((r, idx) => {
        const b = document.createElement("button");
        b.type = "button";
        const conflictFirst = res.conflicts && res.conflicts.length && r.tone === "negotiate";
        b.className = "chip" + ((conflictFirst || (!(res.conflicts && res.conflicts.length) && idx === 0)) ? " active" : "");
        b.textContent = r.label;
        b.addEventListener("click", () => {
          textarea.value = r.text;
          draftTones.querySelectorAll(".chip").forEach((c) => c.classList.toggle("active", c === b));
        });
        draftTones.appendChild(b);
      });
      if (!textarea.value.trim() && replies.length) {
        const pick = (res.conflicts && res.conflicts.length && replies.find((r) => r.tone === "negotiate")) || replies[0];
        textarea.value = pick.text;
      }
      showRefs(res);
    }

    const cached = hubState.draftCache[mail.id];
    if (mail.kind && mail.kind !== "normal") {
      draftNote.textContent = `${mail.kind === "ad" ? "광고성 메일" : "자동 발송 메일"}이라 답장 초안을 만들지 않았어요. (${mail.kindReason})`;
    } else if (cached) {
      showDrafts(cached);
    } else if (!(mail.sentReplies && mail.sentReplies.length)) {
      draftNote.textContent = "메일을 읽고 드라이브·이전 메일·캘린더에서 관련 자료를 찾는 중이에요...";
      // 1) 자료를 먼저 보여 주고  2) 초안은 이어서 채운다 (초안은 AI가 쓰느라 20초 안팎 걸림)
      OfficeAPI.mailResearch(mail.id)
        .then((facts) => {
          if (hubState.activeMailId !== mail.id || hubState.draftCache[mail.id]) return;
          showRefs(facts);
          const n = (facts.sources || []).length;
          draftNote.textContent = `${n ? `관련 자료 ${n}건을 찾았어요. ` : ""}${(facts.conflicts || []).length ? "일정이 겹치는 부분도 있어요. " : ""}이제 답장 초안 3가지를 쓰는 중이에요...`;
        })
        .catch(() => { draftNote.textContent = "답장 초안을 쓰는 중이에요..."; })
        .then(() => OfficeAPI.mailDraft(mail.id)) // 찾은 자료는 서버가 기억해 두었다가 초안에 그대로 쓴다
        .then((res) => {
          hubState.draftCache[mail.id] = res;
          if (hubState.activeMailId === mail.id && !res.skipped && res.replies && res.replies.length) showDrafts(res);
        })
        .catch(() => {
          draftNote.textContent = "초안을 만들지 못했어요. 직접 작성해 주세요.";
        });
    } else {
      draftNote.textContent = "";
    }

    composer.append(label, draftBar, refBox, textarea, sendRow);

    area.append(meta, bodyBox, kindBar, topActions, composer);

    if (mail.sentReplies && mail.sentReplies.length > 0) {
      const hist = document.createElement("div");
      hist.style.marginTop = "12px";
      for (const r of mail.sentReplies) {
        const item = document.createElement("div");
        item.className = "safe-empty-card";
        item.style.marginTop = "6px";
        item.style.fontWeight = "500";
        item.textContent = `[${r.at} 발송 완료] ${r.body}`;
        hist.appendChild(item);
      }
      area.appendChild(hist);
    }
  }

  /* ---- VIEW 4: Google 드라이브 관리 ---- */
  document.addEventListener("officelang:drive-changed", () => {
    if (hubState.activeView === "drive") loadDriveFiles();
  });

  async function loadDriveFiles() {
    try {
      const q = els.driveSearchInput.value.trim();
      const kind = els.driveKindSelect.value;
      const data = await OfficeAPI.driveFiles(q, kind);
      hubState.driveFiles = data.files || [];
      const isLive = data.source === "drive";
      els.driveSourceBadge.textContent = isLive ? data.account : "체험 데이터";
      els.driveSourceBadge.className = `source-badge ${isLive ? "" : "demo"}`;
      setConnectBanner(els.driveFileList, isLive, "드라이브");
      renderDriveList();
    } catch (err) {
      toast(err.message);
    }
  }

  function renderDriveList() {
    els.driveFileList.textContent = "";
    if (hubState.driveFiles.length === 0) {
      els.driveFileList.textContent = "조건에 맞는 문서가 없습니다.";
      return;
    }
    for (const f of hubState.driveFiles) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `list-row ${hubState.activeDriveDoc?.meta?.id === f.id ? "active" : ""}`;
      const icon = f.mimeType.includes("spreadsheet")
        ? " "
        : f.mimeType.includes("folder")
        ? " "
        : f.mimeType.includes("pdf")
        ? " "
        : " ";
      const top = document.createElement("div");
      top.className = "list-row-top";
      top.textContent = `${icon}${f.name}`;
      const sub = document.createElement("div");
      sub.className = "list-row-sub";
      sub.textContent = `${f.owner || "소유자"} · ${f.modifiedAt || ""}`;
      btn.append(top, sub);
      btn.addEventListener("click", () => openDriveDoc(f.id));
      els.driveFileList.appendChild(btn);
    }
  }

  async function openDriveDoc(fileId) {
    try {
      const doc = await OfficeAPI.driveRead(fileId);
      hubState.activeDriveDoc = doc;
      renderDriveList();
      renderDrivePreview(doc);
    } catch (err) {
      toast(err.message);
    }
  }

  function renderDrivePreview(doc) {
    const area = els.drivePreviewArea;
    area.textContent = "";

    const head = document.createElement("div");
    head.className = "hub-head";
    const title = document.createElement("h2");
    title.textContent = `${doc.meta.name}`;
    head.appendChild(title);

    const preview = document.createElement("div");
    preview.className = "doc-preview";
    preview.textContent = doc.text || "(내용 없음)";

    const actions = document.createElement("div");
    actions.className = "reply-actions";

    const attachBtn = document.createElement("button");
    attachBtn.type = "button";
    attachBtn.className = "mini-btn solid";
    attachBtn.textContent = "답장 코치에 참고 문서로 붙이기";
    attachBtn.addEventListener("click", () => {
      setAttachedDoc({ id: doc.meta.id, name: doc.meta.name, text: doc.text });
      switchView("coach");
      toast(`'${doc.meta.name}' 문서를 답장 참고 자료로 연결했습니다.`);
    });
    actions.appendChild(attachBtn);

    if (doc.meta.webViewLink) {
      const extBtn = document.createElement("button");
      extBtn.type = "button";
      extBtn.className = "mini-btn";
      extBtn.textContent = "↗ 드라이브에서 열기";
      extBtn.addEventListener("click", () => openExternalUrl(doc.meta.webViewLink));
      actions.appendChild(extBtn);
    }

    area.append(head, preview, actions);
  }

  /* ---- 답장 코치 결과에서 바로 슬랙/메일로 보내기 위한 공개 API ---- */
  /* 전송 직전 지뢰 확인: 검사에 실패해도 일반 확인창은 띄운다. */
  async function confirmSend(text, channel, header) {
    let warning = "";
    try {
      const { mines } = await OfficeAPI.scan({ draft: text, sender: "boss", channel });
      if (mines.length) {
        const lines = mines.map((m) => `• "${m.phrase}" — ${m.category}`);
        warning = `지뢰 ${mines.length}건 (팀장 기준)\n${lines.join("\n")}\n\n`;
      }
    } catch {
      warning = "지뢰 검사를 하지 못했습니다.\n\n";
    }
    return window.confirm(`${warning}${header}\n\n${text}`);
  }

  window.OfficeHubBridge = {
    sendTextToSlack: async (text) => {
      const chId = hubState.activeSlackChannelId || "demo-boss-dm";
      const ch = hubState.slackChannels.find((c) => c.id === chId);
      const where = ch && !ch.id.startsWith("demo-") ? `슬랙 #${ch.name} 채널로` : "슬랙으로";
      if (!(await confirmSend(text, "slack", `아래 답장을 ${where} 전송할까요?`))) return;
      try {
        const res = await OfficeAPI.slackSend({ text, target: "slack", channelId: chId });
        toast(res.message);
      } catch (err) {
        toast(err.message);
      }
    },
    openMailWithDraft: async (text) => {
      await switchView("mail");
      const ta = els.mailDetailArea.querySelector("textarea");
      if (ta) {
        ta.value = text;
        ta.focus();
        toast("교정된 답장을 메일 작성창에 넣었습니다. 수신자와 내용을 확인 후 발송하세요.");
      } else {
        toast("답장할 메일을 먼저 선택해 주세요.");
      }
    },
  };

  /* ---- 이벤트 연결 ---- */
  function bindHubEvents() {
    els.navPills.forEach((pill) => {
      pill.addEventListener("click", () => switchView(pill.dataset.view));
    });

    els.clearAttachedDocBtn.addEventListener("click", () => {
      setAttachedDoc(null);
      toast("참고 문서 연결을 해제했습니다.");
    });

    // 구독 엔진 모달
    els.openEngineModalBtn.addEventListener("click", () => setEngineModal(true));
    els.closeEngineModalBtn.addEventListener("click", () => setEngineModal(false));
    els.refreshEnginesBtn.addEventListener("click", loadEngines);
    els.engineModalBackdrop.addEventListener("click", (e) => {
      if (e.target === els.engineModalBackdrop) setEngineModal(false);
    });

    // 연동 설정 모달
    els.openIntegrationsModalBtn.addEventListener("click", () => setIntegrationsModal(true, "slack"));
    els.openSlackSetupBtn.addEventListener("click", async () => {
      try {
        const st = await OfficeAPI.slackStatus();
        if (st.oauthConfigured && !st.botConnected) {
          els.startSlackLoginBtn.click();
          return;
        }
      } catch (_) {}
      setIntegrationsModal(true, "slack");
    });
    els.openGoogleSetupBtn.addEventListener("click", async () => {
      try {
        const st = await OfficeAPI.googleStatus();
        if (st.configured && !st.connected) {
          els.startGoogleLoginBtn.click();
          return;
        }
      } catch (_) {}
      setIntegrationsModal(true, "google");
    });
    els.closeIntegrationsModalBtn.addEventListener("click", () => setIntegrationsModal(false));
    els.integrationsModalBackdrop.addEventListener("click", (e) => {
      if (e.target === els.integrationsModalBackdrop) setIntegrationsModal(false);
    });
    els.intTabSlack.addEventListener("click", () => setIntTab("slack"));
    els.intTabGoogle.addEventListener("click", () => setIntTab("google"));

    els.startSlackLoginBtn.addEventListener("click", async () => {
      try {
        const res = await OfficeAPI.slackStartAuth();
        openExternalUrl(res.url);
        toast("브라우저에서 Slack 로그인을 진행해 주세요.");
        await loadSlackStatusIntoModal();
        clearInterval(hubState.slackPollTimer);
        hubState.slackPollTimer = setInterval(loadSlackStatusIntoModal, 2000);
      } catch (err) {
        toast(err.message);
      }
    });

    // Slack 설정 저장/해제
    els.saveSlackConfigBtn.addEventListener("click", async () => {
      const payload = {};
      if (els.slackBotTokenInput.value.trim()) payload.botToken = els.slackBotTokenInput.value.trim();
      if (els.slackWebhookInput.value.trim()) payload.slackWebhook = els.slackWebhookInput.value.trim();
      if (els.discordWebhookInput.value.trim()) payload.discordWebhook = els.discordWebhookInput.value.trim();
      if (Object.keys(payload).length === 0) {
        toast("저장할 토큰이나 웹훅 URL을 입력해 주세요.");
        return;
      }
      try {
        await OfficeAPI.slackConfig(payload);
        els.slackBotTokenInput.value = "";
        els.slackWebhookInput.value = "";
        els.discordWebhookInput.value = "";
        await loadSlackStatusIntoModal();
        await syncIntegrationBadges();
        toast("Slack·Discord 연동을 저장했습니다!");
        if (hubState.activeView === "slack") loadSlackChannels();
      } catch (err) {
        toast(err.message);
      }
    });

    els.disconnectSlackBtn.addEventListener("click", async () => {
      await OfficeAPI.slackDisconnect();
      await loadSlackStatusIntoModal();
      await syncIntegrationBadges();
      toast("Slack·Discord 연동을 해제했습니다.");
      if (hubState.activeView === "slack") loadSlackChannels();
    });

    // Google OAuth 저장/로그인
    els.saveGoogleClientBtn.addEventListener("click", async () => {
      const raw = els.googleClientJsonInput.value.trim();
      if (!raw) {
        toast("Google Cloud OAuth JSON을 붙여넣어 주세요.");
        return;
      }
      try {
        await OfficeAPI.googleSaveClient({ clientJson: raw });
        els.googleClientJsonInput.value = "";
        await loadGoogleStatusIntoModal();
        toast("Google OAuth 클라이언트 설정을 저장했습니다.");
      } catch (err) {
        toast(err.message);
      }
    });

    els.startGoogleLoginBtn.addEventListener("click", async () => {
      try {
        const res = await OfficeAPI.googleStartAuth();
        openExternalUrl(res.url);
        toast("브라우저에서 Google 로그인을 진행해 주세요.");
        await loadGoogleStatusIntoModal();
        clearInterval(hubState.googlePollTimer);
        hubState.googlePollTimer = setInterval(loadGoogleStatusIntoModal, 2000);
      } catch (err) {
        toast(err.message);
      }
    });

    // 슬랙 뷰 버튼
    els.refreshSlackBtn.addEventListener("click", loadSlackChannels);
    els.reloadSlackMsgsBtn.addEventListener("click", () => {
      if (hubState.activeSlackChannelId) loadSlackMessages(hubState.activeSlackChannelId);
    });
    els.slackCheckBeforeSendBtn.addEventListener("click", () => {
      const draft = els.slackComposerInput.value.trim();
      if (!draft) {
        toast("검수할 답장을 입력해 주세요.");
        return;
      }
      const ch = hubState.slackChannels.find((c) => c.id === hubState.activeSlackChannelId);
      const lastIncoming = [...hubState.slackMessages].reverse().find((m) => m.senderRole !== "self");
      switchView("coach");
      bridge().openInCoach?.({
        mode: "check_draft",
        text: draft,
        receivedMessage: lastIncoming?.text || "",
        sender: ch?.senderRole || "senior",
        channel: "slack",
        autoRun: true,
      });
    });

    els.slackSendDirectBtn.addEventListener("click", async () => {
      const text = els.slackComposerInput.value.trim();
      if (!text) {
        toast("보낼 메시지를 입력해 주세요.");
        return;
      }
      if (!(await confirmSend(text, "slack", "슬랙으로 전송할까요?"))) return;
      try {
        const res = await OfficeAPI.slackSend({
          text,
          target: "slack",
          channelId: hubState.activeSlackChannelId,
        });
        els.slackComposerInput.value = "";
        toast(res.message);
        if (hubState.activeSlackChannelId) await loadSlackMessages(hubState.activeSlackChannelId);
      } catch (err) {
        toast(err.message);
      }
    });

    els.discordSendDirectBtn.addEventListener("click", async () => {
      const text = els.slackComposerInput.value.trim();
      if (!text) {
        toast("보낼 메시지를 입력해 주세요.");
        return;
      }
      if (!(await confirmSend(text, "slack", "Discord로 전송할까요?"))) return;
      try {
        const res = await OfficeAPI.slackSend({ text, target: "discord" });
        toast(res.message);
      } catch (err) {
        toast(err.message);
      }
    });

    // 메일 / 드라이브 뷰 버튼
    els.refreshMailBtn.addEventListener("click", () => loadMails(true));
    els.driveSearchBtn.addEventListener("click", loadDriveFiles);
    els.driveKindSelect.addEventListener("change", loadDriveFiles);
    els.driveSearchInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") loadDriveFiles();
    });
  }

  bindHubEvents();
  syncIntegrationBadges();
})();
