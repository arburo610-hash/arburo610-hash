"""Read-only project -> write-only TEST Gantt projection for ЖК ОСТРОВ.

The signed contract's initial dates remain in the project sheet.  This sync
never edits any project document, stage, pause record or initial calculation.
It refreshes only the pinned test Gantt and the presentation's pause cells.
"""
import datetime
import logging
import os
import re
import threading
from zoneinfo import ZoneInfo
import sheets
import contour_config

LOG = logging.getLogger("assistant.gantt_sync")
PULT = contour_config.PILOT.pult_id
TEST = contour_config.PILOT.projects["ЖК ОСТРОВ"]
PRODUCTION = "1Uey8MstJ_jbJBriHRTKg5dtnS6pqzvvqSWQYS1oq6C4"
PROJECT = "ЖК ОСТРОВ"
MOD_PROJECT = "ЖК МОД"
MOD_TEST = contour_config.PILOT.projects["ЖК МОД"]
MOD_PRODUCTION = "1SzBEU99reXbf_hOFhCxXDbamhTGArsMNkCqcWRfvsw4"
_LOCK = threading.RLock()
ORIGIN = datetime.date(1899, 12, 30)
FMT = "%d.%m.%Y"

def _date(value):
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, (int, float)):
        return ORIGIN + datetime.timedelta(days=int(value))
    if not value or str(value).strip() in {"На паузе", "Вне календаря"}:
        return None
    try:
        return datetime.datetime.strptime(str(value).strip(), FMT).date()
    except ValueError as exc:
        raise ValueError("Недопустимая дата в проектной таблице: ожидается ДД.ММ.ГГГГ") from exc

def _routing(project_name=PROJECT):
    contour = sheets._active_contour()
    if contour is None or project_name not in contour.projects:
        raise PermissionError("Проект не входит в изолированный контур")
    return contour, contour.projects[project_name]


def _guard(project_name=PROJECT):
    contour, target = _routing(project_name)
    if sheets._pult_read_id() != contour.pult_id or sheets.PULT_ID == contour.pult_id:
        raise PermissionError("Требуется закреплённый изолированный Пульт")
    if os.environ.get("PULT_SYNC_ENABLED", "").lower() != "true":
        raise PermissionError("Синхронизация изолированного Ганта отключена")
    project = sheets.find_project(project_name)
    if not project or project.get("Проект") != project_name:
        raise PermissionError("Проект отсутствует в изолированном Пульте")
    contour_config.require_project(
        contour, project_name,
        sheets._spreadsheet_id(project.get("Таблица управления", "")), target)
    return contour, target

def _stage_rows(ws, require_forecast=True):
    values = ws.get_all_values()
    required = ("№","Этап","План: старт","План: завершение","Факт: старт",
                "Факт: завершение","Статус этапа","Аванс","Акт")
    forecast = ("Прогноз: старт","Прогноз: конец","Паузы, раб. дни")
    if require_forecast:
        required += forecast
    if not values or not set(required).issubset(values[0]):
        raise ValueError("Изменены заголовки тестового листа этапов")
    columns = {h:i for i,h in enumerate(values[0])}
    out = {}
    for cells in values[1:]:
        def val(key):
            j=columns[key]
            return cells[j].strip() if j<len(cells) else ""
        if val("№") not in {"1","2","3"}:
            continue
        stage=int(val("№"))
        if stage in out:
            raise ValueError("Повторный номер этапа")
        out[stage] = {key:val(key) for key in required}
        for optional in ("Статус выполнения работ", "Статус документооборота") + forecast:
            if optional in columns:
                out[stage][optional] = val(optional)
        for key in ("План: старт","План: завершение","Факт: старт","Факт: завершение","Прогноз: старт","Прогноз: конец"):
            _date(out[stage].get(key, ""))
    if set(out)!={1,2,3}:
        raise ValueError("Отсутствуют строки этапов 1–3")
    return out

def _pauses(ws, active_stages=None):
    rows = ws.get_all_values()
    required=("Этап №","Начало паузы","Дата возобновления","Статус","Влияет на прогноз")
    if not rows or not set(required).issubset(rows[0]):
        raise ValueError("Изменены заголовки листа пауз")
    cols={h:i for i,h in enumerate(rows[0])}
    output={1:[],2:[],3:[]}
    for r in rows[1:]:
        def get(h):
            i=cols[h]
            return r[i].strip() if i<len(r) else ""
        if get("Этап №") not in ("1","2","3") or get("Влияет на прогноз")!="Да":
            continue
        state=get("Статус")
        if state not in ("Завершена","Активна"):
            continue
        start=_date(get("Начало паузы"))
        end=_date(get("Дата возобновления")) if state=="Завершена" else datetime.datetime.now(ZoneInfo("Europe/Moscow")).date()+datetime.timedelta(days=1)
        if not start or not end or end<=start:
            raise ValueError("Недопустимый интервал клиентской паузы")
        stage = int(get("Этап №"))
        output[stage].append((start,end))
        if state == "Активна" and active_stages is not None:
            active_stages.add(stage)
    return output

def _weeks(ws):
    raw=ws.get("N3:AA3",value_render_option="UNFORMATTED_VALUE")
    if not raw or len(raw[0])!=14:
        raise ValueError("Недельная шкала Ганта отсутствует")
    weeks=[_date(x) for x in raw[0]]
    if any(w is None or w.weekday()!=0 for w in weeks):
        raise ValueError("Некорректная недельная шкала")
    if any(weeks[i+1]-weeks[i]!=datetime.timedelta(days=7) for i in range(13)):
        raise ValueError("Недельная шкала не последовательна")
    return weeks

def _marks(weeks, start, end, pause_intervals=()):
    if pause_intervals:
        # Pause intervals are [start, resume_date), never invent a future
        # resume for active pauses (active intervals end at today).
        return ["●" if any(p0<w+datetime.timedelta(days=7) and p1>w
                           for p0,p1 in pause_intervals) else ""
                for w in weeks]
    if not start or not end:
        return [""]*len(weeks)
    if end<start:
        raise ValueError("Конец этапа ранее начала")
    return ["■" if w<=end and w+datetime.timedelta(days=6)>=start else ""
            for w in weeks]

def _projection(stage, weeks, pause_intervals, active_pause=False):
    def at(k):
        return stage.get(k) or ""
    start,end=(_date(at(k)) for k in ("План: старт","План: завершение"))
    actual_start,actual_end=(_date(at(k)) for k in ("Факт: старт","Факт: завершение"))
    pred_start,pred_end=(_date(at(k)) for k in ("Прогноз: старт","Прогноз: конец"))
    paused=at("Паузы, раб. дни")
    if paused and not re.fullmatch(r"\d+",paused):
        raise ValueError("Некорректное количество рабочих дней паузы")
    return {
        "start":at("План: старт"),"end":at("План: завершение"),
        "actual_start":at("Факт: старт"),"actual_end":at("Факт: завершение"),
        "stage_status":at("Статус этапа"),"work_status":at("Статус выполнения работ"),"advance":at("Аванс"),"act":at("Акт"),
        "pred_start":at("Прогноз: старт"),"pred_end":"На паузе" if active_pause else at("Прогноз: конец"),
        "paused":paused,
        "plan_marks":_marks(weeks,start,end),
        "pause_marks":_marks(weeks,start,end,pause_intervals) if pause_intervals else [""]*14
    }

def sync():
    """Idempotent refresh. Never touches project dates or signed documents."""
    with _LOCK:
        contour, target = _guard()
        client=sheets._gc()
        project=client.open_by_key(target)
        pult=client.open_by_key(contour.pult_id)
        stages=_stage_rows(project.worksheet("02 Этапы"))
        active_stages = set()
        pauses=_pauses(project.worksheet("Паузы | ТЕСТ"), active_stages)
        gantt=pult.worksheet("Гант | ТЕСТ")
        dashboard=pult.worksheet("Гант | Дашборд")
        weeks=_weeks(gantt)
        source_rows=gantt.get("A10:AE12")
        if len(source_rows)!=3:
            raise ValueError("Нет трёх строк ЖК ОСТРОВ в тестовом Ганте")
        for stage, r in enumerate(source_rows,1):
            if len(r)<3 or r[0]!=PROJECT or r[1]!=str(stage) or r[2]!=stages[stage]["Этап"]:
                raise ValueError("Состав или порядок этапов Ганта изменён; запись запрещена")
        # Dashboard pause presentation: rows 34/38/42 (C:P) are the only
        # authored cells; plan/prognosis/fact remain live formulas.
        expected_rows=[]
        for i in (1,2,3):
            s=_projection(stages[i],weeks,pauses[i],active_pause=i in active_stages)
            src=(list(source_rows[i-1])+[""]*31)[:31]
            proposed=[s["start"],s["end"],s["actual_start"],s["actual_end"],
                      s["stage_status"],s["work_status"],s["advance"],s["act"]]
            # Keep source columns N:AA and AB:AD coherent with stage data.
            dates=[s["pred_start"],s["pred_end"],s["paused"]]
            proposed_marks=s["plan_marks"]
            proposed_status=("Период задан" if s["start"] and s["end"] else
                             "Только начало; срок требует сверки" if s["start"] else
                             "Только завершение" if s["end"] else "Нет плановых дат")
            blocks={
                f"D{9+i}:H{9+i}":proposed[:5],
                f"I{9+i}:K{9+i}":proposed[5:8],
                f"L{9+i}":[proposed_status],
                f"N{9+i}:AA{9+i}":proposed_marks,
                f"AB{9+i}:AD{9+i}":dates
            }
            now_display={
                f"D{9+i}:H{9+i}":src[3:8],
                f"I{9+i}:K{9+i}":src[8:11],
                f"L{9+i}":src[11:12],
                f"N{9+i}:AA{9+i}":src[13:27],
                f"AB{9+i}:AD{9+i}":src[27:30]
            }
            for key,expected in blocks.items():
                current=now_display[key]
                if [str(x) for x in current]!=[str(x) for x in expected]:
                    expected_rows.append((gantt,key,expected))
            # Pause bar is a union of all confirmed pause intervals and doesn't
            # depend on a single hidden helper interval.
            pause_row=30+4*i
            existing=(dashboard.row_values(pause_row)+[""]*16)[2:16]
            if existing!=s["pause_marks"]:
                expected_rows.append((dashboard,f"C{pause_row}:P{pause_row}",s["pause_marks"]))
        if not expected_rows:
            return {"changed":False,"writes":0}
        # Preflight complete: only now write, per worksheet in batch. All
        # authored cells already have centered, wrapped formatting.

        for ws in (gantt,dashboard):
            ranges=[{"range":address,"values":[values]} for dest,address,values in expected_rows if dest is ws]
            if ranges:
                ws.batch_update(ranges,value_input_option="USER_ENTERED")
        # Do not silently hide partial failures. Next scheduled run is
        # idempotent and can reconcile projection after source remains intact.
        for ws,address,values in expected_rows:
            got=ws.get(address, value_render_option="FORMATTED_VALUE")
            actual=(got[0] if got else [])+[""]*len(values)
            if [str(x) for x in actual[:len(values)]]!=[str(x) for x in values]:
                raise RuntimeError(f"Синхронизация не подтверждена: {ws.title} {address}")
        sheets._cache.clear()
        return {"changed":True,"writes":len(expected_rows)}

def sync_mod_gantt():
    """Refresh only MOD's derived rows; no assumed forecast or pause history."""
    with _LOCK:
        contour, target = _guard(MOD_PROJECT)
        client = sheets._gc()
        project = client.open_by_key(target)
        gantt = client.open_by_key(contour.pult_id).worksheet("Гант | ТЕСТ")
        stages = _stage_rows(project.worksheet("02 Этапы"), require_forecast=False)
        weeks = _weeks(gantt)
        header = gantt.get("A3:M3")
        expected_header = ["Проект", "№", "Этап из таблицы", "План: старт",
                           "План: финиш", "Факт: старт", "Факт: финиш",
                           "Статус этапа", "Статус работ", "Аванс", "Акт", "Даты", "Источник"]
        if header != [expected_header]:
            raise ValueError("Изменены заголовки Ганта")
        rows = gantt.get("A4:AE6", value_render_option="FORMATTED_VALUE")
        if len(rows) != 3:
            raise ValueError("Нет трёх строк МОД в Ганте")
        links = gantt.get("M4:M6", value_render_option="FORMULA")
        if len(links) != 3 or any(len(r) != 1 or target not in r[0] for r in links):
            raise PermissionError("Источники Ганта МОД не соответствуют контуру")
        changes = []
        for i, row in enumerate(rows, 1):
            if row[:3] != [MOD_PROJECT, str(i), stages[i]["Этап"]]:
                raise ValueError("Не совпадают строки этапов МОД")
            n = i + 3
            p = _projection(stages[i], weeks, [])
            status = ("Период задан" if p["start"] and p["end"] else
                      "Только начало; срок требует сверки" if p["start"] else
                      "Только завершение" if p["end"] else "Нет плановых дат")
            desired = [p["start"], p["end"], p["actual_start"], p["actual_end"],
                       p["stage_status"], p["work_status"], p["advance"], p["act"], status]
            current = (row + [""] * 31)[:31]
            for address, values, old in ((f"D{n}:L{n}", desired, current[3:12]),
                                        (f"N{n}:AA{n}", p["plan_marks"], current[13:27])):
                if old != values:
                    formulas = gantt.get(address, value_render_option="FORMULA")
                    if any(str(v).startswith("=") for r in formulas for v in r):
                        raise ValueError("Перезапись формул Ганта запрещена")
                    changes.append({"range": address, "values": [values]})
        if not changes:
            return {"changed": False, "writes": 0}
        if gantt.get("A4:AE6", value_render_option="FORMATTED_VALUE") != rows:
            raise RuntimeError("Строки Ганта изменились; повторить сверку")
        gantt.batch_update([dict(c) for c in changes], value_input_option="USER_ENTERED")
        for c in changes:
            observed = gantt.get(c["range"], value_render_option="FORMATTED_VALUE")
            actual = ((observed[0] if observed else []) + [""] * len(c["values"][0]))[:len(c["values"][0])]
            if actual != c["values"][0]:
                raise RuntimeError("Синхронизация Ганта МОД не подтверждена")
        sheets._cache.clear()
        return {"changed": True, "writes": len(changes)}


def _last_confirmed_report_date(ws, source_name="Подтверждённое сообщение в тестовом Telegram"):
    """Use only dated, confirmed test Telegram change records, not poll time."""
    return _confirmed_date_from_rows(ws.get_all_values(), source_name)


def _confirmed_date_from_rows(rows, source_name):
    required = ("Дата", "Тип", "Источник")
    if not rows or not all(h in rows[0] for h in required):
        raise ValueError("Изменены заголовки журнала проекта")
    columns = [rows[0].index(h) for h in required]
    sources = {source_name} if isinstance(source_name, str) else set(source_name)
    dates = []
    for row in rows[1:]:
        if len(row) <= max(columns):
            continue
        date, kind, source = (row[i].strip() for i in columns)
        if kind != "Изменение" or source not in sources:
            continue
        if not date:
            raise ValueError("В подтверждённой записи журнала отсутствует дата")
        dates.append(_date(date))
    return max(dates) if dates else None


def sync_summary(project_name=PROJECT):
    """Mirror an allowlisted formula-backed project summary and journal date.
    No authored project facts, LLM decisions, or timestamp on mere polling.
    """
    with _LOCK:
        contour, test_id = _guard(project_name)
        record = sheets.find_project(project_name)
        if sheets._test_override_id(record) != test_id:
            raise PermissionError("Не совпадает тестовая привязка проекта")
        client = sheets._gc()
        book = client.open_by_key(test_id)
        # A single values.batchGet replaces two worksheet metadata reads and two value reads.
        response = book.values_batch_get(["'00 Панель'!A3:E6", "'01 Журнал проекта'!A:H"],
                                         params={"valueRenderOption": "FORMATTED_VALUE"})
        ranges = response.get("valueRanges", [])
        if len(ranges) != 2:
            raise ValueError("Неполный ответ при чтении панели и журнала")
        values = ranges[0].get("values", [])
        confirmed_date = _confirmed_date_from_rows(
            ranges[1].get("values", []),
            "Подтверждённое сообщение в миграционном Telegram" if contour.name == "migration"
            else ("Подтверждённое сообщение в миграционном Telegram", "Подтверждённое сообщение в рабочем Telegram") if contour.name == "work"
            else "Подтверждённое сообщение в тестовом Telegram")
        if len(values) != 4:
            raise ValueError("Неполная панель проекта")
        expected_labels = [
            ("Проект", "Активные задачи"),
            ("Статус проекта", "В ожидании"),
            ("Текущий этап", "Блокирующие вопросы"),
            ("План завершения этапа", "Актуальные решения"),
        ]
        for row, labels in zip(values, expected_labels):
            if len(row) != 5 or (row[0], row[3]) != labels:
                raise ValueError("Структура панели изменилась")
        if values[0][1] != project_name:
            raise PermissionError("Панель относится к другому проекту")
        if any(not row[1] or row[1].startswith("#") for row in values[1:]):
            raise ValueError("Сводка панели не рассчитана")
        counts = [row[4] for row in values]
        if any(not re.fullmatch(r"\d+", str(v)) for v in counts):
            raise ValueError("Некорректные счётчики панели")
        ws = client.open_by_key(contour.pult_id).worksheet("Проекты")
        rows = ws.get("A1:K30", value_render_option="FORMATTED_VALUE")
        headers = ["Проект","Статус","Текущий этап / период","Ближайший срок",
                   "Активные задачи","В ожидании","Блокеры","Актуальные решения","Таблица управления",
                   "В общем брифе","Последнее обновление"]
        if not rows or rows[0] != headers:
            raise ValueError("Изменены заголовки тестового Пульта")
        matches = [(i, row) for i, row in enumerate(rows[1:], 2)
                   if len(row) >= 9 and row[0] == project_name
                   and sheets._spreadsheet_id(row[8])]
        if len(matches) != 1:
            raise ValueError("Нужна единственная строка проекта")
        number, row = matches[0]
        if len(row) < 9 or sheets._spreadsheet_id(row[8]) != test_id:
            raise PermissionError("Строка Пульта не связана с тестовой копией")
        address = f"B{number}:H{number}"
        date_address = f"K{number}"
        # D displays the source's date summary, including missing actual dates.
        desired = [values[1][1], values[2][1], values[3][1]] + [int(v) for v in counts]
        summary_changed = [str(v) for v in row[1:8]] != [str(v) for v in desired]
        existing_date = _date(row[10]) if len(row) > 10 and row[10] else None
        date_changed = bool(confirmed_date and (existing_date is None or confirmed_date > existing_date))
        if not summary_changed and not date_changed:
            return {"changed": False}
        entered = ws.get(f"B{number}:K{number}", value_render_option="FORMULA")
        raw = (entered[0] if entered else []) + [""] * 10
        if summary_changed and any(str(v).startswith("=") for v in raw[:7]):
            raise ValueError("В Пульте появились формулы; перезапись запрещена")
        if date_changed and str(raw[9]).startswith("="):
            raise ValueError("Дата Пульта вычисляется формулой; перезапись запрещена")
        if ws.get(f"A{number}:K{number}", value_render_option="FORMATTED_VALUE") != [row]:
            raise RuntimeError("Строка Пульта изменилась; повторить сверку")
        # Only the derived fields are written; never replace the link or brief flag.
        changes = []
        if summary_changed:
            changes.append({"range": address, "values": [desired]})
        if date_changed:
            changes.append({"range": date_address, "values": [[confirmed_date.strftime(FMT)]]})
        # gspread batch_update mutates the range dictionaries in place,
        # qualifying each range with the worksheet title. Keep our originals
        # local so verification cannot prepend the worksheet title twice.
        ws.batch_update([dict(change) for change in changes], raw=True)
        for change in changes:
            actual = ws.get(change["range"], value_render_option="FORMATTED_VALUE")
            if not actual or [str(v) for v in actual[0]] != [str(v) for v in change["values"][0]]:
                raise RuntimeError("Синхронизация сводки не подтверждена")
        sheets._cache.clear()
        return {"changed": True}


def sync_mod_summary():
    return sync_summary(MOD_PROJECT)


def status():
    """Read-only compare; never write when user is only checking status."""
    contour, target = _guard()
    client=sheets._gc()
    project=client.open_by_key(target)
    pult=client.open_by_key(contour.pult_id)
    stages=_stage_rows(project.worksheet("02 Этапы"))
    pauses=_pauses(project.worksheet("Паузы | ТЕСТ"))
    gantt=pult.worksheet("Гант | ТЕСТ")
    _weeks(gantt)
    source_rows=gantt.get("A10:AE12")
    if len(source_rows)!=3:
        raise ValueError("В Ганте нет трёх строк ЖК ОСТРОВ")
    lines=[]
    for i,r in enumerate(source_rows,1):
        if len(r)<3 or r[:3]!=[PROJECT,str(i),stages[i]["Этап"]]:
            raise ValueError("Не совпадают названия и номера этапов Ганта")
        d=stages[i]
        stage_plan=(d["План: старт"],d["План: завершение"])
        gantt_plan=tuple((r+[""]*31)[3:5])
        lines.append({"этап":i,"название":d["Этап"],"план_проекта":stage_plan,
                      "план_ганта":gantt_plan,
                      "прогноз":(d["Прогноз: старт"],d["Прогноз: конец"]),
                      "пауз":len(pauses[i]),"требует_сверки":stage_plan!=gantt_plan})
    return lines
