"""ERP export: Tally XML parses and carries one Receipt Note per posted GRN; SAP CSV has mvt 101 rows."""

import csv
import io
import xml.etree.ElementTree as ET

import httpx

PW = "test-demo-pw"


async def _h(c: httpx.AsyncClient, email: str) -> dict[str, str]:
    r = await c.post("/api/auth/login", json={"email": email, "password": PW})
    return {"Authorization": f"Bearer {r.json()['token']}"}


async def test_tally_and_sap(client: httpx.AsyncClient) -> None:
    pm = await _h(client, "anita@munshi.demo")
    t = await client.get("/api/export/grns?fmt=tally&start=2026-01-01&end=2027-12-31", headers=pm)
    assert t.status_code == 200 and "tally.xml" in t.headers["content-disposition"]
    root = ET.fromstring(t.content)
    vouchers = root.findall(".//VOUCHER")
    assert vouchers and all(v.get("VCHTYPE") == "Receipt Note" for v in vouchers)
    assert all(v.findtext("VOUCHERNUMBER", "").startswith("GRN-") for v in vouchers)
    assert all(v.find("ALLINVENTORYENTRIES.LIST/STOCKITEMNAME") is not None for v in vouchers)
    s = await client.get("/api/export/grns?fmt=sap&start=2026-01-01&end=2027-12-31", headers=pm)
    rows = list(csv.DictReader(io.StringIO(s.text)))
    assert rows and {r["movement_type"] for r in rows} == {"101"} and all(r["plant"] == "PNQ-B" for r in rows)
    assert len({r["header_text"] for r in rows}) == len(vouchers)  # one GRN = one voucher = >=1 CSV rows


async def test_export_access(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/export/grns", headers=await _h(client, "ramesh@munshi.demo"))).status_code == 403
    pm = await _h(client, "anita@munshi.demo")
    assert (await client.get("/api/export/grns?site=MAA-C", headers=pm)).status_code == 403
    assert (await client.get("/api/export/grns?fmt=xls", headers=pm)).status_code == 400


async def test_looker_link(client: httpx.AsyncClient) -> None:
    from urllib.parse import parse_qs, urlparse

    r = (await client.get("/api/analytics/looker-link", headers=await _h(client, "anita@munshi.demo"))).json()
    q = parse_qs(urlparse(r["url"]).query)
    assert r["url"].startswith("https://lookerstudio.google.com/reporting/create?")
    assert q["ds.ds0.connector"] == ["bigQuery"] and len(r["views"]) == 7 and q["ds.ds6.tableId"] == ["v_eval_accuracy"]
    assert (await client.get("/api/analytics/looker-link",
                             headers=await _h(client, "ramesh@munshi.demo"))).status_code == 403
