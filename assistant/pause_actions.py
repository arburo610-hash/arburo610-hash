"""Confirmed client pause events for the ISOLATED TEST ЖК ОСТРОВ.

No speculative dates, no production writes, no automatic changes to contractual
deadlines. Each action needs a Telegram preview and a single-use approval.
"""
import datetime
import os
import re
from zoneinfo import ZoneInfo
from pydantic import BaseModel

import sheets
import gantt_sync

TEST = gantt_sync.TEST
PROJECT = gantt_sync.PROJECT
SHEET = "Паузы | ТЕСТ"
DATE = "%d.%m.%Y"
COLUMN_COUNT = 12


class PauseProposal(BaseModel):
    action: str
    project_id: str
    stage: int
    pult_id: str = ""
    start: str = ""
    resume: str = ""
    reason: str = ""
    row: int = 0
    pause_id: str = ""
    old_resume: str = ""
    old_state: str = ""


def _parse(text):
    text = str(text or "").strip()
    if not re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", text):
        raise ValueError("Укажи точную дату ДД.ММ.ГГГГ")
    try:
        return datetime.datetime.strptime(text, DATE).date()
    except ValueError as exc:
        raise ValueError("Недопустимая календарная дата") from exc


def _guard():
    contour, target = gantt_sync._guard()
    if os.environ.get("PROJECT_UPDATES_ENABLED", "").lower() != "true":
        raise PermissionError("Запись в изолированный проект отключена")
    project = sheets.find_project(PROJECT)
    if sheets._test_override_id(project) != target:
        raise PermissionError("ЖК ОСТРОВ не включён в текущий контур")
    sheets._assert_test_write_allowed(target)
    return contour, target


def _ws(target):
    return sheets._gc().open_by_key(target).worksheet(SHEET)


def _rows(ws):
    grid = ws.get_all_values()
    required = ("ID паузы", "Этап №", "Начало паузы", "Дата возобновления",
                "Статус", "Влияет на прогноз")
    if not grid or not set(required).issubset(grid[0]):
        raise ValueError("Изменились заголовки таблицы пауз")
    cols = {key: grid[0].index(key) for key in required}
    out = []
    for index, values in enumerate(grid[1:], 2):
        def val(key):
            j = cols[key]
            return values[j].strip() if j < len(values) else ""
        if val("ID паузы"):
            out.append((index, {k: val(k) for k in required}))
    return out


def _active(rows, stage):
    found = [(row, record) for row, record in rows
             if record["Этап №"] == str(stage) and record["Статус"] == "Активна"]
    if len(found) > 1:
        raise ValueError("Несколько активных пауз этапа: требуется проверка")
    return found[0] if found else None


def draft_start(stage, start, reason):
    if stage not in (1, 2, 3):
        raise ValueError("Номер этапа должен быть 1, 2 или 3")
    date = _parse(start)
    if date > datetime.datetime.now(ZoneInfo("Europe/Moscow")).date():
        raise ValueError("Нельзя задним числом подтверждать будущую клиентскую паузу как уже начатую")
    reason = str(reason or "").strip()
    if len(reason) < 8 or len(reason) > 400:
        raise ValueError("Укажи конкретную причину паузы (8–400 символов)")
    contour, target = _guard()
    ws = _ws(target)
    rows = _rows(ws)
    if _active(rows, stage):
        raise ValueError("У этапа уже есть активная пауза. Сначала укажи возобновление")
    stage_row = sheets._gc().open_by_key(target).worksheet("02 Этапы").row_values(stage + 1)
    if not stage_row or stage_row[0] != str(stage):
        raise ValueError("Строка этапа изменилась")
    if stage_row[9] in ("Завершён", "Закрыт"):
        raise ValueError("Этап уже завершён; нельзя открыть паузу")
    for _, old in rows:
        if old["Этап №"] == str(stage) and old["Начало паузы"] == start:
            raise ValueError("Пауза с этой датой уже зарегистрирована")
    ids = {x["ID паузы"] for _, x in rows}
    seq = 1
    while f"OST-P-{seq:03d}" in ids:
        seq += 1
    return PauseProposal(action="start",project_id=target,pult_id=contour.pult_id,stage=stage,
                         start=start,reason=reason,pause_id=f"OST-P-{seq:03d}")


def draft_resume(stage, resume):
    if stage not in (1, 2, 3):
        raise ValueError("Номер этапа должен быть 1, 2 или 3")
    d = _parse(resume)
    if d > datetime.datetime.now(ZoneInfo("Europe/Moscow")).date():
        raise ValueError("Нельзя подтвердить будущее возобновление как состоявшееся")
    contour, target = _guard()
    active = _active(_rows(_ws(target)),stage)
    if active is None:
        raise ValueError("Для этого этапа нет активной паузы")
    row, item = active
    if d <= _parse(item["Начало паузы"]):
        raise ValueError("Возобновление должно быть позже начала паузы")
    return PauseProposal(action="resume",project_id=target,pult_id=contour.pult_id,stage=stage,
                         row=row,pause_id=item["ID паузы"],
                         start=item["Начало паузы"],resume=resume,
                         old_resume=item["Дата возобновления"],old_state=item["Статус"])


def apply(proposal):
    contour, target = _guard()
    if (proposal.project_id != target or proposal.pult_id != contour.pult_id
            or proposal.stage not in (1,2,3)):
        raise PermissionError("Пауза относится к другому контуру или устаревшему предложению")
    ws = _ws(target)
    existing = _rows(ws)
    if proposal.action == "start":
        if _parse(proposal.start) > datetime.datetime.now(ZoneInfo("Europe/Moscow")).date():
            raise ValueError("Нельзя начать паузу в будущем")
        if not (8 <= len(proposal.reason.strip()) <= 400):
            raise ValueError("Не указана причина паузы")
        if _active(existing, proposal.stage):
            raise ValueError("Пауза появилась после предпросмотра; запись отменена")
        if any(x["ID паузы"] == proposal.pause_id for _,x in existing):
            raise ValueError("ID занят после предпросмотра")
        # A confirmed customer pause affects the operational forecast, never
        # modifies the signed agreement. The source of the event is Telegram.
        stamp = datetime.datetime.now(ZoneInfo("Europe/Moscow")).strftime(DATE)
        record = [proposal.pause_id,proposal.stage,proposal.reason,proposal.start,
                  "","Активна","Заказчик",f"Telegram ({contour.name}): подтверждено дизайнером",
                  "", "Да",stamp,
                  "Влияет на рабочий прогноз; продление договорного срока требует отдельной проверки."]
        # The sheet has prefilled formulas in I2:I160. append_row would
        # skip past those formulas and may expand into unformatted rows.
        # Write the first genuinely unused, preformatted pause slot instead.
        existing_ids = {row for row, _ in existing}
        target = next((row for row in range(2, 161) if row not in existing_ids), None)
        if target is None:
            raise ValueError("Нет свободных строк для клиентских пауз")
        current = (ws.row_values(target) + [""] * COLUMN_COUNT)[:COLUMN_COUNT]
        if any(current[i] for i in list(range(8)) + list(range(9,12))):
            raise ValueError("Свободная строка содержит данные: нужна проверка")
        # Never overwrite I: formula computing the number of working days.
        if not ws.acell(f"I{target}", value_render_option="FORMULA").value:
            raise ValueError("У строки паузы нет формулы рабочих дней — запись запрещена")
        ws.batch_update([
            {"range":f"A{target}:H{target}","values":[record[:8]]},
            {"range":f"J{target}:L{target}","values":[record[9:12]]},
        ],value_input_option="USER_ENTERED")
        confirmed=[x for _,x in _rows(ws) if x["ID паузы"]==proposal.pause_id]
        if len(confirmed)!=1 or confirmed[0]["Статус"]!="Активна":
            raise RuntimeError("Пауза могла записаться, но проверка не прошла; повторное подтверждение запрещено")
        msg=f"Пауза {proposal.pause_id} началась {proposal.start}, этап {proposal.stage}"
    elif proposal.action == "resume":
        if _parse(proposal.resume) > datetime.datetime.now(ZoneInfo("Europe/Moscow")).date():
            raise ValueError("Нельзя подтверждать будущее возобновление")
        found=[(row,x) for row,x in existing if x["ID паузы"]==proposal.pause_id]
        if len(found)!=1 or found[0][0]!=proposal.row:
            raise ValueError("Пауза перемещена после предпросмотра")
        row, x=found[0]
        if (x["Этап №"]!=str(proposal.stage) or
                x["Статус"]!=proposal.old_state or
                x["Дата возобновления"]!=proposal.old_resume or
                x["Начало паузы"]!=proposal.start):
            raise ValueError("Пауза изменена после предпросмотра, запись отменена")
        if proposal.old_state!="Активна" or _parse(proposal.resume)<=_parse(proposal.start):
            raise ValueError("Неправильный статус или дата возобновления")
        ws.update(f"E{row}:F{row}",[[proposal.resume,"Завершена"]],
                  value_input_option="USER_ENTERED")
        refreshed=[z for _,z in _rows(ws) if z["ID паузы"]==proposal.pause_id]
        if len(refreshed)!=1 or refreshed[0]["Дата возобновления"]!=proposal.resume or refreshed[0]["Статус"]!="Завершена":
            raise RuntimeError("Данные частично записались; сверить таблицу до следующей попытки")
        msg=f"Пауза {proposal.pause_id} завершена; работа возобновлена {proposal.resume}"
    else:
        raise ValueError("Неизвестное действие с паузой")
    sheets._cache.clear()
    # A source event is already verified. Try both projections independently;
    # neither secondary failure may undo or replay the recorded event.
    return _refresh_after_pause(msg)


def _refresh_after_pause(msg):
    results = []
    failed = []
    for label, fn in (("Пульт", gantt_sync.sync_summary), ("Гант", gantt_sync.sync)):
        try:
            result = fn()
            results.append(label + (": обновлён" if result["changed"] else ": уже актуален"))
        except Exception as exc:
            failed.append(label + ": " + type(exc).__name__)
    if failed:
        raise RuntimeError(msg + "; запись в проекте сохранена; " +
                           "; ".join(results + failed) +
                           "; требуется сверка, повторять запись не нужно")
    return msg + "; " + "; ".join(results)
