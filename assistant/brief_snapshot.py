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
import waiting_brief

LOG = logging.getLogger("assistant.brief_snapshot")
TZ = ZoneInfo("Europe/Moscow")
SECTIONS = ("этапы", "задачи", "вопросы")
CLOSED = {"готово", "выполнено", "закрыта", "закрыт", "решён", "решен",
          "отменена", "отменено", "неактуально", "заменено", "устарело", "закрыт без решения"}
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


BRIEF_VERSION = "БРИФ v4.1 | Проверенный снимок"


def is_brief_request(text):
    """Recognize read-only management summaries, including speech variants."""
    q = re.sub(r"[^\w\s]", " ", str(text or "").casefold().replace("ё", "е"))
    q = " ".join(q.split())
    if not q:
        return False
    # Explicit project-update instructions must keep their original route.
    if re.match(r"^(?:пожалуйста\s+)?(?:запиши|обнови|измени|зафиксируй|создай|закрой|добавь|отправь|напомни|перенеси)\b", q):
        return False
    if re.search(r"\b(?:отчет|отчета|отчету|отчетом)\s+(?:заказчику|клиенту|для заказчика|для клиента)\b", q):
        return False
    if re.fullmatch(r"(?:(?:дай|покажи|подготовь|сделай|составь)\s+)?(?:(?:утреннюю|управленческую|актуальную|краткую)\s+)*(?:сводку|сводка|бриф)", q):
        return True
    if q in {"утренний бриф", "управленческий отчет", "brief", "svodka"}:
        return True
    management = bool(re.search(r"\bуправленческ\w*\s+(?:отч[ео]т\w*|сводк\w*|бриф\w*)", q))
    scope = bool(re.search(r"\b(?:всем|всех|все|активн\w*|текущ\w*|моим|моих|моими|кажд\w*)\b(?:\s+\w+){0,5}\s+проект\w*\b|\bпо проектам\b", q))
    report = bool(re.search(r"\b(?:сводк\w*|бриф\w*|отч[ео]т\w*|состояни\w*|статус\w*|итог\w*)\b", q))
    question = bool(re.search(r"\b(?:что|как|какие|расскажи|покажи|скажи|сделай|подготовь|составь)\b", q))
    # A specific-project brief remains a normal project question.
    return (scope and (management or report or question)) or (
        management and not re.search(r"\b(?:по|для)\s+(?:жк|проекту)\b", q)
        and not re.search(r"\b(?:мод|остров|гранат\w*|талисман|ривер)\b", q))


def mark_verified_brief(answer, snapshot):
    """Attach the verified route marker independently of model output."""
    mode = ("МИГРАЦИОННЫЙ" if snapshot.get("миграционный_бриф") else
            "ТЕСТОВЫЙ" if snapshot.get("тестовый_бриф") else "РАБОЧИЙ")
    return f"{BRIEF_VERSION} | {mode}\n{answer}"


def _stage_number(value):
    match = re.search(r"\bэтап(?:у|а|е|ом)?\s*(\d+)\b|^\s*(\d+)\s*[.]", str(value or "").casefold())
    return int(match.group(1) or match.group(2)) if match else None


def _project_gate(status, stages):
    """Only explicit project-wide restrictions, not a generic blocked question."""
    if re.search(r"ожидание.*(?:подписани|оплат|аванс)", str(status).casefold()):
        return "Проект ожидает подписания/оплаты: проверить условия начала работ"
    for stage in stages:
        note = str(stage.get("Блокер / примечание", "")).strip()
        if re.search(r"дальнейшая работа зависит от выбора", note.casefold()):
            return note
    return ""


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
        or bool(re.search(r"\b(?:ожидаем|ожидается|жд[её]м|только после|после получения|после подтверждения|при получении|зависит от выбора|зависит от решения|после выбора|после согласования)\b", dependency + " " + next_step, re.I))
    )
    prep = "подготовка к этапу" in stage_label or bool(re.search(r"приступить к разработке планировоч|систематизировать ответы анкеты|создать файл проекта", title))
    owner = str(row.get("Ответственный", "")).strip().casefold()
    administrative = bool(re.search(r"документ|срок|договор|акт\b|акта\b|чек\b|оплат|аванс", title + " " + stage_label))
    if waiting:
        category = "ожидание или условное действие; проверить основание перед стартом"
        result["Срок приходится на дату брифа"] = False
    elif completed_stage and (prep or not administrative):
        category = "сверить старую задачу завершённого этапа; не повторять и не закрывать автоматически"
    elif (due and due[1] < today) or (stale_words and not confirmed_today):
        category = "сверить актуальность старого срока или следующего шага"
    elif dependency.strip():
        category = "ожидание или условное действие; проверить основание перед стартом"
        result["Срок приходится на дату брифа"] = False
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
        "тестовый_бриф": source_name in ("ТЕСТОВЫЙ Пульт", "МИГРАЦИОННЫЙ Пульт"),
        "миграционный_бриф": source_name == "МИГРАЦИОННЫЙ Пульт",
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
                ("миграционная копия проекта" if output["миграционный_бриф"] else "тестовая копия проекта" if output["тестовый_бриф"] else "основная таблица проекта") if sheets._test_override_id(project)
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
        try:
            stages = row["разделы"].get("этапы", {})
            row["ожидания заказчика"], row["договорный расчёт"] = waiting_brief.gather_with_projection(
                project, now.date(), stages.get("записи", []))
            if stages.get("состояние") != "доступен":
                row["договорный расчёт"] = None
        except Exception as exc:
            LOG.warning("Waiting brief unavailable project=%s type=%s", name, type(exc).__name__)
            row["ожидания заказчика"] = None
            row["договорный расчёт"] = None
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


def _compact_task(task):
    return {k: task[k] for k in ("ID", "Этап", "Задача", "Ответственный",
            "Срок", "Приоритет", "Статус", "Зависит от / ожидаем",
            "Следующий шаг", "Категория для брифа") if task.get(k)}


def select_brief(snapshot):
    """Select disjoint, bounded groups before the model sees the data."""
    result = {k: snapshot.get(k) for k in ("дата", "тестовый_бриф", "миграционный_бриф", "ошибки")}
    result["активные"] = []
    result["архив"] = []
    focus = []
    dated = 0
    incomplete = False
    for p in snapshot["проекты"]:
        info = p.get("сведения_пульта", {})
        name = p["проект"]
        status = str(info.get("Статус", ""))
        if status.casefold() in INACTIVE or "архив" in status.casefold():
            result["архив"].append({"проект": name, "статус": status})
            continue
        sections = p.get("разделы", {})
        stages = sections.get("этапы", {}).get("записи", [])
        current = {_stage_number("Этап " + str(s.get("№", ""))) for s in stages
                   if (s.get("Статус выполнения работ") or s.get("Статус этапа")) == "В работе"}
        current.discard(None)
        gate = _project_gate(status, stages)
        groups = {"действия": [], "условные": [], "сверка": [], "другие": [], "будущие": []}
        tasks = sections.get("задачи", {})
        questions = sections.get("вопросы", {})
        for task in tasks.get("записи", []):
            if not task.get("ID") or not task.get("Задача"):
                continue
            cat = task.get("Категория для брифа", "")
            if cat.startswith("сверить"):
                group = "сверка"
            elif cat.startswith("ожидание"):
                group = "условные"
            elif cat.startswith("другой"):
                group = "другие"
            elif cat == "будущий срок":
                group = "будущие"
            else:
                group = "действия"
            if group == "действия" and gate:
                # A project-wide gate prevents promoting even an otherwise
                # open task. Administrative preparation may be possible, but
                # must be checked, not automatically scheduled or prohibited.
                task = {**task, "Категория для брифа": "ожидание или условное действие; " + gate,
                        "Срок приходится на дату брифа": False}
                group = "условные"
            groups[group].append(task)
            if group == "действия" and task.get("Срок приходится на дату брифа"):
                dated += 1
        def rank(task):
            return (not task.get("Срок приходится на дату брифа", False),
                    _stage_number(task.get("Этап")) not in current,
                    {"высокий": 0, "средний": 1, "низкий": 2}.get(str(task.get("Приоритет", "")).casefold(), 3))
        for group in groups:
            groups[group].sort(key=rank)
        groups["условные"].sort(key=lambda t: (
            str(t.get("Статус", "")).strip().casefold() != "ожидание", rank(t)))
        # Prioritize the current stage for review as well as action. Never
        # promote a review item to an execution candidate.
        for task in groups["действия"][:1]:
            focus.append((rank(task), name, _compact_task(task)))
        if not groups["действия"] and groups["сверка"]:
            task = groups["сверка"][0]
            focus.append(((True, True, 4), name, _compact_task(task)))
        qrows = sorted(questions.get("записи", []), key=lambda q: (
            q.get("Блокирует этап") != "Да",
            str(q.get("Приоритет", "")).casefold() != "высокий"))
        unavailable = [k for k in SECTIONS if sections.get(k, {}).get("состояние") != "доступен"]
        truncated = any(s.get("показано", 0) < s.get("всего_актуальных", 0)
                        for s in sections.values())
        incomplete = incomplete or bool(unavailable) or truncated
        result["активные"].append({
            "проект": name, "источник": p.get("источник"), "статус": status,
            "условие дальнейшей работы": gate,
            "сводка Пульта": info.get("Текущий этап / период", ""),
            "дата Пульта": info.get("Последнее обновление", ""),
            "этапы": [{k: s[k] for k in ("№", "Этап", "Статус этапа",
                        "Статус выполнения работ", "Статус документооборота",
                        "Аванс", "Акт", "Блокер / примечание", "Следующий шаг")
                        if s.get(k)} for s in stages],
            "мои кандидаты": [_compact_task(x) for x in groups["действия"][:3]],
            "условные действия": [_compact_task(x) for x in groups["условные"][:2]],
            "ожидания и вопросы": [{k: q[k] for k in ("ID", "Вопрос", "Что нужно решить",
                         "Кто отвечает", "Блокирует этап", "Статус") if q.get(k)}
                         for q in qrows[:2]],
            "ожидания заказчика": p.get("ожидания заказчика"),
            "договорный расчёт": p.get("договорный расчёт"),
            "другие ответственные": [_compact_task(x) for x in groups["другие"][:1]],
            "сверка (только проверить, не исполнять)": [
                {**_compact_task(x), "причина": x.get("Категория для брифа")} for x in groups["сверка"][:3]],
            "всего задач на сверку в выборке": len(groups["сверка"]),
            "всего условных в выборке": len(groups["условные"]),
            "всего вопросов в выборке": len(qrows),
            "недоступные разделы": unavailable, "неполная выборка": truncated})
    result["фокус (кандидаты или сверка, не план дня)"] = [
        {"проект": name, **task} for _, name, task in sorted(focus, key=lambda x: x[0])[:3]]
    result["назначено на сегодня в проверенной выборке"] = dated
    result["неполные источники"] = incomplete
    result["события"] = snapshot.get("события", [])[:5]
    return result


def render_brief(snapshot):
    """Render the classified snapshot directly; no model may promote a task."""
    if not snapshot or not snapshot.get("проекты"):
        raise ValueError("Нет доступного Пульта")
    data = select_brief(snapshot)
    lines = ["Бриф по состоянию на " + str(data.get("дата") or "дата не указана"),
             "Назначено на сегодня в проверенной выборке: " +
             str(data["назначено на сегодня в проверенной выборке"]),
             "Кандидаты не являются утверждённым планом дня."]
    def task_line(task, dependency=False):
        result = "• " + str(task.get("ID", "")) + " — " + str(task.get("Задача", ""))
        if dependency:
            condition = task.get("Зависит от / ожидаем")
            if condition:
                result += " | Условие: " + str(condition)
        if task.get("Срок"):
            result += " | Срок в таблице: " + str(task["Срок"])
        if task.get("Ответственный"):
            result += " | Ответственный: " + str(task["Ответственный"])
        return result
    for p in data["активные"]:
        lines += ["", p["проект"] + " — " + p["статус"],
                  "Источник: " + str(p.get("источник") or "не указан")]
        gate = p["условие дальнейшей работы"]
        if gate:
            lines.append("Условие продолжения: " + gate)
        unavailable = p["недоступные разделы"]
        if unavailable:
            lines.append("Недоступно: " + ", ".join(unavailable))
        if p["неполная выборка"]:
            lines.append("Выборка ограничена.")
        candidates = p["мои кандидаты"] if not unavailable and not p["неполная выборка"] else []
        lines.append("Мои кандидаты (проверить актуальность):")
        lines.extend(task_line(t) for t in candidates)
        if not candidates:
            lines.append("• Не выделены в проверенной выборке.")
        lines.append("Ожидания / условия — не запускать без проверки:")
        lines.extend(task_line(t, True) for t in p["условные действия"])
        if p["всего условных в выборке"] > len(p["условные действия"]):
            lines.append("Показано условных: " + str(len(p["условные действия"])) + " из " + str(p["всего условных в выборке"]))
        lines.extend(task_line(t, True) for t in p["другие ответственные"])
        for q in p["ожидания и вопросы"]:
            line = "• " + str(q.get("ID", "")) + " — " + str(q.get("Вопрос", ""))
            if q.get("Кто отвечает"):
                line += " | Кто отвечает: " + str(q["Кто отвечает"])
            if q.get("Блокирует этап") == "Да":
                line += " | Блокирует этап"
            lines.append(line)
        if not (p["условные действия"] or p["другие ответственные"] or p["ожидания и вопросы"]):
            lines.append("• Не выделены в проверенной выборке.")
        if p["всего вопросов в выборке"] > len(p["ожидания и вопросы"]):
            lines.append("Показано вопросов: " + str(len(p["ожидания и вопросы"])) + " из " + str(p["всего вопросов в выборке"]))
        lines.append("Зарегистрированные ожидания заказчика:")
        lines.extend(waiting_brief.lines(p["ожидания заказчика"]))
        if p["проект"] == "ЖК ОСТРОВ":
            lines.append("Договорный расчёт (не прогноз фактического завершения):")
            lines.extend(waiting_brief.projection_lines(p["договорный расчёт"]))
        lines.append("Сверка — только проверить актуальность, не выполнять:")
        lines.extend(task_line(t) + " | Причина: " + t["причина"] for t in p["сверка (только проверить, не исполнять)"])
        lines.append("Всего задач на сверку в выборке: " + str(p["всего задач на сверку в выборке"]))
        lines.append("Этапы / документы / оплата:")
        for stage in p["этапы"]:
            details = ["Этап " + str(stage.get("№", ""))]
            for key in ("Статус выполнения работ", "Статус этапа", "Статус документооборота", "Аванс", "Акт"):
                if stage.get(key):
                    details.append(key + ": " + str(stage[key]))
            lines.append("• " + "; ".join(details))
    lines += ["", "События:"]
    if data["ошибки"]:
        lines.extend(str(e) for e in data["ошибки"])
    elif not data["события"]:
        lines.append("Нет записей в выборке.")
    else:
        lines.extend(str(e) for e in data["события"])
    lines.append("Архив: " + (", ".join(p["проект"] for p in data["архив"]) or "нет в выборке"))
    return mark_verified_brief("\n".join(lines), snapshot)


def prompt(snapshot):
    if not snapshot or not snapshot.get("проекты"):
        raise ValueError("Нет доступного Пульта — составление брифа запрещено")
    header = ("МИГРАЦИОННЫЙ БРИФ — не рабочий отчёт." if snapshot.get("миграционный_бриф") else
              "ТЕСТОВЫЙ БРИФ — не рабочий отчёт." if snapshot.get("тестовый_бриф") else "Управленческий бриф.")
    return (
        header + "\n"
        "Составь короткую русскоязычную сводку для телефона, целевой объём 250–350 слов. "
        "Используй только отобранные данные ниже. Начни с даты и общего фокуса (до 3 действий). "
        "Не повторяй фокус дословно в проектах. Отдельно укажи наличие назначенных на сегодня задач "
        "в проверенной выборке; отсутствие срока не означает отсутствие работы. "
        "Затем только активные проекты: статус, до 3 основных действий суммарно, ожидания, внимание. "
        "Кандидаты не являются утверждённым планом. Условные действия не рекомендовать до выполнения условий. "
        "Если указано условие дальнейшей работы проекта, назови его в ожиданиях; не предлагай запуск работ до проверки условия. "
        "Не превращай отсутствие кандидатов в обязанность придумать действие: допустим пустой фокус. "
        "Фокус отделяй от проверки актуальности. Не называй проверку задач выполнением работ. "
        "Если зависимость указана, но её выполнение не подтверждено, сообщи о необходимости проверки; не утверждай, что она точно не выполнена. "
        "Не обобщай аванс или акт одного этапа на весь проект. Указывай конкретный этап. "
        "Записи из группы сверки — только проверить актуальность, НЕ исполнять, НЕ переносить на следующий этап. "
        "Даже в фокусе для записи с категорией сверки предложи только проверку. "
        "Старые сроки не считать просрочкой; исторические сегодня/завтра не считать текущими. "
        "Не придумывай сроки, действия, ID, ответственных, согласования. "
        "Блокером называй только явно отмеченный блокер; не все вопросы. "
        "Различай выполнение работ, акт и условия старта следующего этапа. "
        "Не утверждай, что аванс следующего этапа юридически закрывает предыдущий. "
        "При расхождении используй проверенные этапы, не старый текст Пульта; обозначь расхождение кратко. "
        "Укажи реальные ID у выбранных действий, не перечисляй все ID. "
        "Не показывай сырые счётчики, технические поля и повторные оговорки. "
        "Отметь тестовые источники и недоступные разделы, не выдавай неполные данные за полные. "
        "В конце одной строкой события и одной строкой архивные проекты без детализации. "
        "Если напоминания недоступны, не утверждай, что событий нет. "
        "Ничего не записывай и не закрывай.\n\n"
        + json.dumps(select_brief(snapshot), ensure_ascii=False, default=str)
    )
