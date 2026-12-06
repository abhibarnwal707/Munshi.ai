"""Create (or reset) an admin account: all-site access. Admins cannot be created through signup.
   uv run python scripts/create_admin.py admin@example.com "Full Name"   (prompts for the password)"""
import asyncio
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.auth import hash_password  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import base  # noqa: E402
from app.domain.models import User  # noqa: E402


async def main(email: str, name: str) -> None:
    pw = getpass.getpass("Admin password (min 12 chars): ")
    if len(pw) < 12:
        sys.exit("password too short")
    base.init_engine(get_settings().database_url)
    async with base.session_factory()() as db:
        u = (await db.execute(select(User).where(User.email == email.lower()))).scalar_one_or_none()
        if u is None:
            u = User(name=name, email=email.lower(), role="admin", site_id=None)
            db.add(u)
        u.role, u.password_hash, u.active = "admin", hash_password(pw), True
        await db.commit()
    print("admin ready:", email)
    await base.engine().dispose()

if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "Admin"))
