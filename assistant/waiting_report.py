"""Conservative report adapter. No automatic contractual extensions."""
from dataclasses import replace
from datetime import date, timedelta
import hashlib
import re
from typing import Literal
from pydantic import BaseModel
from waiting_registry import WaitingEvent, register, revise
import waiting_storage as storage

class WaitingAction(BaseModel):
    action: Literal["open","response","resume"]
    stage: Literal[1,2,3]
    material: str
    event_date: str
    evidence: str
    event_id: str = ""
    expected_version: str = ""

def _date(value, report_date, evidence):
    if value in ("today", "yesterday"):
        word = "сегодня" if value == "today" else "вчера"
        if report_date is None or not re.search(r"\b" + word + r"\b", evidence, re.I):
            raise ValueError("Относительная дата не подтверждена исходным отчётом")
        return report_date - timedelta(days=value == "yesterday")
    parsed = date.fromisoformat(value)
    if parsed.strftime("%d.%m.%Y") not in evidence and value not in evidence:
        raise ValueError("Дата ожидания не подтверждена цитатой")
    return parsed


def _material_mentioned(material, evidence):
    """Match literal whole words or explicitly supported Russian case forms.

    Do not use fuzzy similarity or discard distinguishing adjectives.
    """
    def normalise(text):
        text = text.casefold().replace("ё", "е")
        for pattern, lemma in (
            (r"\bтестов(?:ая|ую|ой|ою|ая)\b", "тестовая"),
            (r"\bстилистическ(?:ая|ую|ой|ою)\b", "стилистическая"),
            (r"\bконцепци(?:я|ю|и|ей|ею|е)\b", "концепция"),
        ):
            text = re.sub(pattern, lemma, text)
        return text
    phrase = normalise(material.strip())
    return bool(phrase and re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", normalise(evidence)))


def build(action, source, current, today, project_id, *, report_date=None):
    evidence = action.evidence.strip()
    if not evidence or evidence not in source or "?" in evidence:
        raise ValueError("Нет точной цитаты ожидания")
    # A model must not cut off a negation or question at a sentence edge.
    occurrences = list(re.finditer(re.escape(evidence), source))
    if len(occurrences) != 1:
        raise ValueError("Цитата неоднозначна")
    match = occurrences[0]
    before = source[:match.start()].rstrip()
    after = source[match.end():].lstrip()
    if (before and before[-1] not in ".!?\n") or (after and evidence[-1] not in ".!?\n" and after[0] not in ".!"):
        raise ValueError("Требуется полное утверждение без обрезки контекста")
    if after.startswith("?"):
        raise ValueError("Вопрос не подтверждает событие")

    if re.search(r"\b(?:не|если|буду|планирую|завтра|возможно|наверное)\b",evidence,re.I):
        raise ValueError("Ожидание не подтверждено")
    patterns = {
        "open": r"\b(?:жду|ожидаю|ожидаем)\b",
        "response": r"\b(?:получила|получил|получены|прислал|прислала)\b",
        "resume": r"\b(?:возобновила|возобновил|продолжила|продолжил)\b",
    }
    if not re.search(patterns[action.action],evidence,re.I):
        raise ValueError("Не подтверждён тип события")
    if not action.material.strip() or not (action.material.casefold() in evidence.casefold() if action.action == "open" else _material_mentioned(action.material, evidence)):
        raise ValueError("Материалы не названы в цитате")
    if action.action == "response":
        if not re.search(r"\b(?:комментар\w*|отзыв\w*|ответ\w*|согласовани\w*|правк\w*|обратн\w*\s+связ\w*)\b",evidence,re.I):
            raise ValueError("Не подтверждена обратная связь по материалам")
        if not re.search(r"\b(?:заказчик\w*|клиент\w*)\b",evidence,re.I):
            raise ValueError("Не подтверждён источник ответа")
        if re.search(r"\b(?:аванс\w*|оплат\w*|плат[её]ж\w*|сч[её]т\w*)\b",evidence,re.I):
            raise ValueError("Оплата не является обратной связью")
    when = _date(action.event_date,report_date,evidence)
    records = tuple(v[1] for v in current.values())
    if action.action == "open":
        if not re.search(r"\b(?:отправила|отправил|передала|передал|переданы|отправлены)\b",evidence,re.I):
            raise ValueError("Не подтверждена передача материалов")
        if not re.search(r"\b(?:заказчик\w*|клиент\w*)\b",evidence,re.I):
            raise ValueError("Не подтверждено ожидание заказчика")
        key = "W-" + hashlib.sha256(f"{project_id}|{action.stage}|{action.material.strip().casefold()}|{when}".encode()).hexdigest()[:24]
        event = WaitingEvent(key,action.stage,action.material.strip(),when,evidence)
        register(records,event,today)
        return "-",event
    old = current.get(action.event_id)
    if not old or old[0] != action.expected_version:
        raise ValueError("Ожидание не найдено или изменилось")
    event = old[1]
    if event.stage != action.stage or event.material.casefold() != action.material.casefold():
        raise ValueError("Не совпадают этап или материалы")
    matches = [v[1] for v in current.values() if v[1].stage == action.stage and v[1].resumed is None and _material_mentioned(v[1].material, evidence)]
    if len(matches) != 1 or matches[0].event_id != event.event_id:
        raise ValueError("Материалы соответствуют нескольким ожиданиям или ожидание неактуально")
    field = "response" if action.action == "response" else "resumed"
    if getattr(event,field) is not None:
        raise ValueError("Дата уже зарегистрирована")
    updated = replace(event,**{field:when})
    revise(records,event,updated,today)
    return old[0],updated

def preview(action, report_date=None):
    labels = {"open":"Открыть ожидание","response":"Зафиксировать ответ","resume":"Зафиксировать возобновление"}
    return f"{labels[action.action]}: этап {action.stage}, {action.material}, {_date(action.event_date, report_date, action.evidence).strftime('%d.%m.%Y')}. Основание: «{action.evidence}». Влияние на прогноз автоматически не меняется."


def explicit_open_candidate(source):
    """Conservative fallback for one explicit, dated delivery and client wait.

    Never infer a stage from the active project, or split ambiguous sentences.
    Returned actions still pass build() and separate user confirmation.
    """
    evidence = source.strip()
    if not evidence or re.search(r"\b(?:не|если|буду|планирую|завтра|возможно|наверное)\b|\?", evidence, re.I):
        return None
    match = re.fullmatch(
        r"(?P<date>\d{2}\.\d{2}\.\d{4}|\d{4}-\d{2}-\d{2}|сегодня|вчера)\s+"
        r"(?:отправила|отправил|передала|передал)\s+(?:заказчику|заказчице|клиенту|клиентке)\s+"
        r"(?P<material>[^.!?;\n]+?)\s+"
        r"(?P<stage>первого|второго|третьего|1-го|2-го|3-го)\s+этапа\s+"
        r"и\s+(?:жду|ожидаю)\s+(?:обратной связи|ответа|комментариев)(?:\s+от\s+заказчика)?[.!]?",
        evidence, re.I)
    if not match:
        return None
    stage = {"первого":1,"второго":2,"третьего":3,"1-го":1,"2-го":2,"3-го":3}[match["stage"].casefold()]
    raw = match["date"].casefold()
    try:
        when = {"сегодня":"today","вчера":"yesterday"}.get(raw)
        if when is None:
            when = date.fromisoformat(raw).isoformat() if "-" in raw else date(*map(int,raw.split(".")[::-1])).isoformat()
    except ValueError:
        return None
    return WaitingAction(action="open", stage=stage, material=match["material"].strip(),
                         event_date=when, evidence=evidence)


def mentions_client_wait(source):
    """Diagnostic only: never authorizes an event or a contractual pause."""
    return bool(re.search(r"\b(?:жду|ожидаю|ожидаем)\b",source,re.I)
                and re.search(r"\b(?:заказчик\w*|клиент\w*)\b",source,re.I)
                and re.search(r"\b(?:обратной связи|ответа|комментариев)\b",source,re.I))
