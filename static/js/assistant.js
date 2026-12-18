/* AI 비서: 말 한마디를 기능으로 연결하고 결과를 대화 카드로 보여준다 */
(() => {
  const $ = (id) => document.getElementById(id);
  const W = () => window.OfficeWorkday;
  const toast = (m) => window.OfficeCoachBridge && window.OfficeCoachBridge.showToast(m);
  const go = (view) => document.querySelector(`.nav-pill[data-view="${view}"]`)?.click();
  const log = $("aiLog");
  let history = [];
  let chatId = null; // 지금 대화의 저장 번호 (새 대화면 null)
  const SENDER = { boss: "팀장·임원", senior: "사수·선임", peer: "동료", client: "거래처" };

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }

  function bubble(role, text, target = log) {
    const b = el("div", `ai-msg ${role}`);
    if (text) b.appendChild(el("p", "", text));
    target.appendChild(b);
    target.scrollTop = target.scrollHeight;
    return b;
  }

  function copyBtn(text) {
    const b = el("button", "mini-btn", "복사");
    b.type = "button";
    b.addEventListener("click", () => navigator.clipboard.writeText(text).then(() => toast("복사했어요.")));
    return b;
  }

  /* ----- 기능 안내 카드: 누르면 그 화면으로 들어가고, 예시를 누르면 말로 시켜 본다 ----- */
  function openFeature(f) {
    if (f.view === "integrations") return $("openIntegrationsModalBtn")?.click();
    if (f.view === "notes") return $("openMistakeNoteBtn")?.click();
    go(f.view);
  }

  function featureCards(items, say) {
    const grid = el("div", "ai-feature-grid");
    items.forEach((f) => {
      const card = el("div", "ai-feature");
      card.dataset.view = f.view; // 도트 아이콘을 고르는 데 쓴다
      const open = el("button", "ai-feature-main");
      open.type = "button";
      open.append(el("strong", "", f.title), el("span", "", f.desc));
      open.addEventListener("click", () => openFeature(f));
      const ex = el("button", "ai-feature-example", `예) ${f.example}`);
      ex.type = "button";
      ex.addEventListener("click", () => say(f.example));
      card.append(open, ex);
      grid.appendChild(card);
    });
    return grid;
  }

  // 묶음(하루 관리 / 메일·메시지 / 자료 / 설정)별로 나눠 보여 준다
  function featureGrid(items, say, groups) {
    if (!groups || !groups.length) return featureCards(items, say);
    const wrap = el("div", "ai-feature-groups");
    groups.forEach((g) => {
      const list = items.filter((f) => f.group === g.id);
      if (!list.length) return;
      const sec = el("section", `ai-feature-group group-${g.id}`);
      const head = el("div", "ai-feature-group-head");
      head.append(el("h3", "", g.title), el("span", "", g.desc));
      sec.append(head, featureCards(list, say));
      wrap.appendChild(sec);
    });
    return wrap;
  }

  /* ----- 카드 ----- */
  const cards = {
    features(c, say) {
      return featureGrid(c.items, say, c.groups);
    },
    events(c) {
      const box = el("div", "ai-card");
      const list = el("div", "wd-list");
      if (c.suggest) {
        box.appendChild(el("h4", "", "이 메시지 속 일정"));
        W().renderSuggestions(list, c.events);
      } else {
        c.events.forEach((ev) => list.appendChild(W().eventRow(ev, () => {})));
      }
      box.appendChild(list);
      return box;
    },
    briefing(c, say) {
      const box = el("div", "ai-card");
      if (!c.items.length) box.appendChild(el("p", "", "확인할 새 연락이 없어요."));
      c.items.forEach((it) => {
        const row = el("div", `wd-row urg-${it.urgency}`);
        const main = el("div", "wd-row-main");
        main.append(el("strong", "", `${it.kind === "mail" ? "메일" : "슬랙"} · ${it.title}`), el("span", "wd-sub", it.from), el("span", "wd-preview", it.preview));
        const act = el("button", "mini-btn solid", "답장 도와줘");
        act.type = "button";
        act.addEventListener("click", () => say(it.kind === "mail" ? `${it.from} 메일 답장 초안 써줘` : `이 메시지 무슨 뜻이야: ${it.preview}`));
        row.append(main, act);
        box.appendChild(row);
      });
      if (c.events.length) {
        box.appendChild(el("h4", "", "오늘 일정"));
        c.events.forEach((ev) => box.appendChild(W().eventRow(ev, () => {})));
      }
      if ((c.todos || []).length && window.OfficeTodos) {
        box.appendChild(el("h4", "", "할 일"));
        const ul = el("ul", "todo-list");
        c.todos.slice(0, 5).forEach((t) => ul.appendChild(window.OfficeTodos.row(t, { compact: true })));
        box.appendChild(ul);
      }
      if ((c.news || []).length) {
        box.appendChild(el("h4", "", "관심 뉴스"));
        c.news.forEach((g) => {
          const row = el("div", "ai-news");
          row.appendChild(el("strong", "", g.interest));
          if (g.summary) row.appendChild(el("p", "ai-line", g.summary));
          (g.items || []).slice(0, 2).forEach((n) => {
            const a = el("button", "ai-news-link", `${n.title}${n.source ? ` · ${n.source}` : ""}`);
            a.type = "button";
            a.addEventListener("click", () => {
              if (window.officeDesktop?.openExternal) window.officeDesktop.openExternal(n.url);
              else window.open(n.url, "_blank", "noopener");
            });
            row.appendChild(a);
          });
          box.appendChild(row);
        });
      }
      return box;
    },
    decode(c, say) {
      const d = c.data;
      const box = el("div", "ai-card");
      const gauges = el("div", "ai-gauges");
      gauges.append(
        el("span", "ai-gauge", `겉으로 보이는 톤 ${d.surfaceTone.score}점 · ${d.surfaceTone.label}`),
        el("span", `ai-gauge urg-${d.realUrgency.level}`, `실제 긴급도 ${d.realUrgency.score}점 · ${d.realUrgency.label}`)
      );
      box.append(gauges, el("p", "ai-warn", `${d.warningTip}`));
      if ((d.phrases || []).length) {
        box.appendChild(el("h4", "", "속뜻이 숨은 표현"));
        d.phrases.forEach((p) => box.appendChild(el("p", "ai-line", `“${p.matched || p.term}” → ${p.meaning}`)));
      }
      if ((d.actionItems || []).length) {
        box.appendChild(el("h4", "", "해야 할 일"));
        const ul = el("ul", "mt-list");
        d.actionItems.forEach((a) => ul.appendChild(el("li", "", `${a.task}${a.deadline ? ` (${a.deadline})` : ""}`)));
        box.appendChild(ul);
      }
      box.appendChild(replies(d.replies || [], null, say));
      return box;
    },
    check(c) {
      const box = el("div", "ai-card");
      box.appendChild(el("p", "ai-score", `안전 점수 ${c.score}점 → 교정 후 ${c.improvedScore}점`));
      c.mines.forEach((m) => {
        const row = el("div", `ai-mine sev-${m.severity}`);
        row.append(el("strong", "", `“${m.phrase}”`), el("span", "", ` ${m.reason}`), el("em", "", ` → ${m.suggestion}`));
        box.appendChild(row);
      });
      if (c.improvedText) {
        box.appendChild(el("h4", "", "이렇게 고쳐 보세요"));
        box.appendChild(el("div", "ai-draft-view", c.improvedText));
        const row = el("div", "reply-actions");
        row.appendChild(copyBtn(c.improvedText));
        box.appendChild(row);
      }
      return box;
    },
    mail(c, say) {
      const box = el("div", "ai-card");
      box.append(el("strong", "", c.mail.subject), el("span", "wd-sub", `${c.mail.sender} · ${c.mail.receivedAt}`));
      if (c.hiddenMeaning) box.appendChild(el("p", "ai-line", `속뜻: ${c.hiddenMeaning}`));
      (c.conflicts || []).forEach((t) => box.appendChild(el("p", "ai-conflict", `일정 겹침: ${t}`)));
      if ((c.sources || []).length) {
        box.appendChild(el("h4", "", "초안을 쓰며 참고한 자료"));
        const TYPE = { drive: "드라이브", mail: "이전 메일", calendar: "캘린더" };
        c.sources.forEach((s) => box.appendChild(el("p", "ai-line", `[${TYPE[s.type] || "자료"}] ${s.title}${s.snippet ? `: ${s.snippet}` : ""}`)));
      }
      box.appendChild(replies(c.replies, c.mail, say));
      return box;
    },
    meeting(c) {
      const m = c.meeting;
      const box = el("div", "ai-card");
      const sec = (title, items) => {
        if (!items.length) return;
        box.appendChild(el("h4", "", title));
        const ul = el("ul", "mt-list");
        items.forEach((t) => ul.appendChild(el("li", "", t)));
        box.appendChild(ul);
      };
      sec("핵심 요약", m.summary);
      sec("결정된 사항", m.decisions);
      sec("해야 할 일", m.actionItems.map((a) => `[${a.owner}] ${a.task}${a.due ? ` (${a.due})` : ""}`));
      if (m.actionItems.length && window.OfficeTodos) {
        const b = el("button", "mini-btn solid", "할 일 목록에 담기");
        b.type = "button";
        b.addEventListener("click", async () => {
          try {
            const added = await window.OfficeTodos.addMany(m.actionItems, "meeting", m.title);
            b.disabled = true;
            b.textContent = added.length ? `${added.length}건 담음` : "이미 담겨 있음";
          } catch (err) { toast(err.message); }
        });
        box.appendChild(b);
      }
      if (m.events.length) {
        box.appendChild(el("h4", "", "일정으로 등록할까요?"));
        const list = el("div", "wd-list");
        W().renderSuggestions(list, m.events);
        box.appendChild(list);
      }
      return box;
    },
    links(c) {
      const box = el("div", "ai-card ai-links");
      c.items.forEach((i) => box.appendChild(window.OfficeLinks.card(i, { compact: true })));
      if (c.more) box.appendChild(el("p", "ai-line", `그 밖에 ${c.more}개는 링크 자료함에서 볼 수 있어요.`));
      document.dispatchEvent(new CustomEvent("officelang:links-changed"));
      return box;
    },
    todos(c) {
      const box = el("div", "ai-card");
      const ul = el("ul", "todo-list");
      (c.items || []).forEach((t) => ul.appendChild(window.OfficeTodos ? window.OfficeTodos.row(t, { compact: true }) : el("li", "", t.text)));
      box.appendChild(ul);
      const more = el("button", "mini-btn", "할 일 전체 보기");
      more.type = "button";
      more.addEventListener("click", () => go("today"));
      box.appendChild(more);
      return box;
    },
    report(c) {
      const box = el("div", "ai-card ai-report");
      box.appendChild(el("strong", "ai-report-subject", c.subject));
      const area = el("textarea", "ai-report-body");
      area.value = c.body;
      area.rows = Math.min(18, c.body.split("\n").length + 1);
      area.setAttribute("aria-label", "주간 보고 초안 (고칠 수 있어요)");
      box.appendChild(area);
      const row = el("div", "reply-actions");
      const copy = el("button", "mini-btn", "복사");
      copy.type = "button";
      copy.addEventListener("click", () => navigator.clipboard.writeText(`${c.subject}\n\n${area.value}`).then(() => toast("복사했어요.")));
      const mail = el("button", "mini-btn solid", "메일로 보내기");
      mail.type = "button";
      mail.title = "새 메일 쓰기 화면에 제목과 본문을 채워요. 받는 사람만 고르면 돼요.";
      mail.addEventListener("click", () => {
        go("compose");
        setTimeout(() => {
          $("cmSubject").value = c.subject;
          $("cmBody").value = area.value;
          $("cmTo").focus();
          toast("제목과 본문을 채웠어요. 받는 사람(팀장님)을 고르고 검수해 보세요.");
        }, 200);
      });
      row.append(copy, mail);
      box.appendChild(row);
      if (!c.usedAI) box.appendChild(el("p", "ai-tip", "AI 없이 자료를 정리한 초안이에요. 문장을 조금 다듬어 주세요."));
      return box;
    },
    glossary(c) {
      const box = el("div", "ai-card");
      c.items.forEach((i) => {
        box.appendChild(el("strong", "", `“${i.term}”`));
        box.appendChild(el("p", "ai-line", i.meaning));
        box.appendChild(el("p", "ai-tip", `대응: ${i.tip}`));
      });
      return box;
    },
    reauth(c) {
      const box = el("div", "ai-card");
      const b = el("button", "mini-btn solid", c.label);
      b.type = "button";
      b.addEventListener("click", async () => {
        try {
          const res = await OfficeAPI.googleStartAuth();
          window.open(res.url, "_blank", "noopener");
          toast("브라우저에서 로그인을 마친 뒤, 다시 “드라이브 정리해줘”라고 말해 주세요.");
        } catch (err) { toast(err.message); }
      });
      box.append(b, el("p", "ai-line", "로그인 화면에서 드라이브 권한을 꼭 체크해 주세요."));
      return box;
    },
    drive_plan(c) {
      const p = c.plan;
      const box = el("div", "ai-card");
      box.appendChild(el("p", "ai-line", `'${p.wrapper}' 폴더 안에 ${p.groups.length}개 폴더를 만들고 파일 ${p.moveCount}개를 옮겨요. 삭제는 하지 않아요.`));
      p.groups.forEach((g) => {
        const row = el("div", "plan-group");
        row.appendChild(el("strong", "", `${g.folder} (${g.count})`));
        row.appendChild(el("span", "wd-sub", g.files.join(", ") + (g.count > g.files.length ? " …" : "")));
        box.appendChild(row);
      });
      if (p.renames.length) {
        box.appendChild(el("h4", "", "이름 변경"));
        p.renames.forEach((r) => box.appendChild(el("p", "ai-line", `${r.from} → ${r.to}`)));
      }
      const row = el("div", "reply-actions");
      const apply = el("button", "mini-btn safe-solid", "이대로 정리하기");
      apply.type = "button";
      const cancel = el("button", "mini-btn", "취소");
      cancel.type = "button";
      const result = el("p", "ai-line");
      cancel.addEventListener("click", () => { row.remove(); result.textContent = "취소했어요. 아무것도 바뀌지 않았어요."; });
      apply.addEventListener("click", async () => {
        apply.disabled = true; cancel.disabled = true;
        result.textContent = "정리하는 중이에요...";
        try {
          const r = await OfficeAPI.driveOrganizeApply(p.id);
          result.textContent = `완료! 파일 ${r.moved}개를 옮겼어요.` + (r.renamed ? ` 이름 ${r.renamed}개를 바꿨어요.` : "") + (r.failed.length ? ` (실패 ${r.failed.length}건: ${r.failed[0]})` : "");
          row.textContent = "";
          const open = el("button", "mini-btn solid", "드라이브 열기");
          open.type = "button";
          open.addEventListener("click", () => go("drive"));
          const undo = el("button", "mini-btn", "되돌리기");
          undo.type = "button";
          undo.addEventListener("click", async () => {
            undo.disabled = true;
            try {
              const u = await OfficeAPI.driveOrganizeUndo();
              result.textContent = `${u.restored}개를 원래 위치로 되돌렸어요. ${u.note}`;
              row.remove();
              document.dispatchEvent(new CustomEvent("officelang:drive-changed"));
            } catch (err) { toast(err.message); undo.disabled = false; }
          });
          row.append(open, undo);
          document.dispatchEvent(new CustomEvent("officelang:drive-changed"));
        } catch (err) {
          result.textContent = err.message;
          apply.disabled = false; cancel.disabled = false;
        }
      });
      row.append(apply, cancel);
      box.append(row, result);
      return box;
    },
    view(c, say, restoring = false) {
      const open = () => {
        if (c.window && window.OfficePopout && !["integrations", "notes"].includes(c.view)) return window.OfficePopout(c.view);
        if (c.view === "integrations") return $("openIntegrationsModalBtn")?.click();
        if (c.view === "notes") return $("openMistakeNoteBtn")?.click();
        go(c.view);
      };
      const box = el("div", "ai-card");
      const b = el("button", "mini-btn solid", c.window ? `${c.label} 새 창으로 열기` : `${c.label} 열기`);
      b.type = "button";
      b.addEventListener("click", open);
      box.appendChild(b);
      if (!c.window && !["integrations", "notes"].includes(c.view)) {
        const pop = el("button", "mini-btn", "↗ 새 창으로 열기");
        pop.type = "button";
        pop.addEventListener("click", () => window.OfficePopout(c.view));
        box.appendChild(pop);
      }
      if (!c.window && !restoring) setTimeout(open, 350); // 지난 대화를 불러올 때는 화면을 옮기지 않는다
      return box;
    },
  };

  /* 답장 초안 3종: 톤 선택 → 편집 → 복사/검수/발송 */
  function replies(list, mail, say) {
    const wrap = el("div", "ai-replies");
    if (!list.length) return wrap;
    wrap.appendChild(el("h4", "", "AI 답장 초안 (조금만 고쳐서 보내세요)"));
    const tones = el("div", "draft-tones");
    const ta = el("textarea", "ai-draft");
    ta.value = list[0].text;
    list.forEach((r, i) => {
      const b = el("button", `chip${i === 0 ? " active" : ""}`, r.label);
      b.type = "button";
      b.addEventListener("click", () => {
        ta.value = r.text;
        tones.querySelectorAll(".chip").forEach((c) => c.classList.toggle("active", c === b));
      });
      tones.appendChild(b);
    });
    const row = el("div", "reply-actions");
    const check = el("button", "mini-btn", "지뢰 검수");
    check.type = "button";
    check.addEventListener("click", () => say(`이 답장 괜찮아? : ${ta.value}`));
    row.append(copyBtn(ta.value), check);
    row.firstChild.addEventListener("click", (e) => { e.stopImmediatePropagation(); navigator.clipboard.writeText(ta.value).then(() => toast("복사했어요.")); });
    if (mail && mail.replyTo) {
      const sendBtn = el("button", "mini-btn safe-solid", "Gmail로 보내기");
      sendBtn.type = "button";
      sendBtn.addEventListener("click", async () => {
        const subject = /^re:/i.test(mail.subject) ? mail.subject : `Re: ${mail.subject}`;
        if (!window.confirm(`받는 사람: ${mail.replyTo}\n제목: ${subject}\n\n${ta.value}\n\n이대로 보낼까요?`)) return;
        try { toast((await OfficeAPI.mailSend({ to: mail.replyTo, subject, body: ta.value, threadId: mail.threadId })).message); }
        catch (err) { toast(err.message); }
      });
      row.appendChild(sendBtn);
    }
    wrap.append(tones, ta, row);
    return wrap;
  }

  /* ----- 보내기 ----- */
  let busy = false;
  const pet = (state, text) => document.dispatchEvent(new CustomEvent("officelang:pet", { detail: { state, text } }));

  // opts.log: 답을 그릴 곳(기본: 큰 대화창), opts.stay: 화면을 옮기지 않음(펫 대화창에서 보낼 때)
  async function send(message, opts = {}) {
    const text = message.trim();
    if (!text || busy) return;
    busy = true;
    const target = opts.log || log;
    const conversation = history;
    const say = (m) => send(m, opts);
    if (!opts.stay) {
      openChat();
      resumeChat.hidden = false;
    }
    bubble("me", text, target);
    conversation.push({ role: "user", text });
    const pending = bubble("bot", "", target);
    pending.appendChild(el("span", "ai-typing", "생각하는 중..."));
    pet("thinking");
    try {
      const res = await OfficeAPI.assistant({
        message: text, history: conversation.slice(-8),
        // 큰 대화창의 대화만 '지난 대화'에 저장한다 (펫 대화창은 저장하지 않음)
        chatId: opts.log ? undefined : chatId, save: !opts.log,
      });
      if (!opts.log && res.chatId) chatId = res.chatId;
      pending.textContent = "";
      if (res.reply) pending.appendChild(el("p", "", res.reply));
      (res.cards || []).forEach((c) => cards[c.type] && pending.appendChild(cards[c.type](c, say)));
      if (res.usedFallback && !opts.stay) pending.appendChild(el("span", "ai-badge", "기본 모드 · AI를 연결하면 더 자연스럽게 알아들어요"));
      conversation.push({ role: "assistant", text: res.reply });
      // 낮·밤 테마: 위쪽 막대의 테마 버튼과 같은 방법으로 바꾼다(저장도 그 버튼이 맡음)
      const theme = res.ui?.theme;
      if ((theme === "dark" || theme === "light") && (document.documentElement.dataset.theme || "light") !== theme) {
        $("themeToggleBtn")?.click();
      }
      const completed = res.ui || (res.cards?.length && !res.cards.some(c => c.type === "reauth"));
      pet(completed ? "happy" : "idle");
    } catch (err) {
      pending.textContent = err.message || "지금은 답할 수 없어요.";
      pet("sad");
    } finally {
      busy = false;
      target.scrollTop = target.scrollHeight;
    }
  }

  /* ----- 첫 화면: 인사 · 추천 요청 · 오늘 한눈에 · 기능 묶음 ----- */
  const view = $("viewAssistant");
  const featuresDialog = $("aiFeatures");
  const suggestions = $("showSuggestions");
  const resumeChat = $("aiResumeChatBtn");

  function greetingFor(h) {
    if (h < 6) return "늦은 시간까지 수고가 많아요.";
    if (h < 11) return "좋은 아침이에요.";
    if (h < 14) return "점심은 챙기셨어요?";
    if (h < 18) return "좋은 오후예요.";
    return "오늘 하루도 고생 많았어요.";
  }

  const clock = new Intl.DateTimeFormat("ko-KR", {
    hourCycle: "h23", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Seoul",
  });
  const dateLabel = new Intl.DateTimeFormat("ko-KR", {
    month: "long", day: "numeric", weekday: "long", timeZone: "Asia/Seoul",
  });

  function renderHero() {
    const now = new Date();
    const time = clock.format(now);
    $("lakeTime").textContent = time;
    $("aiHeroDate").textContent = dateLabel.format(now);
    $("aiHeroTitle").textContent = greetingFor(Number(time.slice(0, 2))) + "\n무엇을 도와드릴까요?";
  }

  function showSuggestions(open) {
    suggestions.setAttribute("aria-expanded", String(open));
    $("aiChips").hidden = !open;
  }

  function setChips(list) {
    const box = $("aiChips");
    box.textContent = "";
    list.slice(0, 3).forEach((t) => {
      const c = el("button", "chip", t);
      c.type = "button";
      c.addEventListener("click", () => send(t));
      box.appendChild(c);
    });
  }

  function setTile(id, value, sub, state) {
    if ($(id).textContent !== value) $(id).textContent = value;
    if ($(`${id}Sub`).textContent !== sub) $(`${id}Sub`).textContent = sub;
    const tile = $(id).closest(".glance-tile");
    tile.dataset.state = state || "";
    tile.title = sub || "";
  }

  let liveCalendar;
  function renderNextEvent(events, today = new Date()) {
    const nowHm = `${String(today.getHours()).padStart(2, "0")}:${String(today.getMinutes()).padStart(2, "0")}`;
    const next = events.find((event) => !event.done && (!event.start || event.start >= nowHm));
    if (next) setTile("glanceEvent", next.start || "종일", next.title, "upcoming");
    else setTile("glanceEvent", "없음", "오늘 남은 일정이 없어요", "");
    return Boolean(next);
  }

  async function loadGlance() {
    const today = new Date();
    const ymd = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
    const chips = [];
    try {
      // 지금 기준으로 다시 센 숫자(저장하지 않음). 실패하면 마지막 브리핑으로 대신한다.
      let briefing = null;
      try { briefing = (await OfficeAPI.briefingPreview()).briefing; } catch (_) {}
      if (!briefing) briefing = (await OfficeAPI.briefingLatest()).briefing;
      const items = (briefing && briefing.items) || [];
      const urgent = items.filter((i) => i.urgency === "high").length;
      const mails = items.filter((i) => i.kind === "mail").length;
      setTile("glanceContacts", `${items.length}건`, urgent ? `급한 연락 ${urgent}건` : "급한 연락 없음", urgent ? "alert" : "");
      setTile("glanceMail", `${mails}통`, mails ? "AI 초안을 만들어 드려요" : "답장할 메일 없음", "");
      if (urgent) chips.push("급한 연락부터 알려줘");
      if (mails) chips.push("받은 메일에 답장 초안 써줘");
    } catch (_) {
      setTile("glanceContacts", "-", "브리핑을 불러오지 못했어요", "");
      setTile("glanceMail", "-", "", "");
    }
    try {
      const { events } = await OfficeAPI.calendarEvents(`?date=${ymd}`);
      const hasNext = renderNextEvent(liveCalendar?.date === ymd ? liveCalendar.events : events, today);
      chips.push(hasNext ? "오늘 일정 알려줘" : "내일 일정 알려줘");
    } catch (_) {
      setTile("glanceEvent", "-", "", "");
    }
    try {
      const { counts } = await OfficeAPI.todos();
      const due = counts.overdue + counts.today;
      setTile("glanceTodo", `${counts.open}건`,
        counts.overdue ? `마감 지난 일 ${counts.overdue}건` : counts.today ? `오늘까지 ${counts.today}건` : counts.open ? "오늘 마감 없음" : "남은 할 일 없음",
        due ? "alert" : "");
      if (counts.open) chips.push("남은 할 일 보여줘");
    } catch (_) {
      setTile("glanceTodo", "-", "", "");
    }
    chips.push("회의 녹음 켜줘", "이 메시지 무슨 뜻이야: 아 네, 확인했습니다.");
    setChips([...new Set(chips)]);
  }

  /* 전체 기능·지난 대화 창: 바깥(어두운 배경)을 누르면 닫는다. 창 안에서 끌다가 밖에서 놓은 경우는 닫지 않는다. */
  function closeOnBackdrop(dialog) {
    let downOutside = false;
    const outside = (e) => {
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    dialog.addEventListener("pointerdown", (e) => { downOutside = e.target === dialog && outside(e); });
    dialog.addEventListener("click", (e) => {
      if (downOutside && e.target === dialog && outside(e)) dialog.close();
      downOutside = false;
    });
  }
  document.querySelectorAll("dialog.toolbox").forEach(closeOnBackdrop);

  async function initFeatures() {
    const grid = $("aiFeatureGrid");
    const toggle = $("aiFeaturesToggle");
    toggle.addEventListener("click", () => featuresDialog.showModal());
    featuresDialog.addEventListener("click", (event) => {
      if (event.target.closest(".ai-feature button")) featuresDialog.close();
    }, true);
    try {
      const { features, groups } = await OfficeAPI.features();
      grid.replaceWith(Object.assign(featureGrid(features, (t) => send(t), groups), { id: "aiFeatureGrid" }));
    } catch (_) { grid.textContent = "기능 목록을 불러올 수 없어요."; }
  }

  function openChat() {
    if (view.classList.contains("hidden")) go("assistant");
    featuresDialog.close();
    showSuggestions(false);
    view.classList.add("chatting");
    log.scrollTop = log.scrollHeight;
  }

  /* ----- 지난 대화: 목록에서 골라 다시 열고 이어서 말하기 ----- */
  function when(iso) {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    const now = new Date();
    const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
    if (d.toDateString() === now.toDateString()) return `오늘 ${hm}`;
    const y = new Date(now); y.setDate(now.getDate() - 1);
    if (d.toDateString() === y.toDateString()) return `어제 ${hm}`;
    return `${d.getMonth() + 1}/${d.getDate()} ${hm}`;
  }

  async function openPastChat(id) {
    try {
      const { chat } = await OfficeAPI.chat(id);
      $("aiHistory").close();
      log.textContent = "";
      history = [];
      chatId = chat.id;
      const say = (m) => send(m);
      for (const m of chat.messages) {
        if (m.role === "user") {
          bubble("me", m.text);
        } else {
          const b = bubble("bot", m.text);
          (m.cards || []).forEach((c) => {
            try { if (cards[c.type]) b.appendChild(cards[c.type](c, say, true)); } catch (_) { /* 오래된 카드는 건너뛴다 */ }
          });
        }
        history.push({ role: m.role, text: m.text });
      }
      openChat();
      resumeChat.hidden = false;
      log.scrollTop = log.scrollHeight;
      $("aiInput").focus();
    } catch (err) { toast(err.message); }
  }

  async function renderHistory() {
    const list = $("aiHistoryList");
    const q = $("aiHistorySearch").value.trim().toLowerCase();
    list.textContent = "";
    let chats = [];
    try { chats = (await OfficeAPI.chats()).chats; } catch (err) { list.appendChild(el("li", "history-empty", err.message)); return; }
    $("aiHistoryClear").disabled = !chats.length;
    const shown = q ? chats.filter((c) => `${c.title} ${c.preview}`.toLowerCase().includes(q)) : chats;
    if (!shown.length) {
      list.appendChild(el("li", "history-empty", chats.length ? "찾는 대화가 없어요." : "아직 저장된 대화가 없어요. 키로에게 말을 걸면 여기에 쌓여요."));
      return;
    }
    shown.forEach((c) => {
      const li = el("li", `history-item${c.id === chatId ? " current" : ""}`);
      const open = el("button", "history-open");
      open.type = "button";
      open.append(el("strong", "", c.title), el("span", "history-meta", `${when(c.updatedAt)} · 메시지 ${c.count}개${c.id === chatId ? " · 지금 대화" : ""}`));
      if (c.preview) open.appendChild(el("span", "history-preview", c.preview));
      open.addEventListener("click", () => openPastChat(c.id));
      const del = el("button", "mini-btn danger", "삭제");
      del.type = "button";
      del.setAttribute("aria-label", `${c.title} 대화 삭제`);
      del.addEventListener("click", async () => {
        if (!confirm(`‘${c.title}’ 대화를 지울까요?`)) return;
        try {
          await OfficeAPI.chatDelete(c.id);
          if (c.id === chatId) chatId = null;
          renderHistory();
        } catch (err) { toast(err.message); }
      });
      li.append(open, del);
      list.appendChild(li);
    });
  }

  function initHistory() {
    const dialog = $("aiHistory");
    $("aiHistoryBtn").addEventListener("click", () => {
      $("aiHistorySearch").value = "";
      renderHistory();
      dialog.showModal();
    });
    let t;
    $("aiHistorySearch").addEventListener("input", () => { clearTimeout(t); t = setTimeout(renderHistory, 200); });
    $("aiHistoryClear").addEventListener("click", async () => {
      if (!confirm("저장된 대화를 모두 지울까요? 되돌릴 수 없어요.")) return;
      try { await OfficeAPI.chatsClear(); chatId = null; renderHistory(); } catch (err) { toast(err.message); }
    });
  }

  function newChat() {
    log.textContent = "";
    history = [];
    chatId = null;
    resumeChat.hidden = true;
    go("assistant");
    $("aiInput").focus();
  }

  function init() {
    renderHero();
    setInterval(renderHero, 30000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) renderHero(); });
    setChips(["오늘 일정 알려줘", "급한 연락부터 알려줘", "회의 녹음 켜줘"]);
    showSuggestions(false);
    suggestions.addEventListener("click", () => showSuggestions($("aiChips").hidden));
    document.addEventListener("click", (event) => {
      if (!event.target.closest("#showSuggestions, #aiChips")) showSuggestions(false);
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !$("aiChips").hidden) {
        event.preventDefault();
        showSuggestions(false);
        suggestions.focus();
      }
    });
    $("greetPet").addEventListener("click", () => {
      $("aiInput").focus();
      pet("greet");
    });
    initFeatures();
    loadGlance();
    document.addEventListener("officelang:agenda", (e) => {
      liveCalendar = e.detail;
      if (!view.matches(".hidden, .chatting")) renderNextEvent(liveCalendar.events);
    });
    $("aiHomeBtn").addEventListener("click", () => {
      go("assistant");
      $("greetPet").focus({ preventScroll: true });
    });
    resumeChat.addEventListener("click", () => {
      openChat();
      $("aiInput").focus();
    });
    $("aiNewChatBtn").addEventListener("click", newChat);
    initHistory();
    document.querySelectorAll(".glance-tile").forEach((t) => t.addEventListener("click", () => {
      const v = t.dataset.open;
      go(v);
    }));
    $("aiForm").addEventListener("submit", (e) => {
      e.preventDefault();
      if (busy) return;
      const input = $("aiInput");
      const message = input.value;
      input.value = "";
      input.style.height = "";
      send(message);
    });
    $("aiInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("aiForm").requestSubmit(); }
    });
    $("aiInput").addEventListener("input", (e) => { e.target.style.height = "auto"; e.target.style.height = Math.min(e.target.scrollHeight, 160) + "px"; });
    $("askBar").addEventListener("submit", (e) => { e.preventDefault(); const v = $("askInput").value; $("askInput").value = ""; send(v); });
    document.addEventListener("officelang:viewchange", (e) => {
      if (e.detail !== "assistant") return;
      renderHero();
      loadGlance();
    });
  }
  init();
  const orgBtn = $("driveAiOrganizeBtn");
  if (orgBtn) orgBtn.addEventListener("click", () => send("내 드라이브 정리해줘"));
  window.OfficeAssistant = { send, bubble };
})();
