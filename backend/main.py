"""MovilChat — chat privado por WebSocket.

- Salas privadas de 2 personas con código de 5 caracteres.
- Historial para quien entra después y para reconexiones.
- Indicador de "escribiendo…", avisos de conexión y reconexión con gracia.
- Sin cuentas ni base de datos: todo en memoria.
"""
from __future__ import annotations

import asyncio
import json
import os
import random
import re
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

VERSION = "1.0.0"

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
STATIC_DIR = FRONTEND_DIR / "static"
INDEX_FILE = FRONTEND_DIR / "index.html"

MAX_NAME_LEN = 16
MAX_TEXT_LEN = 500
HISTORY = 200
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
# Segundos que se conserva la plaza de alguien que perdió la conexión
# (pantalla apagada, cambio de red…).
GRACE_SECONDS = 90
ROOM_TTL_SECONDS = 6 * 60 * 60

NAME_RE = re.compile(r"[\x00-\x1f\x7f]")
TEXT_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_name(value: Any, fallback: str) -> str:
    text = NAME_RE.sub("", str(value or "")).strip()
    return text[:MAX_NAME_LEN] or fallback


def clean_text(value: Any) -> str:
    text = TEXT_RE.sub("", str(value or "")).replace("\r\n", "\n").strip()
    return text[:MAX_TEXT_LEN]


def clean_code(value: Any) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())[:5]


def clean_client_id(value: Any) -> str:
    text = re.sub(r"[^A-Za-z0-9_-]", "", str(value or ""))[:64]
    return text or f"anon-{uuid.uuid4().hex[:12]}"


# --------------------------------------------------------------------------- #
# Modelos
# --------------------------------------------------------------------------- #


@dataclass
class Client:
    id: str
    ws: Optional[WebSocket] = None
    name: str = "Invitado"
    room_code: Optional[str] = None
    connected: bool = True
    last_seen: float = field(default_factory=time.time)
    typing: bool = False


@dataclass
class Room:
    code: str
    members: List[str] = field(default_factory=list)
    messages: deque = field(default_factory=lambda: deque(maxlen=HISTORY))
    created: float = field(default_factory=time.time)
    last_active: float = field(default_factory=time.time)
    expire_tasks: Dict[str, asyncio.Task] = field(default_factory=dict)


class ChatError(Exception):
    """Error legible que se devuelve al cliente."""


# --------------------------------------------------------------------------- #
# Gestor del chat
# --------------------------------------------------------------------------- #


class Manager:
    def __init__(self) -> None:
        self.clients: Dict[str, Client] = {}
        self.rooms: Dict[str, Room] = {}

    # -- infraestructura --------------------------------------------------- #
    @staticmethod
    async def send(client: Client, payload: dict) -> None:
        if not client.ws:
            return
        try:
            await client.ws.send_text(json.dumps(payload, ensure_ascii=False))
        except Exception:
            pass

    async def send_error(self, client: Client, message: str) -> None:
        await self.send(client, {"type": "error", "message": message})

    def new_code(self) -> str:
        for _ in range(80):
            code = "".join(random.choice(CODE_ALPHABET) for _ in range(5))
            if code not in self.rooms:
                return code
        raise ChatError("No se pudo crear el chat. Inténtalo otra vez.")

    def purge_rooms(self) -> None:
        now = time.time()
        for code, room in list(self.rooms.items()):
            online = any(
                self.clients.get(m) and self.clients[m].connected for m in room.members
            )
            if not online and now - room.last_active > ROOM_TTL_SECONDS:
                self._drop_room(room)

    def _drop_room(self, room: Room) -> None:
        for task in room.expire_tasks.values():
            task.cancel()
        room.expire_tasks.clear()
        self.rooms.pop(room.code, None)

    # -- vistas ------------------------------------------------------------ #
    def room_payload(self, room: Room, viewer_id: str) -> dict:
        peers = [
            self.clients[m].name
            for m in room.members
            if m != viewer_id and m in self.clients
        ]
        peer_online = any(
            self.clients[m].connected
            for m in room.members
            if m != viewer_id and m in self.clients
        )
        return {
            "type": "room",
            "code": room.code,
            "messages": list(room.messages),
            "peers": peers,
            "peerOnline": peer_online,
            "maxMembers": 2,
        }

    async def send_room(self, room: Room, event: str = "update") -> None:
        for member_id in list(room.members):
            member = self.clients.get(member_id)
            if member and member.connected:
                payload = self.room_payload(room, member_id)
                payload["event"] = event
                await self.send(member, payload)

    async def notify_peer(self, room: Room, client_id: str, connected: bool) -> None:
        for member_id in list(room.members):
            if member_id == client_id:
                continue
            member = self.clients.get(member_id)
            if member and member.connected:
                await self.send(member, {"type": "peer", "connected": connected})

    # -- conexión ---------------------------------------------------------- #
    async def hello(self, ws: WebSocket, raw_id: Any, raw_name: Any) -> Client:
        cid = clean_client_id(raw_id)
        display = clean_name(raw_name, f"Invitado{random.randint(100, 999)}")

        client = self.clients.get(cid)
        if client is None:
            client = Client(id=cid, name=display)
            self.clients[cid] = client
        else:
            old = client.ws
            if old is not None and old is not ws:
                try:
                    await old.close(code=4001)
                except Exception:
                    pass
            client.name = display

        client.ws = ws
        client.connected = True
        client.last_seen = time.time()

        await self.send(client, {
            "type": "welcome",
            "clientId": cid,
            "name": client.name,
            "version": VERSION,
            "room": client.room_code,
        })

        # Volver a la sala tras una reconexión (pantalla apagada, red móvil…).
        room = self.rooms.get(client.room_code or "")
        if room and cid in room.members:
            task = room.expire_tasks.pop(cid, None)
            if task:
                task.cancel()
            room.last_active = time.time()
            await self.send_room(room, "resume")
            await self.notify_peer(room, cid, True)
        else:
            client.room_code = None

        return client

    def disconnect(self, ws: WebSocket) -> None:
        client = next((c for c in self.clients.values() if c.ws is ws), None)
        if client is None or client.ws is not ws:
            return
        client.ws = None
        client.connected = False
        client.last_seen = time.time()
        client.typing = False

        room = self.rooms.get(client.room_code or "")
        if room and client.id in room.members:
            room.last_active = time.time()
            asyncio.create_task(self.notify_peer(room, client.id, False))
            asyncio.create_task(self._expire_member(room.code, client.id))

    async def _expire_member(self, code: str, client_id: str) -> None:
        """Tras la gracia, libera la plaza y avisa al otro."""
        try:
            await asyncio.sleep(GRACE_SECONDS)
        except asyncio.CancelledError:
            return
        room = self.rooms.get(code)
        if room is None or client_id not in room.members:
            return
        client = self.clients.get(client_id)
        if client and client.connected:
            return
        room.members.remove(client_id)
        room.expire_tasks.pop(client_id, None)
        if client:
            client.room_code = None
        if not room.members:
            self._drop_room(room)
            return
        room.last_active = time.time()
        await self.send_room(room, "peer_left")

    # -- acciones ---------------------------------------------------------- #
    async def create_room(self, client: Client) -> None:
        self.purge_rooms()
        await self.leave_room(client, notify=False)
        code = self.new_code()
        room = Room(code=code, members=[client.id])
        self.rooms[code] = room
        client.room_code = code
        await self.send_room(room, "created")

    async def join_room(self, client: Client, raw_code: Any) -> None:
        code = clean_code(raw_code)
        if len(code) != 5:
            raise ChatError("El código debe tener 5 caracteres.")
        self.purge_rooms()
        room = self.rooms.get(code)
        if room is None:
            raise ChatError("Ese chat no existe o ya caducó. Pide un código nuevo.")
        if client.id not in room.members:
            if len(room.members) >= 2:
                raise ChatError("Ese chat ya tiene dos personas.")
            await self.leave_room(client, notify=False)
            room.members.append(client.id)
        client.room_code = code
        room.last_active = time.time()
        task = room.expire_tasks.pop(client.id, None)
        if task:
            task.cancel()
        await self.send_room(room, "joined")
        await self.notify_peer(room, client.id, True)

    async def leave_room(self, client: Client, notify: bool = True) -> None:
        code = client.room_code
        client.room_code = None
        client.typing = False
        room = self.rooms.get(code or "")
        if room is None:
            if notify:
                await self.send(client, {"type": "left"})
            return
        if client.id in room.members:
            room.members.remove(client.id)
        task = room.expire_tasks.pop(client.id, None)
        if task:
            task.cancel()
        if notify:
            await self.send(client, {"type": "left"})
        if not room.members:
            self._drop_room(room)
        else:
            room.last_active = time.time()
            await self.send_room(room, "peer_left")

    async def send_message(self, client: Client, raw_text: Any) -> None:
        room = self.rooms.get(client.room_code or "")
        if room is None or client.id not in room.members:
            raise ChatError("No estás dentro de un chat.")
        text = clean_text(raw_text)
        if not text:
            return
        message = {
            "id": uuid.uuid4().hex[:12],
            "fromId": client.id,
            "from": client.name,
            "text": text,
            "ts": time.time(),
        }
        room.messages.append(message)
        room.last_active = time.time()
        client.typing = False
        for member_id in list(room.members):
            member = self.clients.get(member_id)
            if member and member.connected:
                await self.send(member, {"type": "message", "message": message})

    async def set_typing(self, client: Client, value: Any) -> None:
        room = self.rooms.get(client.room_code or "")
        if room is None or client.id not in room.members:
            return
        typing = bool(value)
        if typing == client.typing:
            return
        client.typing = typing
        for member_id in list(room.members):
            if member_id == client.id:
                continue
            member = self.clients.get(member_id)
            if member and member.connected:
                await self.send(member, {
                    "type": "typing",
                    "name": client.name,
                    "typing": typing,
                })


manager = Manager()


# --------------------------------------------------------------------------- #
# App
# --------------------------------------------------------------------------- #

app = FastAPI(title="MovilChat", version=VERSION, docs_url=None, redoc_url=None)

# La app Android carga desde https://localhost y habla con este servidor.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def base_url_for(request: Request) -> str:
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = request.headers.get("x-forwarded-host") or request.url.netloc
    return f"{proto}://{host}"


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
    return {
        "players": sum(1 for c in manager.clients.values() if c.connected),
        "rooms": len(manager.rooms),
    }


@app.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok", "version": VERSION}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await websocket.accept()
    client: Optional[Client] = None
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
                if kind == "hello":
                    client = await manager.hello(
                        websocket, data.get("clientId"), data.get("name")
                    )
                    continue
                if client is None:
                    await websocket.send_text(json.dumps({
                        "type": "error",
                        "message": "Primero debes enviar hello.",
                    }))
                    continue

                if kind == "ping":
                    await manager.send(client, {"type": "pong", "t": data.get("t")})
                elif kind == "create":
                    await manager.create_room(client)
                elif kind == "join":
                    await manager.join_room(client, data.get("code"))
                elif kind == "send":
                    await manager.send_message(client, data.get("text"))
                elif kind == "typing":
                    await manager.set_typing(client, data.get("typing"))
                elif kind == "leave":
                    await manager.leave_room(client)
                elif kind == "set_name":
                    client.name = clean_name(data.get("name"), client.name)
                    room = manager.rooms.get(client.room_code or "")
                    if room:
                        await manager.send_room(room, "names")
                    await manager.send(client, {"type": "name_updated", "name": client.name})
                else:
                    await manager.send_error(client, "Acción desconocida.")
            except ChatError as exc:
                await manager.send_error(client, str(exc))
            except Exception:
                await manager.send_error(client, "No se pudo completar la acción.")
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        manager.disconnect(websocket)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
