# SPDX-License-Identifier: Apache-2.0
"""Irrigation Dept HMIS gauges: registry parsing, readings parsing, ingest into the shared gauge tables, sync."""
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import create_engine, func, select

from app.database import Base
from app.models import GaugeReading
from app.services import hmis_fetcher as hm
from app.services.irrigation_fetcher import IrrigationFetcher

NOW = datetime.now(timezone.utc).replace(second=0, microsecond=0)


def _engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'h.db'}")
    Base.metadata.create_all(eng, tables=[Base.metadata.tables[t] for t in ("gauge_readings", "gauge_stations", "gauge_info")])
    return eng


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


REGISTRY = [
    # rain entry for the same device: mm bands, must be ignored
    {"device_id": "IDS", "status": "Active", "latitude": "7.93874", "longitude": "81.25717",
     "threshold_value": {"< 10": "0.01", "10-50": "10"}},
    {"device_id": "IDS", "status": "Active", "latitude": "7.93874", "longitude": "81.25717",
     "threshold_value": {"alert": "5", "minor": "7", "major": "8", "extreme": "10"}},
    # inactive duplicate with other thresholds must not override the active one
    {"device_id": "00099HD002", "status": "Active", "latitude": "7.5467", "longitude": "80.305",
     "threshold_value": {"alert": "4", "minor": "5", "major": "7", "extreme": "12"}},
    {"device_id": "00099HD002", "status": "Inactive", "latitude": "7.5467", "longitude": "80.305",
     "threshold_value": {"alert": "4.75", "minor": "6", "major": "7", "extreme": ""}},
    # not one of ours
    {"device_id": "BD001", "status": "Active", "latitude": "7.1", "longitude": "81.0",
     "threshold_value": {"alert": "1", "minor": "2", "major": "3"}},
]


def test_parse_registry_takes_active_water_level_entry():
    reg = hm.parse_registry({"data": REGISTRY})
    assert set(reg) == {"IDS", "00099HD002"}
    assert (reg["IDS"]["alert_m"], reg["IDS"]["minor_m"], reg["IDS"]["major_m"]) == (5, 7, 8)
    assert reg["00099HD002"]["alert_m"] == 4 and reg["00099HD002"]["minor_m"] == 5
    assert reg["IDS"]["lat"] == pytest.approx(7.93874)


def test_parse_readings_utc_skips_future_and_bad_rows():
    rows = [
        {"timestamp": _iso(NOW - timedelta(minutes=30)), "value": "8.013000000000002"},
        {"timestamp": _iso(NOW + timedelta(hours=5)), "value": "9"},       # local time mislabelled as UTC
        {"timestamp": "not a time", "value": "1"},
        {"timestamp": _iso(NOW - timedelta(hours=1)), "value": "0"},       # 0 = no reading
    ]
    out = hm.parse_readings(rows, now=NOW)
    assert out == [(NOW - timedelta(minutes=30), 8.013), (NOW - timedelta(hours=1), None)]


def test_ingest_feeds_get_gauges_with_status_and_source(tmp_path):
    eng = _engine(tmp_path)
    f = hm.HmisFetcher(eng)
    reg = hm.parse_registry(REGISTRY)
    readings = {"IDS": [(NOW, 8.06), (NOW - timedelta(minutes=30), 8.0), (NOW - timedelta(minutes=60), 7.9)]}
    assert f.ingest(reg, readings) == 3
    assert f.ingest(reg, readings) == 3  # idempotent
    with eng.connect() as c:
        assert c.execute(select(func.count()).select_from(GaugeReading.__table__)).scalar() == 3
    g = {x["station"]: x for x in IrrigationFetcher(eng).get_gauges()}["Vadamunai Bridge"]
    assert g["source"] == "hmis" and g["basin"] == "Maduru Oya"
    assert g["status"] == "major" and g["water_level_m"] == 8.06 and g["trend"] == "rising"
    assert g["lat"] == pytest.approx(7.93874) and not g["stale"]


ARCGIS_DEVICES = [
    # same gauge as ArcGIS "Hanwella", same major level -> facts added
    {"device_id": "Kelani Ganga_Hanwella", "station_name": "Hanwella", "status": "Active", "device_category_name": "Auto",
     "institute_name": "Irrigation Department", "latitude": "6.9", "longitude": "80.08",
     "threshold_value": {"alert": "6.50", "minor": "7.50", "major": "9.50", "extreme": "10.50"}},
    # Nagalagam Street: registry levels in feet (major 7) vs ours in metres (2.13) -> must not match
    {"device_id": "Kelani Ganga_Nagalagam Street", "station_name": "Nagalagam Street", "status": "Active",
     "institute_name": "Irrigation Department", "latitude": "6.96", "longitude": "79.88",
     "threshold_value": {"alert": "4.00", "minor": "5.00", "major": "7.00", "extreme": "9.00"}},
]


def test_facts_extreme_method_institute_for_hmis_and_matching_arcgis_gauges(tmp_path):
    eng = _engine(tmp_path)
    irr_f = IrrigationFetcher(eng)
    irr_f.ingest([], [
        {"station": "Hanwella", "basin": "Kelani Ganga", "latitude": 6.9, "longitude": 80.08, "Unit": "m",
         "Alert_Level": 6.5, "Minor_Flood_Level": 7.5, "Major_Flood_Level": 9.5, "Tributory": "Kelani Ganga",
         "Elivation_m_MSL": 0.56},
        {"station": "Nagalagam Street", "basin": "Kelani Ganga", "latitude": 6.96, "longitude": 79.88, "Unit": "ft",
         "Alert_Level": 4, "Minor_Flood_Level": 5, "Major_Flood_Level": 7},
    ])
    f = hm.HmisFetcher(eng)
    reg = hm.parse_registry(REGISTRY + ARCGIS_DEVICES + [
        {"device_id": "Kelani River_Karawanella Bridge", "station_name": "Karawanella Bridge", "status": "Active",
         "device_category_name": "Manual", "institute_name": "A C C I M T", "latitude": "7.02", "longitude": "80.26",
         "threshold_value": {"alert": "3", "minor": "4", "major": "6", "extreme": "8"}}], all_devices=True)
    f.ingest(reg, {"IDS": [(NOW, 8.06)], "Kelani River_Karawanella Bridge": [(NOW, 1.58)]})
    irr_f.ingest([{"gauge": "Hanwella", "water_level": 2.6, "EditDate": int(NOW.timestamp() * 1000)},
                  {"gauge": "Nagalagam Street", "water_level": 1.8, "EditDate": int(NOW.timestamp() * 1000)}], [])
    g = {x["station"]: x for x in irr_f.get_gauges()}
    assert g["Vadamunai Bridge"]["extreme_flood_level_m"] == 10
    assert g["Karawanella Bridge"]["reading_method"] == "manual" and g["Karawanella Bridge"]["institute"] == "ACCIMT"
    assert g["Hanwella"]["extreme_flood_level_m"] == 10.5 and g["Hanwella"]["reading_method"] == "automatic"
    assert g["Hanwella"]["tributary"] == "Kelani Ganga" and g["Hanwella"]["gauge_elevation_m"] == 0.56
    assert g["Nagalagam Street"]["extreme_flood_level_m"] is None  # feet vs metres: not matched


def test_ingest_without_registry_uses_stored_thresholds(tmp_path):
    eng = _engine(tmp_path)
    f = hm.HmisFetcher(eng)
    f.ingest(hm.parse_registry(REGISTRY), {})
    f.ingest({}, {"IDS": [(NOW, 7.2)]})
    g = {x["station"]: x for x in IrrigationFetcher(eng).get_gauges()}["Vadamunai Bridge"]
    assert g["status"] == "minor" and g["major_flood_level_m"] == 8


@pytest.mark.asyncio
async def test_sync_backfills_then_one_day_and_survives_one_bad_device(tmp_path):
    eng = _engine(tmp_path)
    durations = []

    def handler(req: httpx.Request):
        if req.url.path.endswith("getAllDevicesData"):
            return httpx.Response(200, json=REGISTRY)
        body = __import__("json").loads(req.content)
        durations.append(body["duration"])
        if body["device"] == ["IDX"]:
            return httpx.Response(500)
        if body["device"] == ["IDS"]:
            return httpx.Response(200, json=[{"timestamp": _iso(NOW), "value": "8.06", "unit_type": "m"}])
        return httpx.Response(200, json=[])

    f = hm.HmisFetcher(eng)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await f.sync(client) == 1
        assert "Galodaya Bridge" in f.last_error
        assert set(durations) == {"3_day"}
        durations.clear()
        await f.sync(client)
    assert durations[list(hm.HMIS_GAUGES).index("IDS")] == "1_day"


@pytest.mark.asyncio
async def test_sync_raises_when_hmis_is_down(tmp_path):
    f = hm.HmisFetcher(_engine(tmp_path))
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(503))) as client:
        with pytest.raises(RuntimeError):
            await f.sync(client)
