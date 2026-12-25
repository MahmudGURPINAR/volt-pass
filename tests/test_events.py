"""Etkinlik CRUD, kilit süresi ayarları ve demo sıfırlama API testleri."""

from pathlib import Path

from fastapi.testclient import TestClient

from backend.database import read_connection


def test_list_and_detail_events_return_live_counts(client: TestClient) -> None:
    """Etkinlik listesi ve detayı üç boş başlangıç etkinliğini doğru sayılarla döndürmelidir."""
    list_resp = client.get("/api/events")
    assert list_resp.status_code == 200
    events = list_resp.json()
    assert len(events) == 3

    expected_totals = [70, 60, 80]
    for event, expected_total in zip(events, expected_totals, strict=True):
        assert event["total_seats"] == expected_total
        assert event["available_seats"] == expected_total
        assert event["locked_seats"] == 0
        assert event["sold_seats"] == 0
        assert event["checked_in_count"] == 0
        assert event["revenue_tl"] == 0

    first_id = events[0]["id"]
    detail_resp = client.get(f"/api/events/{first_id}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert len(detail["seats"]) == 70
    assert detail["seats"][0]["seat_code"] == "A1"
    assert detail["seats"][-1]["seat_code"] == "G10"

    missing_resp = client.get("/api/events/99999")
    assert missing_resp.status_code == 404


def test_create_custom_event_tiers_and_validation(client: TestClient) -> None:
    """Özel etkinlik oluşturma doğru koltuk kademelerini üretmeli, hatalı girdiyi reddetmelidir."""
    payload = {
        "title": "Boğaz Caz Akşamı",
        "category": "Konser",
        "venue": "Harbiye Açıkhava",
        "event_date": "2027-07-20T21:00:00",
        "rows_count": 5,
        "cols_count": 8,
        "vip_price": 2500,
        "standard_price": 1500,
        "balcony_price": 900,
    }
    create_resp = client.post("/api/events", json=payload)
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["title"] == "Boğaz Caz Akşamı"
    assert created["total_seats"] == 40
    assert created["available_seats"] == 40
    assert len(created["seats"]) == 40

    # [VERI] 5 sıra için (5+2)//4 = 1 -> 1 VIP (A), 3 STANDARD (B-D), 1 BALCONY (E)
    vip_seats = [seat for seat in created["seats"] if seat["category"] == "VIP"]
    standard_seats = [seat for seat in created["seats"] if seat["category"] == "STANDARD"]
    balcony_seats = [seat for seat in created["seats"] if seat["category"] == "BALCONY"]
    assert len(vip_seats) == 8
    assert len(standard_seats) == 24
    assert len(balcony_seats) == 8
    assert all(seat["price"] == 2500 for seat in vip_seats)
    assert all(seat["price"] == 1500 for seat in standard_seats)
    assert all(seat["price"] == 900 for seat in balcony_seats)

    # Hatalı sınır ve fiyat değerleri 422 dönmelidir
    invalid_rows = dict(payload, rows_count=27)
    invalid_cols = dict(payload, cols_count=0)
    invalid_price = dict(payload, vip_price=0)
    invalid_title = dict(payload, title="   ")
    for bad_payload in (invalid_rows, invalid_cols, invalid_price, invalid_title):
        assert client.post("/api/events", json=bad_payload).status_code == 422


def test_delete_event_cascades_seats_and_handles_missing(
    client: TestClient,
    db_path: Path,
) -> None:
    """Etkinlik silme koltukları basamaklı kaldırmalı ve eksik kayıtta 404 döndürmelidir."""
    events = client.get("/api/events").json()
    target_id = events[0]["id"]

    delete_resp = client.delete(f"/api/events/{target_id}")
    assert delete_resp.status_code == 200
    assert delete_resp.json() == {"deleted": True, "event_id": target_id}

    assert client.get(f"/api/events/{target_id}").status_code == 404
    assert client.delete(f"/api/events/{target_id}").status_code == 404

    with read_connection(db_path) as conn:
        remaining_seats = int(
            conn.execute(
                "SELECT COUNT(*) FROM seats WHERE event_id = ?",
                (target_id,),
            ).fetchone()[0]
        )
    assert remaining_seats == 0


def test_lock_ttl_settings_toggle_and_rejection(client: TestClient) -> None:
    """Kilit süresi ayarı 120 ve 15 saniye arasında değişmeli, diğer değerler reddedilmelidir."""
    initial = client.get("/api/settings")
    assert initial.status_code == 200
    assert initial.json() == {"lock_ttl_seconds": 120, "max_seats_per_lock": 4}

    fast = client.patch("/api/settings/lock-ttl", json={"lock_ttl_seconds": 15})
    assert fast.status_code == 200
    assert fast.json() == {"lock_ttl_seconds": 15, "max_seats_per_lock": 4}

    health = client.get("/api/health").json()
    assert health["lock_ttl_seconds"] == 15

    normal = client.patch("/api/settings/lock-ttl", json={"lock_ttl_seconds": 120})
    assert normal.status_code == 200
    assert normal.json()["lock_ttl_seconds"] == 120

    assert client.patch("/api/settings/lock-ttl", json={"lock_ttl_seconds": 60}).status_code == 422
    assert client.patch("/api/settings/lock-ttl", json={"lock_ttl_seconds": 0}).status_code == 422


def test_demo_reset_restores_clean_seed_state(client: TestClient, db_path: Path) -> None:
    """Demo sıfırlama özel kayıtları ve kilitleri silip üç boş etkinliği geri yüklemelidir."""
    client.patch("/api/settings/lock-ttl", json={"lock_ttl_seconds": 15})
    events = client.get("/api/events").json()
    first_detail = client.get(f"/api/events/{events[0]['id']}").json()
    seat_id = first_detail["seats"][0]["id"]

    lock_resp = client.post(
        "/api/locks",
        json={"event_id": events[0]["id"], "seat_ids": [seat_id]},
    )
    assert lock_resp.status_code == 201

    client.post(
        "/api/events",
        json={
            "title": "Geçici Etkinlik",
            "category": "Tiyatro",
            "venue": "Moda Sahnesi",
            "event_date": "2027-09-01T20:00:00",
            "rows_count": 3,
            "cols_count": 5,
            "vip_price": 1200,
            "standard_price": 800,
            "balcony_price": 500,
        },
    )
    client.delete(f"/api/events/{events[1]['id']}")

    reset_resp = client.post("/api/demo/reset")
    assert reset_resp.status_code == 200
    assert reset_resp.json() == {
        "status": "ok",
        "events_count": 3,
        "seats_count": 210,
        "lock_ttl_seconds": 120,
    }

    refreshed_events = client.get("/api/events").json()
    assert len(refreshed_events) == 3
    assert sum(event["available_seats"] for event in refreshed_events) == 210
    assert sum(event["locked_seats"] for event in refreshed_events) == 0
    assert client.get("/api/settings").json()["lock_ttl_seconds"] == 120

    with read_connection(db_path) as conn:
        transitions_count = int(
            conn.execute("SELECT COUNT(*) FROM state_transitions").fetchone()[0]
        )
    assert transitions_count == 0
