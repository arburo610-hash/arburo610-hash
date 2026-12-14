"""Build auditable derived contractual calculations and pilot-only history.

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


def append_verified(ws, proposed):
    """Append RAW rows to a pre-provisioned history worksheet and verify them.
    A failed or uncertain append is not retried by this function.
    Caller must serialize writes and validate the target beforehand.
    """
    before = ws.get_all_values()
    additions = pending_rows(before, proposed)
    if not additions:
        return 0
    try:
        ws.append_rows(additions,value_input_option="RAW",table_range="A1:I")
        after = ws.get_all_values()
        if pending_rows(after, proposed):
            raise RuntimeError("Forecast history readback mismatch")
        if after[:len(before)] != before:
            raise RuntimeError("Forecast history prefix changed")
    except Exception as exc:
        raise RuntimeError("История расчётов требует сверки; не повторять автоматически") from exc
    return len(additions)


def save_pilot_snapshot(project_name, project_id, pult_id, today):
    """Explicitly enabled pilot only. Never creates sheets or edits stage cells."""
    import os
    import sheets
    import contour_config
    import waiting_storage
    from project_calendar import CALENDAR_SHEET, parse_calendar
    if os.environ.get("FORECAST_HISTORY_ENABLED","false").lower() != "true":
        raise PermissionError("Forecast history disabled")
    contour = sheets._active_contour()
    if contour not in (contour_config.PILOT, contour_config.WORK) or project_name != "ЖК ОСТРОВ":
        raise PermissionError("Forecast history allowed only for authorized OSTROV")
    if pult_id != contour.pult_id or project_id != contour.projects.get(project_name):
        raise PermissionError("Wrong pilot target")
    # Use the same exact-target guard and lock as the waiting registry.
    with waiting_storage._LOCK:
        waiting_ws = waiting_storage._target(project_name,project_id,pult_id)
        book = sheets._gc().open_by_key(project_id)
        stage_ws = book.worksheet("02 Этапы")
        history = book.worksheet(SHEET)
        def snapshot():
            grid = stage_ws.get_all_values()
            if not grid or len(grid[0]) != len(set(grid[0])) or "№" not in grid[0]:
                raise ValueError("Invalid stage header")
            records = sheets._rows_as_dicts(grid)
            calendar = parse_calendar(book.worksheet(CALENDAR_SHEET).get_all_values())
            current = waiting_storage.read(waiting_ws,today)
            pauses = book.worksheet("Паузы | ТЕСТ").get_all_values()
            return prepare_rows(records,calendar,current,pauses,today)
        proposed = snapshot()
        if snapshot() != proposed:
            raise ValueError("Calculation sources changed; no history written")
        count = append_verified(history,proposed)
        sheets._cache.clear()
        return count
