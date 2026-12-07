"""Strict read-only adapters for explicitly recorded calendar days and pauses."""
from datetime import datetime, timedelta

CALENDAR_SHEET = "Рабочий календарь | ТЕСТ"

def parse_date(value):
    return datetime.strptime(str(value).strip(), "%d.%m.%Y").date()

def parse_calendar(grid):
    if not grid or grid[0][:2] != ["Дата","Тип дня"]:
        raise ValueError("Неверные заголовки календаря")
    result = {}
    for row in grid[1:]:
        if not any(row):
            continue
        if len(row)<2 or row[1] not in ("Рабочий","Выходной"):
            raise ValueError("Не определён тип дня")
        day = parse_date(row[0])
        if day in result:
            raise ValueError("Повторная дата календаря")
        result[day] = row[1]=="Рабочий"
    if not result:
        raise ValueError("Пустой календарь")
    return result

def formal_pauses(grid, stage, today):
    required = ("Этап №","Начало паузы","Дата возобновления","Статус","Влияет на прогноз")
    if not grid or any(grid[0].count(h)!=1 for h in required):
        raise ValueError("Неверные заголовки пауз")
    cols = {h:grid[0].index(h) for h in required}
    result = []
    for row in grid[1:]:
        def get(h):
            i = cols[h]
            return str(row[i]).strip() if i<len(row) else ""
        if get("Этап №") != str(stage):
            continue
        if get("Влияет на прогноз") == "Нет":
            continue
        if get("Влияет на прогноз") != "Да":
            raise ValueError("Не определено влияние формальной паузы")
        start = parse_date(get("Начало паузы"))
        state = get("Статус")
        if state == "Активна" and not get("Дата возобновления"):
            end = None
        elif state == "Завершена":
            end = parse_date(get("Дата возобновления"))
        else:
            raise ValueError("Не определён статус формальной паузы")
        if start > today or (end is not None and not start < end <= today):
            raise ValueError("Неверные даты формальной паузы")
        result.append((start,end))
    return result
