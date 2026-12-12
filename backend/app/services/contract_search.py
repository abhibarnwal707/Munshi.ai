"""Vertex AI Search over the contract documents (rate contracts per vendor + site goods-receipt rules), for
"explain why" answers that quote the clause. The decision itself never comes from search: the rules engine
decides from the database, and search only finds the clause text that says the same thing.
Engine: settings.vertex_search_engine (empty = off). Documents: gs://<bucket>/contracts/ (fictional samples, eval/contracts/).
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
from typing import Any

from app.config import get_settings

log = logging.getLogger("munshi.search")
_TAG = re.compile(r"<[^>]+>")


def _creds_token() -> str:
    import google.auth
    from google.auth.transport.requests import Request

    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    creds.refresh(Request())
    return str(creds.token)


def _search_sync(query: str, n: int) -> list[dict[str, Any]]:
    import httpx

    s = get_settings()
    url = f"https://discoveryengine.googleapis.com/v1/{s.vertex_search_engine}/servingConfigs/default_search:search"
    body = {"query": query, "pageSize": n, "contentSearchSpec": {"snippetSpec": {"returnSnippet": True}}}
    r = httpx.post(url, json=body, timeout=10, headers={"Authorization": f"Bearer {_creds_token()}",
                                                        "X-Goog-User-Project": s.google_cloud_project})
    r.raise_for_status()
    out = []
    for res in r.json().get("results", []):
        d = res.get("document", {}).get("derivedStructData", {})
        snip = (d.get("snippets") or [{}])[0].get("snippet", "")
        link = d.get("link", "")
        out.append({"source": d.get("title", ""), "doc_id": link.rsplit("/", 1)[-1].removesuffix(".html"),
                    "clause": html.unescape(_TAG.sub("", snip)).strip()})
    return out


async def search(query: str, n: int = 2) -> list[dict[str, Any]]:
    if not get_settings().vertex_search_engine:
        return []
    try:
        return await asyncio.to_thread(_search_sync, query, n)
    except Exception as e:  # search is supporting evidence only: never break the explanation
        log.warning("contract search failed: %s", e)
        return []


QUERY = {"SHORTAGE": "shortage approval before payment", "OVER_RATE": "invoice above the contract rate payable only at the contract rate",
         "EXCESS": "excess quantity purchase order amendment", "DUPLICATE_CHALLAN": "challan billed once duplicate",
         "SUSPECTED_DUPLICATE": "same truck same quantity new challan 24 hours",
         "DUPLICATE_PHOTO": "photographs of challans for that delivery", "TRUCK_MISMATCH": "vehicle registration mismatch",
         "LOW_CONFIDENCE_FIELD": "read back challan digit by digit confirmation"}


async def clauses_for(vendor: str | None, reason_types: list[str]) -> dict[str, dict[str, Any]]:
    """Best clause per reason, preferring the vendor's own contract, else the site rules."""
    out: dict[str, dict[str, Any]] = {}
    first = (vendor or "").split()[0].upper() if vendor else ""
    for t in reason_types:
        hits = await search(f"{vendor or ''} {QUERY.get(t, t.lower().replace('_', ' '))}", 3)
        pick = next((h for h in hits if first and h["doc_id"].startswith(f"RC-{first}")), None) or \
            next((h for h in hits if h["doc_id"].startswith("SITE-RULES")), None) or (hits[0] if hits else None)
        if pick and pick["clause"]:
            out[t] = pick
    return out
