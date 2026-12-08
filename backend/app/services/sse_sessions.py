"""A-share session dates from the Shanghai Stock Exchange annual notices."""

from datetime import date, timedelta

_HOLIDAY_PERIODS = {
    # https://www.sse.com.cn/disclosure/announcement/general/c/c_20231226_5733939.shtml
    2024: (
        ("01-01", "01-01"), ("02-09", "02-17"), ("04-04", "04-06"),
        ("05-01", "05-05"), ("06-10", "06-10"), ("09-15", "09-17"), ("10-01", "10-07"),
    ),
    # https://www.sse.com.cn/disclosure/dealinstruc/closed/c/c_20241223_10767110.shtml
    2025: (
        ("01-01", "01-01"), ("01-28", "02-04"), ("04-04", "04-06"),
        ("05-01", "05-05"), ("05-31", "06-02"), ("10-01", "10-08"),
    ),
    # https://www.sse.com.cn/disclosure/dealinstruc/closed/c/c_20251222_10802510.shtml
    2026: (
        ("01-01", "01-03"), ("02-15", "02-23"), ("04-04", "04-06"),
        ("05-01", "05-05"), ("06-19", "06-21"), ("09-25", "09-27"), ("10-01", "10-07"),
    ),
}
SSE_COVERED_YEARS = frozenset(_HOLIDAY_PERIODS)


def published_sse_sessions(start: date, end: date) -> list[date]:
    """Return weekday sessions in the closed date range for covered years."""
    sessions = []
    day = timedelta(days=1)
    for year, periods in _HOLIDAY_PERIODS.items():
        first = max(start, date(year, 1, 1))
        last = min(end, date(year, 12, 31))
        if first > last:
            continue
        closures = [
            (date.fromisoformat(f"{year}-{closed_from}"), date.fromisoformat(f"{year}-{closed_to}"))
            for closed_from, closed_to in periods
        ]
        while first <= last:
            if first.weekday() < 5 and not any(low <= first <= high for low, high in closures):
                sessions.append(first)
            first += day
    return sessions
