"""Pruebas del backend de MovilChat."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.main import app, manager


@pytest.fixture(autouse=True)
def clean_state():
    manager.clients.clear()
    manager.rooms.clear()
    yield
    manager.clients.clear()
    manager.rooms.clear()


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


def recv(ws) -> dict:
    return json.loads(ws.receive_text())


def hello(ws, client_id: str, name: str) -> dict:
    ws.send_text(json.dumps({"type": "hello", "clientId": client_id, "name": name}))
    message = recv(ws)
    assert message["type"] == "welcome"
    return message


def create_room(ws) -> dict:
    ws.send_text(json.dumps({"type": "create"}))
    message = recv(ws)
    assert message["type"] == "room"
    assert message["event"] == "created"
    assert len(message["code"]) == 5
    return message


def test_index_and_health(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "MovilChat" in response.text

    health = client.get("/healthz")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    manifest = client.get("/manifest.webmanifest")
    assert manifest.status_code == 200
    assert manifest.json()["short_name"] == "MovilChat"


def test_create_join_and_exchange_messages(client):
    with client.websocket_connect("/ws") as ana:
        hello(ana, "ana-1", "Ana")
        room = create_room(ana)
        code = room["code"]

        with client.websocket_connect("/ws") as luis:
            hello(luis, "luis-1", "Luis")
            luis.send_text(json.dumps({"type": "join", "code": code}))
            joined = recv(luis)
            assert joined["type"] == "room"
            assert joined["event"] == "joined"
            assert joined["peers"] == ["Ana"]
            assert joined["peerOnline"] is True

            # Ana recibe la actualización de la sala y el aviso de conexión.
            update = recv(ana)
            assert update["type"] == "room"
            assert update["peers"] == ["Luis"]
            assert recv(ana) == {"type": "peer", "connected": True}

            ana.send_text(json.dumps({"type": "send", "text": "Hola Luis"}))
            to_ana = recv(ana)
            to_luis = recv(luis)
            assert to_ana["type"] == "message"
            assert to_luis["message"]["text"] == "Hola Luis"
            assert to_luis["message"]["from"] == "Ana"
            assert to_luis["message"]["fromId"] == "ana-1"

            luis.send_text(json.dumps({"type": "typing", "typing": True}))
            typing = recv(ana)
            assert typing == {"type": "typing", "name": "Luis", "typing": True}


def test_invalid_code_reports_error(client):
    with client.websocket_connect("/ws") as ws:
        hello(ws, "solo-1", "Solo")
        ws.send_text(json.dumps({"type": "join", "code": "ZZZZZ"}))
        error = recv(ws)
        assert error["type"] == "error"
        assert "no existe" in error["message"]


def test_third_person_is_rejected(client):
    with client.websocket_connect("/ws") as ana:
        hello(ana, "ana-2", "Ana")
        code = create_room(ana)["code"]
        with client.websocket_connect("/ws") as luis:
            hello(luis, "luis-2", "Luis")
            luis.send_text(json.dumps({"type": "join", "code": code}))
            recv(luis)
            recv(ana)
            with client.websocket_connect("/ws") as extra:
                hello(extra, "extra-2", "Extra")
                extra.send_text(json.dumps({"type": "join", "code": code}))
                error = recv(extra)
                assert error["type"] == "error"
                assert "dos personas" in error["message"]


def test_leave_notifies_peer(client):
    with client.websocket_connect("/ws") as ana:
        hello(ana, "ana-3", "Ana")
        code = create_room(ana)["code"]
        with client.websocket_connect("/ws") as luis:
            hello(luis, "luis-3", "Luis")
            luis.send_text(json.dumps({"type": "join", "code": code}))
            recv(luis)
            recv(ana)
            assert recv(ana)["type"] == "peer"

            luis.send_text(json.dumps({"type": "leave"}))
            assert recv(luis)["type"] == "left"
            update = recv(ana)
            assert update["type"] == "room"
            assert update["peers"] == []
            assert update["peerOnline"] is False


def test_reconnect_resumes_room(client):
    with client.websocket_connect("/ws") as ana:
        hello(ana, "ana-4", "Ana")
        code = create_room(ana)["code"]

    # Ana se reconecta con el mismo id: debe volver a su sala con historial.
    with client.websocket_connect("/ws") as ana2:
        hello(ana2, "ana-4", "Ana")
        resumed = recv(ana2)
        assert resumed["type"] == "room"
        assert resumed["event"] == "resume"
        assert resumed["code"] == code


def test_message_validation(client):
    with client.websocket_connect("/ws") as ws:
        hello(ws, "val-1", "Val")
        ws.send_text(json.dumps({"type": "send", "text": "sin sala"}))
        error = recv(ws)
        assert error["type"] == "error"
        assert "No estás" in error["message"]

        room = create_room(ws)
        assert room["code"]

        ws.send_text(json.dumps({"type": "send", "text": "   "}))
        ws.send_text(json.dumps({"type": "ping", "t": 7}))
        pong = recv(ws)
        assert pong == {"type": "pong", "t": 7}


def test_config_and_stats(client):
    config = client.get("/api/config").json()
    assert config["version"] == main.VERSION
    assert config["primaryUrl"].startswith("http")

    stats = client.get("/api/stats").json()
    assert stats == {"players": 0, "rooms": 0}
