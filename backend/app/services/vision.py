"""Challan / truck-plate reading with Gemini Flash + structured JSON (the Live model has no structured output)."""

from __future__ import annotations

import contextlib
import logging
from functools import lru_cache
from typing import Any

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from app.config import get_settings

log = logging.getLogger("munshi.vision")


class ChallanLine(BaseModel):
    item: str = Field(description="Item description exactly as printed, e.g. 'OPC 53 Grade Cement'")
    qty: float | None = Field(None, description="Quantity as printed (number only)")
    uom: str | None = Field(None, description="Unit as printed: bags, kg, MT, cft, brass, nos")
    rate: float | None = Field(None, description="Rate per unit in INR if printed")


class ChallanRead(BaseModel):
    legible: bool = Field(description="False if the photo is too blurry, dark, cropped or glary to read numbers reliably")
    problem: str | None = Field(None, description="If not legible: blur | glare | dark | cropped | not_a_challan")
    vendor_name: str | None = None
    challan_no: str | None = Field(None, description="Challan / delivery note number, digits and letters only")
    date: str | None = None
    truck_no: str | None = Field(None, description="Vehicle registration number if printed, e.g. MH12AB4321")
    lines: list[ChallanLine] = Field(default_factory=list)
    confidence: float = Field(description="0..1 confidence that challan_no and quantities are read correctly")


class PlateRead(BaseModel):
    truck_no: str | None = Field(None, description="Indian vehicle registration number, e.g. MH12AB4321")
    legible: bool
    confidence: float


CHALLAN_PROMPT = (
    "You are reading a delivery challan (goods delivery note) photographed on an Indian construction site. "
    "Extract the fields exactly as printed. Do not guess digits: if a digit is unreadable, set legible=false. "
    "Quantities are numbers only; keep the unit separately."
)
PLATE_PROMPT = "Read the Indian vehicle registration plate on the truck. Uppercase, no spaces. Do not guess digits."


@lru_cache
def _client(location: str | None = None) -> genai.Client:
    s = get_settings()
    return genai.Client(vertexai=s.google_genai_use_vertexai, project=s.google_cloud_project,
                        location=location or s.vision_location)


def _retryable(e: Exception) -> bool:
    code = getattr(e, "code", None) or getattr(e, "status_code", None)
    return code in (403, 429, 500, 502, 503, 504)


async def generate(attempts: int = 10, **kw: Any) -> Any:
    """generate_content with retries. Observed 2026-12-06: the Flash endpoints (global / us) intermittently answer
    403 "eligible paid billing account" for the same project and request that succeeds a moment later, so a 403 is
    retried too, alternating between the configured location and the "us" multi-region, with a short backoff."""
    import asyncio

    s = get_settings()
    locations = [s.vision_location] + [x for x in ("us", "global") if x != s.vision_location]
    last: Exception | None = None
    for i in range(attempts):
        try:
            return await _client(locations[i % len(locations)]).aio.models.generate_content(**kw)
        except Exception as e:
            if not _retryable(e):
                raise
            last = e
            log.warning("flash call failed (%s), retry %d/%d", str(e)[:80], i + 1, attempts)
            await asyncio.sleep(min(0.3 * (i + 1), 1.5))
    assert last is not None
    raise last


def _cfg(schema: type[BaseModel]) -> types.GenerateContentConfig:
    kw: dict[str, Any] = {"response_mime_type": "application/json", "response_schema": schema, "temperature": 0}
    with contextlib.suppress(Exception):  # older SDKs lack thinking_level
        kw["thinking_config"] = types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)
    return types.GenerateContentConfig(**kw)


# A photo read happens inside a BLOCKING tool while the supervisor waits: a few quick attempts within a hard
# deadline, then ask for another photo. (generate() alone could retry for 20 s+ in silence.)
PHOTO_ATTEMPTS = 3
PHOTO_DEADLINE_S = 9.0


async def _photo_call(**kw: Any) -> Any:
    import asyncio

    return await asyncio.wait_for(generate(attempts=PHOTO_ATTEMPTS, **kw), timeout=PHOTO_DEADLINE_S)


async def read_challan(image: bytes, mime: str) -> dict[str, Any]:
    s = get_settings()
    resp = await _photo_call(
        model=s.vision_model, contents=[types.Part.from_bytes(data=image, mime_type=mime), CHALLAN_PROMPT],
        config=_cfg(ChallanRead))
    parsed = resp.parsed if isinstance(resp.parsed, ChallanRead) else ChallanRead.model_validate_json(resp.text or "{}")
    return parsed.model_dump()


async def read_plate(image: bytes, mime: str) -> dict[str, Any]:
    s = get_settings()
    resp = await _photo_call(
        model=s.vision_model, contents=[types.Part.from_bytes(data=image, mime_type=mime), PLATE_PROMPT],
        config=_cfg(PlateRead))
    parsed = resp.parsed if isinstance(resp.parsed, PlateRead) else PlateRead.model_validate_json(resp.text or "{}")
    return parsed.model_dump()
