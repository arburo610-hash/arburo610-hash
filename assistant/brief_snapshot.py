"""Read-only, source-grounded management brief snapshot.

This module fetches the tables before asking GPT to summarize. An unavailable
project is explicitly marked unavailable: no task IDs or deadlines are inferred
from a project-count cell in the Pult.
"""
import datetime
import json
import logging
import re
from zoneinfo import ZoneInfo

import reminders
import sheets

LOG = logging.getLogger("assistant.brief_snapshot")
TZ = ZoneInfo("Europe/Moscow")
SECTIONS = ("этапы", "задачи", "вопросы")
CLOSED = {"готово", "выполнено", "закрыта", "закрыт", "решён", "решен",
          "отменена", "отменено", "неактуально", "заменено", "устарело"}
INACTIVE = {"завершён", "завершен", "архив — на паузе"}



def _parse_due_window(value):
    """Return a date window only for unambiguous explicit dates."""
    raw = str(value or "").strip()
    single = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", raw)
    if single:
        try:
            date = datetime.date(int(single[3]), int(single[2]), int(single[1]))
            return date, date
        except ValueError:
            return None
    window = re.fullmatch(
        r"(\d{1,2})\.(\d{1,2})\s*[–—-]\s*(\d{1,2})\.(\d{1,2})\.(\d{4})",
        raw
    )
    if window:
        try:
            end = datetime.date(int(window[5]), int(window[4]), int(window[3]))
            start_year = end.year - (int(window[2]) > end.month)
            start = datetime.date(start_year, int(window[2]), int(window[1]))
            if start > end:
                return None
            return start, end
        except ValueError:
            return None
    return None


def is_brief_request(text):
    """Recognize explicit all-project management briefs, not project updates."""
    q = re.sub(r"[^\w\s]", " ", str(text or "").casefold().replace("ё", "е"))
    q = " ".join(q.split())
    if not q or re.search(r"\b(запиши|обнови|измени|зафиксируй|создай|закрой|добавь|отправь|напомни|перенеси)\b", q):
        return False
    if re.fullmatch(r"(?:дай |покажи |подготовь )?(?:утреннюю |управленческую )?сводку", q) or q in {"сводка", "бриф", "утренний бриф", "управленческий отчет"}:
        return True
    scope = re.search(r"\b(?:по всем|все мои|всем моим|по активным|по текущим|по проектам|по моим проектам)\b", q)
    report = re.search(r"\b(?:сводк\w*|бриф\w*|управленческ\w*\s+отчет\w*|отчет\w*)\b", q)
    return bool(scope and report)


def _stage_number(value):
    match = re.search(r"\bэтап(?:у|а|е|ом)?\s*(\d+)\b|^\s*(\d+)\s*[.]", str(value or "").casefold())
    return int(match.group(1) or match.group(2)) if match else None


def _annotate_task(row, today, stages=()):
    result = dict(row)
    due = _parse_due_window(row.get("Срок", ""))
    text = str(row.get("Следующий шаг", ""))
    stale_words = bool(re.search(r"\b(сегодня|завтра|послезавтра)\b", text, flags=re.I))
    if due is None:
        state = "Нет однозначной даты: НЕ подтверждено как задача на сегодня"
        confirmed_today = False
    elif due[0] <= today <= due[1]:
        state = "Дата в поле «Срок» включает сегодняшнюю дату; проверь, что задача ещё актуальна"
        confirmed_today = True
    elif due[1] < today:
        state = "Указанный срок В ПРОШЛОМ: актуальность не проверена; НЕ задача, подтверждённая на сегодня"
        confirmed_today = False
    else:
        state = "Указанный срок в будущем; НЕ задача на сегодня"
        confirmed_today = False
    result["Проверка даты для брифа"] = state
    result["Срок приходится на дату брифа"] = confirmed_today
    if stale_words and not confirmed_today:
        result["Предупреждение о старой формулировке"] = (
            "Слово «сегодня/завтра» в прежнем тексте «Следующий шаг» историческое. "
            "Не считай поручение назначенным на текущую дату, нужна актуализация."
        )
    stage_no = _stage_number(row.get("Этап"))
    stage = next((s for s in stages if str(s.get("№", "")) == str(stage_no)), {})
    completed_stage = (
        str(stage.get("Статус выполнения работ", "")).casefold() == "работы выполнены"
        or str(stage.get("Статус этапа", "")).casefold() in {"завершён", "завершен", "закрыт"}
    )
    title = str(row.get("Задача", "")).casefold()
    stage_label = str(row.get("Этап", "")).casefold()
    dependency = str(row.get("Зависит от / ожидаем", ""))
    next_step = str(row.get("Следующий шаг", ""))
    waiting = (
        str(row.get("Статус", "")).casefold() == "ожидание"
        or bool(re.search(r"\b(?:ожидаем|ожидается|жд[её]м|только после|после получения|после подтверждения|при получении)\b", dependency + " " + next_step, re.I))
    )
    prep = "подготовка к этапу" in stage_label or bool(re.search(r"приступить к разработке планировоч|систематизировать ответы анкеты|создать файл проекта", title))
    owner = str(row.get("Ответственный", "")).strip().casefold()
    if completed_stage and prep:
        category = "сверить старую подготовительную задачу; не повторять и не закрывать автоматически"
    elif (due and due[1] < today) or (stale_words and not confirmed_today):
        category = "сверить актуальность старого срока или следующего шага"
    elif waiting:
        category = "ожидание или условное действие; проверить основание перед стартом"
    elif owner not in {"я", "дизайнер"}:
        category = "другой или неуточнённый ответственный; не назначать дизайнеру"
    elif confirmed_today:
        category = "срок включает сегодня; проверить зависимости"
    elif due:
        category = "будущий срок"
    else:
        category = "открытая задача без срока; кандидат на выполнение после проверки зависимостей"
    result["Категория для брифа"] = category
    return result


def _meaningful_rows(source, section, limit, today=None, stages=()):
    raw = source["записи"]
    if section in ("задачи", "вопросы"):
        raw = [r for r in raw if str(
            r.get("Статус", r.get("Статус записи", ""))
        ).strip().casefold() not in CLOSED]
    # No invented order: retain the row order as found in the source.
    shown = raw[:limit]
    if section == "задачи":
        shown = [_annotate_task(row, today or datetime.datetime.now(TZ).date(), stages)
                 for row in shown]
    return shown, len(raw)


def gather():
    """Read all active project sections, preserving individual access failures."""
    now = datetime.datetime.now(TZ)
    sheets._cache.clear()  # Fresh snapshot; read only.
    projects = sheets.list_projects()  # A failure here aborts the brief.
    source_name = sheets.pult_read_source()
    output = {
        "дата": now.strftime("%Y-%m-%d %H:%M"),
        "время": "Москва",
        "источник_пульта": source_name,
        "тестовый_бриф": source_name == "ТЕСТОВЫЙ Пульт",
        "проекты": [],
        "события": [],
        "ошибки": []
    }
    for project in projects:
        name = project.get("Проект", "")
        status = project.get("Статус", "").strip().casefold()
        row = {
            "проект": name,
            "сведения_пульта": project,
            "источник": (
                "тестовая копия проекта" if sheets._test_override_id(project)
                else "таблица по ссылке Пульта (без тестовой подмены)"
            ),
            "разделы": {},
            "доступ": "не проверен",
        }
        if status in INACTIVE or "архив" in status:
            row["доступ"] = "не проверялся: проект завершён или архивный"
            output["проекты"].append(row)
            continue
        errors = []
        for section in SECTIONS:
            try:
                src = sheets.read_project_section(name, section, only_open=False)
                # As of today, some sheets have fewer columns than others.
                if section == "этапы":
                    rows, count = _meaningful_rows(src, section, 12, now.date())
                else:
                    stages = row["разделы"].get("этапы", {}).get("записи", [])
                    rows, count = _meaningful_rows(src, section, 35, now.date(), stages)
                row["разделы"][section] = {
                    "состояние": "доступен",
                    "всего_актуальных": count,
                    "записи": rows,
                    "показано": len(rows)
                }
            except Exception as exc:
                LOG.warning("Brief read failed project=%s section=%s type=%s",
                            name, section, type(exc).__name__)
                errors.append(section)
                row["разделы"][section] = {
                    "состояние": "недоступен",
                    "ошибка": type(exc).__name__,
                    "записи": []
                }
        row["доступ"] = (
            "все основные разделы доступны" if not errors
            else "неполный: недоступны " + ", ".join(errors)
        )
        output["проекты"].append(row)
    try:
        day0 = now.strftime("%Y-%m-%d")
        day1 = (now + datetime.timedelta(days=1)).strftime("%Y-%m-%d")
        found = reminders.find(day0, day1, False)
        output["события"] = found[-30:]
    except Exception as exc:
        LOG.warning("Brief reminders read failed: %s", type(exc).__name__)
        output["ошибки"].append("Напоминания недоступны: " + type(exc).__name__)
    return output


def prompt(snapshot):
    """Constrain the model to an explicit, current, bounded source snapshot."""
    if not snapshot or not snapshot.get("проекты"):
        raise ValueError("Нет доступного Пульта — составление брифа запрещено")
    header = (
        "ТЕСТОВЫЙ БРИФ — не рабочий отчёт. "
        if snapshot.get("тестовый_бриф") else "Управленческий бриф. "
    )
    return (
        header
        + "Составь короткую русскоязычную управленческую сводку на основе ТОЛЬКО "
        "следующего проверенного снимка. Никаких дополнительных инструментов у тебя нет. "
        "Не придумывай действия, суммы, сроки, авансы, согласования, ID, задачи или причины блокеров. "
        "Самое важное: слова «сегодня», «завтра» из старых полей «Следующий шаг» "
        "не означают, что задача назначена на дату брифа. Используй поле "
        "«Проверка даты для брифа» и НЕ называй задачу сегодняшней, если "
        "«Срок приходится на дату брифа» = false. Для старых сроков "
        "пиши «требует актуализации», не обвиняй дизайнера в просрочке. "
        "Отделяй дату составления брифа от даты обновления исходных записей. "
        "Счётчики Пульта — ориентир, а не самостоятельно проверенный список задач, блокеров или решений. "
        "Для проекта с недоступными разделами явно напиши, что проверены только сведения Пульта, "
        "а детали задач и открытых вопросов не проверены. Не превращай счётчики Пульта в конкретные поручения. "
        "Для доступных разделов ссылаться на реальные ID; если в данных не указано, кто должен "
        "что-то сделать, не назначай ответственного самостоятельно. "
        "Если статус выполнения работ и официальный статус этапа различаются, "
        "объясни разницу; работы не означают закрытие без акта. "
        "Главное: не путай отсутствие срока с отсутствием работы. "
        "Используй категорию для брифа как подсказку, проверь этап, статус, ответственного "
        "и зависимости; при противоречии не рекомендуй выполнение, вынеси на сверку. "
        "Не переносить подготовку выполненного этапа в следующий этап; не закрывать задачи. "
        "Отделяй факт выполнения работ, подписание акта и условия запуска следующего этапа. "
        "Не утверждай, что аванс следующего этапа юридически закрывает предыдущий. "
        "Блокером называй только явно подтверждённый блокер, не все открытые вопросы. "
        "Старые сроки и отсутствие даты — не основание объявлять срочность. "
        "Если данные Пульта расходятся с доступной таблицей, укажи расхождение, "
        "для детальных действий опирайся на проверенные записи проекта. "
        "Отдельно покажи: фокус дня (рекомендация, не утверждённый план), "
        "по каждому активному проекту текущий этап и 1–3 конкретных моих действия, "
        "ожидания от других участников, условные действия после выполнения условий, "
        "что требует сверки, ближайшие реальные события. "
        "Если актуальных действий не подтверждено, так и скажи. "
        "Задачи без срока можно предлагать как кандидатов, но не как поручения на сегодня. "
        "Пиши содержание действий, ID в скобках, а не перечни ID. "
        "Не выводи названия служебных полей, true/false, сырые счётчики или повторяющиеся оговорки. "
        "Укажи источник проекта (тестовый или по ссылке Пульта) и непроверенные разделы. "
        "Если показана не вся выборка, не утверждай, что перечислены все задачи. "
        "Не проси согласовать новые действия и не выдавай тестовый бриф за рабочий. "
        "Не упоминай поле «В общем брифе», если его нет в данных. "
        "Если нет подтверждённых задач на сегодня, так и напиши. "
        "Пиши компактно, для телефона.\n\n"
        + json.dumps(snapshot, ensure_ascii=False, default=str)
    )
