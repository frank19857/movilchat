"""Pruebas del backend de MovilChat (cuentas + chats)."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import pytest

TEST_DB = Path(tempfile.gettempdir()) / "movilchat_pytest.db"
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"

from fastapi.testclient import TestClient  # noqa: E402

from backend import db  # noqa: E402
from backend.main import app, realtime  # noqa: E402


@pytest.fixture(autouse=True)
def clean_state():
    db.reset_db()
    realtime.sockets.clear()
    yield
    realtime.sockets.clear()


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


def register(client, username: str, password: str = "secreto123") -> dict:
    response = client.post(
        "/api/register", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return response.json()


def auth(data: dict) -> dict:
    return {"Authorization": f"Bearer {data['token']}"}


def recv_type(ws, kind: str) -> dict:
    for _ in range(30):
        message = json.loads(ws.receive_text())
        if message.get("type") == kind:
            return message
    raise AssertionError(f"No llegó el mensaje {kind}")


def open_chat(client, ana: dict, username: str) -> dict:
    response = client.post(
        "/api/chats", json={"username": username}, headers=auth(ana)
    )
    assert response.status_code == 200, response.text
    return response.json()["chat"]


def test_index_health_and_manifest(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "MovilChat" in response.text

    health = client.get("/healthz")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    manifest = client.get("/manifest.webmanifest")
    assert manifest.status_code == 200
    assert manifest.json()["short_name"] == "MovilChat"


def test_register_login_and_session(client):
    ana = register(client, "Ana")
    assert ana["user"]["username"] == "Ana"
    assert ana["token"]

    duplicate = client.post(
        "/api/register", json={"username": "ana", "password": "otraclave"}
    )
    assert duplicate.status_code == 409

    short = client.post(
        "/api/register", json={"username": "corto", "password": "123"}
    )
    assert short.status_code == 400

    bad = client.post(
        "/api/login", json={"username": "Ana", "password": "incorrecta"}
    )
    assert bad.status_code == 401
    assert "incorrectos" in bad.json()["detail"]

    login = client.post(
        "/api/login", json={"username": "ANA", "password": "secreto123"}
    )
    assert login.status_code == 200
    token = login.json()["token"]

    me = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["user"]["username"] == "Ana"

    assert client.post("/api/logout", headers=auth(ana)).status_code == 200
    assert client.get("/api/me", headers=auth(ana)).status_code == 401
    assert client.get("/api/chats").status_code == 401


def test_search_users(client):
    ana = register(client, "ana")
    register(client, "luis")
    register(client, "lucia")

    response = client.get("/api/users?q=lu", headers=auth(ana))
    names = [user["username"] for user in response.json()["users"]]
    assert names == ["lucia", "luis"]

    assert client.get("/api/users?q=l", headers=auth(ana)).json()["users"] == []


def test_open_chat_and_exchange_messages(client):
    ana = register(client, "ana")
    luis = register(client, "luis")
    chat = open_chat(client, ana, "luis")

    inbox = client.get("/api/chats", headers=auth(ana)).json()["chats"]
    assert len(inbox) == 1
    assert inbox[0]["peer"]["username"] == "luis"
    assert inbox[0]["unread"] == 0

    with client.websocket_connect(f"/ws?token={ana['token']}") as ws_ana:
        recv_type(ws_ana, "ready")
        with client.websocket_connect(f"/ws?token={luis['token']}") as ws_luis:
            recv_type(ws_luis, "ready")
            presence = recv_type(ws_ana, "presence")
            assert presence["userId"] == luis["user"]["id"]
            assert presence["online"] is True

            ws_ana.send_text(
                json.dumps({"type": "send", "chatId": chat["id"], "text": "Hola Luis"})
            )
            to_ana = recv_type(ws_ana, "message")
            to_luis = recv_type(ws_luis, "message")
            assert to_ana["message"]["text"] == "Hola Luis"
            assert to_luis["message"]["fromId"] == ana["user"]["id"]
            assert to_luis["chat"]["unread"] == 1

            ws_luis.send_text(json.dumps({"type": "typing", "chatId": chat["id"], "typing": True}))
            typing = recv_type(ws_ana, "typing")
            assert typing == {
                "type": "typing",
                "chatId": chat["id"],
                "fromId": luis["user"]["id"],
                "typing": True,
            }

            ws_luis.send_text(json.dumps({"type": "read", "chatId": chat["id"]}))
            read = recv_type(ws_ana, "read")
            assert read["chatId"] == chat["id"]

    history = client.get(
        f"/api/chats/{chat['id']}/messages", headers=auth(ana)
    ).json()
    assert len(history["messages"]) == 1
    assert history["messages"][0]["readAt"] is not None
    assert history["chat"]["last"]["readAt"] is not None
    assert history["chat"]["last"]["fromMe"] is True

    luis_inbox = client.get("/api/chats", headers=auth(luis)).json()["chats"]
    assert luis_inbox[0]["unread"] == 0


def test_new_chat_notifies_peer(client):
    ana = register(client, "ana")
    luis = register(client, "luis")

    with client.websocket_connect(f"/ws?token={luis['token']}") as ws_luis:
        recv_type(ws_luis, "ready")
        open_chat(client, ana, "luis")
        event = recv_type(ws_luis, "chat")
        assert event["chat"]["peer"]["username"] == "ana"


def test_presence_offline(client):
    ana = register(client, "ana")
    luis = register(client, "luis")
    open_chat(client, ana, "luis")

    with client.websocket_connect(f"/ws?token={ana['token']}") as ws_ana:
        recv_type(ws_ana, "ready")
        with client.websocket_connect(f"/ws?token={luis['token']}") as ws_luis:
            recv_type(ws_luis, "ready")
            assert recv_type(ws_ana, "presence")["online"] is True
        offline = recv_type(ws_ana, "presence")
        assert offline["userId"] == luis["user"]["id"]
        assert offline["online"] is False
        assert offline["lastSeen"]


def test_permissions_and_validation(client):
    ana = register(client, "ana")
    luis = register(client, "luis")
    extra = register(client, "extra")
    chat = open_chat(client, ana, "luis")

    assert client.get(
        f"/api/chats/{chat['id']}/messages", headers=auth(extra)
    ).status_code == 403

    assert client.post(
        "/api/chats", json={"username": "ana"}, headers=auth(ana)
    ).status_code == 400
    assert client.post(
        "/api/chats", json={"username": "nadie"}, headers=auth(ana)
    ).status_code == 404

    with client.websocket_connect(f"/ws?token={ana['token']}") as ws:
        recv_type(ws, "ready")
        ws.send_text(json.dumps({"type": "send", "chatId": "no-existe", "text": "hola"}))
        error = recv_type(ws, "error")
        assert "no existe" in error["message"]

    with pytest.raises(Exception):
        with client.websocket_connect("/ws?token=inventado") as ws:
            ws.receive_text()


def test_empty_messages_are_ignored(client):
    ana = register(client, "ana")
    luis = register(client, "luis")
    chat = open_chat(client, ana, "luis")

    with client.websocket_connect(f"/ws?token={ana['token']}") as ws:
        recv_type(ws, "ready")
        ws.send_text(json.dumps({"type": "send", "chatId": chat["id"], "text": "   "}))
        ws.send_text(json.dumps({"type": "ping", "t": 7}))
        assert recv_type(ws, "pong") == {"type": "pong", "t": 7}

    history = client.get(
        f"/api/chats/{chat['id']}/messages", headers=auth(ana)
    ).json()
    assert history["messages"] == []
