"""Чтение рабочей среды из Google Sheets: «00 ПУЛЬТ УПРАВЛЕНИЯ ПРОЕКТАМИ» и таблицы «Управление проектом | …».

Доступ — через сервисный аккаунт Google. Таблицы нужно расшарить на его e-mail (права «Читатель»).
"""
import json
import os
import re
import time
import threading
from collections import deque

import gspread
import contour_config

PULT_ID = os.environ.get("PULT_SPREADSHEET_ID", "1U36B8N-5Su94kX6FSMq4Xmxw7dOngygdSd9Dpi73yjk")
PULT_SHEET = "Проекты"
# A test pilot may use a separate read-only Pult view. The exact copy is pinned
# so an incorrect environment value cannot quietly redirect the assistant.
PILOT_TEST_PULT_ID = contour_config.PILOT.pult_id


def _active_contour():
    """Validate the entire isolated routing configuration, or read-only work mode."""
    name = os.environ.get("ASSISTANT_CONTOUR", "").strip()
    configured = os.environ.get("TEST_PULT_SPREADSHEET_ID", "").strip()
    raw = os.environ.get("TEST_PROJECT_SHEET_OVERRIDES_JSON", "").strip()
    allow = os.environ.get("PROJECT_UPDATE_TEST_SHEET_IDS", "").strip()
    if not name and not configured:
        if raw or allow or os.environ.get("PROJECT_UPDATES_ENABLED", "").lower() == "true" or os.environ.get("PULT_SYNC_ENABLED", "").lower() == "true":
            raise PermissionError("Разрешения изолированного контура без его Пульта запрещены")
        return None
    if not name:
        name = "pilot"  # compatibility with the pinned pilot environment
    if name == "work":
        if configured != PULT_ID or os.environ.get("WORK_OSTROV_ENABLED", "false").lower() != "true":
            raise PermissionError("Рабочий контур ОСТРОВА не активирован")
    elif configured == PULT_ID:
        raise PermissionError("Рабочий Пульт не может быть изолированным контуром")
    try:
        redirects = json.loads(raw or "{}")
    except (ValueError, TypeError) as exc:
        raise PermissionError("Некорректная карта проектов") from exc
    write_ids = {x.strip() for x in allow.split(",") if x.strip()}
    return contour_config.validate_contour(name, configured, redirects, write_ids)


def _pult_read_id():
    contour = _active_contour()
    return contour.pult_id if contour else PULT_ID


def pult_read_source():
    contour = _active_contour()
    if contour is None:
        return "Рабочий Пульт"
    return {"migration": "МИГРАЦИОННЫЙ Пульт", "pilot": "ТЕСТОВЫЙ Пульт", "work": "Рабочий Пульт"}[contour.name]

# Разделы таблицы проекта: короткое имя -> префикс названия листа
SECTIONS = {
    "панель": "00 Панель",
    "паспорт": "01 Паспорт",
    "журнал": "01 Журнал",
    "этапы": "02 Этапы",
    "задачи": "03 Задачи",
    "решения": "04 Решения",
    "вопросы": "05 Открытые вопросы",
    "визуализатор": "06 Визуализатор",
    "чертёжник": "07 Чертёжник",
}

# Статусы, которые считаем закрытыми при only_open=True
CLOSED_STATUSES = {"готово", "решён", "решен", "закрыт", "закрыта", "неактуально", "отменено", "выполнено", "заменено", "устарело"}

CACHE_SECONDS = 120

_client = None
_cache = {}


_client_lock = threading.Lock()
_request_lock = threading.Lock()
_read_requests = deque()
_write_requests = deque()


def _pace_request(method):
    """Bound each process's Sheets calls, retaining quota headroom for other clients.
    Called only from synchronous Google workers; no automatic replay of requests.
    """
    reads = str(method).lower() in {"get", "head"}
    queue = _read_requests if reads else _write_requests
    limit = 35 if reads else 30
    while True:
        with _request_lock:
            now = time.monotonic()
            while queue and now - queue[0] >= 60:
                queue.popleft()
            if len(queue) < limit:
                queue.append(now)
                return
            delay = max(0.01, 60 - (now - queue[0]))
        time.sleep(delay)


def _gc():
    global _client
    with _client_lock:
        if _client is None:
            raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
            if raw:
                client = gspread.service_account_from_dict(json.loads(raw))
            else:
                path = os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE", "service_account.json")
                client = gspread.service_account(filename=path)
            original = client.http_client.request

            def paced_request(method, endpoint, *args, **kwargs):
                _pace_request(method)
                return original(method, endpoint, *args, **kwargs)

            client.http_client.request = paced_request
            _client = client
        return _client


def _cached(key, loader):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    value = loader()
    _cache[key] = (time.time(), value)
    return value


def _rows_as_dicts(values):
    """Первая непустая строка с ≥3 заполненными ячейками — заголовок, остальное — записи."""
    header_idx = next((i for i, row in enumerate(values) if sum(1 for c in row if c.strip()) >= 3), None)
    if header_idx is None:
        # Лист-анкета вида «Параметр | Значение» (паспорт, панель) — отдаём как пары
        return [{"поле": row[0], "значение": " | ".join(c for c in row[1:] if c)} for row in values if row and row[0]]
    header = [h.strip() for h in values[header_idx]]
    records = []
    for row in values[header_idx + 1:]:
        if not any(c.strip() for c in row):
            continue
        records.append({h: v for h, v in zip(header, row) if h and v.strip()})
    return records


def list_projects():
    """Строки «Пульта»: проект, статус, этап, ближайший срок, счётчики, ссылка на таблицу управления."""
    source_id = _pult_read_id()
    def load():
        ws = _gc().open_by_key(source_id).worksheet(PULT_SHEET)
        # History and explanatory rows below the registry are not projects.
        rows = _rows_as_dicts(ws.get_all_values())
        return [r for r in rows if r.get("Проект") and _spreadsheet_id(r.get("Таблица управления"))]
    rows = _cached(("pult", source_id), load)
    contour = _active_contour()
    if contour is not None and contour.name == "pilot":
        result = []
        for row in rows:
            name = row.get("Проект")
            if name not in contour.projects:
                continue
            linked = _spreadsheet_id(row.get("Таблица управления"))
            contour_config.require_project(contour, name, linked, contour.projects[name])
            if sum(_spreadsheet_id(p.get("Таблица управления")) == linked for p in rows) != 1:
                raise ValueError("Одна таблица указана у нескольких проектов; проверь Пульт")
            result.append(row)
        return result
    return rows


def _spreadsheet_id(url):
    m = re.search(r"/spreadsheets/d/([a-zA-Z0-9_-]+)", url or "")
    return m.group(1) if m else None


def find_project(name):
    """Prefer exact identity; reject ambiguous partial project names."""
    needle = str(name or "").strip().casefold()
    if not needle:
        return None
    rows = list_projects()
    exact = [p for p in rows if p.get("Проект", "").strip().casefold() == needle]
    if len(exact) > 1:
        raise ValueError("Название проекта неоднозначно; проверь Пульт")
    if exact:
        selected = exact[0]
    else:
        short = re.sub(r"^жк\s+", "", needle).strip()
        if not short:
            return None
        matches = [p for p in rows if short in p.get("Проект", "").casefold()]
        if len(matches) > 1:
            raise ValueError("Уточни полное название проекта")
        if not matches:
            return None
        selected = matches[0]
    target = _spreadsheet_id(selected.get("Таблица управления"))
    if sum(_spreadsheet_id(p.get("Таблица управления")) == target for p in rows) != 1:
        raise ValueError("Одна таблица указана у нескольких проектов; проверь Пульт")
    return selected


def _test_override_id(project):
    """Return only the pinned project target and verify its current registry link."""
    contour = _active_contour()
    if contour is None:
        return None
    name = project.get("Проект", "")
    target = contour.projects.get(name)
    if target is None:
        if contour.name == "pilot":
            raise PermissionError("Проект вне тестового контура")
        return None  # other projects remain readable, not writable outside pilot
    linked_id = _spreadsheet_id(project.get("Таблица управления", ""))
    return contour_config.require_project(contour, name, linked_id, target)


def _assert_test_write_allowed(sheet_id):
    """Explicit enablement and exact membership in the active contour."""
    contour = _active_contour()
    if contour is None or os.environ.get("PROJECT_UPDATES_ENABLED", "false").lower() != "true":
        raise PermissionError("Запись изолированного ассистента отключена")
    if sheet_id not in contour.projects.values():
        raise PermissionError("Запись вне закреплённого контура запрещена")

def _project_sheet(project_name, section):
    """(строка проекта из Пульта, id таблицы проекта, лист раздела)."""
    project = find_project(project_name)
    if project is None:
        names = ", ".join(p.get("Проект", "") for p in list_projects())
        raise ValueError(f"Проект «{project_name}» не найден в Пульте. Есть: {names}")
    sheet_id = _test_override_id(project) or _spreadsheet_id(project.get("Таблица управления"))
    if not sheet_id:
        raise ValueError(f"У проекта «{project['Проект']}» в Пульте нет ссылки на таблицу управления")
    prefix = SECTIONS[section]
    ws = next((w for w in _gc().open_by_key(sheet_id).worksheets() if w.title.startswith(prefix)), None)
    if ws is None:
        raise ValueError(f"В таблице проекта нет листа «{prefix}…»")
    return project, sheet_id, ws


def read_project_section(project_name, section, only_open=True):
    project = find_project(project_name)
    key = (project and (_test_override_id(project) or project.get("Таблица управления")), section)
    project, _, ws = _cached(("sheet",) + key, lambda: _project_sheet(project_name, section))
    records = _cached(key, lambda: _rows_as_dicts(ws.get_all_values()))
    if only_open:
        records = [r for r in records
                   if r.get("Статус", r.get("Статус записи", "")).strip().lower() not in CLOSED_STATUSES]
    return {"проект": project["Проект"], "раздел": section, "записей": len(records), "записи": records}


def append_records(project_name, section, records, id_letter=None):
    """Дописывает записи в конец раздела, раскладывая поля по заголовкам листа.

    id_letter — буква в ID раздела (T — задачи, Q — вопросы): следующий номер берётся по максимальному
    существующему, префикс — как у остальных записей (MOD-T-021). Возвращает присвоенные ID.
    Нужен доступ сервисного аккаунта на редактирование таблицы.
    """
    project, sheet_id, ws = _project_sheet(project_name, section)
    _assert_test_write_allowed(sheet_id)
    if _test_override_id(project) != sheet_id:
        raise PermissionError("Проект не разрешён для записи")
    values = ws.get_all_values()
    header_idx = next(i for i, row in enumerate(values) if sum(1 for c in row if c.strip()) >= 3)
    header = [h.strip() for h in values[header_idx]]

    ids = []
    if id_letter:
        pattern = re.compile(rf"^(.*-{id_letter}-)(\d+)$")
        found = [m for row in values[header_idx + 1:] if row and (m := pattern.match(row[0].strip()))]
        known_prefix = {"ЖК МОД": "MOD", "ЖК ОСТРОВ": "OST"}.get(project.get("Проект"))
        if not found and not known_prefix:
            raise ValueError("Не определён префикс ID проекта")
        prefix = found[0].group(1) if found else f"{known_prefix}-{id_letter}-"
        existing_ids = [row[0].strip() for row in values[header_idx + 1:] if row and row[0].strip()]
        if len(existing_ids) != len(set(existing_ids)) or len(found) != len(existing_ids):
            raise ValueError("Некорректные или повторные ID реестра")
        if any(m.group(1) != prefix for m in found):
            raise ValueError("Смешанные префиксы ID реестра")
        width = len(found[0].group(2)) if found else 3
        start = max((int(m.group(2)) for m in found), default=0) + 1
        ids = [f"{prefix}{n:0{width}d}" for n in range(start, start + len(records))]
        records = [{**r, "ID": i} for r, i in zip(records, ids)]

    rows = [[r.get(h, "") for h in header] for r in records]
    ws.append_rows(rows, value_input_option="USER_ENTERED", table_range=f"A{header_idx + 1}")
    _cache.clear()
    return ids
