"""Local restaurant time. Always call timeutil.now() (not datetime.now) so tests can patch it."""
from datetime import datetime, timedelta, timezone, time as dtime

from config import Config

try:
    from zoneinfo import ZoneInfo
    _TZ = ZoneInfo(Config.APP_TIMEZONE)
except Exception:                      # tzdata missing (common on Windows) -> UTC+8
    _TZ = timezone(timedelta(hours=8))


def now():
    """Current local time as a naive datetime (matches MySQL DATETIME columns)."""
    return datetime.now(_TZ).replace(tzinfo=None, microsecond=0)


def today():
    return now().date()


def parse_hhmm(text):
    h, m = text.split(":")
    return dtime(int(h), int(m))


def combine(day, hhmm):
    return datetime.combine(day, parse_hhmm(hhmm))
