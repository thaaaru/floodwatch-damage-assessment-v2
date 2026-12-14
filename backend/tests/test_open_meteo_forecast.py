# SPDX-License-Identifier: Apache-2.0
"""The 7-day forecast total: summed over the next 168 h, and absent rather than short."""
from datetime import datetime, timedelta, timezone

from app.services.open_meteo import OpenMeteoService

COLOMBO = timezone(timedelta(hours=5, minutes=30))


def _response(past_days: int, forecast_days: int) -> dict:
    start = datetime.now(COLOMBO).replace(tzinfo=None, minute=0, second=0, microsecond=0)
    start = start.replace(hour=0) - timedelta(days=past_days)
    n = (past_days + forecast_days) * 24
    times = [(start + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(n)]
    return {"current": {"precipitation": 0.0},
            "hourly": {"time": times, "precipitation": [1.0] * n, "precipitation_probability": [50] * n}}


def test_seven_day_total_sums_the_next_168_hours():
    out = OpenMeteoService()._parse_response(_response(3, 9), hours=72)
    assert out["forecast_precip_7d_mm"] == 168.0
    assert out["forecast_precip_48h_mm"] == 48.0


def test_seven_day_total_is_none_when_the_fetch_is_too_short():
    out = OpenMeteoService()._parse_response(_response(3, 5), hours=72)  # the old 5-day fetch
    assert out["forecast_precip_7d_mm"] is None
