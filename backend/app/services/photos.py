"""Photo storage: local disk in dev, Cloud Storage in prod (PHOTO_STORE=gcs)."""

from __future__ import annotations

import asyncio
import secrets
from pathlib import Path

from app.config import get_settings


def new_photo_id() -> str:
    return "P-" + secrets.token_hex(4)


async def save_photo(data: bytes, content_type: str) -> str:
    s = get_settings()
    pid = new_photo_id()
    ext = ".png" if "png" in content_type else ".jpg"
    if s.photo_store == "gcs":
        from google.cloud import storage

        def _up() -> None:
            b = storage.Client(project=s.google_cloud_project).bucket(s.gcs_bucket)
            b.blob(f"photos/{pid}{ext}").upload_from_string(data, content_type=content_type)

        await asyncio.to_thread(_up)
    else:
        d = Path(s.local_media_dir)
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{pid}{ext}").write_bytes(data)
    _index[pid] = (ext, content_type)
    return pid


_index: dict[str, tuple[str, str]] = {}


async def load_photo(pid: str) -> tuple[bytes, str]:
    s = get_settings()
    ext, ctype = _index.get(pid, (".jpg", "image/jpeg"))
    if s.photo_store == "gcs":
        from google.cloud import storage

        def _down() -> bytes:
            b = storage.Client(project=s.google_cloud_project).bucket(s.gcs_bucket)
            for e in (ext, ".jpg", ".png"):
                blob = b.blob(f"photos/{pid}{e}")
                if blob.exists():
                    return blob.download_as_bytes()
            raise FileNotFoundError(pid)

        return await asyncio.to_thread(_down), ctype
    d = Path(s.local_media_dir)
    for e in (ext, ".jpg", ".png"):
        p = d / f"{pid}{e}"
        if p.exists():
            return p.read_bytes(), ("image/png" if e == ".png" else "image/jpeg")
    raise FileNotFoundError(pid)
