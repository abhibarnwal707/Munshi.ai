"""Daily report: numbers come from SQL; prose with any number not in the facts is rejected (retry, then template)."""

import httpx
import pytest

from app.services import daily_report as dr

PW = "test-demo-pw"


async def _hdr(c: httpx.AsyncClient, email: str) -> dict[str, str]:
    r = await c.post("/api/auth/login", json={"email": email, "password": PW})
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_number_check() -> None:
    f = {"site": "Tower B", "day": "2026-12-07", "deliveries_posted": 3, "value_received_inr": 145200.5,
         "attendance": {"total": 23, "role_counts": {"mason": 4}, "absent": ["Murugan"]}, "low_stock": []}
    assert dr.unverified_numbers("3 deliveries worth ₹1,45,200.5; 23 present, 4 masons. 7 Dec 2026.", f) == []
    assert dr.unverified_numbers("3 deliveries, about ₹145000 received", f) == ["145000"]  # rounded = invented
    assert dr.unverified_numbers("26 workers present", f) == ["26"]


async def test_report_uses_model_prose_only_when_numbers_check(client: httpx.AsyncClient,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    async def fake(f: dict, lang: str) -> dr.Prose:  # type: ignore[type-arg]
        calls["n"] += 1
        n = f["deliveries_posted"]
        return dr.Prose(english=f"Deliveries posted: {n}.", local=f"आज {n} डिलीवरी पोस्ट हुईं।")

    monkeypatch.setattr(dr, "_prose", fake)
    pm = await _hdr(client, "anita@munshi.demo")
    r = await client.post("/api/reports/daily", headers=pm)
    assert r.status_code == 200 and r.json()["source"] == "model" and r.json()["verified"] is True
    latest = await client.get("/api/reports/daily/latest", headers=pm)
    assert latest.status_code == 200 and latest.json()["english"].startswith("Deliveries posted")
    sup = await _hdr(client, "ramesh@munshi.demo")
    assert (await client.post("/api/reports/daily", headers=sup)).status_code == 403
    assert (await client.post("/api/reports/daily?site=MAA-C", headers=pm)).status_code == 403


async def test_invented_numbers_fall_back_to_template(client: httpx.AsyncClient,
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    async def liar(f: dict, lang: str) -> dr.Prose:  # type: ignore[type-arg]
        return dr.Prose(english="Deliveries posted: 987654.", local="987654")

    monkeypatch.setattr(dr, "_prose", liar)
    r = (await client.post("/api/reports/daily", headers=await _hdr(client, "anita@munshi.demo"))).json()
    assert r["source"] == "template" and len(r["attempts"]) == 2
    assert "987654" not in r["english"] and dr.unverified_numbers(r["english"], r["facts"]) == []


async def test_cron_needs_secret(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    assert (await client.post("/api/reports/daily/run")).status_code == 403  # disabled without a secret
    monkeypatch.setattr(get_settings(), "cron_secret", "cron-s3cret")

    async def fake(f: dict, lang: str) -> dr.Prose:  # type: ignore[type-arg]
        return dr.Prose(english="ok", local="ok")

    monkeypatch.setattr(dr, "_prose", fake)
    assert (await client.post("/api/reports/daily/run", headers={"x-cron-secret": "nope"})).status_code == 403
    r = await client.post("/api/reports/daily/run", headers={"x-cron-secret": "cron-s3cret"})
    assert r.status_code == 200 and {x["site"] for x in r.json()["reports"]} == {"PNQ-B", "MAA-C"}
