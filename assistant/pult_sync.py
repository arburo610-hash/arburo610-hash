"""Safely mirror confirmed project-stage facts to an isolated copy of the Pult.

Pilot scope: one project, one field ('Текущий этап / период'), explicit approval.
Never write to the actual Pult or change project counts, payments, or dates.
"""
import os
from pydantic import BaseModel
import sheets

TEST_PROJECT_ID = "1xPpsq2TLWRPqFMtRza2XraVvUKMZOuZw6VY1u2_YvIw"
TEST_PULT_ID = "1a5ZQWEG6EB576NO8XYxXZ2zMTvYY8p4XYSbctQayF6M"
PROJECT_NAME = "ЖК МОД"
PULT_COLUMN = "Текущий этап / период"


class PultProposal(BaseModel):
    project: str
    sheet_id: str
    test_project_id: str
    expected: str
    value: str


def _pilot_project():
    project = sheets.find_project(PROJECT_NAME)
    if not project or project.get("Проект") != PROJECT_NAME:
        raise ValueError("Пилотный проект не найден или имя отличается")
    if sheets._test_override_id(project) != TEST_PROJECT_ID:
        raise PermissionError("Доступ к проверенной тестовой копии проекта не настроен")
    return project


def _test_pult():
    configured = os.environ.get("TEST_PULT_SPREADSHEET_ID", "").strip()
    if not configured:
        raise PermissionError(
            "Тестовый сервис Railway не видит TEST_PULT_SPREADSHEET_ID. "
            "Проверь, что переменная сохранена в vigilant-rebirth и применено новое развёртывание"
        )
    if configured != TEST_PULT_ID:
        raise PermissionError(
            "Значение TEST_PULT_SPREADSHEET_ID не совпадает с проверенной тестовой копией. "
            "Укажи только ID таблицы, без ссылки, кавычек или пробелов внутри"
        )
    if configured == sheets.PULT_ID:
        raise PermissionError("Запрещено использовать рабочий Пульт для тестовой записи")
    return sheets._gc().open_by_key(configured).worksheet(sheets.PULT_SHEET)


def _row_for_project(ws):
    values = ws.get_all_values()
    if not values or "Проект" not in values[0] or PULT_COLUMN not in values[0]:
        raise ValueError("Заголовки Пульта не соответствуют ожидаемым")
    name_col = values[0].index("Проект")
    found = [i for i, row in enumerate(values[1:], start=1)
             if len(row) > name_col and row[name_col].strip() == PROJECT_NAME]
    if len(found) != 1:
        raise ValueError("Нужна ровно одна строка ЖК МОД в тестовом Пульте")
    row = values[found[0]]
    col = values[0].index(PULT_COLUMN)
    return found[0] + 1, col + 1, row[col] if len(row) > col else ""


def _stage_rows():
    _, source_id, ws = sheets._project_sheet(PROJECT_NAME, "этапы")
    if source_id != TEST_PROJECT_ID:
        raise PermissionError("В работе неожиданно оказалась НЕ тестовая таблица проекта")
    grid = ws.get_all_values()
    if not grid:
        raise ValueError("Лист этапов пуст")
    headings = [x.strip() for x in grid[0]]
    keys = ("№", "Статус выполнения работ", "Акт")
    if not all(k in headings for k in keys):
        raise ValueError("В тестовой таблице отсутствует статус выполнения работ или акт")
    n_col = headings.index("№")
    rows = {}
    for row in grid[1:]:
        if len(row) > n_col and row[n_col].strip() in ("1", "2"):
            rows[row[n_col].strip()] = {
                k: row[headings.index(k)].strip() if len(row) > headings.index(k) else ""
                for k in keys
            }
    if set(rows) != {"1", "2"}:
        raise ValueError("Не найдены этапы 1 и 2")
    return rows


def draft():
    """Retired: use the deterministic contour-aware projection instead."""
    raise PermissionError("Устаревший механизм отключён. Используй /синхр_пульт")


def apply(proposal: PultProposal):
    """Old proposals must never write, even if called outside Telegram."""
    raise PermissionError("Устаревший механизм отключён. Используй /синхр_пульт")
