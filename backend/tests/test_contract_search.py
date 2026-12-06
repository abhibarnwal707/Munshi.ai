"""explain_policy attaches the contract clause found by Vertex AI Search; search failures never break it."""

import httpx
import pytest

from app.services import contract_search


async def test_clause_prefers_vendor_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake(q: str, n: int = 2) -> list[dict[str, str]]:
        return [{"source": "Rate contract: Tata Tiscon", "doc_id": "RC-TATA-2026", "clause": "tata clause"},
                {"source": "Rate contract: Ambuja Cement", "doc_id": "RC-AMBUJA-2026", "clause": "Shortages ... approval"},
                {"source": "Site rules", "doc_id": "SITE-RULES-2026", "clause": "rule"}]

    monkeypatch.setattr(contract_search, "search", fake)
    r = await contract_search.clauses_for("Ambuja Cement", ["SHORTAGE"])
    assert r["SHORTAGE"]["doc_id"] == "RC-AMBUJA-2026"


async def test_search_off_or_failing(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "vertex_search_engine", "")
    assert await contract_search.search("anything") == []
    monkeypatch.setattr(get_settings(), "vertex_search_engine", "projects/x/engines/y")

    def boom(q: str, n: int) -> list[dict[str, str]]:
        raise RuntimeError("down")

    monkeypatch.setattr(contract_search, "_search_sync", boom)
    assert await contract_search.search("anything") == []  # never breaks the explanation
