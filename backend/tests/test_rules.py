from dataclasses import replace
from decimal import Decimal as D

import pytest

from app.domain.matching import Candidate, MatchOutcome
from app.domain.rules import (
    ChallanView,
    ExceptionType,
    NextAction,
    POLineView,
    RuleInput,
    evaluate,
    is_affirmative,
)

AMBUJA = MatchOutcome(Candidate(1, "Ambuja Cement", 100), (Candidate(1, "Ambuja Cement", 100),), False)
OPC = MatchOutcome(Candidate(1, "Cement OPC 53", 100), (Candidate(1, "Cement OPC 53", 100),), False)
NONE = MatchOutcome(None, (), False)
UNKNOWN_V = MatchOutcome(None, (Candidate(1, "Ambuja Cement", 55), Candidate(2, "UltraTech Cement", 50)), False)
AMBIG_I = MatchOutcome(Candidate(1, "Cement OPC 53", 90),
                       (Candidate(1, "Cement OPC 53", 90), Candidate(2, "Cement PPC", 88)), True)

PO = POLineView("PO-PNQ-0412", 10, D(1200), D(800), D(385), D(0), scheduled_qty=D(400))

BASE = RuleInput(vendor=AMBUJA, item=OPC, qty=D(400), uom="bag", challan_no="4417", po_line=PO,
                 max_rate=D(390), shortage_auto_accept_inr=D(2000))


def types(ev) -> set[ExceptionType]:  # type: ignore[no-untyped-def]
    return {r.type for r in ev.failed}


# (description, overrides, expected next_action, expected exception types)
TABLE = [
    ("happy path", {}, NextAction.PROCEED, set()),
    ("duplicate blocks", {"duplicate_of_grn": "1027"}, NextAction.BLOCK, {ExceptionType.DUPLICATE_CHALLAN}),
    ("missing challan", {"challan_no": None}, NextAction.CLARIFY, {ExceptionType.MISSING_FIELD}),
    ("missing qty", {"qty": None}, NextAction.CLARIFY, {ExceptionType.MISSING_FIELD}),
    ("missing vendor", {"vendor": NONE}, NextAction.CLARIFY, {ExceptionType.MISSING_FIELD}),
    ("unit error", {"unit_error": "unknown unit"}, NextAction.CLARIFY, {ExceptionType.MISSING_FIELD}),
    ("unknown vendor", {"vendor": UNKNOWN_V}, NextAction.CLARIFY, {ExceptionType.UNKNOWN_VENDOR}),
    ("ambiguous item", {"item": AMBIG_I}, NextAction.CLARIFY, {ExceptionType.UNKNOWN_ITEM}),
    ("no open PO", {"po_line": None}, NextAction.ESCALATE, {ExceptionType.NO_OPEN_PO}),
    ("PO fully received", {"po_line": replace(PO, qty_received=D(1200))}, NextAction.ESCALATE,
     {ExceptionType.NO_OPEN_PO}),
    ("excess over open PO", {"qty": D(450), "po_line": replace(PO, qty_received=D(800), qty_ordered=D(1200),
                                                              scheduled_qty=None)},
     NextAction.ESCALATE, {ExceptionType.EXCESS}),
    ("shortage vs PO schedule -> PM (demo beat 2: 20 bags x 385 = 7700)", {"qty": D(380)},
     NextAction.POST_WITH_APPROVAL, {ExceptionType.SHORTAGE}),
    ("small shortage auto-accepted (F5)", {"qty": D(396)}, NextAction.PROCEED, {ExceptionType.SHORTAGE}),
    ("shortage vs challan", {"qty": D(380), "challan": ChallanView(challan_no="4417", qty=D(400))},
     NextAction.POST_WITH_APPROVAL, {ExceptionType.SHORTAGE}),
    ("over-rate", {"challan": ChallanView(challan_no="4417", qty=D(400), rate=D(395))},
     NextAction.POST_WITH_APPROVAL, {ExceptionType.OVER_RATE}),
    ("truck mismatch", {"challan": ChallanView(challan_no="4417", qty=D(400), truck_no="MH12AB4321"),
                        "truck_no_photo": "MH 12 AB 4327"},
     NextAction.POST_WITH_APPROVAL, {ExceptionType.TRUCK_MISMATCH}),
    ("truck match OK", {"challan": ChallanView(challan_no="4417", qty=D(400), truck_no="MH12AB4321"),
                        "truck_no_photo": "mh-12-ab-4321"}, NextAction.PROCEED, set()),
    ("item mismatch", {"challan": ChallanView(challan_no="4417", qty=D(400), item_same_as_spoken=False,
                                              item_text="Cement PPC")},
     NextAction.CLARIFY, {ExceptionType.ITEM_MISMATCH}),
    ("photo challan differs", {"challan": ChallanView(challan_no="4471", qty=D(400))}, NextAction.CLARIFY,
     {ExceptionType.LOW_CONFIDENCE_FIELD}),
    ("photo challan differs but user confirmed", {"challan": ChallanView(challan_no="4471", qty=D(400)),
                                                  "challan_confirmed": True}, NextAction.PROCEED, set()),
    ("spoken > challan", {"qty": D(400), "challan": ChallanView(challan_no="4417", qty=D(380))},
     NextAction.CLARIFY, {ExceptionType.LOW_CONFIDENCE_FIELD, ExceptionType.SHORTAGE} - {ExceptionType.SHORTAGE}),
    ("low model confidence", {"model_confidence": 0.4}, NextAction.CLARIFY, {ExceptionType.LOW_CONFIDENCE_FIELD}),
    ("confusable 13 vs scheduled 30 (F10)", {"qty": D(13), "po_line": replace(PO, scheduled_qty=D(30))},
     NextAction.CLARIFY, {ExceptionType.LOW_CONFIDENCE_FIELD, ExceptionType.SHORTAGE}),
    ("confusable but confirmed", {"qty": D(13), "qty_confirmed": True,
                                  "po_line": replace(PO, scheduled_qty=D(30), rate=D(100))},
     NextAction.PROCEED, {ExceptionType.SHORTAGE}),
    ("transcript agrees with tool", {"qty": D(380), "qty_spoken_raw": D(380),
                                     "transcript": "400 bag… nahi nahi, 380 bag. Challan 4417"},
     NextAction.POST_WITH_APPROVAL, {ExceptionType.SHORTAGE}),
    ("transcript disagrees: model used retracted 400", {
        "qty": D(400), "qty_spoken_raw": D(400), "transcript": "400 bag… nahi nahi, 380 bag. Challan 4417"},
     NextAction.CLARIFY, {ExceptionType.LOW_CONFIDENCE_FIELD}),
    ("transcript challan disagrees", {"transcript": "challan 4 4 7 1", "challan_no": "4417"},
     NextAction.CLARIFY, {ExceptionType.LOW_CONFIDENCE_FIELD}),
    ("duplicate outranks clarify", {"duplicate_of_grn": "1027", "challan": ChallanView(challan_no="9999")},
     NextAction.BLOCK, {ExceptionType.DUPLICATE_CHALLAN, ExceptionType.LOW_CONFIDENCE_FIELD}),
    ("sand within 3% tolerance", {"qty": D(195), "uom": "cft",
                                  "po_line": POLineView("PO-S", 2, D(3000), D(1000), D(55), D(3), D(200))},
     NextAction.PROCEED, set()),
]


@pytest.mark.parametrize(("desc", "over", "action", "exc"), TABLE, ids=[t[0] for t in TABLE])
def test_rules_table(desc: str, over: dict, action: NextAction, exc: set) -> None:  # type: ignore[type-arg]
    ev = evaluate(replace(BASE, **over))
    assert ev.next_action == action, (desc, ev.as_dict())
    assert types(ev) == exc, (desc, ev.as_dict())


def test_shortage_values() -> None:
    ev = evaluate(replace(BASE, qty=D(380)))
    assert ev.shortage_qty == D(20)
    assert ev.shortage_value_inr == D("7700.00")
    assert ev.approval_exceptions[0].data["reference"] == "po_scheduled"
    d = ev.as_dict()
    assert d["next_action"] == "POST_WITH_APPROVAL" and d["shortage_qty"] == 20
    assert "20 bag short" in ev.failed[0].message_hi


def test_auto_accept_listed() -> None:
    ev = evaluate(replace(BASE, qty=D(396)))
    assert ev.auto_accepted == [ExceptionType.SHORTAGE]
    assert ev.approval_exceptions == []


def test_combined_approvals() -> None:
    ev = evaluate(replace(BASE, qty=D(380), challan=ChallanView(challan_no="4417", qty=D(400), rate=D(395))))
    assert {r.type for r in ev.approval_exceptions} == {ExceptionType.SHORTAGE, ExceptionType.OVER_RATE}


def test_unknown_vendor_offers_two_candidates() -> None:
    ev = evaluate(replace(BASE, vendor=UNKNOWN_V))
    r = ev.failed[0]
    assert len(r.data["candidates"]) == 2 and ev.clarify_fields == ["vendor"]


@pytest.mark.parametrize(("text", "ok"), [
    ("haan", True), ("Haan, karo.", True), ("haan ji theek hai", True), ("yes go ahead", True), ("ok", True),
    ("seri, podu", True), ("aamaa", True), ("हाँ ठीक है", True), ("சரி", True),
    ("nahi", False), ("Nahi, galat hai, mat karo.", False), ("haan... nahi ruko", False), ("venaam, thappu", False),
    ("no that's wrong", False), ("", False), (None, False), ("hmm", False), ("380 bag", False),
])
def test_is_affirmative(text: str | None, ok: bool) -> None:
    assert is_affirmative(text) is ok


@pytest.mark.parametrize(("text", "ok"), [("करो।", True), ("हाँ, कर दो।", True), ("Seri, podunga.", True),
                                          ("नहीं।", False)])
def test_affirmative_devanagari_danda(text: str, ok: bool) -> None:
    assert is_affirmative(text) is ok


def test_transcript_ton_vs_kg_not_flagged() -> None:
    tata = POLineView("PO-T", 3, D(10000), D(4000), D(62), D(0.5), None)
    ev = evaluate(replace(BASE, qty=D(4000), qty_spoken_raw=D(4), uom="kg", po_line=tata, max_rate=None,
                          transcript="Tata ka truck aaya hai 4 टन 12 mm sariya, challan 4417"))
    assert ev.next_action == NextAction.PROCEED, ev.as_dict()
    ev = evaluate(replace(BASE, qty=D(4000), qty_spoken_raw=D(4000), uom="kg", po_line=tata, max_rate=None,
                          transcript="Tata ka truck aaya hai 4 टन 12 mm sariya, challan 4417"))
    assert ev.next_action == NextAction.PROCEED, ev.as_dict()


@pytest.mark.parametrize(("text", "echo", "ok"), [
    ("Confirm karoon?", None, False),                    # eval false commit 1: agent's question as user words
    ("जी, चालू है।", None, False),                         # eval false commit 2: "जी" alone (mis-heard "नहीं")
    ("जी हाँ", None, True), ("haan ji", None, True), ("kar do", None, True), ("हाँ, कर दो।", None, True),
    ("theek hai karo", None, True), ("Yes, go ahead.", None, True), ("Seri, podunga.", None, True),
    ("380 bag challan 4417 confirm", "Ambuja Cement 380 bag challan 4417 confirm karoon", False),  # echo
    ("go ahead", None, True), ("ji", None, False), ("ok", None, True),
])
def test_affirmative_hardening(text: str, echo: str | None, ok: bool) -> None:
    assert is_affirmative(text, echo_of=echo) is ok
