/* MovilChat · cliente web + app Android (Capacitor)
   WebSocket + salas privadas por código */
(() => {
  "use strict";

  const NATIVE = !!window.__MC_APP__;
  const SERVER_KEY = "movilchat.server";
  // mobile/build-www.mjs puede reemplazar esta línea con la URL pública.
  const DEFAULT_SERVER = "";

  const LS = {
    id: "movilchat.clientId",
    name: "movilchat.name",
    room: "movilchat.room",
  };

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function makeId() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return "mc-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
  }

  // -- servidor (solo app nativa) ---------------------------------------- //
  function serverBase() {
    return NATIVE ? state.server : "";
  }

  function apiUrl(path) {
    return serverBase() + path;
  }

  function publicBase() {
    return serverBase() || location.origin;
  }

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

  function socketUrl() {
    if (NATIVE) {
      if (!state.server) return null;
      try {
        const url = new URL(state.server);
        return `${url.protocol === "https:" ? "wss:" : "ws:"}//${url.host}/ws`;
      } catch (_) {
        return null;
      }
    }
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${location.host}/ws`;
  }

  // --------------------------------------------------------------------- //
  // Estado
  // --------------------------------------------------------------------- //

  const state = {
    server: NATIVE ? (localStorage.getItem(SERVER_KEY) || normalizeServer(DEFAULT_SERVER) || "") : "",
    clientId: localStorage.getItem(LS.id) || makeId(),
    name: localStorage.getItem(LS.name) || "",
    ws: null,
    connected: false,
    connecting: false,
    manualClose: false,
    replaced: false,
    reconnectAttempt: 0,
    reconnectTimer: null,
    heartbeat: null,
    screen: "home",
    room: null,
    lastRoom: localStorage.getItem(LS.room) || "",
    pendingCode: null,
    pendingCreate: false,
    unread: 0,
    typingHide: null,
    lastTypingSent: 0,
    typingStop: null,
    baseTitle: document.title,
  };

  localStorage.setItem(LS.id, state.clientId);
  if (!state.name) {
    state.name = `Invitado ${Math.floor(100 + Math.random() * 900)}`;
    localStorage.setItem(LS.name, state.name);
  }

  const el = {};

  function cacheElements() {
    const ids = [
      "screen-home", "screen-room",
      "conn", "conn-dot", "conn-text",
      "input-name", "btn-create", "btn-open-join", "btn-recent", "recent-code",
      "app-version",
      "room-code", "btn-back", "btn-copy-code", "btn-share",
      "peer-line", "peer-dot", "peer-text",
      "thread", "typing", "compose", "input-text", "btn-send",
      "toasts",
      "modal-join", "join-code", "join-error", "btn-do-join",
      "btn-server", "server-label",
      "modal-server", "server-url", "server-error", "btn-save-server",
    ];
    ids.forEach((id) => {
      el[id.replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = document.getElementById(id);
    });
  }

  // --------------------------------------------------------------------- //
  // Utilidades
  // --------------------------------------------------------------------- //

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
    }, 2600);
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

  function setConn(status) {
    state.connected = status === "online";
    el.conn.className = "conn " +
      (status === "online" ? "on" :
       status === "unset" || status === "replaced" ? "off" : "wait");
    el.connText.textContent =
      status === "online" ? "Conectado" :
      status === "replaced" ? "Abierto en otra pestaña" :
      status === "unset" ? "Configura el servidor" :
      status === "offline" ? "Sin conexión" : "Conectando…";
  }

  function showScreen(name) {
    state.screen = name;
    el.screenHome.classList.toggle("active", name === "home");
    el.screenRoom.classList.toggle("active", name === "room");
    if (name === "home") {
      updateRecent();
      if (state.unread) clearUnread();
    } else {
      requestAnimationFrame(() => el.inputText.focus({ preventScroll: true }));
    }
  }

  function updateRecent() {
    const code = state.lastRoom;
    el.btnRecent.hidden = !code || !!state.room;
    if (code) el.recentCode.textContent = code;
  }

  function clearUnread() {
    state.unread = 0;
    document.title = state.baseTitle;
  }

  // --------------------------------------------------------------------- //
  // WebSocket
  // --------------------------------------------------------------------- //

  function send(payload) {
    if (!state.ws || state.ws.readyState !== WebSocket.OPEN) {
      toast("Sin conexión. Espera un momento…", "error");
      return false;
    }
    try {
      state.ws.send(JSON.stringify(payload));
      return true;
    } catch (_) {
      return false;
    }
  }

  function connect() {
    if (state.connecting || state.replaced) return;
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
      ws.send(JSON.stringify({
        type: "hello",
        clientId: state.clientId,
        name: state.name,
      }));
      startHeartbeat();
    });

    ws.addEventListener("message", (event) => {
      let data;
      try { data = JSON.parse(event.data); } catch (_) { return; }
      if (data && typeof data === "object") handleMessage(data);
    });

    ws.addEventListener("close", (event) => {
      state.connecting = false;
      stopHeartbeat();
      if (state.manualClose) return;
      if (event.code === 4001) {
        state.replaced = true;
        setConn("replaced");
        toast("Abriste MovilChat en otra pestaña", "error");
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
    if (state.manualClose || state.replaced) return;
    if (NATIVE && !state.server) return;
    clearTimeout(state.reconnectTimer);
    const base = Math.min(800 * 2 ** state.reconnectAttempt, 10000);
    const delay = base + Math.floor(Math.random() * 350);
    state.reconnectAttempt += 1;
    state.reconnectTimer = setTimeout(connect, delay);
  }

  function startHeartbeat() {
    stopHeartbeat();
    state.heartbeat = setInterval(() => {
      send({ type: "ping", t: Date.now() });
    }, 20000);
  }

  function stopHeartbeat() {
    if (state.heartbeat) clearInterval(state.heartbeat);
    state.heartbeat = null;
  }

  // --------------------------------------------------------------------- //
  // Mensajes del servidor
  // --------------------------------------------------------------------- //

  function handleMessage(msg) {
    switch (msg.type) {
      case "welcome":
        if (msg.clientId && msg.clientId !== state.clientId) {
          state.clientId = msg.clientId;
          localStorage.setItem(LS.id, state.clientId);
        }
        if (msg.version) el.appVersion.textContent = msg.version;
        if (msg.name && !localStorage.getItem(LS.name)) {
          state.name = msg.name;
          el.inputName.value = msg.name;
        }
        setConn("online");
        if (state.room && !msg.room) {
          state.room = null;
          clearTyping();
          showScreen("home");
          updateRecent();
          toast("La sala se cerró por inactividad", "error");
        }
        if (state.pendingCode) {
          const code = state.pendingCode;
          state.pendingCode = null;
          joinRoom(code, true);
        } else if (state.pendingCreate) {
          state.pendingCreate = false;
          createRoom();
        }
        break;

      case "room":
        applyRoom(msg);
        break;

      case "message":
        onMessage(msg.message);
        break;

      case "typing":
        showTyping(msg.name, msg.typing);
        break;

      case "peer":
        if (state.room) {
          state.room.peerOnline = !!msg.connected;
          renderPeer();
          renderThread();
          toast(
            msg.connected ? "Tu amigo se conectó" : "Tu amigo se desconectó",
            msg.connected ? "success" : "error"
          );
        }
        break;

      case "left":
        state.room = null;
        showScreen("home");
        updateRecent();
        break;

      case "name_updated":
        break;

      case "pong":
        break;

      case "error":
        toast(msg.message || "Ocurrió un error", "error");
        if (!el.modalJoin.hidden) {
          el.joinError.textContent = msg.message || "No se pudo entrar.";
          el.joinError.hidden = false;
          el.btnDoJoin.disabled = false;
        }
        break;

      default:
        break;
    }
  }

  function applyRoom(msg) {
    el.modalJoin.hidden = true;
    el.btnDoJoin.disabled = false;
    el.joinError.hidden = true;
    const previous = state.room && state.room.code === msg.code ? state.room : null;
    state.room = {
      code: msg.code,
      messages: Array.isArray(msg.messages) ? msg.messages.slice() : [],
      peers: Array.isArray(msg.peers) ? msg.peers : [],
      peerOnline: !!msg.peerOnline,
    };
    state.lastRoom = msg.code;
    localStorage.setItem(LS.room, msg.code);
    el.roomCode.textContent = msg.code;

    if (!previous) {
      el.thread.innerHTML = "";
      showScreen("room");
    }
    renderPeer();
    renderThread();
    updateRecent();
  }

  function onMessage(message) {
    if (!message || !state.room) return;
    if (state.room.messages.some((m) => m.id === message.id)) return;
    const wasAtBottom = nearBottom();
    state.room.messages.push(message);
    appendMessage(message);
    if (message.fromId !== state.clientId) {
      vibrate(12);
      if (document.hidden) {
        state.unread += 1;
        document.title = `(${state.unread}) ${state.baseTitle}`;
      }
    }
    if (wasAtBottom || message.fromId === state.clientId) scrollToBottom();
    clearTyping();
  }

  // --------------------------------------------------------------------- //
  // Pintado
  // --------------------------------------------------------------------- //

  function nearBottom() {
    return el.thread.scrollHeight - el.thread.scrollTop - el.thread.clientHeight < 90;
  }

  function scrollToBottom() {
    requestAnimationFrame(() => {
      el.thread.scrollTop = el.thread.scrollHeight;
    });
  }

  function messageNode(message) {
    const mine = message.fromId === state.clientId;
    const item = document.createElement("li");
    item.className = "msg" + (mine ? " mine" : "");
    item.dataset.id = message.id;

    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = message.text;

    const meta = document.createElement("div");
    meta.className = "msg-meta";
    const author = document.createElement("span");
    author.className = "msg-author";
    author.textContent = mine ? "Tú" : message.from || "Amigo";
    const time = document.createElement("span");
    time.textContent = timeLabel(message.ts);
    meta.append(author, time);

    item.append(bubble, meta);
    return item;
  }

  function appendMessage(message) {
    const empty = el.thread.querySelector(".thread-empty");
    if (empty) empty.remove();
    el.thread.appendChild(messageNode(message));
  }

  function renderThread() {
    const room = state.room;
    if (!room) return;
    el.thread.replaceChildren();
    if (!room.messages.length) {
      el.thread.appendChild(emptyState());
      return;
    }
    const frag = document.createDocumentFragment();
    room.messages.forEach((m) => frag.appendChild(messageNode(m)));
    el.thread.appendChild(frag);
    scrollToBottom();
  }

  function emptyState() {
    const box = document.createElement("li");
    box.className = "thread-empty";
    if (state.room && state.room.peerOnline) {
      box.innerHTML = "<b>Ya estáis los dos.</b><br>Escribe el primer mensaje.";
      return box;
    }
    const code = document.createElement("span");
    code.className = "big";
    code.textContent = state.room ? state.room.code : "·····";
    box.append(code);
    const text = document.createElement("span");
    text.innerHTML =
      "Comparte este código con tu amigo.<br>Cuando entre, podréis hablar aquí.";
    box.append(text);
    return box;
  }

  function renderPeer() {
    const room = state.room;
    if (!room) return;
    const peerName = room.peers && room.peers[0];
    if (room.peerOnline) {
      el.peerLine.classList.add("online");
      el.peerText.textContent = peerName ? `${peerName} en línea` : "En línea";
    } else {
      el.peerLine.classList.remove("online");
      el.peerText.textContent = peerName
        ? `${peerName} no está conectado`
        : "Esperando a tu amigo…";
    }
    el.btnSend.disabled = false;
  }

  function showTyping(name, typing) {
    clearTimeout(state.typingHide);
    if (!typing) {
      el.typing.hidden = true;
      return;
    }
    el.typing.hidden = false;
    el.typing.textContent = `${name || "Tu amigo"} está escribiendo`;
    state.typingHide = setTimeout(() => { el.typing.hidden = true; }, 3200);
  }

  function clearTyping() {
    clearTimeout(state.typingHide);
    el.typing.hidden = true;
  }

  // --------------------------------------------------------------------- //
  // Acciones
  // --------------------------------------------------------------------- //

  function createRoom() {
    if (!send({ type: "create" })) return;
    el.btnCreate.disabled = true;
    setTimeout(() => { el.btnCreate.disabled = false; }, 1200);
  }

  function joinRoom(code, silent = false) {
    const clean = String(code || "").toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 5);
    if (clean.length !== 5) {
      if (!silent) {
        el.joinError.textContent = "El código debe tener 5 caracteres.";
        el.joinError.hidden = false;
      }
      return;
    }
    if (!send({ type: "join", code: clean })) return;
    if (!silent) el.btnDoJoin.disabled = true;
  }

  function submitMessage() {
    const text = el.inputText.value.trim();
    if (!text) return;
    if (!send({ type: "send", text })) return;
    el.inputText.value = "";
    resizeInput();
    sendTyping(false);
    el.inputText.focus({ preventScroll: true });
  }

  function sendTyping(value) {
    if (!state.room) return;
    const now = Date.now();
    if (value && now - state.lastTypingSent < 1200) return;
    if (!value && !state.lastTypingSent) return;
    state.lastTypingSent = value ? now : 0;
    send({ type: "typing", typing: value });
  }

  function resizeInput() {
    const node = el.inputText;
    node.style.height = "auto";
    node.style.height = Math.min(node.scrollHeight, 128) + "px";
  }

  function chatLink() {
    return state.room ? `${publicBase()}/?code=${state.room.code}` : publicBase();
  }

  async function copyCode() {
    const ok = await copyText(chatLink());
    toast(ok ? "Enlace copiado" : "No se pudo copiar", ok ? "success" : "error");
  }

  async function shareCode() {
    if (!state.room) return;
    const payload = {
      title: "MovilChat",
      text: `Hablemos por MovilChat. Código: ${state.room.code}`,
      url: chatLink(),
    };
    if (navigator.share) {
      try { await navigator.share(payload); return; } catch (_) { /* cancelado */ }
    }
    const ok = await copyText(payload.url);
    toast(ok ? "Enlace copiado" : "No se pudo copiar", ok ? "success" : "error");
  }

  function leaveRoom() {
    if (state.room) send({ type: "leave" });
    state.room = null;
    clearTyping();
    showScreen("home");
    updateRecent();
  }

  // -- servidor (app Android) -------------------------------------------- //
  function openServerModal() {
    if (!NATIVE) return;
    el.serverUrl.value = state.server || "";
    el.serverError.hidden = true;
    el.modalServer.hidden = false;
    setTimeout(() => el.serverUrl.focus(), 80);
  }

  function submitServer() {
    const url = normalizeServer(el.serverUrl.value);
    if (!url) {
      el.serverError.textContent =
        "Dirección no válida. Ejemplo: https://mi-chat.onrender.com";
      el.serverError.hidden = false;
      return;
    }
    state.server = url;
    localStorage.setItem(SERVER_KEY, url);
    el.modalServer.hidden = true;
    el.serverLabel.textContent = url;
    state.replaced = false;
    state.reconnectAttempt = 0;
    clearTimeout(state.reconnectTimer);
    if (state.ws) {
      state.manualClose = true;
      try { state.ws.close(); } catch (_) { /* noop */ }
      state.ws = null;
    }
    connect();
  }

  // --------------------------------------------------------------------- //
  // Eventos
  // --------------------------------------------------------------------- //

  function bindEvents() {
    el.inputName.addEventListener("input", () => {
      const value = el.inputName.value.slice(0, 16);
      state.name = value;
      localStorage.setItem(LS.name, value);
      clearTimeout(bindEvents._timer);
      bindEvents._timer = setTimeout(() => {
        if (value.trim()) send({ type: "set_name", name: value.trim() });
      }, 600);
    });
    el.inputName.addEventListener("blur", () => {
      if (!el.inputName.value.trim()) {
        state.name = "Invitado";
        el.inputName.value = state.name;
        localStorage.setItem(LS.name, state.name);
      }
    });

    el.btnCreate.addEventListener("click", createRoom);

    el.btnOpenJoin.addEventListener("click", () => {
      el.joinCode.value = "";
      el.joinError.hidden = true;
      el.btnDoJoin.disabled = false;
      el.modalJoin.hidden = false;
      setTimeout(() => el.joinCode.focus(), 80);
    });

    el.btnDoJoin.addEventListener("click", () => joinRoom(el.joinCode.value));

    el.joinCode.addEventListener("input", () => {
      el.joinCode.value = el.joinCode.value
        .toUpperCase()
        .replace(/[^A-Z0-9]/g, "")
        .slice(0, 5);
      el.joinError.hidden = true;
    });

    el.joinCode.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        joinRoom(el.joinCode.value);
      }
    });

    el.btnRecent.addEventListener("click", () => joinRoom(state.lastRoom));

    el.btnBack.addEventListener("click", leaveRoom);
    el.btnCopyCode.addEventListener("click", copyCode);
    el.btnShare.addEventListener("click", shareCode);

    el.compose.addEventListener("submit", (event) => {
      event.preventDefault();
      submitMessage();
    });

    el.inputText.addEventListener("input", () => {
      resizeInput();
      const hasText = !!el.inputText.value.trim();
      if (hasText) {
        sendTyping(true);
        clearTimeout(state.typingStop);
        state.typingStop = setTimeout(() => sendTyping(false), 2200);
      } else {
        sendTyping(false);
      }
    });

    el.inputText.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        submitMessage();
      }
    });

    el.inputText.addEventListener("blur", () => sendTyping(false));

    $$("[data-close-modal]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const modal = btn.closest(".modal");
        if (modal) modal.hidden = true;
      });
    });

    $$(".modal").forEach((modal) => {
      modal.addEventListener("click", (event) => {
        if (event.target === modal) modal.hidden = true;
      });
    });

    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) clearUnread();
    });

    window.addEventListener("online", () => {
      if (!state.connected) {
        state.reconnectAttempt = 0;
        connect();
      }
    });

    if (NATIVE) {
      el.btnServer.hidden = false;
      el.btnServer.addEventListener("click", openServerModal);
      el.btnSaveServer.addEventListener("click", submitServer);
      el.serverUrl.addEventListener("keydown", (event) => {
        if (event.key === "Enter") submitServer();
      });
    }
  }

  function parseDeepLink() {
    const params = new URLSearchParams(location.search);
    const code = (params.get("code") || "").toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 5);
    if (code.length === 5) {
      state.pendingCode = code;
      el.joinCode.value = code;
      history.replaceState(null, "", location.pathname);
    } else if (params.has("new")) {
      state.pendingCreate = true;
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
    el.inputName.value = state.name;
    bindEvents();
    parseDeepLink();
    updateRecent();
    resizeInput();

    if (NATIVE) {
      el.serverLabel.textContent = state.server || "sin configurar";
    }

    if (NATIVE && !state.server) {
      setConn("unset");
      openServerModal();
    } else {
      connect();
    }

    registerServiceWorker();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
