# SPDX-License-Identifier: Apache-2.0
"""Regression tests for the measured Met Department bulletin."""
import asyncio
import json

from app.services.met_department import MetDepartmentService, MetStation, parse_observations


class FailingMetDepartmentService(MetDepartmentService):
    def __init__(self) -> None:
        super().__init__()
        self.FALLBACK_BULLETIN_PATH = None
        self.LAST_GOOD_PATH = None
        self.LAST_GOOD_JSON_PATH = None
        self.fetch_count = 0

    async def _fetch_and_parse(self):
        self.fetch_count += 1
        raise RuntimeError("upstream unavailable")


def test_summary_reuses_failed_station_fetch_without_retrying():
    service = FailingMetDepartmentService()

    async def load():
        stations = await service.get_stations()
        summary = await service.get_summary(stations)
        return stations, summary

    stations, summary = asyncio.run(load())

    assert stations == []
    assert summary["station_count"] == 0
    assert service.fetch_count == 1


def test_failed_fetch_uses_bundled_measured_bulletin(tmp_path):
    snapshot = tmp_path / "3hourly.xlsx"
    snapshot.write_bytes(b"measured bulletin")
    station = MetStation(
        wmo_id=43466,
        name="Colombo",
        district="Colombo",
        latitude=6.9,
        longitude=79.9,
        report_time_utc="2026-10-25T06:00:00+00:00",
        rainfall_3h_mm=1.0,
        rainfall_since_830am_mm=2.0,
        temperature_c=28.0,
        relative_humidity_pct=80,
        weather_type="rain",
    )
    service = FailingMetDepartmentService()
    service.FALLBACK_BULLETIN_PATH = snapshot
    service._parse_workbook = lambda content: [station]

    stations = asyncio.run(service.get_stations())

    assert stations == [station]
    assert service.fetch_count == 1


def test_failed_fetch_backs_off_instead_of_retrying_every_request():
    service = FailingMetDepartmentService()

    async def load_twice():
        await service.get_stations()
        await service.get_stations()

    asyncio.run(load_twice())
    assert service.fetch_count == 1

    asyncio.run(service.get_stations(force_refresh=True))
    assert service.fetch_count == 2


# Two rows as /api/observations/three-hourly/latest returned them on 8 Dec 2026, plus one with no time.
OBS = [
    {"stationId": "43479", "stationName": "Badulla", "district": "Badulla", "lat": 6.9934, "lon": 81.055,
     "temperature": 21.5, "rainfall": 25.4, "totalRfSince830": 36.2, "humidity": 99, "weatherType": "showers",
     "reportTime": "2026-12-08T12:00:00.000Z"},
    {"stationId": "99999", "stationName": "New Station", "district": "Galle", "lat": 6.1, "lon": 80.2,
     "temperature": None, "rainfall": None, "totalRfSince830": 3, "humidity": None, "weatherType": "Rain",
     "reportTime": "2026-12-08T12:00:00.000Z"},
    {"stationId": "43466", "stationName": "Colombo", "rainfall": 1.5, "reportTime": None},
]


def test_parse_observations_from_the_new_json_api():
    badulla, new = parse_observations(OBS)  # Colombo dropped: no report time, none invented
    assert (badulla.wmo_id, badulla.name, badulla.latitude) == (43479, "Badulla", 6.9934)
    assert (badulla.rainfall_3h_mm, badulla.rainfall_since_830am_mm, badulla.relative_humidity_pct) == (25.4, 36.2, 99)
    assert badulla.report_time_utc == "2026-12-08T12:00:00+00:00"
    assert (new.name, new.district, new.temperature_c, new.weather_type) == ("New Station", "Galle", None, "rain")
    assert parse_observations("<html>") == [] and parse_observations([{"stationId": "x"}]) == []


def test_last_good_readings_survive_restart(tmp_path):
    """Readings fetched OK are saved; after a restart with the Met Dept down they are served."""
    class Resp:
        content = json.dumps(OBS).encode()
        def raise_for_status(self): pass
        def json(self): return OBS

    class Client:
        async def get(self, *a, **k): return Resp()

    up = MetDepartmentService()
    up.LAST_GOOD_JSON_PATH = tmp_path / "last_good.json"
    async def client(): return Client()
    up._get_client = client
    assert [s.name for s in asyncio.run(up.get_stations())] == ["Badulla", "New Station"]

    down = FailingMetDepartmentService()  # the restarted process, Met Dept unreachable
    down.LAST_GOOD_JSON_PATH = up.LAST_GOOD_JSON_PATH
    assert [s.name for s in asyncio.run(down.get_stations())] == ["Badulla", "New Station"]


def test_relay_json_upload_keeps_readings_and_warnings(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app.config import get_settings
    from app.main import app
    from app.services.met_department import met_department_service as svc

    monkeypatch.setattr(svc, "LAST_GOOD_JSON_PATH", tmp_path / "last_good.json")
    monkeypatch.setattr(svc, "_warnings", None)
    monkeypatch.setattr(get_settings(), "met_relay_token", "s3cret")
    c, url = TestClient(app), "/api/weather/met-stations/upload"
    h = {"X-Relay-Token": "s3cret", "Content-Type": "application/json"}
    assert c.post(url, content=b'{"observations": [], "warnings": []}', headers=h).status_code == 422
    assert c.post(url, content=b"<html>", headers=h).status_code == 422
    r = c.post(url, content=json.dumps({"observations": OBS, "warnings": [{"_id": "w1"}]}), headers=h)
    assert r.status_code == 200 and r.json()["stations"] == 2
    assert svc.relayed_warnings() == [{"_id": "w1"}]
    c.post(url, content=json.dumps({"observations": OBS, "warnings": None}), headers=h)  # warnings call failed
    assert svc.relayed_warnings() == [{"_id": "w1"}]  # kept, not wiped
    assert c.get("/api/weather/met-stations").json()["stations"][0]["name"] == "Badulla"


def test_relay_upload_needs_token_and_a_real_bulletin(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app.config import get_settings
    from app.main import app
    from app.services.met_department import met_department_service as svc

    station = MetStation(43466, "Colombo", "Colombo", 6.9, 79.9, "2026-10-31T03:00:00+00:00", 1.0, 2.0, 28.0, 80, "rain")
    monkeypatch.setattr(svc, "LAST_GOOD_PATH", tmp_path / "last_good.xlsx")
    monkeypatch.setattr(svc, "_parse_workbook", lambda content: [station] if content == b"xlsx" else [])
    c, url = TestClient(app), "/api/weather/met-stations/upload"
    monkeypatch.setattr(get_settings(), "met_relay_token", "")
    assert c.post(url, content=b"xlsx", headers={"X-Relay-Token": "s3cret"}).status_code == 404  # off
    monkeypatch.setattr(get_settings(), "met_relay_token", "s3cret")
    assert c.post(url, content=b"xlsx", headers={"X-Relay-Token": "wrong"}).status_code == 401
    assert c.post(url, content=b"junk", headers={"X-Relay-Token": "s3cret"}).status_code == 422
    r = c.post(url, content=b"xlsx", headers={"X-Relay-Token": "s3cret"})
    assert r.status_code == 200 and r.json()["stations"] == 1
    assert (tmp_path / "last_good.xlsx").read_bytes() == b"xlsx"
    assert c.get("/api/weather/met-stations").json()["stations"][0]["name"] == "Colombo"
