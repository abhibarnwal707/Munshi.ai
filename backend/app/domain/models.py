"""SQLAlchemy 2 models for the mock ERP. Portable types (JSON, Numeric) so tests run on SQLite and prod on Postgres.

Ledgers (`inventory_ledger`, `cash_ledger`) are APPEND-ONLY: undo writes compensating rows, never UPDATE/DELETE.
3-day scope: one line per delivery (delivery_lines folded into deliveries), see docs/decisions.md.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(UTC)


QTY = Numeric(14, 3)
MONEY = Numeric(14, 2)


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSON, list[Any]: JSON}


class Site(Base):
    __tablename__ = "sites"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(128))
    city: Mapped[str] = mapped_column(String(64))
    language_pref: Mapped[str] = mapped_column(String(8))  # hi | ta | en
    supervisor: Mapped[str] = mapped_column(String(64))
    pm_name: Mapped[str] = mapped_column(String(64))


class Worker(Base):
    __tablename__ = "workers"
    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    name: Mapped[str] = mapped_column(String(64))
    aliases: Mapped[list[Any]] = mapped_column(JSON, default=list)
    role: Mapped[str] = mapped_column(String(32))  # mistri | mason | mazdoor | helper | supervisor
    daily_rate: Mapped[Decimal] = mapped_column(MONEY)


class Vendor(Base):
    __tablename__ = "vendors"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    aliases: Mapped[list[Any]] = mapped_column(JSON, default=list)
    gstin: Mapped[str] = mapped_column(String(20))
    reliability_score: Mapped[float] = mapped_column(default=1.0)


class Item(Base):
    __tablename__ = "items"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    aliases: Mapped[list[Any]] = mapped_column(JSON, default=list)
    uom: Mapped[str] = mapped_column(String(16))  # base uom: bag | kg | cft | nos
    category: Mapped[str] = mapped_column(String(32))  # cement | steel | sand | aggregate | bricks


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"))
    po_no: Mapped[str] = mapped_column(String(32), unique=True)
    status: Mapped[str] = mapped_column(String(16), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class POLine(Base):
    __tablename__ = "po_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id"))
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    qty_ordered: Mapped[Decimal] = mapped_column(QTY)
    qty_received: Mapped[Decimal] = mapped_column(QTY, default=Decimal(0))
    rate: Mapped[Decimal] = mapped_column(MONEY)
    tolerance_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal(0))
    scheduled_qty: Mapped[Decimal | None] = mapped_column(QTY, nullable=True)
    scheduled_date: Mapped[date | None] = mapped_column(Date, nullable=True)


class RateContract(Base):
    __tablename__ = "rate_contracts"
    id: Mapped[int] = mapped_column(primary_key=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"))
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    max_rate: Mapped[Decimal] = mapped_column(MONEY)
    valid_from: Mapped[date] = mapped_column(Date)
    valid_to: Mapped[date] = mapped_column(Date)


class StockParam(Base):
    """Opening stock + average daily consumption per site/item (drives the stock-low nudge, plan F4)."""
    __tablename__ = "stock_params"
    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    opening_stock: Mapped[Decimal] = mapped_column(QTY)
    avg_daily_use: Mapped[Decimal] = mapped_column(QTY)


class Delivery(Base):
    """GRN header + its single line. Status: draft | posted | discarded | reversed.
    approval_status: none | pending | approved | rejected | auto_accepted."""
    __tablename__ = "deliveries"
    id: Mapped[int] = mapped_column(primary_key=True)
    grn_no: Mapped[int | None] = mapped_column(Integer, unique=True, nullable=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"))
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    po_line_id: Mapped[int | None] = mapped_column(ForeignKey("po_lines.id"), nullable=True)
    challan_no: Mapped[str] = mapped_column(String(32))
    truck_no: Mapped[str | None] = mapped_column(String(20), nullable=True)
    photo_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="draft")
    approval_status: Mapped[str] = mapped_column(String(16), default="none")
    payment_hold: Mapped[bool] = mapped_column(Boolean, default=False)
    # Idempotency: "vendor_id:challan_no" while posted; NULL when draft/reversed. UNIQUE blocks double-posting.
    posted_key: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    session_id: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(64))
    uom: Mapped[str] = mapped_column(String(16))
    qty_spoken: Mapped[Decimal] = mapped_column(QTY)
    qty_challan: Mapped[Decimal | None] = mapped_column(QTY, nullable=True)
    qty_po_open: Mapped[Decimal | None] = mapped_column(QTY, nullable=True)
    qty_accepted: Mapped[Decimal] = mapped_column(QTY)
    rate: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    next_action: Mapped[str] = mapped_column(String(24))
    readback: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    evaluation: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # F1: transcripts, geo, confirm words
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class InventoryLedger(Base):
    __tablename__ = "inventory_ledger"
    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    delta: Mapped[Decimal] = mapped_column(QTY)
    ref_type: Mapped[str] = mapped_column(String(24))  # grn | grn_reversal
    ref_id: Mapped[int] = mapped_column(Integer)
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
    ref_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # for reversals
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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ExceptionRecord(Base):
    __tablename__ = "exceptions"
    id: Mapped[int] = mapped_column(primary_key=True)
    delivery_id: Mapped[int] = mapped_column(ForeignKey("deliveries.id"))
    type: Mapped[str] = mapped_column(String(32))
    severity: Mapped[str] = mapped_column(String(8))
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open|approved|rejected|auto_accepted|void
    decided_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Draft(Base):
    """Two-phase drafts for non-delivery writes (attendance, expense). Deliveries draft in `deliveries` itself."""
    __tablename__ = "drafts"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))  # attendance | expense
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    session_id: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft | posted | discarded
    ref_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # id of the posted row
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
