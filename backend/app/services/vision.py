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
def _client() -> genai.Client:
    s = get_settings()
    return genai.Client(vertexai=s.google_genai_use_vertexai, project=s.google_cloud_project,
                        location=s.vision_location)


def _cfg(schema: type[BaseModel]) -> types.GenerateContentConfig:
    kw: dict[str, Any] = {"response_mime_type": "application/json", "response_schema": schema, "temperature": 0}
    with contextlib.suppress(Exception):  # older SDKs lack thinking_level
        kw["thinking_config"] = types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)
    return types.GenerateContentConfig(**kw)


async def read_challan(image: bytes, mime: str) -> dict[str, Any]:
    s = get_settings()
    resp = await _client().aio.models.generate_content(
        model=s.vision_model, contents=[types.Part.from_bytes(data=image, mime_type=mime), CHALLAN_PROMPT],
        config=_cfg(ChallanRead))
    parsed = resp.parsed if isinstance(resp.parsed, ChallanRead) else ChallanRead.model_validate_json(resp.text or "{}")
    return parsed.model_dump()


async def read_plate(image: bytes, mime: str) -> dict[str, Any]:
    s = get_settings()
    resp = await _client().aio.models.generate_content(
        model=s.vision_model, contents=[types.Part.from_bytes(data=image, mime_type=mime), PLATE_PROMPT],
        config=_cfg(PlateRead))
    parsed = resp.parsed if isinstance(resp.parsed, PlateRead) else PlateRead.model_validate_json(resp.text or "{}")
    return parsed.model_dump()
