"""Append-only waiting history. Never creates sheets or changes stage dates."""
from dataclasses import asdict
from datetime import date
import hashlib
import json
import threading
import sheets
from waiting_registry import WaitingEvent, register, revise

SHEET = "Ожидания заказчика"
HEADER = ["ID события", "Версия", "Предыдущая версия", "Данные JSON", "Источник изменения"]
_LOCK = threading.RLock()

def _encode(event):
    return json.dumps(asdict(event), default=lambda d: d.isoformat(),
                      ensure_ascii=False, sort_keys=True, separators=(",", ":"))

def _decode(payload):
    data = json.loads(payload)
    for key in ("sent", "response", "resumed"):
        if data.get(key) is not None:
            data[key] = date.fromisoformat(data[key])
    event = WaitingEvent(**data)
    if _encode(event) != payload:
        raise ValueError("Noncanonical waiting payload")
    return event

def _version(previous, payload, evidence):
    return hashlib.sha256(json.dumps([previous,payload,evidence],
        ensure_ascii=False,separators=(",",":")).encode()).hexdigest()

def _history(grid, today):
    if not grid or grid[0] != HEADER:
        raise ValueError("Неверная структура реестра ожиданий")
    current = {}
    versions = set()
    for row in grid[1:]:
        if not any(row):
            continue
        if len(row) != len(HEADER):
            raise ValueError("Неполная строка истории ожидания")
        key, version, previous, payload, evidence = row
        event = _decode(payload)
        event.validate(today)
        old = current.get(key)
        if (key != event.event_id or not evidence.strip() or version in versions
                or version != _version(previous,payload,evidence)
                or previous != (old[0] if old else "-")):
            raise ValueError("Нарушена история ожидания")
        records = tuple(v[1] for v in current.values())
        if old:
            revise(records,old[1],event,today)
        else:
            register(records,event,today)
        current[key] = (version,event)
        versions.add(version)
    return current

def _target(project_name, project_id, pult_id):
    contour = sheets._active_contour()
    if contour is None or contour.pult_id != pult_id:
        raise PermissionError("Неверный контур ожиданий")
    project = sheets.find_project(project_name)
    if not project or project.get("Проект") != project_name:
        raise PermissionError("Требуется точное имя проекта")
    if project_name not in ("ЖК ОСТРОВ", "ЖК МОД"):
        raise PermissionError("Проект не разрешён для ожиданий")
    if sheets._test_override_id(project) != project_id:
        raise PermissionError("Неверная таблица проекта")
    sheets._assert_test_write_allowed(project_id)
    return sheets._gc().open_by_key(project_id).worksheet(SHEET)

def read(ws, today):
    return _history(ws.get_all_values(),today)

def apply_confirmed(project_name, project_id, pult_id, event, expected_version, evidence, today):
    """Call only after single-use user confirmation. Never automatically retry.
    expected_version is '-' for creation or the version shown in the preview.
    """
    if not evidence.strip():
        raise ValueError("Требуется источник подтверждённого изменения")
    with _LOCK:
        ws = _target(project_name, project_id, pult_id)
        current = read(ws,today)
        old = current.get(event.event_id)
        if expected_version != (old[0] if old else "-"):
            raise ValueError("Ожидание изменилось после предпросмотра")
        records = tuple(v[1] for v in current.values())
        if old:
            if old[1] == event:
                raise ValueError("Нет изменений")
            revise(records,old[1],event,today)
        else:
            register(records,event,today)
        payload = _encode(event)
        version = _version(expected_version,payload,evidence)
        row = [event.event_id,version,expected_version,payload,evidence]
        try:
            ws.append_rows([row],value_input_option="RAW",table_range="A1:E")
            sheets._cache.clear()
            observed = read(ws,today)
            if observed.get(event.event_id) != (version,event):
                raise RuntimeError("Readback mismatch")
        except Exception as exc:
            raise RuntimeError("Запись требует сверки; не повторять автоматически") from exc
        return version
