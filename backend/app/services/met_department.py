# SPDX-License-Identifier: Apache-2.0

"""
Sri Lanka Department of Meteorology - official ground-gauge service.

Data source:
  https://meteo.gov.lk/excels/3hourly.xlsx

This is the *authoritative* rainfall source for Sri Lanka: 24 WMO-compliant
weather stations reporting measured precipitation every 3 hours. Compared
against model forecasts (Open-Meteo), this is ground truth
(not modeled, not interpolated) and is the value Sri Lanka officially
uses for flood declarations.

The Excel sheet's "Rainfall (mm)" column is the 3-hour total for the most
recent reporting period. "Tot RF since 830am" is the daily accumulation
from 08:30 local time. Hourly forecasts and modeled rainfall are
intentionally NOT exposed by this module.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import re
from dataclasses import dataclass, asdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

import httpx

try:  # stdlib in 3.9+
    from zoneinfo import ZoneInfo
    COLOMBO_TZ = ZoneInfo("Asia/Colombo")
except ImportError:  # pragma: no cover
    COLOMBO_TZ = timezone(timedelta(hours=5, minutes=30))

from openpyxl import load_workbook

logger = logging.getLogger(__name__)

EXCEL_URL = "https://meteo.gov.lk/excels/3hourly.xlsx"  # 404 since the Dec 2026 redesign; still accepted from the relay
# The redesigned site's JSON API (undocumented; found in its page code).
OBS_URL = "https://meteo.gov.lk/api/observations/three-hourly/latest"
WARNINGS_URL = "https://meteo.gov.lk/api/warnings/public"

# Station coordinates. The Met Dept Excel does NOT include lat/lon, so we
# maintain a canonical lookup. WMO IDs are stable; we key on those when
# possible, with case-insensitive name match as a fallback.
#
# Coordinates verified against Wikipedia / WMO station registry entries.
STATION_LOCATIONS: dict[int, dict] = {
    43404:  {"name": "Jaffna",            "lat": 9.66500, "lon": 80.01500, "district": "Jaffna"},
    43410:  {"name": "Mullaitivu",        "lat": 9.26670, "lon": 80.81670, "district": "Mullaitivu"},
    43413:  {"name": "Mannar",            "lat": 8.98170, "lon": 79.90430, "district": "Mannar"},
    43415:  {"name": "Vavuniya",          "lat": 8.75220, "lon": 80.49740, "district": "Vavuniya"},
    43418:  {"name": "Trincomalee",       "lat": 8.58720, "lon": 81.21520, "district": "Trincomalee"},
    43421:  {"name": "Anuradhapura",      "lat": 8.31100, "lon": 80.40370, "district": "Anuradhapura"},
    43422:  {"name": "Maha Illuppallama", "lat": 8.11670, "lon": 80.46670, "district": "Anuradhapura"},
    43424:  {"name": "Puttalam",          "lat": 8.04080, "lon": 79.82780, "district": "Puttalam"},
    43436:  {"name": "Batticaloa",        "lat": 7.71670, "lon": 81.70000, "district": "Batticaloa"},
    43441:  {"name": "Kurunegala",        "lat": 7.48660, "lon": 80.36220, "district": "Kurunegala"},
    43444:  {"name": "Katugastota",       "lat": 7.31670, "lon": 80.63330, "district": "Kandy"},
    43450:  {"name": "Katunayake",        "lat": 7.16970, "lon": 79.88410, "district": "Gampaha"},
    43466:  {"name": "Colombo",           "lat": 6.92710, "lon": 79.86120, "district": "Colombo"},
    43467:  {"name": "Ratmalana",         "lat": 6.82110, "lon": 79.88610, "district": "Colombo"},
    43473:  {"name": "Nuwara Eliya",      "lat": 6.94970, "lon": 80.78910, "district": "Nuwara Eliya"},
    43475:  {"name": "Pottuvil",          "lat": 6.87360, "lon": 81.84000, "district": "Ampara"},
    43476:  {"name": "Bandarawela",       "lat": 6.83280, "lon": 80.98520, "district": "Badulla"},
    43479:  {"name": "Badulla",           "lat": 6.99340, "lon": 81.05500, "district": "Badulla"},
    43486:  {"name": "Ratnapura",         "lat": 6.68280, "lon": 80.39920, "district": "Ratnapura"},
    43495:  {"name": "Galle",             "lat": 6.05350, "lon": 80.22100, "district": "Galle"},
    43497:  {"name": "Hambantota",        "lat": 6.12410, "lon": 81.11850, "district": "Hambantota"},
    330601: {"name": "Mattala",           "lat": 6.28490, "lon": 81.12380, "district": "Hambantota"},
    721501: {"name": "Polonnaruwa",       "lat": 7.93840, "lon": 81.01880, "district": "Polonnaruwa"},
    821501: {"name": "Monaragala",        "lat": 6.87280, "lon": 81.35070, "district": "Monaragala"},
}

# Name-keyed fallback (case-insensitive, stripped). Used when the Excel file
# revision renumbers a station or temporarily omits its WMO ID.
STATION_BY_NAME: dict[str, dict] = {
    v["name"].lower(): {"wmo": k, **v} for k, v in STATION_LOCATIONS.items()
}


def _parse_rainfall(value) -> float:
    """Convert an Excel cell value to mm. Handles "Trace" and stringy floats."""
    if value is None or value == "":
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().lower()
    if s in ("", "-", "nil", "0"):
        return 0.0
    if s == "trace":
        # Met Dept convention: trace = measurable but < 0.1 mm.
        return 0.05
    # Strip stray units, then try parse.
    s = re.sub(r"[^\d.\-]", "", s)
    try:
        return float(s) if s else 0.0
    except ValueError:
        return 0.0


def _parse_report_time(raw) -> Optional[datetime]:
    """Convert the Excel 'Report_Time' value to a tz-aware datetime."""
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=COLOMBO_TZ) if raw.tzinfo is None else raw
    s = str(raw).strip()
    for fmt in ("%Y-%m-%d %H%M", "%Y-%m-%d %H:%M", "%Y/%m/%d %H%M", "%Y/%m/%d %H:%M"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=COLOMBO_TZ)
        except ValueError:
            continue
    return None


def parse_observations(rows) -> list["MetStation"]:
    """/api/observations/three-hourly/latest -> stations. Known WMO stations keep our canonical
    name and coordinates; an unknown one is taken as published when it has coordinates."""
    out: list[MetStation] = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        try:
            wmo_id = int(r.get("stationId"))
        except (TypeError, ValueError):
            continue
        meta = STATION_LOCATIONS.get(wmo_id) or STATION_BY_NAME.get(str(r.get("stationName") or "").strip().lower())
        if meta is None:
            if not isinstance(r.get("lat"), (int, float)) or not isinstance(r.get("lon"), (int, float)):
                continue
            meta = {"name": str(r.get("stationName") or wmo_id), "district": str(r.get("district") or ""),
                    "lat": float(r["lat"]), "lon": float(r["lon"])}
        try:
            report = datetime.fromisoformat(str(r.get("reportTime")).replace("Z", "+00:00")).astimezone(timezone.utc)
        except ValueError:
            continue  # never invent a report time
        temp, rh = r.get("temperature"), r.get("humidity")
        out.append(MetStation(
            wmo_id=wmo_id, name=meta["name"], district=meta["district"], latitude=meta["lat"], longitude=meta["lon"],
            report_time_utc=report.isoformat(),
            rainfall_3h_mm=_parse_rainfall(r.get("rainfall")),
            rainfall_since_830am_mm=_parse_rainfall(r.get("totalRfSince830")),
            temperature_c=float(temp) if isinstance(temp, (int, float)) else None,
            relative_humidity_pct=int(rh) if isinstance(rh, (int, float)) else None,
            weather_type=str(r.get("weatherType") or "").strip().lower(),
        ))
    return out


@dataclass
class MetStation:
    """One reading from a Met Dept WMO station."""
    wmo_id: int
    name: str
    district: str
    latitude: float
    longitude: float
    report_time_utc: str           # ISO-8601 UTC
    rainfall_3h_mm: float          # 3-hour total
    rainfall_since_830am_mm: float # daily accumulation from 08:30 local
    temperature_c: Optional[float]
    relative_humidity_pct: Optional[int]
    weather_type: str              # 'rain', 'showers', 'fairday', etc.

    def to_dict(self) -> dict:
        return asdict(self)


class MetDepartmentService:
    """Async client for Sri Lanka Department of Meteorology 3-hourly bulletin."""

    # The Met Dept publishes a new bulletin every 3 hours. We refresh every
    # 15 min so we pick up the new file within a few minutes of release
    # without hammering their server.
    CACHE_TTL_SECONDS = 15 * 60
    REQUEST_TIMEOUT = 8.0
    # After a failed fetch, serve what we have for this long instead of making
    # every request wait out REQUEST_TIMEOUT against a dead upstream.
    FAILURE_BACKOFF_SECONDS = 5 * 60
    FALLBACK_BULLETIN_PATH: Optional[Path] = (
        Path(__file__).resolve().parents[2] / "data" / "met_department_3hourly.xlsx"
    )
    # Last bulletin fetched OK, kept on disk (a volume in prod) so a restart during
    # a Met Dept outage still serves the latest measured readings.
    LAST_GOOD_PATH: Optional[Path] = (
        Path(__file__).resolve().parents[2] / "cache" / "met_department_last_good.xlsx"
    )
    LAST_GOOD_JSON_PATH: Optional[Path] = (
        Path(__file__).resolve().parents[2] / "cache" / "met_department_last_good.json"
    )

    def __init__(self) -> None:
        self._client: Optional[httpx.AsyncClient] = None
        self._client_lock = asyncio.Lock()
        self._cache: list[MetStation] = []
        self._cache_at: Optional[datetime] = None
        self._cache_lock = asyncio.Lock()
        self._last_report_time: Optional[datetime] = None
        self._failed_at: Optional[datetime] = None
        # Warnings list (as /api/warnings/public returns it) last pushed by the relay, and when.
        self._warnings: Optional[list] = None
        self._warnings_at: Optional[datetime] = None

    def relayed_warnings(self, max_age: timedelta = timedelta(hours=1)) -> Optional[list]:
        """The warnings the relay last pushed, or None if none arrived within max_age."""
        if self._warnings is None or self._warnings_at is None:
            return None
        return self._warnings if datetime.now(timezone.utc) - self._warnings_at <= max_age else None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            async with self._client_lock:
                if self._client is None:
                    self._client = httpx.AsyncClient(
                        timeout=self.REQUEST_TIMEOUT,
                        # Met Dept's CDN sometimes returns gzipped HTML on bad
                        # accept headers; pin explicit UA + accept.
                        headers={
                            "User-Agent": "FloodWatch-LK/1.0 (+https://floodwatch.teklab.dev)",
                            "Accept": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,*/*",
                        },
                        follow_redirects=True,
                    )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _is_cache_fresh(self) -> bool:
        now = datetime.now(timezone.utc)
        if self._failed_at is not None and (now - self._failed_at).total_seconds() < self.FAILURE_BACKOFF_SECONDS:
            return True
        if self._cache_at is None:
            return False
        return (now - self._cache_at).total_seconds() < self.CACHE_TTL_SECONDS

    async def get_stations(self, force_refresh: bool = False) -> list[MetStation]:
        """Return the latest measured readings from all 24 Met Dept stations.

        Stations are returned in the order the Met Dept publishes them
        (north to south). Empty list on persistent failure.
        """
        if not force_refresh and self._is_cache_fresh():
            return self._cache

        async with self._cache_lock:
            # Re-check under lock to avoid a thundering herd refresh.
            if not force_refresh and self._is_cache_fresh():
                return self._cache

            try:
                stations = await self._fetch_and_parse()
            except Exception as exc:
                self._failed_at = datetime.now(timezone.utc)
                logger.warning(
                    "Met Dept fetch failed (%s); serving stale cache of %d stations",
                    exc, len(self._cache),
                )
                if self._cache:
                    return self._cache
                stations = self._read_fallback()
                if not stations:
                    return self._cache
            else:
                self._failed_at = None
            self._cache = stations
            self._cache_at = datetime.now(timezone.utc)
            if stations:
                # Track the *report time* (when Met Dept generated the bulletin)
                # separately from when we fetched it.
                report_time_str = stations[0].report_time_utc
                try:
                    self._last_report_time = datetime.fromisoformat(report_time_str)
                except ValueError:
                    self._last_report_time = None
            logger.info(
                "Met Dept bulletin refreshed: %d stations, report_time=%s",
                len(stations), self._last_report_time,
            )
            return stations

    async def accept_bulletin(self, content: bytes) -> list[MetStation]:
        """Take a bulletin pushed by the Sri Lanka relay; raises ValueError if it has no stations."""
        stations = self._parse_workbook(content)
        if not stations:
            raise ValueError("bulletin has no known stations")
        self._save_last_good(content)
        async with self._cache_lock:
            self._cache, self._cache_at, self._failed_at = stations, datetime.now(timezone.utc), None
            self._last_report_time = datetime.fromisoformat(stations[0].report_time_utc)
        return stations

    async def accept_json(self, bundle) -> list[MetStation]:
        """Take {"observations": [...], "warnings": [...] | null} from the relay (the new JSON API).
        Raises ValueError if it has no stations; warnings are kept only when they are a list."""
        if not isinstance(bundle, dict):
            raise ValueError("expected a JSON object")
        stations = parse_observations(bundle.get("observations"))
        if not stations:
            raise ValueError("no known stations")
        self._save_last_good(json.dumps(bundle["observations"]).encode(), self.LAST_GOOD_JSON_PATH)
        if isinstance(bundle.get("warnings"), list):
            self._warnings, self._warnings_at = bundle["warnings"], datetime.now(timezone.utc)
        async with self._cache_lock:
            self._cache, self._cache_at, self._failed_at = stations, datetime.now(timezone.utc), None
            self._last_report_time = datetime.fromisoformat(stations[0].report_time_utc)
        return stations

    def _save_last_good(self, content: bytes, path: Optional[Path] = None) -> None:
        path = path if path is not None else self.LAST_GOOD_PATH
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        except OSError as exc:
            logger.warning("Could not save Met Dept bulletin: %s", exc)

    async def _fetch_and_parse(self) -> list[MetStation]:
        client = await self._get_client()
        # Cache-bust on every fetch since their CDN has aggressive headers.
        params = {"t": int(datetime.now(timezone.utc).timestamp())}
        resp = await client.get(OBS_URL, params=params, headers={"Accept": "application/json"})
        resp.raise_for_status()
        stations = parse_observations(resp.json())
        if stations:
            self._save_last_good(resp.content, self.LAST_GOOD_JSON_PATH)
        return stations

    def _read_fallback(self) -> list[MetStation]:
        """Last readings saved to disk (JSON, then the older xlsx), else the bundled bulletin; [] if none is usable."""
        path = self.LAST_GOOD_JSON_PATH
        if path is not None and path.is_file():
            try:
                stations = parse_observations(json.loads(path.read_bytes()))
            except ValueError as exc:
                logger.warning("Saved Met Dept readings %s are unreadable: %s", path, exc)
                stations = []
            if stations:
                logger.warning("Serving saved measured Met Dept readings from %s", path)
                return stations
        for path in (self.LAST_GOOD_PATH, self.FALLBACK_BULLETIN_PATH):
            if path is None or not path.is_file():
                continue
            try:
                stations = self._parse_workbook(path.read_bytes())
            except Exception as exc:
                logger.warning("Met Dept bulletin %s is unreadable: %s", path, exc)
                continue
            if stations:
                logger.warning("Serving saved measured Met Dept bulletin from %s", path)
                return stations
        return []

    @staticmethod
    def _parse_workbook(content: bytes) -> list[MetStation]:
        wb = load_workbook(io.BytesIO(content), data_only=True)
        if "Sheet1" not in wb.sheetnames:
            raise ValueError(
                "Met Dept Excel layout changed: 'Sheet1' missing "
                f"(sheets={wb.sheetnames!r})"
            )
        ws = wb["Sheet1"]
        rows = ws.iter_rows(min_row=2, values_only=True)

        out: list[MetStation] = []
        for row in rows:
            # Schema: Station_ID, Station_Name, Report_Time, Rainfall (mm),
            # Tot RF since 830am, Temperature (C), RH (%), weathertype
            if not row or row[0] is None:
                continue
            try:
                wmo_id = int(row[0])
            except (TypeError, ValueError):
                continue

            raw_name = (row[1] or "").strip().title()
            report_time = _parse_report_time(row[2])
            rainfall_3h = _parse_rainfall(row[3])
            rainfall_day = _parse_rainfall(row[4])

            try:
                temp = float(row[5]) if row[5] not in (None, "") else None
            except (TypeError, ValueError):
                temp = None
            try:
                rh = int(row[6]) if row[6] not in (None, "") else None
            except (TypeError, ValueError):
                rh = None
            weather_type = (row[7] or "").strip().lower() if len(row) > 7 else ""

            meta = STATION_LOCATIONS.get(wmo_id)
            if meta is None:
                # Try name match as fallback (Met Dept occasionally retires
                # a WMO ID).
                meta = STATION_BY_NAME.get(raw_name.lower())
            if meta is None:
                logger.warning(
                    "Met Dept station %s (%s) has no known coordinates; skipping",
                    wmo_id, raw_name,
                )
                continue

            report_iso = (
                report_time.astimezone(timezone.utc).isoformat()
                if report_time else
                datetime.now(timezone.utc).isoformat()
            )
            out.append(MetStation(
                wmo_id=wmo_id,
                name=meta["name"],
                district=meta["district"],
                latitude=meta["lat"],
                longitude=meta["lon"],
                report_time_utc=report_iso,
                rainfall_3h_mm=rainfall_3h,
                rainfall_since_830am_mm=rainfall_day,
                temperature_c=temp,
                relative_humidity_pct=rh,
                weather_type=weather_type,
            ))

        return out

    async def get_summary(self, stations: Optional[list[MetStation]] = None) -> dict:
        """Aggregate a station snapshot (used for legend / status strip)."""
        if stations is None:
            stations = await self.get_stations()
        if not stations:
            return {
                "station_count": 0,
                "report_time_utc": None,
                "rainfall_total_mm": 0.0,
                "wettest_station": None,
                "stations_with_rain": 0,
            }
        wettest = max(stations, key=lambda s: s.rainfall_since_830am_mm)
        return {
            "station_count": len(stations),
            "report_time_utc": stations[0].report_time_utc,
            "rainfall_total_mm": round(sum(s.rainfall_since_830am_mm for s in stations), 1),
            "wettest_station": {
                "name": wettest.name,
                "district": wettest.district,
                "rainfall_since_830am_mm": wettest.rainfall_since_830am_mm,
            },
            "stations_with_rain": sum(1 for s in stations if s.rainfall_since_830am_mm > 0),
        }


# Module-level singleton, mirroring the google_floods_service pattern.
met_department_service = MetDepartmentService()
