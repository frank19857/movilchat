/* MovilChat · cliente web + app Android (Capacitor)
   Cuentas con usuario y contraseña, chats privados y WebSocket. */
(() => {
  "use strict";

  const NATIVE = !!window.__MC_APP__;
  const SERVER_KEY = "movilchat.server";
  const TOKEN_KEY = "movilchat.token";
  // mobile/build-www.mjs reemplaza esta línea con la URL pública.
  const DEFAULT_SERVER = "";

  const AV_COLORS = [
    "#6a7175", "#007a63", "#7c5cff", "#b5523b",
    "#2f6fb5", "#a33f67", "#8a6d1f", "#3f7d6f",
  ];

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  const state = {
    server: NATIVE ? (localStorage.getItem(SERVER_KEY) || normalizeServer(DEFAULT_SERVER) || "") : "",
    token: localStorage.getItem(TOKEN_KEY) || "",
    me: null,
    chats: [],
    chatsLoaded: false,
    online: new Set(),
    activeId: null,
    messages: new Map(),
    loaded: new Set(),
    authMode: "login",
    authBusy: false,
    ws: null,
    connected: false,
    connecting: false,
    manualClose: false,
    replaced: false,
    reconnectAttempt: 0,
    reconnectTimer: null,
    heartbeat: null,
    typing: null,
    typingTimer: null,
    typingStop: null,
    lastTypingSent: 0,
    userSearchTimer: null,
    pendingUser: "",
  };

  const el = {};

  function cacheElements() {
    const ids = [
      "view-auth", "view-app",
      "auth-form", "auth-username", "auth-password", "auth-confirm",
      "confirm-box", "auth-error", "auth-submit", "btn-eye",
      "btn-server", "server-label",
      "me-avatar", "me-name", "btn-new", "btn-menu", "menu",
      "btn-copy-user", "btn-logout",
      "search-chats", "chat-list", "side-empty", "btn-empty-new",
      "conn", "conn-text",
      "pane-empty", "btn-pane-new", "chat-view",
      "btn-back", "chat-avatar", "chat-name", "chat-status", "btn-chat-info",
      "messages", "composer", "message-input", "btn-send", "toasts",
      "modal-new", "user-query", "new-error", "user-results",
      "results-hint", "my-username", "btn-copy-my-user",
      "modal-info", "info-avatar", "info-name", "info-username",
      "info-status", "btn-copy-peer", "btn-share-peer", "info-peer-name",
      "modal-server", "server-url", "server-error", "btn-save-server",
    ];
    ids.forEach((id) => {
      el[id.replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = document.getElementById(id);
    });
  }

  // --------------------------------------------------------------------- //
  // Utilidades
  // --------------------------------------------------------------------- //

  function normalizeServer(value) {
    let text = String(value || "").trim();
    if (!text) return null;
    if (!/^https?:\/\//i.test(text)) {
      const host = text.split("/")[0].split(":")[0];
      const local = /^(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/i.test(host);
      text = (local ? "http://" : "https://") + text;
    }
    try {
      const url = new URL(text);
      if (!url.hostname) return null;
      return (url.origin + url.pathname).replace(/\/+$/, "");
    } catch (_) {
      return null;
    }
  }

  function baseUrl() {
    return NATIVE ? state.server : "";
  }

  function publicBase() {
    return baseUrl() || location.origin;
  }

  function socketUrl() {
    if (!state.token) return null;
    const token = encodeURIComponent(state.token);
    if (NATIVE) {
      if (!state.server) return null;
      try {
        const url = new URL(state.server);
        return `${url.protocol === "https:" ? "wss:" : "ws:"}//${url.host}/ws?token=${token}`;
      } catch (_) {
        return null;
      }
    }
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${location.host}/ws?token=${token}`;
  }

  function initials(name) {
    const parts = String(name || "").trim().split(/[\s_.-]+/).filter(Boolean);
    if (!parts.length) return "?";
    return ((parts[0][0] || "") + (parts[1] ? parts[1][0] : "")).toUpperCase();
  }

  function colorFor(name) {
    const text = String(name || "");
    let hash = 0;
    for (let i = 0; i < text.length; i += 1) {
      hash = (hash * 31 + text.charCodeAt(i)) | 0;
    }
    return AV_COLORS[Math.abs(hash) % AV_COLORS.length];
  }

  function paintAvatar(node, name) {
    if (!node) return;
    node.textContent = initials(name);
    node.style.setProperty("--av", colorFor(name));
  }

  function avatarWithPresence(name, online) {
    const wrap = document.createElement("span");
    wrap.className = "avatar-wrap";
    const avatar = document.createElement("span");
    avatar.className = "avatar";
    paintAvatar(avatar, name);
    const dot = document.createElement("i");
    dot.className = "presence" + (online ? "" : " off");
    wrap.append(avatar, dot);
    return wrap;
  }

  function icon(id, cls) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "ic" + (cls ? ` ${cls}` : ""));
    const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
    use.setAttribute("href", id);
    svg.appendChild(use);
    return svg;
  }

  function toast(message, kind = "") {
    const node = document.createElement("div");
    node.className = "toast" + (kind ? ` ${kind}` : "");
    node.textContent = message;
    el.toasts.appendChild(node);
    while (el.toasts.children.length > 3) el.toasts.firstElementChild.remove();
    setTimeout(() => {
      node.style.opacity = "0";
      node.style.transition = "opacity .2s";
      setTimeout(() => node.remove(), 220);
    }, 2800);
  }

  function vibrate(pattern) {
    if (navigator.vibrate) {
      try { navigator.vibrate(pattern); } catch (_) { /* noop */ }
    }
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
      } else {
        const area = document.createElement("textarea");
        area.value = text;
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        document.execCommand("copy");
        area.remove();
      }
      return true;
    } catch (_) {
      return false;
    }
  }

  function timeLabel(ts) {
    try {
      return new Date(ts * 1000).toLocaleTimeString("es", {
        hour: "2-digit",
        minute: "2-digit",
      });
    } catch (_) {
      return "";
    }
  }

  function sameDay(a, b) {
    return a.getFullYear() === b.getFullYear()
      && a.getMonth() === b.getMonth()
      && a.getDate() === b.getDate();
  }

  function dayLabel(ts) {
    const date = new Date(ts * 1000);
    const today = new Date();
    const yesterday = new Date();
    yesterday.setDate(today.getDate() - 1);
    if (sameDay(date, today)) return "Hoy";
    if (sameDay(date, yesterday)) return "Ayer";
    return date.toLocaleDateString("es", { day: "2-digit", month: "2-digit", year: "numeric" });
  }

  function listTime(ts) {
    if (!ts) return "";
    const date = new Date(ts * 1000);
    const today = new Date();
    const yesterday = new Date();
    yesterday.setDate(today.getDate() - 1);
    if (sameDay(date, today)) return timeLabel(ts);
    if (sameDay(date, yesterday)) return "Ayer";
    const weekAgo = new Date();
    weekAgo.setDate(today.getDate() - 6);
    if (date >= weekAgo) {
      return date.toLocaleDateString("es", { weekday: "short" }).replace(".", "");
    }
    return date.toLocaleDateString("es", { day: "2-digit", month: "2-digit", year: "2-digit" });
  }

  function lastSeenLabel(ts) {
    if (!ts) return "desconectado";
    const date = new Date(ts * 1000);
    const now = new Date();
    if (sameDay(date, now)) {
      return `hoy a las ${timeLabel(ts)}`;
    }
    const yesterday = new Date();
    yesterday.setDate(now.getDate() - 1);
    if (sameDay(date, yesterday)) {
      return `ayer a las ${timeLabel(ts)}`;
    }
    return `el ${date.toLocaleDateString("es", { day: "2-digit", month: "2-digit", year: "numeric" })}`;
  }

  function findChat(chatId) {
    return state.chats.find((chat) => chat.id === chatId) || null;
  }

  function activeChat() {
    return state.activeId ? findChat(state.activeId) : null;
  }

  function sortChats() {
    state.chats.sort((a, b) => (b.lastAt || b.createdAt || 0) - (a.lastAt || a.createdAt || 0));
  }

  function updateTitle() {
    const unread = state.chats.reduce((total, chat) => total + (chat.unread || 0), 0);
    document.title = unread ? `(${unread}) MovilChat` : "MovilChat · Chat privado";
  }

  function setConn(status) {
    state.connected = status === "online";
    el.conn.className = "conn-bar " +
      (status === "online" ? "on" :
       status === "unset" || status === "replaced" ? "off" : "wait");
    el.connText.textContent =
      status === "online" ? "Conectado" :
      status === "replaced" ? "Abierto en otra pestaña" :
      status === "unset" ? "Configura el servidor" :
      status === "offline" ? "Sin conexión" : "Conectando…";
  }

  // --------------------------------------------------------------------- //
  // API
  // --------------------------------------------------------------------- //

  async function api(path, options = {}) {
    const headers = { Accept: "application/json" };
    if (state.token) headers.Authorization = `Bearer ${state.token}`;
    let body;
    if (options.body !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(options.body);
    }
    let response;
    try {
      response = await fetch(baseUrl() + path, {
        method: options.method || "GET",
        headers,
        body,
      });
    } catch (_) {
      throw new Error("No hay conexión con el servidor.");
    }
    let data = null;
    try { data = await response.json(); } catch (_) { /* sin cuerpo */ }
    if (!response.ok) {
      if (response.status === 401 && state.token) {
        logoutLocal("Tu sesión caducó. Vuelve a entrar.");
      }
      const message = (data && (data.detail || data.message)) || "No se pudo completar la acción.";
      throw new Error(message);
    }
    return data;
  }

  // --------------------------------------------------------------------- //
  // WebSocket
  // --------------------------------------------------------------------- //

  function connect() {
    if (!state.token || state.connecting || state.replaced) return;
    const url = socketUrl();
    if (!url) {
      setConn("unset");
      return;
    }

    state.connecting = true;
    state.manualClose = false;
    setConn("connecting");

    let ws;
    try {
      ws = new WebSocket(url);
    } catch (_) {
      state.connecting = false;
      scheduleReconnect();
      return;
    }
    state.ws = ws;

    ws.addEventListener("open", () => {
      state.connecting = false;
      state.reconnectAttempt = 0;
      startHeartbeat();
    });

    ws.addEventListener("message", (event) => {
      let data;
      try { data = JSON.parse(event.data); } catch (_) { return; }
      if (data && typeof data === "object") handleEvent(data);
    });

    ws.addEventListener("close", (event) => {
      state.connecting = false;
      stopHeartbeat();
      state.ws = null;
      if (state.manualClose) return;
      if (event.code === 4401) {
        state.replaced = true;
        logoutLocal("Tu sesión caducó. Vuelve a entrar.");
        return;
      }
      setConn("offline");
      scheduleReconnect();
    });

    ws.addEventListener("error", () => {
      try { ws.close(); } catch (_) { /* noop */ }
    });
  }

  function scheduleReconnect() {
    if (state.manualClose || state.replaced || !state.token) return;
    if (NATIVE && !state.server) return;
    clearTimeout(state.reconnectTimer);
    const base = Math.min(800 * 2 ** state.reconnectAttempt, 12000);
    const delay = base + Math.floor(Math.random() * 350);
    state.reconnectAttempt += 1;
    state.reconnectTimer = setTimeout(connect, delay);
  }

  function startHeartbeat() {
    stopHeartbeat();
    state.heartbeat = setInterval(() => {
      sendWS({ type: "ping", t: Date.now() });
    }, 20000);
  }

  function stopHeartbeat() {
    if (state.heartbeat) clearInterval(state.heartbeat);
    state.heartbeat = null;
  }

  function closeSocket() {
    state.manualClose = true;
    stopHeartbeat();
    clearTimeout(state.reconnectTimer);
    if (state.ws) {
      try { state.ws.close(); } catch (_) { /* noop */ }
    }
    state.ws = null;
    state.connected = false;
    state.connecting = false;
  }

  function sendWS(payload) {
    if (!state.ws || state.ws.readyState !== WebSocket.OPEN) return false;
    try {
      state.ws.send(JSON.stringify(payload));
      return true;
    } catch (_) {
      return false;
    }
  }

  function handleEvent(msg) {
    switch (msg.type) {
      case "ready":
        state.replaced = false;
        state.connected = true;
        if (msg.user) {
          state.me = msg.user;
          renderMe();
        }
        state.online = new Set(Array.isArray(msg.online) ? msg.online : []);
        setConn("online");
        loadChats();
        if (state.activeId) {
          state.loaded.delete(state.activeId);
          loadMessages(state.activeId);
        }
        break;

      case "message":
        onIncoming(msg.message, msg.chat);
        break;

      case "chat":
        if (msg.chat) {
          upsertChat(msg.chat);
          renderChatList();
        }
        break;

      case "typing":
        onTyping(msg);
        break;

      case "read":
        onRead(msg);
        break;

      case "presence":
        onPresence(msg);
        break;

      case "error":
        toast(msg.message || "Ocurrió un error", "error");
        break;

      case "pong":
      case "read_ack":
      default:
        break;
    }
  }

  function upsertChat(chat) {
    if (!chat || !chat.id) return;
    const index = state.chats.findIndex((item) => item.id === chat.id);
    if (index >= 0) {
      state.chats[index] = chat;
    } else {
      state.chats.push(chat);
    }
    if (chat.peer) {
      if (chat.peer.online) state.online.add(chat.peer.id);
      else state.online.delete(chat.peer.id);
    }
    sortChats();
  }

  function onIncoming(message, chat) {
    if (!message || !state.me) return;
    if (chat) {
      chat.unread = message.chatId === state.activeId ? 0 : chat.unread;
      upsertChat(chat);
    }

    const list = state.messages.get(message.chatId);
    if (list && !list.some((item) => item.id === message.id)) {
      list.push(message);
      list.sort((a, b) => a.ts - b.ts);
    }

    const isActive = message.chatId === state.activeId;
    if (isActive) {
      const visible = !document.hidden;
      if (visible) {
        setUnread(message.chatId, 0);
        markRead(message.chatId);
      }
      renderMessages(true);
    } else if (message.fromId !== state.me.id) {
      vibrate(18);
    }

    renderChatList();
    updateTitle();
  }

  function onTyping(msg) {
    if (!state.me || msg.chatId !== state.activeId) return;
    if (msg.fromId === state.me.id) return;
    clearTimeout(state.typingTimer);
    if (msg.typing) {
      state.typing = { chatId: msg.chatId, until: Date.now() + 4200 };
    } else {
      state.typing = null;
    }
    renderTyping();
    renderChatStatus();
    state.typingTimer = setTimeout(() => {
      state.typing = null;
      renderTyping();
      renderChatStatus();
    }, 4300);
  }

  function onRead(msg) {
    const list = state.messages.get(msg.chatId);
    if (list) {
      list.forEach((message) => {
        if (message.fromId === state.me.id && !message.readAt) message.readAt = msg.at;
      });
    }
    const chat = findChat(msg.chatId);
    if (chat && chat.last && chat.last.fromMe && !chat.last.readAt) {
      chat.last.readAt = msg.at;
    }
    if (msg.chatId === state.activeId) renderMessages(true);
    renderChatList();
  }

  function onPresence(msg) {
    if (!msg.userId) return;
    if (msg.online) state.online.add(msg.userId);
    else state.online.delete(msg.userId);

    state.chats.forEach((chat) => {
      if (chat.peer && chat.peer.id === msg.userId) {
        chat.peer.online = !!msg.online;
        if (msg.lastSeen) chat.peer.lastSeen = msg.lastSeen;
      }
    });

    renderChatList();
    const chat = activeChat();
    if (chat && chat.peer && chat.peer.id === msg.userId) {
      renderChatStatus();
      renderInfoStatus();
    }
  }

  // --------------------------------------------------------------------- //
  // Sesión
  // --------------------------------------------------------------------- //

  function showAuthError(message) {
    el.authError.textContent = message;
    el.authError.hidden = false;
  }

  function setAuthMode(mode) {
    state.authMode = mode;
    $$(".tab").forEach((tab) => {
      const active = tab.dataset.mode === mode;
      tab.classList.toggle("active", active);
      tab.setAttribute("aria-selected", active ? "true" : "false");
    });
    el.confirmBox.hidden = mode !== "register";
    el.authSubmit.textContent = mode === "login" ? "Entrar" : "Crear cuenta";
    el.authPassword.autocomplete = mode === "login" ? "current-password" : "new-password";
    el.authError.hidden = true;
  }

  function setAuthBusy(busy) {
    state.authBusy = busy;
    el.authSubmit.disabled = busy;
    el.authSubmit.textContent = busy
      ? "Un momento…"
      : state.authMode === "login" ? "Entrar" : "Crear cuenta";
  }

  function enterApp() {
    el.viewAuth.hidden = true;
    el.viewApp.hidden = false;
    renderMe();
    connect();
    loadChats();
    if (state.pendingUser) {
      const username = state.pendingUser;
      state.pendingUser = "";
      startChat(username).catch((error) => toast(error.message, "error"));
    }
  }

  function showAuth(message) {
    closeSocket();
    state.replaced = false;
    state.me = null;
    state.chats = [];
    state.chatsLoaded = false;
    state.activeId = null;
    state.messages.clear();
    state.loaded.clear();
    state.typing = null;
    document.body.classList.remove("chat-open");
    el.chatView.hidden = true;
    el.paneEmpty.hidden = false;
    el.viewApp.hidden = true;
    el.viewAuth.hidden = false;
    el.menu.hidden = true;
    $$(".modal").forEach((modal) => { modal.hidden = true; });
    el.authPassword.value = "";
    el.authConfirm.value = "";
    setAuthMode("login");
    updateTitle();
    if (message) showAuthError(message);
    if (NATIVE) {
      el.btnServer.hidden = false;
      el.serverLabel.textContent = state.server || "sin configurar";
    }
  }

  function logoutLocal(message) {
    localStorage.removeItem(TOKEN_KEY);
    state.token = "";
    state.pendingUser = "";
    showAuth(message);
  }

  async function doLogout() {
    try { await api("/api/logout", { method: "POST" }); } catch (_) { /* noop */ }
    logoutLocal();
    toast("Sesión cerrada");
  }

  async function bootstrap() {
    if (!state.token) {
      showAuth();
      return;
    }
    if (NATIVE && !state.server) {
      showAuth();
      openServerModal();
      return;
    }
    try {
      const data = await api("/api/me");
      state.me = data.user;
      enterApp();
    } catch (error) {
      if (!state.token) return;
      showAuth(error.message);
    }
  }

  async function submitAuth(event) {
    event.preventDefault();
    if (state.authBusy) return;
    const username = el.authUsername.value.trim();
    const password = el.authPassword.value;

    if (username.length < 3) {
      showAuthError("El usuario debe tener al menos 3 caracteres.");
      el.authUsername.focus();
      return;
    }
    if (password.length < 6) {
      showAuthError("La contraseña debe tener al menos 6 caracteres.");
      el.authPassword.focus();
      return;
    }
    if (state.authMode === "register" && password !== el.authConfirm.value) {
      showAuthError("Las contraseñas no coinciden.");
      el.authConfirm.focus();
      return;
    }

    el.authError.hidden = true;
    setAuthBusy(true);
    const wasRegister = state.authMode === "register";
    try {
      const data = await api(
        wasRegister ? "/api/register" : "/api/login",
        { method: "POST", body: { username, password } }
      );
      state.token = data.token;
      localStorage.setItem(TOKEN_KEY, state.token);
      state.me = data.user;
      el.authPassword.value = "";
      el.authConfirm.value = "";
      enterApp();
      toast(wasRegister ? "Cuenta creada. ¡Bienvenido!" : "Bienvenido de nuevo", "success");
    } catch (error) {
      showAuthError(error.message);
    } finally {
      setAuthBusy(false);
    }
  }

  // --------------------------------------------------------------------- //
  // Chats
  // --------------------------------------------------------------------- //

  async function loadChats() {
    if (!state.token) return;
    try {
      const data = await api("/api/chats");
      const incoming = Array.isArray(data.chats) ? data.chats : [];
      incoming.forEach((chat) => {
        if (chat.peer && chat.peer.online) state.online.add(chat.peer.id);
      });
      state.chats = incoming;
      state.chatsLoaded = true;
      sortChats();
      renderChatList();
      updateTitle();
      if (state.activeId) {
        if (findChat(state.activeId)) {
          renderChatHead();
        } else {
          closeChat();
        }
      }
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function loadMessages(chatId) {
    try {
      const data = await api(`/api/chats/${encodeURIComponent(chatId)}/messages`);
      const server = Array.isArray(data.messages) ? data.messages : [];
      const local = state.messages.get(chatId) || [];
      const byId = new Map(server.map((message) => [message.id, message]));
      local.forEach((message) => {
        if (!byId.has(message.id)) byId.set(message.id, message);
      });
      const all = Array.from(byId.values()).sort((a, b) => a.ts - b.ts);
      state.messages.set(chatId, all);
      state.loaded.add(chatId);
      if (data.chat) upsertChat(data.chat);

      if (state.activeId === chatId) {
        if (!document.hidden) {
          setUnread(chatId, 0);
          markRead(chatId);
        }
        renderMessages();
      }
      renderChatList();
      updateTitle();
    } catch (error) {
      if (state.activeId === chatId) {
        el.messages.replaceChildren();
        const box = document.createElement("div");
        box.className = "msg-intro";
        box.textContent = error.message;
        el.messages.appendChild(box);
      }
      toast(error.message, "error");
    }
  }

  function setUnread(chatId, value) {
    const chat = findChat(chatId);
    if (!chat) return;
    chat.unread = Math.max(0, value | 0);
    updateTitle();
  }

  function markRead(chatId) {
    const chat = findChat(chatId);
    if (chat && chat.unread) {
      chat.unread = 0;
      updateTitle();
    }
    if (!sendWS({ type: "read", chatId })) {
      api(`/api/chats/${encodeURIComponent(chatId)}/read`, { method: "POST" }).catch(() => {});
    }
  }

  function openChat(chatId) {
    const chat = findChat(chatId);
    if (!chat) return;
    state.activeId = chatId;
    state.typing = null;
    clearTimeout(state.typingTimer);
    document.body.classList.add("chat-open");
    el.chatView.hidden = false;
    el.paneEmpty.hidden = true;
    el.messageInput.value = "";
    resizeInput();
    updateSendState();
    renderChatHead();
    renderChatList();

    if (state.loaded.has(chatId)) {
      renderMessages();
    } else {
      el.messages.replaceChildren();
      const loading = document.createElement("div");
      loading.className = "msg-intro";
      loading.textContent = "Cargando mensajes…";
      el.messages.appendChild(loading);
      loadMessages(chatId);
    }

    setUnread(chatId, 0);
    markRead(chatId);
    renderChatList();

    if (window.matchMedia("(min-width: 820px)").matches) {
      el.messageInput.focus({ preventScroll: true });
    }
  }

  function closeChat() {
    state.activeId = null;
    state.typing = null;
    clearTimeout(state.typingTimer);
    document.body.classList.remove("chat-open");
    el.chatView.hidden = true;
    el.paneEmpty.hidden = false;
    renderChatList();
  }

  async function startChat(username) {
    const clean = String(username || "").trim().replace(/^@/, "");
    if (!clean) return;
    el.newError.hidden = true;
    try {
      const data = await api("/api/chats", { method: "POST", body: { username: clean } });
      if (!data.chat) throw new Error("No se pudo abrir el chat.");
      upsertChat(data.chat);
      el.modalNew.hidden = true;
      renderChatList();
      openChat(data.chat.id);
    } catch (error) {
      el.newError.textContent = error.message;
      el.newError.hidden = false;
    }
  }

  // --------------------------------------------------------------------- //
  // Pintado
  // --------------------------------------------------------------------- //

  function renderMe() {
    if (!state.me) return;
    el.meName.textContent = state.me.username;
    paintAvatar(el.meAvatar, state.me.username);
    el.myUsername.textContent = `@${state.me.username}`;
  }

  function renderChatList() {
    const term = (el.searchChats.value || "").trim().toLowerCase();
    const chats = state.chats.filter((chat) => {
      if (!term) return true;
      const name = (chat.peer && chat.peer.username) || "";
      const text = (chat.last && chat.last.text) || "";
      return name.toLowerCase().includes(term) || text.toLowerCase().includes(term);
    });

    el.chatList.replaceChildren();
    el.sideEmpty.hidden = state.chats.length > 0;

    if (!chats.length) {
      if (state.chats.length || term) {
        const empty = document.createElement("li");
        empty.className = "results-hint";
        empty.textContent = term ? "Sin resultados" : "Aún no tienes chats";
        el.chatList.appendChild(empty);
      }
      return;
    }

    chats.forEach((chat) => {
      el.chatList.appendChild(chatItem(chat));
    });
  }

  function chatItem(chat) {
    const item = document.createElement("li");
    item.className = "chat-item" + (chat.id === state.activeId ? " active" : "");
    item.addEventListener("click", () => openChat(chat.id));

    item.appendChild(avatarWithPresence(chat.peer.username, chat.peer.online));

    const main = document.createElement("div");
    main.className = "chat-item-main";

    const top = document.createElement("div");
    top.className = "chat-item-top";
    const name = document.createElement("span");
    name.className = "chat-item-name";
    name.textContent = chat.peer.username;
    const time = document.createElement("span");
    time.className = "chat-item-time" + (chat.unread ? " unread" : "");
    time.textContent = chat.last ? listTime(chat.last.ts) : listTime(chat.createdAt);
    top.append(name, time);

    const bottom = document.createElement("div");
    bottom.className = "chat-item-bottom";

    const preview = document.createElement("span");
    preview.className = "chat-item-preview";
    if (chat.last) {
      if (chat.last.fromMe) {
        preview.appendChild(icon(chat.last.readAt ? "#i-check2" : "#i-check", chat.last.readAt ? "read" : ""));
      }
      const text = document.createElement("span");
      text.className = "preview-text";
      text.textContent = chat.last.text;
      preview.appendChild(text);
    } else {
      const text = document.createElement("span");
      text.className = "preview-text";
      text.textContent = "Di hola 👋";
      preview.appendChild(text);
    }

    bottom.appendChild(preview);
    if (chat.unread) {
      const badge = document.createElement("span");
      badge.className = "badge";
      badge.textContent = chat.unread > 99 ? "99+" : String(chat.unread);
      bottom.appendChild(badge);
    }

    main.append(top, bottom);
    item.appendChild(main);
    return item;
  }

  function renderChatHead() {
    const chat = activeChat();
    if (!chat) return;
    paintAvatar(el.chatAvatar, chat.peer.username);
    el.chatName.textContent = chat.peer.username;
    renderChatStatus();
  }

  function renderChatStatus() {
    const chat = activeChat();
    if (!chat) return;
    const typing = state.typing
      && state.typing.chatId === chat.id
      && Date.now() < state.typing.until;
    if (typing) {
      el.chatStatus.textContent = "escribiendo…";
      el.chatStatus.classList.add("typing");
      return;
    }
    el.chatStatus.classList.remove("typing");
    if (chat.peer.online || state.online.has(chat.peer.id)) {
      el.chatStatus.textContent = "en línea";
    } else if (chat.peer.lastSeen) {
      el.chatStatus.textContent = "última vez " + lastSeenLabel(chat.peer.lastSeen);
    } else {
      el.chatStatus.textContent = "desconectado";
    }
  }

  function isNearBottom() {
    const box = el.messages;
    return box.scrollHeight - box.scrollTop - box.clientHeight < 110;
  }

  function scrollToBottom() {
    requestAnimationFrame(() => {
      el.messages.scrollTop = el.messages.scrollHeight;
    });
  }

  function renderMessages(preserve = false) {
    const chat = activeChat();
    if (!chat) return;
    const box = el.messages;
    const near = isNearBottom();
    const previousTop = box.scrollTop;
    const messages = state.messages.get(chat.id) || [];

    box.replaceChildren();

    if (!messages.length) {
      const intro = document.createElement("div");
      intro.className = "msg-intro";
      const lock = icon("#i-lock");
      intro.appendChild(lock);
      const text = document.createElement("span");
      text.textContent = ` Los mensajes de este chat son privados. Solo tú y ${chat.peer.username} podéis leerlos.`;
      intro.appendChild(text);
      box.appendChild(intro);
    } else {
      let lastDay = "";
      messages.forEach((message) => {
        const day = dayLabel(message.ts);
        if (day !== lastDay) {
          const divider = document.createElement("div");
          divider.className = "day";
          divider.textContent = day;
          box.appendChild(divider);
          lastDay = day;
        }
        box.appendChild(messageNode(message));
      });
    }

    const typing = state.typing
      && state.typing.chatId === chat.id
      && Date.now() < state.typing.until;
    if (typing) {
      const row = document.createElement("div");
      row.className = "typing-row";
      const bubble = document.createElement("div");
      bubble.className = "typing-bubble";
      bubble.append(document.createElement("i"), document.createElement("i"), document.createElement("i"));
      row.appendChild(bubble);
      box.appendChild(row);
    }

    if (preserve && !near) {
      requestAnimationFrame(() => { box.scrollTop = previousTop; });
    } else {
      scrollToBottom();
    }
  }

  function renderTyping() {
    const chat = activeChat();
    if (!chat) return;
    if (state.typing && state.typing.chatId === chat.id) {
      renderMessages(true);
    } else {
      const row = el.messages.querySelector(".typing-row");
      if (row) row.remove();
    }
  }

  function messageNode(message) {
    const mine = state.me && message.fromId === state.me.id;
    const row = document.createElement("div");
    row.className = "msg" + (mine ? " mine" : "");
    row.dataset.id = message.id;

    const bubble = document.createElement("div");
    bubble.className = "bubble";

    const text = document.createElement("span");
    text.className = "bubble-text";
    text.textContent = message.text;

    const meta = document.createElement("span");
    meta.className = "bubble-meta";
    const time = document.createElement("span");
    time.textContent = timeLabel(message.ts);
    meta.appendChild(time);

    if (mine) {
      const tick = icon(message.readAt ? "#i-check2" : "#i-check", message.readAt ? "read" : "");
      meta.appendChild(tick);
    }

    bubble.append(text, meta);
    row.appendChild(bubble);
    return row;
  }

  // --------------------------------------------------------------------- //
  // Escribir / enviar
  // --------------------------------------------------------------------- //

  function updateSendState() {
    el.btnSend.disabled = !el.messageInput.value.trim() || !state.activeId;
  }

  function resizeInput() {
    const node = el.messageInput;
    node.style.height = "auto";
    node.style.height = Math.min(node.scrollHeight, 124) + "px";
  }

  function submitMessage() {
    const text = el.messageInput.value.trim();
    if (!text || !state.activeId) return;
    if (!sendWS({ type: "send", chatId: state.activeId, text })) {
      toast("Sin conexión. Espera un momento…", "error");
      return;
    }
    el.messageInput.value = "";
    resizeInput();
    updateSendState();
    sendTyping(false);
    el.messageInput.focus({ preventScroll: true });
  }

  function sendTyping(value) {
    if (!state.activeId) return;
    const now = Date.now();
    if (value && now - state.lastTypingSent < 1200) return;
    if (!value && !state.lastTypingSent) return;
    state.lastTypingSent = value ? now : 0;
    sendWS({ type: "typing", chatId: state.activeId, typing: value });
  }

  // --------------------------------------------------------------------- //
  // Modales
  // --------------------------------------------------------------------- //

  function openNewModal() {
    el.newError.hidden = true;
    el.userQuery.value = "";
    el.userResults.replaceChildren();
    el.resultsHint.hidden = false;
    el.resultsHint.textContent = "Escribe al menos 2 letras.";
    el.myUsername.textContent = state.me ? `@${state.me.username}` : "@…";
    el.modalNew.hidden = false;
    setTimeout(() => el.userQuery.focus(), 60);
  }

  function renderUserResults(users) {
    el.userResults.replaceChildren();
    if (!users.length) {
      el.resultsHint.hidden = false;
      el.resultsHint.textContent = "No encontramos a nadie con ese usuario.";
      return;
    }
    el.resultsHint.hidden = true;
    users.forEach((user) => {
      const item = document.createElement("li");
      item.appendChild(avatarWithPresence(user.username, user.online));
      const copy = document.createElement("div");
      copy.className = "user-copy";
      const strong = document.createElement("strong");
      strong.textContent = user.username;
      const status = document.createElement("span");
      status.textContent = user.online ? "en línea" : "desconectado";
      copy.append(strong, status);
      item.appendChild(copy);
      item.appendChild(icon("#i-chevron"));
      item.addEventListener("click", () => startChat(user.username));
      el.userResults.appendChild(item);
    });
  }

  async function searchUsers() {
    const query = el.userQuery.value.trim();
    if (query.length < 2) {
      el.userResults.replaceChildren();
      el.resultsHint.hidden = false;
      el.resultsHint.textContent = "Escribe al menos 2 letras.";
      return;
    }
    try {
      const data = await api(`/api/users?q=${encodeURIComponent(query)}`);
      if (el.userQuery.value.trim() !== query) return;
      renderUserResults(Array.isArray(data.users) ? data.users : []);
    } catch (error) {
      el.newError.textContent = error.message;
      el.newError.hidden = false;
    }
  }

  function openInfo() {
    const chat = activeChat();
    if (!chat) return;
    paintAvatar(el.infoAvatar, chat.peer.username);
    el.infoName.textContent = chat.peer.username;
    el.infoUsername.textContent = `@${chat.peer.username}`;
    el.infoPeerName.textContent = chat.peer.username;
    renderInfoStatus();
    el.modalInfo.hidden = false;
  }

  function renderInfoStatus() {
    const chat = activeChat();
    if (!chat) return;
    if (chat.peer.online || state.online.has(chat.peer.id)) {
      el.infoStatus.textContent = "en línea";
    } else if (chat.peer.lastSeen) {
      el.infoStatus.textContent = "última vez " + lastSeenLabel(chat.peer.lastSeen);
    } else {
      el.infoStatus.textContent = "desconectado";
    }
  }

  function openServerModal() {
    if (!NATIVE) return;
    el.serverUrl.value = state.server || "";
    el.serverError.hidden = true;
    el.modalServer.hidden = false;
    setTimeout(() => el.serverUrl.focus(), 70);
  }

  function saveServer() {
    const url = normalizeServer(el.serverUrl.value);
    if (!url) {
      el.serverError.textContent = "Dirección no válida. Ejemplo: https://mi-chat.onrender.com";
      el.serverError.hidden = false;
      return;
    }
    state.server = url;
    localStorage.setItem(SERVER_KEY, url);
    el.modalServer.hidden = true;
    el.serverLabel.textContent = url;
    closeSocket();
    state.replaced = false;
    state.reconnectAttempt = 0;
    if (state.token) bootstrap();
    else showAuth();
  }

  function shareUser(username) {
    const url = `${publicBase()}/?u=${encodeURIComponent(username)}`;
    if (navigator.share) {
      navigator.share({
        title: "MovilChat",
        text: `Habla conmigo en MovilChat. Mi usuario es @${username}`,
        url,
      }).catch(() => {});
      return;
    }
    copyText(url).then((ok) => {
      toast(ok ? "Enlace copiado" : "No se pudo copiar", ok ? "success" : "error");
    });
  }

  // --------------------------------------------------------------------- //
  // Eventos
  // --------------------------------------------------------------------- //

  function bindEvents() {
    el.authForm.addEventListener("submit", submitAuth);

    $$(".tab").forEach((tab) => {
      tab.addEventListener("click", () => setAuthMode(tab.dataset.mode));
    });

    el.btnEye.addEventListener("click", () => {
      const visible = el.authPassword.type === "text";
      el.authPassword.type = visible ? "password" : "text";
      el.btnEye.querySelector("use").setAttribute("href", visible ? "#i-eye" : "#i-eye-off");
      el.btnEye.setAttribute("aria-label", visible ? "Mostrar contraseña" : "Ocultar contraseña");
    });

    el.btnNew.addEventListener("click", openNewModal);
    el.btnEmptyNew.addEventListener("click", openNewModal);
    el.btnPaneNew.addEventListener("click", openNewModal);

    el.btnMenu.addEventListener("click", (event) => {
      event.stopPropagation();
      el.menu.hidden = !el.menu.hidden;
    });

    el.menu.addEventListener("click", (event) => event.stopPropagation());

    document.addEventListener("click", () => {
      el.menu.hidden = true;
    });

    el.btnLogout.addEventListener("click", doLogout);

    el.btnCopyUser.addEventListener("click", async () => {
      if (!state.me) return;
      const ok = await copyText(`@${state.me.username}`);
      toast(ok ? "Usuario copiado" : "No se pudo copiar", ok ? "success" : "error");
    });

    el.btnCopyMyUser.addEventListener("click", async () => {
      if (!state.me) return;
      const ok = await copyText(`@${state.me.username}`);
      toast(ok ? "Usuario copiado" : "No se pudo copiar", ok ? "success" : "error");
    });

    el.searchChats.addEventListener("input", renderChatList);

    el.btnBack.addEventListener("click", closeChat);
    el.btnChatInfo.addEventListener("click", openInfo);

    el.btnCopyPeer.addEventListener("click", async () => {
      const chat = activeChat();
      if (!chat) return;
      const ok = await copyText(`@${chat.peer.username}`);
      toast(ok ? "Usuario copiado" : "No se pudo copiar", ok ? "success" : "error");
    });

    el.btnSharePeer.addEventListener("click", () => {
      const chat = activeChat();
      if (chat) shareUser(chat.peer.username);
    });

    el.composer.addEventListener("submit", (event) => {
      event.preventDefault();
      submitMessage();
    });

    el.messageInput.addEventListener("input", () => {
      resizeInput();
      updateSendState();
      if (el.messageInput.value.trim()) {
        sendTyping(true);
        clearTimeout(state.typingStop);
        state.typingStop = setTimeout(() => sendTyping(false), 2200);
      } else {
        sendTyping(false);
      }
    });

    el.messageInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        submitMessage();
      }
    });

    el.messageInput.addEventListener("blur", () => sendTyping(false));

    el.userQuery.addEventListener("input", () => {
      clearTimeout(state.userSearchTimer);
      state.userSearchTimer = setTimeout(searchUsers, 240);
    });

    el.userQuery.addEventListener("keydown", (event) => {
      if (event.key !== "Enter") return;
      event.preventDefault();
      const query = el.userQuery.value.trim();
      if (query) startChat(query);
    });

    $$("[data-close-modal]").forEach((button) => {
      button.addEventListener("click", () => {
        const modal = button.closest(".modal");
        if (modal) modal.hidden = true;
      });
    });

    $$(".modal").forEach((modal) => {
      modal.addEventListener("click", (event) => {
        if (event.target === modal) modal.hidden = true;
      });
    });

    document.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      el.menu.hidden = true;
      $$(".modal").forEach((modal) => { modal.hidden = true; });
    });

    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && state.activeId) {
        setUnread(state.activeId, 0);
        markRead(state.activeId);
        renderChatList();
        updateTitle();
      }
    });

    window.addEventListener("online", () => {
      if (!state.connected && state.token) {
        state.reconnectAttempt = 0;
        connect();
      }
    });

    if (NATIVE) {
      el.btnServer.hidden = false;
      el.btnServer.addEventListener("click", openServerModal);
      el.btnSaveServer.addEventListener("click", saveServer);
      el.serverUrl.addEventListener("keydown", (event) => {
        if (event.key === "Enter") saveServer();
      });
    }
  }

  function parseDeepLink() {
    const params = new URLSearchParams(location.search);
    const user = (params.get("u") || "").trim().replace(/^@/, "").slice(0, 20);
    if (user) {
      state.pendingUser = user;
      history.replaceState(null, "", location.pathname);
    }
  }

  function registerServiceWorker() {
    if (NATIVE) return;
    if (!("serviceWorker" in navigator) || !window.isSecureContext) return;
    navigator.serviceWorker.register("/sw.js").catch(() => { /* noop */ });
  }

  function init() {
    cacheElements();
    bindEvents();
    parseDeepLink();
    setAuthMode("login");
    updateSendState();
    resizeInput();

    if (NATIVE) {
      el.btnServer.hidden = false;
      el.serverLabel.textContent = state.server || "sin configurar";
    }

    if (state.token && !(NATIVE && !state.server)) {
      bootstrap();
    } else {
      showAuth();
      if (NATIVE && !state.server) openServerModal();
    }

    registerServiceWorker();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
