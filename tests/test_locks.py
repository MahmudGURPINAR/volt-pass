"""Atomik çoklu koltuk kilitleme, süre dolumu ve paralel yarış testleri."""

import asyncio
import logging
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import backend.main as main_module
from backend.database import format_utc_iso, init_db, read_connection, utc_now, write_transaction
from backend.main import _expiry_cleanup_worker, create_app
from backend.services.locks import SeatConflictError, lock_seats
from backend.services.sse import EventBroadcaster


def _first_event_seats(client: TestClient) -> tuple[int, list[dict]]:
    events = client.get("/api/events").json()
    event_id = int(events[0]["id"])
    detail = client.get(f"/api/events/{event_id}").json()
    return event_id, detail["seats"]


def test_lock_seats_utc_expiry_and_transitions(client: TestClient, db_path: Path) -> None:
    """Çoklu koltuk kilidi 201 dönmeli, UTC bitiş süresi ve geçiş günlüğü yazmalıdır."""
    event_id, seats = _first_event_seats(client)
    chosen_ids = [seats[0]["id"], seats[1]["id"], seats[2]["id"]]

    response = client.post(
        "/api/locks",
        json={"event_id": event_id, "seat_ids": chosen_ids},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["event_id"] == event_id
    assert body["ttl_seconds"] == 120
    assert body["expires_at"].endswith("Z")
    assert body["server_time"].endswith("Z")
    assert body["expires_at"] > body["server_time"]
    assert len(body["seats"]) == 3
    assert all(seat["status"] == "LOCKED" for seat in body["seats"])
    assert all(seat["lock_token"] == body["lock_token"] for seat in body["seats"])

    refreshed = client.get(f"/api/events/{event_id}").json()
    assert refreshed["locked_seats"] == 3
    assert refreshed["available_seats"] == 67

    with read_connection(db_path) as conn:
        transitions = conn.execute(
            """
            SELECT seat_code, from_state, to_state, actor
            FROM state_transitions
            ORDER BY id ASC
            """
        ).fetchall()
    assert len(transitions) == 3
    assert all(
        row["from_state"] == "AVAILABLE"
        and row["to_state"] == "LOCKED"
        and row["actor"] == "USER"
        for row in transitions
    )


def test_max_four_seat_limit_enforcement(client: TestClient) -> None:
    """Tek istekte 5 koltuk 422, mevcut kilide 5. koltuk ekleme 400 dönmelidir."""
    event_id, seats = _first_event_seats(client)
    five_ids = [seat["id"] for seat in seats[:5]]

    # 5 koltuk tek istekte Pydantic doğrulamasına takılır (422)
    five_resp = client.post("/api/locks", json={"event_id": event_id, "seat_ids": five_ids})
    assert five_resp.status_code == 422
    # Tekrarlanan koltuk kimliği reddedilir (422)
    assert (
        client.post(
            "/api/locks",
            json={"event_id": event_id, "seat_ids": [seats[0]["id"], seats[0]["id"]]},
        ).status_code
        == 422
    )

    first_lock = client.post(
        "/api/locks",
        json={"event_id": event_id, "seat_ids": [seats[0]["id"], seats[1]["id"], seats[2]["id"]]},
    )
    assert first_lock.status_code == 201
    token = first_lock.json()["lock_token"]

    # 4. koltuk eklenebilir
    fourth_lock = client.post(
        "/api/locks",
        json={"event_id": event_id, "seat_ids": [seats[3]["id"]], "lock_token": token},
    )
    assert fourth_lock.status_code == 201
    assert len(fourth_lock.json()["seats"]) == 4

    # 5. koltuk sepet sınırını aşar (400)
    fifth_attempt = client.post(
        "/api/locks",
        json={"event_id": event_id, "seat_ids": [seats[4]["id"]], "lock_token": token},
    )
    assert fifth_attempt.status_code == 400

    # Bilinmeyen etkinlik veya koltuk 404 dönmelidir
    missing_event = client.post(
        "/api/locks",
        json={"event_id": 99999, "seat_ids": [seats[0]["id"]]},
    )
    assert missing_event.status_code == 404
    assert (
        client.post("/api/locks", json={"event_id": event_id, "seat_ids": [999999]}).status_code
        == 404
    )


def test_conflict_and_atomic_multi_seat_rollback(client: TestClient) -> None:
    """Çoklu seçimde tek koltuk çakışsa bile diğer boş koltuk kilitlenmemelidir."""
    event_id, seats = _first_event_seats(client)
    seat_a = seats[0]
    seat_b = seats[1]

    owner_lock = client.post(
        "/api/locks",
        json={"event_id": event_id, "seat_ids": [seat_a["id"]]},
    )
    assert owner_lock.status_code == 201
    owner_token = owner_lock.json()["lock_token"]

    conflict_resp = client.post(
        "/api/locks",
        json={"event_id": event_id, "seat_ids": [seat_a["id"], seat_b["id"]]},
    )
    assert conflict_resp.status_code == 409
    assert conflict_resp.json()["conflicting_seat_codes"] == [seat_a["seat_code"]]

    # [IS-MANTIGI] Çakışma sonrası boş koltuk AVAILABLE, ilk koltuk sahip kilidinde kalmalıdır
    refreshed = client.get(f"/api/events/{event_id}").json()
    seats_by_id = {seat["id"]: seat for seat in refreshed["seats"]}
    assert seats_by_id[seat_a["id"]]["status"] == "LOCKED"
    assert seats_by_id[seat_a["id"]]["lock_token"] == owner_token
    assert seats_by_id[seat_b["id"]]["status"] == "AVAILABLE"
    assert seats_by_id[seat_b["id"]]["lock_token"] is None


def test_release_single_seat_and_full_lock(client: TestClient) -> None:
    """Tekil koltuk çözme yalnızca o koltuğu, tam çözme kalan kilitleri serbest bırakmalıdır."""
    event_id, seats = _first_event_seats(client)
    seat_1 = seats[0]
    seat_2 = seats[1]

    lock_resp = client.post(
        "/api/locks",
        json={"event_id": event_id, "seat_ids": [seat_1["id"], seat_2["id"]]},
    )
    assert lock_resp.status_code == 201
    token = lock_resp.json()["lock_token"]

    single_release = client.delete(f"/api/locks/{token}", params={"seat_id": seat_1["id"]})
    assert single_release.status_code == 200
    assert single_release.json() == {
        "lock_token": token,
        "released_count": 1,
        "released_seat_codes": [seat_1["seat_code"]],
    }

    mid_detail = client.get(f"/api/events/{event_id}").json()
    assert mid_detail["locked_seats"] == 1

    full_release = client.delete(f"/api/locks/{token}")
    assert full_release.status_code == 200
    assert full_release.json() == {
        "lock_token": token,
        "released_count": 1,
        "released_seat_codes": [seat_2["seat_code"]],
    }

    final_detail = client.get(f"/api/events/{event_id}").json()
    assert final_detail["locked_seats"] == 0


def test_relock_with_same_token_preserves_session_expiry_cap(
    client: TestClient,
    db_path: Path,
) -> None:
    """Aynı lock_token ile tekrar kilitleme veya yeni koltuk ekleme süreyi uzatmamalıdır."""
    event_id, seats = _first_event_seats(client)
    seat_1 = seats[0]
    seat_2 = seats[1]

    initial = client.post(
        "/api/locks",
        json={"event_id": event_id, "seat_ids": [seat_1["id"]]},
    )
    assert initial.status_code == 201
    token = initial.json()["lock_token"]

    # Geçmiş zaman simülasyonu: mevcut oturum bitişini 45 saniye kalaya çek
    capped_expiry = format_utc_iso(utc_now() + timedelta(seconds=45))
    with write_transaction(db_path) as conn:
        conn.execute(
            "UPDATE seats SET lock_expires_at = ? WHERE id = ?",
            (capped_expiry, seat_1["id"]),
        )

    # 1. Aynı koltuğu aynı lock_token ile yeniden kilitleme süreyi uzatmamalıdır
    repeat_resp = client.post(
        "/api/locks",
        json={"event_id": event_id, "seat_ids": [seat_1["id"]], "lock_token": token},
    )
    assert repeat_resp.status_code == 201
    assert repeat_resp.json()["expires_at"] == capped_expiry
    assert repeat_resp.json()["seats"][0]["lock_expires_at"] == capped_expiry

    # 2. Aynı oturuma yeni koltuk eklense bile oturum üst sınırı aşılmamalıdır
    add_resp = client.post(
        "/api/locks",
        json={"event_id": event_id, "seat_ids": [seat_2["id"]], "lock_token": token},
    )
    assert add_resp.status_code == 201
    add_body = add_resp.json()
    assert add_body["expires_at"] == capped_expiry
    assert len(add_body["seats"]) == 2
    assert all(seat["lock_expires_at"] == capped_expiry for seat in add_body["seats"])

    with read_connection(db_path) as conn:
        db_expiries = [
            str(row["lock_expires_at"])
            for row in conn.execute(
                "SELECT lock_expires_at FROM seats WHERE lock_token = ?",
                (token,),
            ).fetchall()
        ]
    assert db_expiries == [capped_expiry, capped_expiry]


def test_on_demand_ttl_expiry_on_read_and_lock(client: TestClient, db_path: Path) -> None:
    """Süresi dolan kilit hem okuma ucunda hem yeni kilit isteğinde otomatik temizlenmelidir."""
    event_id, seats = _first_event_seats(client)
    seat_read = seats[0]
    seat_relock = seats[1]

    first_lock = client.post(
        "/api/locks",
        json={"event_id": event_id, "seat_ids": [seat_read["id"]]},
    )
    assert first_lock.status_code == 201

    past_iso = format_utc_iso(utc_now() - timedelta(seconds=5))
    with write_transaction(db_path) as conn:
        conn.execute(
            "UPDATE seats SET lock_expires_at = ? WHERE id = ?",
            (past_iso, seat_read["id"]),
        )

    # 1. Okuma ucu (GET /api/events/{id}) süresi dolan kilidi temizlemelidir
    detail_after_read = client.get(f"/api/events/{event_id}").json()
    read_seat_state = next(s for s in detail_after_read["seats"] if s["id"] == seat_read["id"])
    assert read_seat_state["status"] == "AVAILABLE"
    assert read_seat_state["lock_token"] is None

    # 2. Yeni kilit isteği (POST /api/locks) süresi dolan kilidi devralabilmelidir
    second_lock = client.post(
        "/api/locks",
        json={"event_id": event_id, "seat_ids": [seat_relock["id"]]},
    )
    assert second_lock.status_code == 201
    old_token = second_lock.json()["lock_token"]

    with write_transaction(db_path) as conn:
        conn.execute(
            "UPDATE seats SET lock_expires_at = ? WHERE id = ?",
            (past_iso, seat_relock["id"]),
        )

    takeover_lock = client.post(
        "/api/locks",
        json={"event_id": event_id, "seat_ids": [seat_relock["id"]]},
    )
    assert takeover_lock.status_code == 201
    assert takeover_lock.json()["lock_token"] != old_token

    with read_connection(db_path) as conn:
        expired_logs = conn.execute(
            """
            SELECT seat_code, from_state, to_state, actor
            FROM state_transitions
            WHERE to_state = 'EXPIRED'
            ORDER BY id ASC
            """
        ).fetchall()
    assert [row["seat_code"] for row in expired_logs] == [
        seat_read["seat_code"],
        seat_relock["seat_code"],
    ]
    assert all(row["from_state"] == "LOCKED" and row["actor"] == "SYSTEM" for row in expired_logs)


def test_background_worker_cleans_expired_lock_without_requests(db_path: Path) -> None:
    """Arka plan görevi hiçbir HTTP isteği gelmese de süresi dolan kilidi çözmelidir."""
    application = create_app(db_path=db_path, expiry_interval=0.05)
    with TestClient(application) as fast_client:
        event_id, seats = _first_event_seats(fast_client)
        seat_id = seats[0]["id"]
        seat_code = seats[0]["seat_code"]

        lock_resp = fast_client.post(
            "/api/locks",
            json={"event_id": event_id, "seat_ids": [seat_id]},
        )
        assert lock_resp.status_code == 201

        past_iso = format_utc_iso(utc_now() - timedelta(seconds=5))
        with write_transaction(db_path) as conn:
            conn.execute(
                "UPDATE seats SET lock_expires_at = ? WHERE id = ?",
                (past_iso, seat_id),
            )

        # [IS-MANTIGI] Hiç API çağrısı yapmadan yalnızca DB durumu gözlemlenir
        cleaned = False
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            with read_connection(db_path) as conn:
                row = conn.execute(
                    "SELECT status, lock_token FROM seats WHERE id = ?",
                    (seat_id,),
                ).fetchone()
            if row["status"] == "AVAILABLE" and row["lock_token"] is None:
                cleaned = True
                break
            time.sleep(0.05)

        assert cleaned is True

        with read_connection(db_path) as conn:
            expired_row = conn.execute(
                """
                SELECT from_state, to_state, actor
                FROM state_transitions
                WHERE seat_code = ? AND to_state = 'EXPIRED'
                """,
                (seat_code,),
            ).fetchone()
        assert expired_row is not None
        assert expired_row["from_state"] == "LOCKED"
        assert expired_row["actor"] == "SYSTEM"


def test_expiry_worker_survives_transient_operational_error(
    monkeypatch: pytest.MonkeyPatch,
    db_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Geçici sqlite3.OperationalError arka plan temizleyici görevini sonlandırmamalıdır."""
    attempts = 0

    def flaky_cleanup(_path: Path) -> int:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise sqlite3.OperationalError("database is locked")
        return 1

    monkeypatch.setattr(main_module, "cleanup_expired_locks", flaky_cleanup)

    async def run_worker_check() -> None:
        hub = EventBroadcaster()
        _, queue = hub.subscribe()
        task = asyncio.create_task(_expiry_cleanup_worker(db_path, 0.01, hub))
        try:
            event = await asyncio.wait_for(queue.get(), timeout=2.0)
            assert event is not None
            assert event["type"] == "seats_updated"
            assert event["action"] == "expired"
            assert event["expired_count"] == 1
            assert not task.done()
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    with caplog.at_level(logging.ERROR):
        asyncio.run(run_worker_check())

    assert attempts >= 2
    assert any("Arka plan kilit temizleyici" in record.message for record in caplog.records)


def test_parallel_threads_lock_same_seat_only_one_wins(db_path: Path) -> None:
    """20 iş parçacığı aynı boş koltuğa yüklendiğinde yalnızca 1 kişi kilit almalıdır."""
    init_db(db_path)
    with read_connection(db_path) as conn:
        seat_row = conn.execute(
            "SELECT id, event_id FROM seats ORDER BY id ASC LIMIT 1"
        ).fetchone()
    seat_id = int(seat_row["id"])
    event_id = int(seat_row["event_id"])

    workers = 20
    barrier = threading.Barrier(workers)

    def attempt_lock() -> tuple[str, str]:
        barrier.wait()
        try:
            result = lock_seats(db_path=db_path, event_id=event_id, seat_ids=[seat_id])
            return ("OK", str(result["lock_token"]))
        except SeatConflictError:
            return ("CONFLICT", "")

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(attempt_lock) for _ in range(workers)]
        outcomes = [future.result() for future in futures]

    winners = [token for outcome, token in outcomes if outcome == "OK"]
    conflicts = [outcome for outcome, _ in outcomes if outcome == "CONFLICT"]
    assert len(winners) == 1
    assert len(conflicts) == workers - 1

    with read_connection(db_path) as conn:
        final_seat = conn.execute(
            "SELECT status, lock_token FROM seats WHERE id = ?",
            (seat_id,),
        ).fetchone()
    assert final_seat["status"] == "LOCKED"
    assert final_seat["lock_token"] == winners[0]


def test_parallel_http_requests_lock_same_seat_only_one_wins(db_path: Path) -> None:
    """20 eşzamanlı POST /api/locks isteğinden 1 adet 201 ve 19 adet 409 dönmelidir."""

    async def run_http_race() -> None:
        application = create_app(db_path=db_path, expiry_interval=5.0)
        async with application.router.lifespan_context(application):
            with read_connection(db_path) as conn:
                seat_row = conn.execute(
                    "SELECT id, event_id FROM seats ORDER BY id ASC LIMIT 1"
                ).fetchone()
            seat_id = int(seat_row["id"])
            event_id = int(seat_row["event_id"])

            transport = httpx.ASGITransport(app=application)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as async_client:
                responses = await asyncio.gather(
                    *[
                        async_client.post(
                            "/api/locks",
                            json={"event_id": event_id, "seat_ids": [seat_id]},
                        )
                        for _ in range(20)
                    ]
                )

        status_codes = [resp.status_code for resp in responses]
        assert status_codes.count(201) == 1
        assert status_codes.count(409) == 19
        assert status_codes.count(500) == 0

        winner_response = next(resp for resp in responses if resp.status_code == 201)
        winner_token = winner_response.json()["lock_token"]

        with read_connection(db_path) as conn:
            final_seat = conn.execute(
                "SELECT status, lock_token FROM seats WHERE id = ?",
                (seat_id,),
            ).fetchone()
        assert final_seat["status"] == "LOCKED"
        assert final_seat["lock_token"] == winner_token

    asyncio.run(run_http_race())
