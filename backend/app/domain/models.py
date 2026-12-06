"""Mock ERP data model (SQLAlchemy 2, portable: SQLite in tests, Postgres in prod).

Design (v2, 2026-11-29):
- users: supervisors / PMs / accounts. Every write records WHO did it.
- purchase_orders -> po_lines -> po_schedules: big POs delivered in dated instalments. Deliveries consume schedules,
  so "expected today" is real and a second truck the same day is not wrongly compared to an already-met schedule.
- grns (header: vendor + challan + truck + photo) -> grn_lines (one per item on the challan).
  A challan is unique per vendor while posted (posted_key); the same vendor with a NEW challan is a normal delivery.
- approvals: one approval request per GRN (covers all its exceptions), with assignee, decider, time and note.
- inventory_ledger and cash_ledger are APPEND-ONLY: opening balances, receipts, site issues (consumption), reversals.
- audit_events: durable, human-readable trail of every business action (posted, reversed, blocked, decided...).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(UTC)


QTY = Numeric(14, 3)
MONEY = Numeric(14, 2)


SCHEMA_VERSION = "11-push"  # bump when tables change: the demo DB is rebuilt + reseeded on startup


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSON, list[Any]: JSON}


class Site(Base):
    __tablename__ = "sites"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(128))
    city: Mapped[str] = mapped_column(String(64))
    address: Mapped[str] = mapped_column(String(256), default="")
    language_pref: Mapped[str] = mapped_column(String(8))  # hi | ta | en
    timezone: Mapped[str] = mapped_column(String(40), default="Asia/Kolkata", server_default="Asia/Kolkata")
    backup_approver_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", use_alter=True,
                                                                      name="fk_sites_backup_approver"), nullable=True)
    lat: Mapped[float | None] = mapped_column(nullable=True)
    lng: Mapped[float | None] = mapped_column(nullable=True)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    email: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(160), nullable=True)
    role: Mapped[str] = mapped_column(String(16))  # supervisor | pm | accounts | admin
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id"), nullable=True)
    phone: Mapped[str] = mapped_column(String(20), default="")
    language: Mapped[str] = mapped_column(String(8), default="hi")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UsageDaily(Base):
    """AI usage per user per day (voice seconds, tokens, sessions, photo reads, off-topic turns) for quotas."""
    __tablename__ = "usage_daily"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    day: Mapped[date] = mapped_column(Date)
    live_seconds: Mapped[int] = mapped_column(Integer, default=0)
    tokens: Mapped[int] = mapped_column(Integer, default=0)
    sessions: Mapped[int] = mapped_column(Integer, default=0)
    photos: Mapped[int] = mapped_column(Integer, default=0)
    off_topic_turns: Mapped[int] = mapped_column(Integer, default=0)
    analyst_requests: Mapped[int] = mapped_column(Integer, default=0)


class Worker(Base):
    __tablename__ = "workers"
    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    name: Mapped[str] = mapped_column(String(64))
    aliases: Mapped[list[Any]] = mapped_column(JSON, default=list)
    role: Mapped[str] = mapped_column(String(32))  # mistri | mason | mazdoor | helper
    daily_rate: Mapped[Decimal] = mapped_column(MONEY)


class Vendor(Base):
    __tablename__ = "vendors"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    aliases: Mapped[list[Any]] = mapped_column(JSON, default=list)
    gstin: Mapped[str] = mapped_column(String(20))
    phone: Mapped[str] = mapped_column(String(20), default="")
    category: Mapped[str] = mapped_column(String(32), default="")
    reliability_score: Mapped[float] = mapped_column(default=1.0)


class Item(Base):
    __tablename__ = "items"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    aliases: Mapped[list[Any]] = mapped_column(JSON, default=list)
    uom: Mapped[str] = mapped_column(String(16))  # base uom: bag | kg | cft | nos
    category: Mapped[str] = mapped_column(String(32))


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"))
    po_no: Mapped[str] = mapped_column(String(32), unique=True)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | closed
    approved_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    valid_till: Mapped[date | None] = mapped_column(Date, nullable=True)


class POLine(Base):
    __tablename__ = "po_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id"))
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    qty_ordered: Mapped[Decimal] = mapped_column(QTY)
    qty_received: Mapped[Decimal] = mapped_column(QTY, default=Decimal(0))
    rate: Mapped[Decimal] = mapped_column(MONEY)
    tolerance_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal(0))


class POSchedule(Base):
    """Dated delivery instalment of a PO line. Deliveries consume the earliest open instalment due <= today."""
    __tablename__ = "po_schedules"
    id: Mapped[int] = mapped_column(primary_key=True)
    po_line_id: Mapped[int] = mapped_column(ForeignKey("po_lines.id"))
    due_date: Mapped[date] = mapped_column(Date)
    qty: Mapped[Decimal] = mapped_column(QTY)
    qty_received: Mapped[Decimal] = mapped_column(QTY, default=Decimal(0))
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | partial | fulfilled


class RateContract(Base):
    __tablename__ = "rate_contracts"
    id: Mapped[int] = mapped_column(primary_key=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"))
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    max_rate: Mapped[Decimal] = mapped_column(MONEY)
    valid_from: Mapped[date] = mapped_column(Date)
    valid_to: Mapped[date] = mapped_column(Date)


class GRN(Base):
    """Goods receipt header. status: draft | posted | discarded | reversed.
    approval_status: none | pending | approved | rejected | auto_accepted | void."""
    __tablename__ = "grns"
    id: Mapped[int] = mapped_column(primary_key=True)
    grn_no: Mapped[int | None] = mapped_column(Integer, unique=True, nullable=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"))
    po_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_orders.id"), nullable=True)
    challan_no: Mapped[str] = mapped_column(String(32))
    truck_no: Mapped[str | None] = mapped_column(String(20), nullable=True)
    photo_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="draft")
    approval_status: Mapped[str] = mapped_column(String(16), default="none")
    payment_hold: Mapped[bool] = mapped_column(Boolean, default=False)
    posted_key: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)  # vendor:challan while posted
    session_id: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(64))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    next_action: Mapped[str] = mapped_column(String(24))
    readback: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    evaluation: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    value_inr: Mapped[Decimal] = mapped_column(MONEY, default=Decimal(0))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reversal_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)


class GRNLine(Base):
    __tablename__ = "grn_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    grn_id: Mapped[int] = mapped_column(ForeignKey("grns.id"))
    line_no: Mapped[int] = mapped_column(Integer)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    po_line_id: Mapped[int | None] = mapped_column(ForeignKey("po_lines.id"), nullable=True)
    schedule_id: Mapped[int | None] = mapped_column(ForeignKey("po_schedules.id"), nullable=True)
    uom: Mapped[str] = mapped_column(String(16))
    qty_spoken: Mapped[Decimal] = mapped_column(QTY)
    qty_challan: Mapped[Decimal | None] = mapped_column(QTY, nullable=True)
    qty_accepted: Mapped[Decimal] = mapped_column(QTY)
    rate: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)


class InventoryLedger(Base):
    __tablename__ = "inventory_ledger"
    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    delta: Mapped[Decimal] = mapped_column(QTY)
    ref_type: Mapped[str] = mapped_column(String(24))  # opening | grn | grn_reversal | issue
    ref_id: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CashLedger(Base):
    __tablename__ = "cash_ledger"
    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    amount: Mapped[Decimal] = mapped_column(MONEY)  # negative = spent
    category: Mapped[str] = mapped_column(String(32))
    note: Mapped[str] = mapped_column(Text, default="")
    photo_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    session_id: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reverses_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # compensating row for an undo
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Attendance(Base):
    __tablename__ = "attendance"
    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    day: Mapped[date] = mapped_column(Date)
    total: Mapped[int] = mapped_column(Integer)
    role_counts: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    absent: Mapped[list[Any]] = mapped_column(JSON, default=list)
    session_id: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="posted", server_default="posted")  # posted | reversed
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ExceptionRecord(Base):
    __tablename__ = "exceptions"
    id: Mapped[int] = mapped_column(primary_key=True)
    grn_id: Mapped[int] = mapped_column(ForeignKey("grns.id"))
    line_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    type: Mapped[str] = mapped_column(String(32))
    severity: Mapped[str] = mapped_column(String(8))
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open|approved|rejected|auto_accepted|void
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Approval(Base):
    """One approval request per GRN with approval-type exceptions. The PM's decision is recorded here."""
    __tablename__ = "approvals"
    id: Mapped[int] = mapped_column(primary_key=True)
    grn_id: Mapped[int] = mapped_column(ForeignKey("grns.id"))
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    reasons: Mapped[list[Any]] = mapped_column(JSON, default=list)  # exception types
    summary: Mapped[str] = mapped_column(Text, default="")
    value_at_risk_inr: Mapped[Decimal] = mapped_column(MONEY, default=Decimal(0))
    requested_by: Mapped[str] = mapped_column(String(64))
    assigned_to: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | approved | rejected | void
    decided_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    escalation_stage: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # 0 new, 1 reminded, 2 backup
    last_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id"), nullable=True)
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(32))  # grn_posted | grn_reversed | duplicate_blocked | approval_* ...
    entity: Mapped[str] = mapped_column(String(16), default="grn")
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Draft(Base):
    """Two-phase drafts for non-delivery writes (attendance, expense). Deliveries draft in `grns` itself."""
    __tablename__ = "drafts"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    session_id: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft | posted | discarded | reversed
    ref_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Photo(Base):
    """Uploaded challan / truck photos. Access is checked against site_id; sha256 detects re-used photos."""
    __tablename__ = "photos"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id"), nullable=True)
    uploaded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    kind: Mapped[str] = mapped_column(String(16), default="challan")
    mime: Mapped[str] = mapped_column(String(32))
    ext: Mapped[str] = mapped_column(String(8))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size: Mapped[int] = mapped_column(Integer)
    gps: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)  # from EXIF, kept as evidence
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SiteInvite(Base):
    """PM-issued code that lets a new supervisor join one site (self-signup to any site only in DEMO_MODE)."""
    __tablename__ = "site_invites"
    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    uses_left: Mapped[int] = mapped_column(Integer, default=1)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class OfflineEntry(Base):
    """A voice note (+ challan photo) recorded with no network and uploaded later. It only ever becomes DRAFTS."""
    __tablename__ = "offline_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    status: Mapped[str] = mapped_column(String(16), default="received")  # received|processing|needs_confirm|unclear|failed
    audio_key: Mapped[str] = mapped_column(String(128))
    photo_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    gps: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    recorded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    extract: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    draft_ids: Mapped[list[Any]] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (UniqueConstraint("user_id", "client_id", name="uq_offline_user_client"),)


class PushSubscription(Base):
    """A browser Web Push subscription (VAPID) for a PM, so approval alerts arrive with the tab closed."""
    __tablename__ = "push_subscriptions"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    endpoint: Mapped[str] = mapped_column(String(512), unique=True)
    p256dh: Mapped[str] = mapped_column(String(128))
    auth: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Counter(Base):
    """Gap-free document numbers (GRN). Incremented with UPDATE … RETURNING, so concurrent commits never collide."""
    __tablename__ = "counters"
    name: Mapped[str] = mapped_column(String(32), primary_key=True)
    value: Mapped[int] = mapped_column(Integer)


class AppMeta(Base):
    __tablename__ = "app_meta"
    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    value: Mapped[str] = mapped_column(String(64))
