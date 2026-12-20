"""Тесты REST API (FastAPI TestClient, без сети)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from habit_tracker import __version__
from habit_tracker.api.main import create_app


@pytest.fixture()
def client(tmp_path):
    app = create_app(f"sqlite:///{(tmp_path / 'api.db').as_posix()}", api_token="")
    with TestClient(app) as test_client:
        yield test_client


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_openapi_docs_available(client):
    response = client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/habits" in paths and "/stats/overview" in paths


def test_habits_crud(client):
    response = client.post(
        "/habits",
        json={
            "name": "Читать 20 минут",
            "description": "перед сном",
            "emoji": "📚",
            "days_of_week": [0, 1, 2, 3, 4, 5, 6],
            "reminder_times": ["9 утра", "9 вечера"],
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    habit_id = body["id"]
    assert body["name"] == "Читать 20 минут"
    assert body["description"] == "перед сном"
    assert body["emoji"] == "📚"
    assert body["reminder_times"] == ["09:00", "21:00"]
    assert body["days_of_week"] == [0, 1, 2, 3, 4, 5, 6]
    assert body["is_active"] is True

    listed = client.get("/habits").json()
    assert [item["id"] for item in listed] == [habit_id]
    assert client.get(f"/habits/{habit_id}").json()["name"] == "Читать 20 минут"

    response = client.patch(
        f"/habits/{habit_id}",
        json={"name": "Читать книги", "reminder_times": ["20:00"], "description": None},
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["name"] == "Читать книги"
    assert updated["reminder_times"] == ["20:00"]
    assert updated["description"] is None

    archived = client.post(f"/habits/{habit_id}/archive")
    assert archived.status_code == 200
    assert archived.json()["is_active"] is False
    assert client.get("/habits").json() == []
    assert len(client.get("/habits?include_archived=true").json()) == 1

    restored = client.post(f"/habits/{habit_id}/restore")
    assert restored.status_code == 200
    assert restored.json()["is_active"] is True

    assert client.delete(f"/habits/{habit_id}").status_code == 204
    assert client.get(f"/habits/{habit_id}").status_code == 404


def test_completions_and_stats(client):
    habit = client.post(
        "/habits", json={"name": "Вода", "days_of_week": [0, 1, 2, 3, 4, 5, 6]}
    ).json()
    habit_id = habit["id"]

    response = client.post(f"/habits/{habit_id}/completions", json={})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] is True
    assert body["habit_id"] == habit_id
    today = body["completed_on"]

    again = client.post(f"/habits/{habit_id}/completions", json={}).json()
    assert again["created"] is False

    stats = client.get(f"/habits/{habit_id}/stats").json()
    assert stats["current_streak"] == 1
    assert stats["done_today"] is True
    assert stats["total_completions"] == 1
    assert len(stats["week_cells"]) == 7

    overview = client.get("/stats/overview").json()
    assert overview["active_habits"] == 1
    assert overview["done_today"] == 1
    assert overview["habits"][0]["habit_id"] == habit_id

    today_resp = client.get("/today").json()
    assert today_resp["today"] == today
    assert [item["habit_id"] for item in today_resp["items"]] == [habit_id]

    removed = client.delete(f"/habits/{habit_id}/completions/{today}").json()
    assert removed == {"removed": True}
    removed_again = client.delete(f"/habits/{habit_id}/completions/{today}").json()
    assert removed_again == {"removed": False}


def test_error_mapping(client):
    assert client.post("/habits", json={"name": "X", "days_of_week": []}).status_code == 422
    bad_time = client.post("/habits", json={"name": "X", "reminder_times": ["25:00"]})
    assert bad_time.status_code == 422
    assert client.post("/habits", json={"name": ""}).status_code == 422

    assert client.post("/habits", json={"name": "Уникальная"}).status_code == 201
    duplicate = client.post("/habits", json={"name": "уникальная"})
    assert duplicate.status_code == 409
    assert "уже существует" in duplicate.json()["detail"]

    assert client.get("/habits/999").status_code == 404
    assert client.patch("/habits/999", json={"name": "Новое"}).status_code == 404

    created = client.post("/habits", json={"name": "Будущая"}).json()
    future = (date.today() + timedelta(days=3)).isoformat()
    response = client.post(f"/habits/{created['id']}/completions", json={"day": future})
    assert response.status_code == 422

    empty_patch = client.patch(f"/habits/{created['id']}", json={})
    assert empty_patch.status_code == 422


def test_user_isolation_by_header(client):
    created = client.post("/habits", json={"name": "Общая"}).json()
    other_headers = {"X-User-Telegram-Id": "777"}

    assert client.get("/habits", headers=other_headers).json() == []
    other = client.post("/habits", json={"name": "Своя"}, headers=other_headers).json()

    own = client.get("/habits").json()
    assert [item["id"] for item in own] == [created["id"]]
    foreign = client.get("/habits", headers=other_headers).json()
    assert [item["id"] for item in foreign] == [other["id"]]
    # чужую привычку не видно и по id
    assert client.get(f"/habits/{created['id']}", headers=other_headers).status_code == 404


def test_api_token_required(tmp_path):
    app = create_app(f"sqlite:///{(tmp_path / 'api.db').as_posix()}", api_token="secret")
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/habits").status_code == 401
        assert client.get("/habits", headers={"X-API-Key": "wrong"}).status_code == 401
        assert client.get("/habits", headers={"X-API-Key": "secret"}).status_code == 200
