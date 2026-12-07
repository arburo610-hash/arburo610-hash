"""Customer waits for management briefs. Never promotes a wait to a task."""
from datetime import datetime, timedelta
import sheets
import waiting_storage
from project_calendar import CALENDAR_SHEET, parse_calendar
from waiting_forecast import working_dates

def summarize(events, today, calendar=None):
    rows = []
    for event in events:
        event.validate(today)
        if event.resumed is not None:
            continue
        days = None
        try:
            if calendar is not None:
                days = len(working_dates(calendar, event.sent + timedelta(days=1), today - timedelta(days=1))) if today > event.sent + timedelta(days=1) else 0
        except ValueError:
            pass
        status = "Ждём ответ заказчика" if event.response is None else "Ответ получен; возобновление не подтверждено"
        impact = ("Блокировка и исключение срока подтверждены" if event.blocks_stage is True and event.contract_excludes is True else
                  "Без автоматического сдвига" if event.blocks_stage is False or event.contract_excludes is False else "Влияние на прогноз не определено")
        rows.append({"этап":event.stage,"материалы":event.material,
                     "передано":event.sent.strftime("%d.%m.%Y"),
                     "статус":status,"рабочие дни":days,"влияние":impact})
    return rows

def gather_with_projection(project, today, stages=()):
    """Read each source once for both the waiting summary and contractual projection."""
    from stage_forecast_preview import annotate_records
    name = project.get("Проект")
    if name not in ("ЖК ОСТРОВ", "ЖК МОД"):
        return None, None
    target = sheets._test_override_id(project)
    if not target:
        return None, None
    book = sheets._gc().open_by_key(target)
    events = calendar = pause_grid = None
    try:
        current = waiting_storage.read(book.worksheet(waiting_storage.SHEET),today)
        events = [v[1] for v in current.values()]
    except Exception:
        pass  # Unknown registry is not an empty registry.
    if name == "ЖК ОСТРОВ":
        try:
            calendar = parse_calendar(book.worksheet(CALENDAR_SHEET).get_all_values())
        except Exception:
            pass
        try:
            pause_grid = book.worksheet("Паузы | ТЕСТ").get_all_values()
        except Exception:
            pass
    waiting = summarize(events,today,calendar) if events is not None else None
    if name != "ЖК ОСТРОВ":
        return waiting, None
    projections = []
    for row in annotate_records(stages,calendar,events,pause_grid,today):
        projection = row.get("_contractual_projection")
        if projection is not None:
            projections.append({"этап":str(row.get("№","?")),
                                "дата":projection["finish"].strftime("%d.%m.%Y") if projection["finish"] else None,
                                "примечание":projection["note"]})
    return waiting, projections


def gather(project, today):
    return gather_with_projection(project,today)[0]


def projection_lines(rows):
    if rows is None:
        return ["Договорный расчёт недоступен или не подключён."]
    if not rows:
        return ["Нет расчёта для незавершённых этапов в доступной выборке."]
    return [f'• Этап {r["этап"]}: ' + (r["дата"] + "; " if r["дата"] else "") + r["примечание"] + "." for r in rows]


def lines(rows):
    if rows is None:
        return ["Реестр ожиданий недоступен или не подключён."]
    if not rows:
        return ["Открытых ожиданий в реестре нет; история может быть неполной."]
    result = []
    for row in rows:
        count = row["рабочие дни"]
        duration = "рабочие дни не рассчитаны: календарь не подтверждён" if count is None else f"рабочих дней: {count}"
        result.append(f'• Этап {row["этап"]}: {row["материалы"]}; с {row["передано"]}; {row["статус"]}; {duration}; {row["влияние"]}.')
    return result
