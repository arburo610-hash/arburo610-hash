"""Read-only project discovery and menu routing.

Registration in Pult never grants write authority. The current contour guard
remains the final authority; menu visibility is not an authorization check.
"""
import re
import hashlib


def catalog(rows, contour, writes_enabled):
    entries = []
    names = {}
    targets = {}
    for row in rows:
        name = str(row.get("Проект", "")).strip()
        match = re.fullmatch(r"https://docs\.google\.com/spreadsheets/d/([A-Za-z0-9_-]+)(?:[/?#].*)?", row.get("Таблица управления", "").strip())
        if not name or not match:
            continue
        target = match.group(1)
        key = hashlib.sha256((name + "\x00" + target).encode()).hexdigest()[:24]
        names[name.casefold()] = names.get(name.casefold(), 0) + 1
        targets[target] = targets.get(target, 0) + 1
        entries.append({"name": name, "target": target, "key": key,
                        "status": row.get("Статус", ""), "writable": False})
    for item in entries:
        unique = names[item["name"].casefold()] == 1 and targets[item["target"]] == 1
        item["ambiguous"] = not unique
        item["writable"] = bool(unique and writes_enabled and contour and
                                contour.projects.get(item["name"]) == item["target"])
    return entries


def resolve(entries, key, write=False):
    matches = [p for p in entries if p["key"] == key]
    if len(matches) != 1 or matches[0]["ambiguous"]:
        raise PermissionError("Проект не найден однозначно; проверь Пульт.")
    item = matches[0]
    if write and not item["writable"]:
        raise PermissionError("Запись в этот проект пока не разрешена.")
    return item


def is_archived(item):
    status = str(item.get("status", "")).casefold()
    return any(x in status for x in ("архив", "заверш", "приостанов", "пауза"))
