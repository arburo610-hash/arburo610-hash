"""Strict calendar adapter for waiting forecasts; no spreadsheet writes."""
from datetime import date, timedelta
from waiting_registry import stage_exclusions

def working_dates(calendar, start, end):
    """Calendar maps every calendar date to an explicit boolean workday flag."""
    if end < start:
        raise ValueError("Invalid calendar range")
    result = set()
    day = start
    while day <= end:
        if day not in calendar or type(calendar[day]) is not bool:
            raise ValueError(f"Calendar coverage insufficient: {day.isoformat()}")
        if calendar[day]:
            result.add(day)
        day += timedelta(days=1)
    return result

def project_forecast(start, duration, calendar, events, stage, today, *, formal_pauses=()):
    """Return forecast only for a fully covered interval, without moving plan.
    An open blocking wait has unknown future duration: forecast is provisional.
    """
    if type(duration) is not int or duration < 1:
        raise ValueError("Invalid duration")
    events = tuple(e for e in events if e.stage == stage)
    excluded = set()
    for event in events:
        event.validate(today)
        end = event.resumed or today
        work = working_dates(calendar, event.sent, end)
        excluded.update(stage_exclusions((event,), stage, work, today))
    formal_pauses = tuple(formal_pauses)
    for pause_start, resume in formal_pauses:
        end = resume or today
        if pause_start > today or end > today or end < pause_start or (resume is not None and end == pause_start):
            raise ValueError('Invalid formal pause')
        if end > pause_start:
            excluded.update(working_dates(calendar, pause_start, end - timedelta(days=1)))
    day = start
    remaining = duration
    while remaining:
        work = working_dates(calendar, day, day)
        if work and day not in excluded:
            remaining -= 1
        if remaining:
            day += timedelta(days=1)
    return {
        "finish": day,
        "excluded_days": frozenset(d for d in excluded if start <= d <= day),
        "provisional": any(resume is None for _, resume in formal_pauses) or any(e.resumed is None and e.blocks_stage is True
                           and e.contract_excludes is True for e in events),
        "unresolved": any(e.blocks_stage is None or
                          (e.blocks_stage is True and e.contract_excludes is None)
                          for e in events),
    }
