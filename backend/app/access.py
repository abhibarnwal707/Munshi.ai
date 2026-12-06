"""Site-level access control for every read path (REST, SSE, photos, tools).

- supervisor: their own site
- pm:         the site(s) they manage (users.site_id today; a user_sites mapping can extend this)
- admin:      all sites. Not available via self-signup; created with scripts/create_admin.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select

from app.db.base import session_factory
from app.domain.models import Site, User

ADMIN = "admin"
# events with no site data that are safe for everyone (no names, numbers or transcripts)
GLOBAL_KINDS = {"demo_reset"}


@dataclass(frozen=True)
class Scope:
    user_id: int
    role: str
    site_ids: frozenset[int] = field(default_factory=frozenset)
    site_codes: frozenset[str] = field(default_factory=frozenset)

    @property
    def is_admin(self) -> bool:
        return self.role == ADMIN

    def has_site_id(self, site_id: int | None) -> bool:
        return self.is_admin or (site_id is not None and site_id in self.site_ids)

    def has_site_code(self, code: str | None) -> bool:
        return self.is_admin or (code is not None and code in self.site_codes)


async def scope_for(user: User) -> Scope:
    async with session_factory()() as db:
        sites = list((await db.execute(select(Site))).scalars())
    ids = {s.id for s in sites} if user.role == ADMIN else {user.site_id} if user.site_id else set()
    return Scope(user.id, user.role, frozenset(ids), frozenset(s.code for s in sites if s.id in ids))


async def resolve_site(user: User, code: str | None) -> Site:
    """The site a request is about: the caller's own site by default; another site only if allowed (else 403)."""
    sc = await scope_for(user)
    async with session_factory()() as db:
        if code is None:
            if user.site_id is None:
                site = (await db.execute(select(Site).order_by(Site.id))).scalars().first()
            else:
                site = await db.get(Site, user.site_id)
        else:
            site = (await db.execute(select(Site).where(Site.code == code))).scalar_one_or_none()
    if site is None:
        raise HTTPException(404, "unknown site")
    if not sc.has_site_id(site.id):
        raise HTTPException(403, "you don't have access to this site")
    return site


async def escalated_to(user: User) -> set[int]:
    """Approval ids escalated to this user as a site's backup approver (they see and decide only those)."""
    from app.domain.models import Approval

    if user.role != "pm":
        return set()
    async with session_factory()() as db:
        site_ids = [s.id for s in (await db.execute(select(Site).where(Site.backup_approver_id == user.id))).scalars()]
        if not site_ids:
            return set()
        q = select(Approval.id).where(Approval.site_id.in_(site_ids), Approval.escalation_stage >= 2)
        return set((await db.execute(q)).scalars())


def event_visible(evt: dict[str, Any], sc: Scope) -> bool:
    """SSE filter: an event is delivered only to callers allowed to see its site."""
    if evt.get("kind") in GLOBAL_KINDS:
        return True
    return sc.has_site_code(evt.get("site"))
