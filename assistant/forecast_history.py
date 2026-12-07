"""Build auditable derived contractual calculations; no sheet mutation.

A contractual calculation is not an operational completion estimate.
The history destination must be provisioned and approved separately.
"""
import hashlib
import json
from stage_forecast_preview import preview_stage
from project_calendar import formal_pauses

SHEET = "История расчётов сроков"
HEADER = ["ID расчёта","Дата расчёта","Этап №","Статус","Расчёт: старт",
          "Расчёт: конец","Исключено раб. дней","Отпечаток источников","Вид расчёта"]

def prepare_rows(records, calendar, current, pause_grid, today):
    """Return deterministic RAW rows. None means unavailable, never empty.
    current maps event id to (verified history version, WaitingEvent).
    Do not persist a date for unresolved or expired calculations.
    """
    if calendar is None or current is None or pause_grid is None:
        raise ValueError("Incomplete calculation sources")
    from dataclasses import asdict
    events = [v[1] for v in current.values()]
    rows = []
    seen = set()
    for record in records:
        stage = int(record["№"])
        if stage not in (1,2,3) or stage in seen:
            raise ValueError("Invalid or duplicate stage")
        seen.add(stage)
        pauses = formal_pauses(pause_grid,stage,today)
        result = preview_stage(record,calendar,events,pauses,today)
        if result["status"] in ("completed","completed_without_date"):
            continue
        def digest(obj):
            return hashlib.sha256(json.dumps(obj,ensure_ascii=False,sort_keys=True,
                separators=(",",":"),default=str).encode()).hexdigest()
        source = digest({
            "stage":dict(record),
            "calendar":[(day.isoformat(),value) for day,value in sorted(calendar.items())],
            "events":[(key,version,asdict(event)) for key,(version,event) in sorted(current.items()) if event.stage==stage],
            "formal_pauses":pauses,
        })
        finish = result.get("contractual_projection")
        start = result.get("calculated_start") if finish else None
        values = [today.isoformat(),str(stage),result["status"],
                  start.isoformat() if start else "",finish.isoformat() if finish else "",
                  str(result["excluded_workdays"]) if finish else "",source,"contractual"]
        rows.append([digest(values),*values])
    return rows

def pending_rows(existing, proposed):
    """Only append new identical-schema records; never silently repair history."""
    if not existing or existing[0] != HEADER:
        raise ValueError("Invalid forecast history header")
    seen = {}
    for row in existing[1:]:
        if not any(row):
            continue
        if len(row)!=len(HEADER) or row[0] in seen:
            raise ValueError("Invalid forecast history row")
        seen[row[0]]=row
    result=[]
    for row in proposed:
        if len(row)!=len(HEADER):
            raise ValueError("Invalid proposed history row")
        if row[0] in seen:
            if row!=seen[row[0]]:
                raise ValueError("Forecast history conflict")
            continue
        seen[row[0]]=row
        result.append(row)
    return result
