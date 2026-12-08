# SPDX-License-Identifier: Apache-2.0

"""
Irrigation Department HMIS (Hydro-Meteorological Information System) river gauges, https://hmis.gov.lk.

Adds the gauges that are not in the department's public ArcGIS layer (gauges_2_view). Use approved by the
Irrigation Department (2026-12-08). Readings go into the same gauge_readings / gauge_stations tables as the
ArcGIS gauges, so every read path (get_gauges, history, Rivers to watch) picks them up unchanged.

  - Registry:  GET  /api/v1/getAllDevicesData                    location + alert/minor/major thresholds (m)
  - Readings:  POST /api/v1/getselectedWaterfalldevicesummery    {"device": [id], "duration": "1_day"}
               -> [{hour, device, timestamp (true UTC), value, unit_type: "m"}]

Not used: /getwaterlevelsummary/.../live stamps Colombo local time with a false "Z" and is capped at 2048 rows.
Gauges that are also in ArcGIS (Hanwella, Baddegama...) stay on ArcGIS; HMIS duplicates are not added.
"""
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
from sqlalchemy import func, select
from sqlalchemy.engine import Engine

from ..database import engine as default_engine
from ..models import GaugeReading, GaugeStation
from .irrigation_fetcher import _insert, _num, upsert_info

logger = logging.getLogger(__name__)

HMIS_BASE = "https://hmis.gov.lk/api/v1"
REGISTRY_URL = f"{HMIS_BASE}/getAllDevicesData"
READINGS_URL = f"{HMIS_BASE}/getselectedWaterfalldevicesummery"
HEADERS = {"Accept": "application/json", "Content-Type": "application/json",
           "User-Agent": "FloodWatchLK/1.0 (+https://floodwatch.teklab.dev)"}
FUTURE_SLACK = timedelta(minutes=10)

# device_id -> (gauge name shown on the map, basin). Basin from the Irrigation Dept river_basins layer
# (point in polygon) or, for Maalayarkattu, the OSM river it sits on; None where neither is certain.
HMIS_GAUGES: dict[str, tuple[str, Optional[str]]] = {
    "IDS": ("Vadamunai Bridge", "Maduru Oya"),
    "IDT": ("Pulipanchakal Bridge", "Maduru Oya"),
    "IDR": ("Punani Anicut", "Maduru Oya"),
    "IDW": ("Lavanai Aru Bridge", None),
    "IDX": ("Galodaya Bridge", None),
    "IDP": ("Maalayarkattu Bridge", "Andella Oya"),
    "IDQ": ("Rajagalathenna Bridge", None),
    "IDV": ("Mullamunai Bridge", None),
    "00099HD002": ("Maspotha", "Deduru Oya"),
    "Kelani River_Karawanella Bridge": ("Karawanella Bridge", "Kelani Ganga"),
    "Mahaweli River_Mahiyanganaya Bridge": ("Mahiyangana Bridge", "Mahaweli Ganga"),
}
HMIS_NAMES = frozenset(name for name, _ in HMIS_GAUGES.values())


def _rows(payload) -> list:
    if isinstance(payload, dict):
        payload = payload.get("data", payload.get("result", []))
    return payload if isinstance(payload, list) else []


METHOD = {"manual": "manual", "auto": "automatic"}
EXTRA_MATCH_M = 0.05  # an ArcGIS gauge takes HMIS facts only if both list the same major flood level


def parse_registry(payload, all_devices: bool = False) -> dict[str, dict]:
    """device_id -> {lat, lon, alert_m, minor_m, major_m, extreme_m, method, institute, names} per water-level device.

    The registry lists a device once per sensor; the water-level entry is the one whose thresholds carry
    alert/minor/major (rain entries carry mm bands). Active entries win over inactive ones. Only our
    HMIS_GAUGES unless all_devices (used to add facts to the ArcGIS gauges).
    """
    out: dict[str, dict] = {}
    for d in _rows(payload):
        dev = d.get("device_id")
        th = d.get("threshold_value") or {}
        if not dev or (not all_devices and dev not in HMIS_GAUGES) or not isinstance(th, dict) or "major" not in th:
            continue
        active = (d.get("status") or "").lower() == "active"
        if dev in out and out[dev]["_active"] and not active:
            continue
        names = {(d.get("station_name") or "").strip(), dev.split("_", 1)[-1].strip()} - {""}
        out[dev] = {
            "_active": active,
            "lat": _num(d.get("latitude")), "lon": _num(d.get("longitude")),
            "alert_m": _num(th.get("alert")), "minor_m": _num(th.get("minor")), "major_m": _num(th.get("major")),
            "extreme_m": _num(th.get("extreme")),
            "method": METHOD.get((d.get("device_category_name") or "").strip().lower()),
            "institute": " ".join((d.get("institute_name") or "").split()).replace("A C C I M T", "ACCIMT") or None,
            "names": names,
        }
    return out


def facts_for_arcgis(registry_all: dict[str, dict], stations: dict[str, dict]) -> dict[str, dict]:
    """ArcGIS gauge name -> HMIS facts, for registry devices naming that gauge with the same major level."""
    out: dict[str, dict] = {}
    by_name = {n.lower(): n for n in stations}
    for dev, r in registry_all.items():
        if dev in HMIS_GAUGES or not r["_active"]:
            continue
        for n in r["names"]:
            gauge = by_name.get(n.lower())
            major = (stations.get(gauge) or {}).get("major_m")
            if gauge and major and r["major_m"] and abs(major - r["major_m"]) <= EXTRA_MATCH_M:
                out[gauge] = {k: r[k] for k in ("extreme_m", "method", "institute")}
    return out


def parse_readings(payload, now: Optional[datetime] = None) -> list[tuple[datetime, Optional[float]]]:
    """[(observed_at UTC, level m)], skipping unparseable and future timestamps; 0 or less means no reading."""
    now = now or datetime.now(timezone.utc)
    out = []
    for r in _rows(payload):
        try:
            t = datetime.fromisoformat(str(r.get("timestamp")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        if t > now + FUTURE_SLACK:
            continue
        v = _num(r.get("value"))
        out.append((t, round(v, 3) if v is not None else None))
    return out


class HmisFetcher:
    def __init__(self, db_engine: Optional[Engine] = None):
        self.engine = db_engine or default_engine
        self.last_error: Optional[str] = None

    def ingest(self, registry: dict[str, dict], readings: dict[str, list]) -> int:
        """Upsert stations and facts (when the registry answered) and readings. Idempotent; returns readings offered.

        registry may hold every water-level device (parse_registry(all_devices=True)): ours become HMIS gauges,
        the rest only add facts (extreme level, method, institute) to matching ArcGIS gauges.
        """
        rows = []
        with self.engine.begin() as conn:
            stored = {r["gauge"]: dict(r) for r in conn.execute(select(GaugeStation.__table__)).mappings()}
            arcgis = {g: s for g, s in stored.items() if g not in HMIS_NAMES}
            for gauge, facts in facts_for_arcgis(registry, arcgis).items():
                upsert_info(conn, self.engine, gauge, **facts)
            for dev, (name, basin) in HMIS_GAUGES.items():
                reg = registry.get(dev)
                if reg:
                    row = {"gauge": name, "basin": basin, "lat": reg["lat"], "lon": reg["lon"], "unit": "m",
                           "alert_m": reg["alert_m"], "minor_m": reg["minor_m"], "major_m": reg["major_m"]}
                    stmt = _insert(self.engine, GaugeStation.__table__).values(**row)
                    conn.execute(stmt.on_conflict_do_update(
                        index_elements=["gauge"], set_={c: stmt.excluded[c] for c in row if c != "gauge"}))
                    upsert_info(conn, self.engine, name, extreme_m=reg["extreme_m"], method=reg["method"],
                                institute=reg["institute"])
                th = reg or stored.get(name) or {}
                for t, level in readings.get(dev, []):
                    rows.append({"gauge": name, "basin": basin, "level_m": level, "rainfall_mm": None,
                                 "alert_m": th.get("alert_m"), "minor_m": th.get("minor_m"),
                                 "major_m": th.get("major_m"), "observed_at": t})
            for i in range(0, len(rows), 500):
                stmt = _insert(self.engine, GaugeReading.__table__).values(rows[i:i + 500])
                conn.execute(stmt.on_conflict_do_nothing(index_elements=["gauge", "observed_at"]))
        return len(rows)

    async def sync(self, client: Optional[httpx.AsyncClient] = None) -> int:
        """Fetch registry + each gauge's readings (3 days for a gauge with no rows yet, else 1 day) and store.

        One failing device is skipped, not fatal; the registry failing falls back to stored stations.
        """
        own = client is None
        client = client or httpx.AsyncClient(timeout=60.0, headers=HEADERS)
        errors = []
        try:
            try:
                resp = await client.get(REGISTRY_URL)
                resp.raise_for_status()
                registry = parse_registry(resp.json(), all_devices=True)
            except Exception as e:
                errors.append(f"registry: {e}")
                registry = {}
            with self.engine.connect() as conn:
                have = set(conn.execute(select(GaugeReading.gauge).where(GaugeReading.gauge.in_(HMIS_NAMES))
                                        .group_by(GaugeReading.gauge).having(func.count() > 0)).scalars())
            readings: dict[str, list] = {}
            for dev, (name, _) in HMIS_GAUGES.items():
                try:
                    resp = await client.post(READINGS_URL, json={"device": [dev],
                                                                 "duration": "1_day" if name in have else "3_day"})
                    resp.raise_for_status()
                    readings[dev] = parse_readings(resp.json())
                except Exception as e:
                    errors.append(f"{name}: {e}")
        finally:
            if own:
                await client.aclose()
        n = self.ingest(registry, readings)
        self.last_error = "; ".join(errors) or None
        if len(errors) > len(HMIS_GAUGES) // 2:
            raise RuntimeError(f"HMIS mostly unavailable: {self.last_error}")
        if errors:
            logger.warning("HMIS partial sync: %s", self.last_error)
        logger.info(f"HMIS gauges synced: {n} readings from {len(readings)}/{len(HMIS_GAUGES)} devices")
        return n


hmis_fetcher = HmisFetcher()
