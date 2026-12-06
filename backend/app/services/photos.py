"""Photo storage: bytes on local disk (dev) or Cloud Storage (prod); metadata + access info in the `photos` table.

Ids are long random tokens (not guessable). Every read through the API checks the photo's site against the caller.
"""

from __future__ import annotations

import asyncio
import hashlib
import secrets
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.db.base import session_factory
from app.domain.models import Photo

_MAGIC = [(b"\xff\xd8\xff", "image/jpeg", ".jpg"), (b"\x89PNG\r\n\x1a\n", "image/png", ".png")]


class BadImage(ValueError):
    pass


def sniff(data: bytes) -> tuple[str, str]:
    """Trust the bytes, not the client's content-type: JPEG, PNG, WebP or HEIC only."""
    for magic, mime, ext in _MAGIC:
        if data.startswith(magic):
            return mime, ext
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", ".webp"
    if data[4:8] == b"ftyp" and data[8:12] in (b"heic", b"heix", b"mif1", b"heim", b"heis"):
        return "image/heic", ".heic"
    raise BadImage("only JPEG, PNG, WebP or HEIC photos are accepted")


def _gps(exif: Any) -> dict[str, float] | None:
    try:
        g = exif.get_ifd(0x8825)  # GPSInfo
        if not g or 2 not in g or 4 not in g:
            return None

        def deg(v: Any, ref: str) -> float:
            d = float(v[0]) + float(v[1]) / 60 + float(v[2]) / 3600
            return round(-d if ref in ("S", "W") else d, 6)

        return {"lat": deg(g[2], g.get(1, "N")), "lng": deg(g[4], g.get(3, "E"))}
    except Exception:
        return None


def clean_image(data: bytes, mime: str) -> tuple[bytes, dict[str, float] | None]:
    """Strip EXIF/metadata (phone model, timestamps, owner) by re-encoding; keep GPS separately as evidence.
    The image is rotated upright first, since dropping EXIF also drops the orientation flag. HEIC is kept as is
    (Pillow can't decode it without an extra plugin)."""
    if mime == "image/heic":
        return data, None
    import io

    from PIL import Image, ImageOps

    try:
        im = Image.open(io.BytesIO(data))
        gps = _gps(im.getexif())
        im = ImageOps.exif_transpose(im)
        out = io.BytesIO()
        if mime == "image/jpeg":
            im.convert("RGB").save(out, "JPEG", quality=90, optimize=True)
        elif mime == "image/png":
            im.save(out, "PNG", optimize=True)
        else:
            im.save(out, "WEBP", quality=90)
        return out.getvalue(), gps
    except Exception as e:  # corrupted file that still had valid magic bytes
        raise BadImage("the photo could not be read") from e


def new_photo_id() -> str:
    return "P-" + secrets.token_urlsafe(16)


async def save_photo(data: bytes, content_type: str = "", *, site_id: int | None = None,
                     uploaded_by_id: int | None = None, kind: str = "challan") -> str:
    s = get_settings()
    raw = data  # hash the original bytes, so re-uploading the same file is detectable
    mime, ext = sniff(data)
    data, gps = clean_image(data, mime)
    pid = new_photo_id()
    if s.photo_store == "gcs":
        from google.cloud import storage

        def _up() -> None:
            b = storage.Client(project=s.google_cloud_project).bucket(s.gcs_bucket)
            b.blob(f"photos/{pid}{ext}").upload_from_string(data, content_type=mime)

        await asyncio.to_thread(_up)
    else:
        d = Path(s.local_media_dir)
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{pid}{ext}").write_bytes(data)
    async with session_factory()() as db:
        db.add(Photo(id=pid, site_id=site_id, uploaded_by_id=uploaded_by_id, kind=kind, mime=mime, ext=ext, gps=gps,
                     sha256=hashlib.sha256(raw).hexdigest(), size=len(data)))
        await db.commit()
    return pid


async def photo_meta(pid: str) -> Photo | None:
    async with session_factory()() as db:
        return await db.get(Photo, pid)


async def load_photo(pid: str) -> tuple[bytes, str]:
    """Internal read (no access check): callers outside the API must check photo_meta(pid).site_id first."""
    s = get_settings()
    meta = await photo_meta(pid)
    if meta is None:
        raise FileNotFoundError(pid)
    if s.photo_store == "gcs":
        from google.cloud import storage

        def _down() -> bytes:
            b = storage.Client(project=s.google_cloud_project).bucket(s.gcs_bucket)
            return b.blob(f"photos/{pid}{meta.ext}").download_as_bytes()

        return await asyncio.to_thread(_down), meta.mime
    p = Path(s.local_media_dir) / f"{pid}{meta.ext}"
    if not p.exists():
        raise FileNotFoundError(pid)
    return p.read_bytes(), meta.mime


async def same_photo_before(pid: str) -> dict[str, Any] | None:
    """Was the exact same image uploaded earlier at this site? (re-billing with an old challan photo)"""
    from sqlalchemy import select

    meta = await photo_meta(pid)
    if meta is None:
        return None
    async with session_factory()() as db:
        prev = (await db.execute(select(Photo).where(Photo.sha256 == meta.sha256, Photo.id != pid,
                                                     Photo.site_id == meta.site_id)
                                 .order_by(Photo.created_at))).scalars().first()
    return {"photo_id": prev.id, "uploaded_at": prev.created_at.isoformat()} if prev else None
