/* 카에루 통합 REST API 클라이언트 */

const OfficeAPI = (() => {
  async function request(url, options = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error || `요청 처리 중 오류가 발생했습니다. (${res.status})`);
    }
    if (!data.error && !data.skipped && data.ok !== false &&
        (options.method === "POST" || url.startsWith("/api/slack/messages?"))) {
      // Only the metadata needed for an acknowledgement, never draft or message text.
      const { sent, mode, tool, source, channelId } = data;
      const result = { sent, mode, tool, source, channelId };
      if (url === "/api/assistant") result.cards = (data.cards || []).map(({type}) => ({type}));
      if (url.startsWith("/api/slack/messages?")) {
        result.messages = (data.messages || []).map(({ts, senderRole}) => ({ts, senderRole}));
      }
      document.dispatchEvent(new CustomEvent("officelang:result", {detail: {url, data:result}}));
    }
    return data;
  }

  return {
    // 핵심 분석
    health: () => request("/api/health"),
    presets: () => request("/api/presets"),
    calendarEvents: (q = "") => request(`/api/calendar/events${q}`),
    calendarAdd: (ev) => request("/api/calendar/events", { method: "POST", body: JSON.stringify(ev) }),
    calendarUpdate: (ev) => request("/api/calendar/events/update", { method: "POST", body: JSON.stringify(ev) }),
    calendarDelete: (id, context) => request(`/api/calendar/events/${encodeURIComponent(id)}`, {
      method: "DELETE",
      body: context ? JSON.stringify(context) : undefined,
    }),
    calendarExtract: (text, source = "chat") =>
      request("/api/calendar/extract", { method: "POST", body: JSON.stringify({ text, source }) }),
    meetings: () => request("/api/meetings"),
    meetingSummarize: (payload) => request("/api/meetings/summarize", { method: "POST", body: JSON.stringify(payload) }),
    meetingDelete: (id) => request(`/api/meetings/${encodeURIComponent(id)}`, { method: "DELETE" }),
    briefingPreview: () => request("/api/briefing/preview"),
    briefingLatest: () => request("/api/briefing/latest"),
    briefingGenerate: () => request("/api/briefing/generate", { method: "POST", body: "{}" }),
    briefingSettings: (payload) => request("/api/briefing/settings", { method: "POST", body: JSON.stringify(payload) }),
    briefingAck: (id) => request("/api/briefing/ack", { method: "POST", body: JSON.stringify({ id }) }),
    mailCoach: (payload) => request("/api/mail-coach", { method: "POST", body: JSON.stringify(payload) }),
    assistant: (payload) => request("/api/assistant", { method: "POST", body: JSON.stringify(payload) }),
    driveOrganizeApply: (planId) =>
      request("/api/drive/organize/apply", { method: "POST", body: JSON.stringify({ planId }) }),
    driveOrganizeUndo: () => request("/api/drive/organize/undo", { method: "POST", body: "{}" }),
    features: () => request("/api/features"),
    todos: () => request("/api/todos"),
    todoAdd: (payload) => request("/api/todos", { method: "POST", body: JSON.stringify(payload) }),
    todoUpdate: (payload) => request("/api/todos/update", { method: "POST", body: JSON.stringify(payload) }),
    todoDelete: (id) => request(`/api/todos/${encodeURIComponent(id)}`, { method: "DELETE" }),
    setDemo: (on) => request("/api/demo", { method: "POST", body: JSON.stringify({ on }) }),
    news: () => request("/api/news"),
    newsRefresh: (force = false) => request("/api/news/refresh", { method: "POST", body: JSON.stringify({ force }) }),
    newsAdd: (keyword) => request("/api/news/interests", { method: "POST", body: JSON.stringify({ keyword }) }),
    newsRemove: (keyword) => request(`/api/news/interests/${encodeURIComponent(keyword)}`, { method: "DELETE" }),
    contacts: () => request("/api/contacts"),
    contactSave: (c) => request("/api/contacts", { method: "POST", body: JSON.stringify(c) }),
    contactDelete: (email) => request(`/api/contacts/${encodeURIComponent(email)}`, { method: "DELETE" }),
    contactsAnalyze: () => request("/api/contacts/analyze", { method: "POST", body: "{}" }),
    chats: () => request("/api/chats"),
    chat: (id) => request(`/api/chats/${encodeURIComponent(id)}`),
    chatDelete: (id) => request(`/api/chats/${encodeURIComponent(id)}`, { method: "DELETE" }),
    chatsClear: () => request("/api/chats", { method: "DELETE" }),
    links: (category = "", q = "") =>
      request(`/api/links?category=${encodeURIComponent(category)}&q=${encodeURIComponent(q)}`),
    linksAdd: (payload) => request("/api/links", { method: "POST", body: JSON.stringify(payload) }),
    linksUpdate: (payload) => request("/api/links/update", { method: "POST", body: JSON.stringify(payload) }),
    linksDelete: (id) => request(`/api/links/${encodeURIComponent(id)}`, { method: "DELETE" }),
    linksRegroup: (request_ = "") => request("/api/links/regroup", { method: "POST", body: JSON.stringify({ request: request_ }) }),
    linksUndo: () => request("/api/links/regroup/undo", { method: "POST", body: "{}" }),
    sttStatus: () => request("/api/stt/status"),
    transcribeStatus: (id) => request(`/api/meetings/transcribe/${encodeURIComponent(id)}`),
    transcribeUpload: async (wavBlob) => {
      const res = await fetch("/api/meetings/transcribe", { method: "POST", headers: { "Content-Type": "audio/wav" }, body: wavBlob });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `녹음을 보내지 못했어요. (${res.status})`);
      return data;
    },
    glossary: (q = "") => request(`/api/glossary?q=${encodeURIComponent(q)}`),
    decode: (payload) =>
      request("/api/decode", { method: "POST", body: JSON.stringify(payload) }),
    scan: (payload) =>
      request("/api/scan", { method: "POST", body: JSON.stringify(payload) }),
    checkDraft: (payload) =>
      request("/api/check-draft", { method: "POST", body: JSON.stringify(payload) }),
    convertChannel: (payload) =>
      request("/api/convert-channel", { method: "POST", body: JSON.stringify(payload) }),

    // 구독제 ACP 엔진
    engines: () => request("/api/engines"),
    connectEngine: (engine) =>
      request("/api/engines/connect", { method: "POST", body: JSON.stringify({ engine }) }),
    disconnectEngine: () =>
      request("/api/engines/disconnect", { method: "POST", body: "{}" }),
    startEngineLogin: (name) =>
      request(`/api/engines/login/${encodeURIComponent(name)}`, { method: "POST", body: "{}" }),
    submitEngineCode: (name, code) =>
      request(`/api/engines/login/${encodeURIComponent(name)}/code`, {
        method: "POST",
        body: JSON.stringify({ code }),
      }),
    cancelEngineLogin: (name) =>
      request(`/api/engines/login/${encodeURIComponent(name)}`, { method: "DELETE" }),
    logoutEngine: (name) =>
      request(`/api/engines/logout/${encodeURIComponent(name)}`, { method: "POST", body: "{}" }),

    // Slack / Discord
    slackStatus: () => request("/api/slack/status"),
    slackConfig: (payload) =>
      request("/api/slack/config", { method: "POST", body: JSON.stringify(payload) }),
    slackStartAuth: () => request("/api/slack/auth/start", { method: "POST", body: "{}" }),
    slackCancelAuth: () => request("/api/slack/auth/cancel", { method: "POST", body: "{}" }),
    slackDisconnect: () =>
      request("/api/slack/disconnect", { method: "POST", body: "{}" }),
    slackChannels: () => request("/api/slack/channels"),
    slackMessages: (channel) =>
      request(`/api/slack/messages?channel=${encodeURIComponent(channel)}`),
    slackSend: (payload) =>
      request("/api/slack/send", { method: "POST", body: JSON.stringify(payload) }),

    // Google OAuth + Gmail + 드라이브
    googleStatus: () => request("/api/google/status"),
    googleSaveClient: (payload) =>
      request("/api/google/client", { method: "POST", body: JSON.stringify(payload) }),
    googleStartAuth: () =>
      request("/api/google/auth/start", { method: "POST", body: "{}" }),
    googleCancelAuth: () =>
      request("/api/google/auth/cancel", { method: "POST", body: "{}" }),
    googleSelectAccount: (email) =>
      request("/api/google/account/select", { method: "POST", body: JSON.stringify({ email }) }),
    googleDisconnect: (email) =>
      request("/api/google/account/disconnect", { method: "POST", body: JSON.stringify({ email }) }),

    mailResearch: (mailId) => request("/api/mail/research", { method: "POST", body: JSON.stringify({ mailId }) }),
    mailDraft: (mailId) => request("/api/mail/draft", { method: "POST", body: JSON.stringify({ mailId }) }),
    mailRule: (sender, action) => request("/api/mail/rules", { method: "POST", body: JSON.stringify({ sender, action }) }),
    mailList: (refresh = false) => request(`/api/mail/list${refresh ? "?refresh=1" : ""}`),
    mailMarkRead: (threadId) =>
      request("/api/mail/read", { method: "POST", body: JSON.stringify({ threadId }) }),
    mailSend: (payload) =>
      request("/api/mail/send", { method: "POST", body: JSON.stringify(payload) }),

    driveFiles: (q = "", kind = "all") =>
      request(`/api/drive/files?q=${encodeURIComponent(q)}&kind=${encodeURIComponent(kind)}`),
    driveRead: (fileId) => request(`/api/drive/read/${encodeURIComponent(fileId)}`),
  };
})();
