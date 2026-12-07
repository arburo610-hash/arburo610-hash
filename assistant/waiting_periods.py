"""Calculation only. Waiting is not automatically a contractual extension."""
from datetime import timedelta


def waiting_days(sent, resumed, working_days, today=None):
    """Exclude delivery day and actual resumption day.
    For open waits, count only fully elapsed days before today.
    working_days must come from the verified project calendar.
    """
    end = resumed if resumed is not None else today
    if end is None or end < sent:
        raise ValueError("Invalid waiting interval")
    return {d for d in working_days if sent < d < end}


def eligible_days(sent, resumed, working_days, *, blocks_stage,
                  contract_excludes, today=None):
    days = waiting_days(sent, resumed, working_days, today)
    return days if len(days) > 1 and blocks_stage is True and contract_excludes is True else set()


def union_days(periods):
    """Never count the same lost working day twice."""
    return set().union(*periods)


def forecast_finish(start, duration, working_days, excluded_days):
    """Keep initial plan immutable; compute a separate forecast."""
    if not isinstance(duration, int) or isinstance(duration, bool) or duration < 1:
        raise ValueError("Invalid duration")
    available = sorted(set(d for d in working_days if d >= start) - set(excluded_days))
    if len(available) < duration:
        raise ValueError("Calendar coverage insufficient")
    return available[duration - 1]
