"""Cadencia del timer: interval_hours en hourly/business_hours."""

import pytest

from src.news.domain.entities.timer_config import TimerConfig, TimerFrequency
from src.news.infrastructure.adapters.systemd_timer_adapter import SystemdTimerAdapter


def _oncalendar(frequency, interval_hours=1):
    return SystemdTimerAdapter()._generate_oncalendar(frequency, "09", "30", "21", interval_hours)


def test_business_hours_every_3_hours():
    assert _oncalendar("business_hours", 3) == "Mon..Fri *-*-* 09..21/3:30:00"


def test_business_hours_default_keeps_hourly_schedule():
    assert _oncalendar("business_hours") == "Mon..Fri *-*-* 09..21:30:00"


def test_hourly_with_interval():
    assert _oncalendar("hourly", 3) == "*-*-* 00/3:30:00"
    assert _oncalendar("hourly") == "*-*-* *:30:00"


def test_legacy_document_without_interval_defaults_to_one():
    cfg = TimerConfig.from_dict({
        "enabled": True, "schedule_time": "09:30",
        "frequency": "business_hours", "end_time": "21:30",
    })
    assert cfg.interval_hours == 1
    assert cfg.to_dict()["interval_hours"] == 1


@pytest.mark.parametrize("bad", [0, 24, -1])
def test_invalid_interval_rejected(bad):
    with pytest.raises(ValueError):
        TimerConfig(enabled=True, schedule_time="09:30",
                    frequency=TimerFrequency.BUSINESS_HOURS, end_time="21:30",
                    interval_hours=bad)
