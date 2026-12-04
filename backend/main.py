"""MovilChat — chat privado con cuentas, estilo WhatsApp.

- Registro e inicio de sesión con usuario y contraseña.
- Chats privados de dos personas (se abren por nombre de usuario).
- Mensajes en tiempo real por WebSocket, historial y confirmaciones de leído.
- Presencia (en línea / última vez) e indicador de "escribiendo…".
- Base de datos: SQLite en local, PostgreSQL en producción.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from . import db, security

VERSION = "2.0.0"

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
STATIC_DIR = FRONTEND_DIR / "static"
INDEX_FILE = FRONTEND_DIR / "index.html"

MAX_USERNAME_LEN = 20
MIN_USERNAME_LEN = 3
MIN_PASSWORD_LEN = 6
MAX_PASSWORD_LEN = 128
MAX_TEXT_LEN = 2000
HISTORY_LIMIT = 300
MAX_CHAT_MESSAGES = 5000

USERNAME_RE = re.compile(r"^[\w.\-]{3,20}$", re.UNICODE)
CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


# --------------------------------------------------------------------------- #
# Utilidades
# --------------------------------------------------------------------------- #


def clean_username(value: Any) -> str:
    text = str(value or "").strip()
    return text[:MAX_USERNAME_LEN]


def valid_username(text: str) -> bool:
    return bool(USERNAME_RE.match(text))


def clean_text(value: Any) -> str:
    text = CONTROL_RE.sub("", str(value or "")).replace("\r\n", "\n").strip()
    return text[:MAX_TEXT_LEN]


def user_payload(row: Any) -> dict:
    return {
        "id": row.id,
        "username": row.username,
        "createdAt": row.created_at,
        "lastSeen": row.last_seen,
    }


def message_payload(row: Any) -> dict:
    return {
        "id": row.id,
        "chatId": row.chat_id,
        "fromId": row.sender_id,
        "text": row.text,
        "ts": row.created_at,
        "readAt": row.read_at,
    }


def find_user(conn, user_id: str):
    return conn.execute(select(db.users).where(db.users.c.id == user_id)).first()


def find_user_by_name(conn, username: str):
    return conn.execute(
        select(db.users).where(db.users.c.username_lower == username.lower())
    ).first()


def load_session(conn, token: str):
    if not token:
        return None
    return conn.execute(
        select(db.users)
        .select_from(
            db.sessions.join(db.users, db.sessions.c.user_id == db.users.c.id)
        )
        .where(db.sessions.c.token == token)
    ).first()


def peer_id_of(chat: Any, viewer_id: str) -> str:
    return chat.user_b if chat.user_a == viewer_id else chat.user_a


def peer_ids(conn, user_id: str) -> List[str]:
    rows = conn.execute(
        select(db.chats.c.user_a, db.chats.c.user_b).where(
            or_(db.chats.c.user_a == user_id, db.chats.c.user_b == user_id)
        )
    ).all()
    out: List[str] = []
    for chat in rows:
        out.append(chat.user_b if chat.user_a == user_id else chat.user_a)
    return out


def ensure_membership(conn, chat_id: str, user_id: str):
    chat = conn.execute(select(db.chats).where(db.chats.c.id == chat_id)).first()
    if chat is None:
        raise HTTPException(status_code=404, detail="Ese chat no existe.")
    if user_id not in (chat.user_a, chat.user_b):
        raise HTTPException(status_code=403, detail="No tienes acceso a ese chat.")
    return chat


def get_or_create_chat(conn, me: str, other: str):
    a, b = sorted((me, other))
    chat = conn.execute(
        select(db.chats).where(db.chats.c.user_a == a, db.chats.c.user_b == b)
    ).first()
    if chat is not None:
        return chat, False
    chat_id = db.new_id()
    now = db.now()
    conn.execute(
        db.chats.insert().values(
            id=chat_id, user_a=a, user_b=b, created_at=now, last_at=now
        )
    )
    chat = conn.execute(select(db.chats).where(db.chats.c.id == chat_id)).one()
    return chat, True


def chat_summary(conn, chat: Any, viewer_id: str) -> dict:
    peer_id = peer_id_of(chat, viewer_id)
    peer = find_user(conn, peer_id)
    last = conn.execute(
        select(db.messages)
        .where(db.messages.c.chat_id == chat.id)
        .order_by(db.messages.c.created_at.desc(), db.messages.c.id.desc())
        .limit(1)
    ).first()
    unread = conn.execute(
        select(func.count())
        .select_from(db.messages)
        .where(
            db.messages.c.chat_id == chat.id,
            db.messages.c.sender_id != viewer_id,
            db.messages.c.read_at.is_(None),
        )
    ).scalar_one()
    return {
        "id": chat.id,
        "peer": {
            "id": peer.id if peer else peer_id,
            "username": peer.username if peer else "Desconocido",
            "online": realtime.is_online(peer.id) if peer else False,
            "lastSeen": peer.last_seen if peer else None,
        },
        "last": None
        if last is None
        else {
            "text": last.text,
            "ts": last.created_at,
            "fromMe": last.sender_id == viewer_id,
            "readAt": last.read_at,
        },
        "unread": int(unread),
        "createdAt": chat.created_at,
        "lastAt": chat.last_at,
    }


def chat_summaries(conn, user_id: str) -> List[dict]:
    chats = conn.execute(
        select(db.chats)
        .where(or_(db.chats.c.user_a == user_id, db.chats.c.user_b == user_id))
        .order_by(db.chats.c.last_at.desc())
    ).all()
    return [chat_summary(conn, chat, user_id) for chat in chats]


def mark_chat_read(conn, chat_id: str, user_id: str) -> tuple[int, float]:
    at = db.now()
    result = conn.execute(
        update(db.messages)
        .where(
            db.messages.c.chat_id == chat_id,
            db.messages.c.sender_id != user_id,
            db.messages.c.read_at.is_(None),
        )
        .values(read_at=at)
    )
    return int(result.rowcount or 0), at


def user_online_ids(user_id: str, conn) -> List[str]:
    return [uid for uid in peer_ids(conn, user_id) if realtime.is_online(uid)]


# --------------------------------------------------------------------------- #
# Presencia y WebSocket
# --------------------------------------------------------------------------- #


class Realtime:
    """Sockets abiertos por usuario (varias pestañas o dispositivos)."""

    def __init__(self) -> None:
        self.sockets: Dict[str, Set[WebSocket]] = {}

    def add(self, user_id: str, ws: WebSocket) -> None:
        self.sockets.setdefault(user_id, set()).add(ws)

    def remove(self, user_id: str, ws: WebSocket) -> None:
        group = self.sockets.get(user_id)
        if not group:
            return
        group.discard(ws)
        if not group:
            self.sockets.pop(user_id, None)

    def is_online(self, user_id: str) -> bool:
        return bool(self.sockets.get(user_id))

    async def send(self, user_id: str, payload: dict) -> None:
        text = json.dumps(payload, ensure_ascii=False)
        for ws in list(self.sockets.get(user_id, ())):
            try:
                await ws.send_text(text)
            except Exception:
                pass

    async def broadcast(self, user_ids: Iterable[str], payload: dict) -> None:
        for uid in set(user_ids):
            await self.send(uid, payload)


realtime = Realtime()


# --------------------------------------------------------------------------- #
# Modelos de entrada
# --------------------------------------------------------------------------- #


class Credentials(BaseModel):
    username: str = ""
    password: str = ""


class NewChatBody(BaseModel):
    username: str = ""


# --------------------------------------------------------------------------- #
# App
# --------------------------------------------------------------------------- #


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()
    yield


app = FastAPI(title="MovilChat", version=VERSION, docs_url=None, redoc_url=None, lifespan=lifespan)

# La app Android carga desde https://localhost y habla con este servidor.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def base_url_for(request: Request) -> str:
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = request.headers.get("x-forwarded-host") or request.url.netloc
    return f"{proto}://{host}"


def token_from_request(request: Request) -> str:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return ""


def require_user(request: Request):
    token = token_from_request(request)
    with db.engine.begin() as conn:
        user = load_session(conn, token)
    if user is None:
        raise HTTPException(status_code=401, detail="Tu sesión caducó. Vuelve a entrar.")
    return user


# ------------------------------- archivos ---------------------------------- #


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(INDEX_FILE, headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest")
async def manifest() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "manifest.webmanifest",
        media_type="application/manifest+json",
        headers={"Cache-Control": "no-cache"},
    )


@app.get("/sw.js")
async def service_worker() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "sw.js",
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
    )


@app.get("/offline.html")
async def offline() -> FileResponse:
    return FileResponse(STATIC_DIR / "offline.html", media_type="text/html")


@app.get("/favicon.ico")
async def favicon() -> FileResponse:
    return FileResponse(STATIC_DIR / "icons" / "favicon-32.png", media_type="image/png")


# --------------------------------- cuenta ---------------------------------- #


@app.post("/api/register")
def api_register(body: Credentials) -> dict:
    username = clean_username(body.username)
    password = body.password or ""
    if not valid_username(username):
        raise HTTPException(
            status_code=400,
            detail="El usuario debe tener entre 3 y 20 caracteres (letras, números, punto, guion o _).",
        )
    if len(password) < MIN_PASSWORD_LEN:
        raise HTTPException(
            status_code=400,
            detail=f"La contraseña debe tener al menos {MIN_PASSWORD_LEN} caracteres.",
        )
    if len(password) > MAX_PASSWORD_LEN:
        raise HTTPException(status_code=400, detail="La contraseña es demasiado larga.")

    now = db.now()
    uid = db.new_id()
    token = security.new_token()
    try:
        with db.engine.begin() as conn:
            conn.execute(
                db.users.insert().values(
                    id=uid,
                    username=username,
                    username_lower=username.lower(),
                    password=security.hash_password(password),
                    created_at=now,
                    last_seen=now,
                )
            )
            conn.execute(
                db.sessions.insert().values(token=token, user_id=uid, created_at=now)
            )
    except IntegrityError:
        raise HTTPException(status_code=409, detail="Ese usuario ya existe. Elige otro.")

    return {
        "token": token,
        "user": {"id": uid, "username": username, "createdAt": now, "lastSeen": now},
    }


@app.post("/api/login")
def api_login(body: Credentials) -> dict:
    username = clean_username(body.username)
    password = body.password or ""
    if not username or not password:
        raise HTTPException(status_code=400, detail="Escribe tu usuario y tu contraseña.")

    with db.engine.begin() as conn:
        user = find_user_by_name(conn, username)
        if user is None or not security.verify_password(password, user.password):
            raise HTTPException(status_code=401, detail="Usuario o contraseña incorrectos.")
        token = security.new_token()
        conn.execute(
            db.sessions.insert().values(token=token, user_id=user.id, created_at=db.now())
        )
        conn.execute(
            update(db.users).where(db.users.c.id == user.id).values(last_seen=db.now())
        )
        user = find_user(conn, user.id)

    return {"token": token, "user": user_payload(user)}


@app.post("/api/logout")
def api_logout(request: Request) -> dict:
    token = token_from_request(request)
    if token:
        with db.engine.begin() as conn:
            conn.execute(delete(db.sessions).where(db.sessions.c.token == token))
    return {"ok": True}


@app.get("/api/me")
def api_me(request: Request) -> dict:
    return {"user": user_payload(require_user(request))}


# --------------------------------- usuarios -------------------------------- #


@app.get("/api/users")
def api_users(request: Request, q: str = "") -> dict:
    me = require_user(request)
    query = clean_username(q)
    if len(query) < 2:
        return {"users": []}
    like = f"%{query.lower()}%"
    with db.engine.begin() as conn:
        rows = conn.execute(
            select(db.users)
            .where(
                db.users.c.id != me.id,
                db.users.c.username_lower.like(like),
            )
            .order_by(db.users.c.username_lower)
            .limit(20)
        ).all()
        users = [
            {
                "id": row.id,
                "username": row.username,
                "online": realtime.is_online(row.id),
                "lastSeen": row.last_seen,
            }
            for row in rows
        ]
    return {"users": users}


# ---------------------------------- chats ---------------------------------- #


@app.get("/api/chats")
def api_chats(request: Request) -> dict:
    me = require_user(request)
    with db.engine.begin() as conn:
        return {"chats": chat_summaries(conn, me.id)}


@app.post("/api/chats")
async def api_open_chat(request: Request, body: NewChatBody) -> dict:
    me = require_user(request)
    username = clean_username(body.username)
    if not username:
        raise HTTPException(status_code=400, detail="Escribe el usuario de la otra persona.")

    with db.engine.begin() as conn:
        other = find_user_by_name(conn, username)
        if other is None:
            raise HTTPException(status_code=404, detail="Ese usuario no existe.")
        if other.id == me.id:
            raise HTTPException(status_code=400, detail="No puedes abrir un chat contigo.")
        chat, created = get_or_create_chat(conn, me.id, other.id)
        summary = chat_summary(conn, chat, me.id)
        peer_summary = chat_summary(conn, chat, other.id) if created else None

    if created and peer_summary:
        await realtime.send(other.id, {"type": "chat", "chat": peer_summary})

    return {"chat": summary}


@app.get("/api/chats/{chat_id}/messages")
def api_messages(request: Request, chat_id: str) -> dict:
    me = require_user(request)
    with db.engine.begin() as conn:
        chat = ensure_membership(conn, chat_id, me.id)
        rows = conn.execute(
            select(db.messages)
            .where(db.messages.c.chat_id == chat_id)
            .order_by(db.messages.c.created_at.desc(), db.messages.c.id.desc())
            .limit(HISTORY_LIMIT)
        ).all()
        rows = list(reversed(rows))
        summary = chat_summary(conn, chat, me.id)
    return {
        "chat": summary,
        "messages": [message_payload(row) for row in rows],
    }


@app.post("/api/chats/{chat_id}/read")
async def api_read(request: Request, chat_id: str) -> dict:
    me = require_user(request)
    with db.engine.begin() as conn:
        ensure_membership(conn, chat_id, me.id)
        count, at = mark_chat_read(conn, chat_id, me.id)
        chat = conn.execute(select(db.chats).where(db.chats.c.id == chat_id)).one()
        notify = peer_id_of(chat, me.id)
    if count:
        await realtime.send(
            notify,
            {"type": "read", "chatId": chat_id, "userId": me.id, "at": at},
        )
    return {"ok": True, "at": at, "count": count}


# ---------------------------------- salud ---------------------------------- #


@app.get("/api/config")
async def api_config(request: Request) -> dict:
    primary = base_url_for(request)
    return {
        "version": VERSION,
        "primaryUrl": primary,
        "secure": primary.startswith("https://"),
        "installable": primary.startswith("https://")
        or primary.startswith("http://localhost")
        or primary.startswith("http://127.0.0.1"),
    }


@app.get("/api/stats")
async def api_stats() -> dict:
    with db.engine.begin() as conn:
        users = conn.execute(select(func.count()).select_from(db.users)).scalar_one()
        chats = conn.execute(select(func.count()).select_from(db.chats)).scalar_one()
        messages = conn.execute(select(func.count()).select_from(db.messages)).scalar_one()
    return {
        "online": len(realtime.sockets),
        "users": int(users),
        "chats": int(chats),
        "messages": int(messages),
    }


@app.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok", "version": VERSION}


# -------------------------------- WebSocket -------------------------------- #


async def deliver_message(conn, chat: Any, sender_id: str, text: str) -> dict:
    now = db.now()
    message_id = db.new_id()
    conn.execute(
        db.messages.insert().values(
            id=message_id,
            chat_id=chat.id,
            sender_id=sender_id,
            text=text,
            created_at=now,
            read_at=None,
        )
    )
    conn.execute(update(db.chats).where(db.chats.c.id == chat.id).values(last_at=now))
    row = conn.execute(select(db.messages).where(db.messages.c.id == message_id)).one()
    return message_payload(row)


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket, token: str = "") -> None:
    with db.engine.begin() as conn:
        user = load_session(conn, token)

    if user is None:
        await websocket.close(code=4401)
        return

    await websocket.accept()
    uid = user.id
    first_connection = not realtime.is_online(uid)
    realtime.add(uid, websocket)

    with db.engine.begin() as conn:
        conn.execute(update(db.users).where(db.users.c.id == uid).values(last_seen=db.now()))
        online = user_online_ids(uid, conn)

    await realtime.send(
        uid,
        {
            "type": "ready",
            "user": user_payload(user),
            "online": online,
        },
    )

    if first_connection:
        with db.engine.begin() as conn:
            peers = peer_ids(conn, uid)
        await realtime.broadcast(
            peers,
            {"type": "presence", "userId": uid, "online": True, "lastSeen": db.now()},
        )

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                data = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                continue
            if not isinstance(data, dict):
                continue

            kind = data.get("type")
            try:
                if kind == "ping":
                    await realtime.send(uid, {"type": "pong", "t": data.get("t")})
                    continue

                if kind == "send":
                    chat_id = str(data.get("chatId") or "")
                    text = clean_text(data.get("text"))
                    if not text:
                        continue
                    with db.engine.begin() as conn:
                        chat = ensure_membership(conn, chat_id, uid)
                        message = await deliver_message(conn, chat, uid, text)
                        recipients = [chat.user_a, chat.user_b]
                        payloads = {
                            recipient: chat_summary(conn, chat, recipient)
                            for recipient in recipients
                        }
                    for recipient in recipients:
                        await realtime.send(
                            recipient,
                            {
                                "type": "message",
                                "message": message,
                                "chat": payloads[recipient],
                            },
                        )

                elif kind == "typing":
                    chat_id = str(data.get("chatId") or "")
                    with db.engine.begin() as conn:
                        chat = ensure_membership(conn, chat_id, uid)
                        other = peer_id_of(chat, uid)
                    await realtime.send(
                        other,
                        {
                            "type": "typing",
                            "chatId": chat_id,
                            "fromId": uid,
                            "typing": bool(data.get("typing")),
                        },
                    )

                elif kind == "read":
                    chat_id = str(data.get("chatId") or "")
                    with db.engine.begin() as conn:
                        chat = ensure_membership(conn, chat_id, uid)
                        count, at = mark_chat_read(conn, chat_id, uid)
                        other = peer_id_of(chat, uid)
                    if count:
                        await realtime.send(
                            other,
                            {"type": "read", "chatId": chat_id, "userId": uid, "at": at},
                        )
                        await realtime.send(
                            uid,
                            {"type": "read_ack", "chatId": chat_id, "at": at},
                        )

            except HTTPException as exc:
                await realtime.send(
                    uid, {"type": "error", "message": str(exc.detail)}
                )
            except Exception:
                await realtime.send(
                    uid, {"type": "error", "message": "No se pudo completar la acción."}
                )

    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        realtime.remove(uid, websocket)
        if not realtime.is_online(uid):
            left_at = db.now()
            with db.engine.begin() as conn:
                conn.execute(
                    update(db.users).where(db.users.c.id == uid).values(last_seen=left_at)
                )
                peers = peer_ids(conn, uid)
            await realtime.broadcast(
                peers,
                {"type": "presence", "userId": uid, "online": False, "lastSeen": left_at},
            )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
