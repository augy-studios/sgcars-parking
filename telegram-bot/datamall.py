"""Live data sources.

Carpark availability comes straight from LTA DataMall, the same feed the
website uses, so the bot keeps working even when the website is down.
Address lookups use the public Nominatim service from OpenStreetMap.
"""

from __future__ import annotations

import asyncio
import logging
import math
from typing import Any

import httpx

DATAMALL_URL = "https://datamall2.mytransport.sg/ltaodataservice/CarParkAvailabilityv2"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
PAGE_SIZE = 500
MAX_PAGES = 40

log = logging.getLogger(__name__)


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    radius = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lng = math.radians(lng2 - lng1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2))
        * math.sin(d_lng / 2) ** 2
    )
    return radius * 2 * math.asin(math.sqrt(a))


def _parse_location(location: str | None) -> tuple[float | None, float | None]:
    if not location:
        return None, None
    parts = location.strip().split()
    if len(parts) < 2:
        return None, None
    try:
        return float(parts[0]), float(parts[1])
    except ValueError:
        return None, None


def _normalise(record: dict[str, Any]) -> dict[str, Any] | None:
    carpark_id = (record.get("CarParkID") or "").strip()
    if not carpark_id:
        return None
    lat, lng = _parse_location(record.get("Location"))
    try:
        lots = int(record.get("AvailableLots") or 0)
    except (TypeError, ValueError):
        lots = 0
    return {
        "carpark_id": carpark_id,
        "lot_type": (record.get("LotType") or "C").strip() or "C",
        "agency": (record.get("Agency") or "").strip() or None,
        "development": (record.get("Development") or "").strip() or carpark_id,
        "area": (record.get("Area") or "").strip() or None,
        "lat": lat,
        "lng": lng,
        "available_lots": max(0, lots),
    }


class DataMall:
    def __init__(self, account_key: str, user_agent: str) -> None:
        self._account_key = account_key
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(20.0),
            headers={"User-Agent": user_agent},
        )
        self._geocode_lock = asyncio.Lock()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def fetch_carparks(self) -> list[dict[str, Any]]:
        """Page through the whole availability feed and normalise it."""
        records: list[dict[str, Any]] = []
        skip = 0
        for _ in range(MAX_PAGES):
            response = await self._client.get(
                DATAMALL_URL,
                params={"$skip": skip},
                headers={"AccountKey": self._account_key, "accept": "application/json"},
            )
            response.raise_for_status()
            page = response.json().get("value") or []
            if not page:
                break
            for raw in page:
                item = _normalise(raw)
                if item is not None:
                    records.append(item)
            if len(page) < PAGE_SIZE:
                break
            skip += PAGE_SIZE
        else:
            log.warning("DataMall paging stopped at the %s page guard", MAX_PAGES)

        # The feed can repeat a carpark id and lot type across pages.
        deduped: dict[tuple[str, str], dict[str, Any]] = {}
        for item in records:
            deduped[(item["carpark_id"], item["lot_type"])] = item
        return list(deduped.values())

    async def geocode(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        """Look up a Singapore address or place name."""
        async with self._geocode_lock:
            # Nominatim asks for at most one request per second.
            await asyncio.sleep(1.0)
            try:
                response = await self._client.get(
                    NOMINATIM_URL,
                    params={
                        "q": f"{query}, Singapore",
                        "format": "json",
                        "limit": limit,
                        "countrycodes": "sg",
                    },
                )
                response.raise_for_status()
            except httpx.HTTPError as exc:
                log.warning("Geocoding failed for %r: %s", query, exc)
                return []

        results = []
        for row in response.json():
            try:
                results.append({
                    "label": ", ".join((row.get("display_name") or "").split(",")[:3]),
                    "lat": float(row["lat"]),
                    "lng": float(row["lon"]),
                })
            except (KeyError, TypeError, ValueError):
                continue
        return results
