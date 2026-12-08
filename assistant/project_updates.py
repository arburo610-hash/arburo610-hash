"""Safe, opt-in changes to existing project records.

Design principles:
- no write without user's separate confirmation;
- exact row and expected-cell checks;
- no speculative dates or automatic closure of an act;
- read-back verification; never claim success when Google did not persist changes.
"""
import os
import datetime
import re
from zoneinfo import ZoneInfo
from typing import Literal
from pydantic import BaseModel, Field

import sheets
import waiting_report
import waiting_storage

class Patch(BaseModel):
    section: Literal["этапы", "задачи", "вопросы"]
    record_id: str = Field(description="For stages use their № (1/2/3); for tasks use existing ID")
    column: str = Field(description="Exact column heading from the selected project sheet")
    expected: str = Field(description="Existing value exactly as read, or blank")
    value: str = Field(description="Proposed new value. Never invent dates or signed acts")
    reason: str = Field(description="Why this field should change")
    evidence: str = Field(default="", description="Verbatim quote from the new report supporting this exact change; required for completing tasks and changing dependencies")

class NewTask(BaseModel):
    title: str = Field(description="Clear, concrete action; no invented commitments")
    stage: Literal["Этап 1", "Этап 2", "Этап 3", "Документы"]
    responsible: Literal["Я", "Клиент", "Визуализатор", "Чертёжник"] = "Я"
    priority: Literal["Высокий", "Средний", "Низкий"] = "Средний"
    status: Literal["Не начата", "Ожидание"] = "Не начата"
    dependency: str = ""
    dependency_evidence: str = Field(default="", description="Verbatim quote from the new report that connects the prerequisite to this action")
    next_step: str = ""
    reason: str = ""


class NewDecision(BaseModel):
    stage: Literal["1. ТЗ и планировка", "2. Стилистическая концепция", "3. Рабочая документация", "Вне этапа"]
    topic: str
    content: str
    evidence: str
    previous_id: str = ""
    previous_content: str = ""


class Proposal(BaseModel):
    project: str
    summary: str
    patches: list[Patch] = Field(default_factory=list, max_length=12)
    unresolved: list[str] = Field(default_factory=list)
    new_tasks: list[NewTask] = Field(default_factory=list, max_length=6)
    new_decisions: list[NewDecision] = Field(default_factory=list, max_length=6)
    waiting_actions: list[waiting_report.WaitingAction] = Field(default_factory=list, max_length=3)
    project_id: str = ""
    pult_id: str = ""
    source_message: str = ""
    report_date: str = ""
    unchanged: list[str] = Field(default_factory=list)

ALLOWED_FIELDS = {
    "этапы": {"Блокер / примечание", "Следующий шаг", "Статус выполнения работ", "Статус документооборота"},
    "задачи": {"Статус", "Следующий шаг", "Зависит от / ожидаем"},
    "вопросы": {"Статус"},
}
TASK_STATUSES = {"Не начата", "В работе", "Ожидание", "Готово", "Отменена"}
WORK_STATUSES = {"Не начат", "В работе", "Работы выполнены"}
DOCUMENT_STATUSES = {
    "Не подготовлен", "Документы готовятся", "Документы подготовлены",
    "Передано заказчику", "Ожидаем подписания"
}
# Act signature and formal closure require documentary verification, not pilot text updates.



def _report_target(project_name):
    contour = sheets._active_contour()
    if contour is None:
        raise PermissionError("Отчёты разрешены только в изолированном контуре")
    project = sheets.find_project(project_name)
    if not project or project.get("Проект") not in contour.projects:
        raise PermissionError("Проект не разрешён для отчётов")
    sheet_id = sheets._test_override_id(project)
    if sheet_id != contour.projects[project["Проект"]]:
        raise PermissionError("Нет проверенной копии проекта")
    sheets._assert_test_write_allowed(sheet_id)
    return contour, project, sheet_id


def _check_proposal_target(proposal):
    contour, project, sheet_id = _report_target(proposal.project)
    if (proposal.project != project["Проект"] or proposal.project_id != sheet_id
            or proposal.pult_id != contour.pult_id):
        raise PermissionError("Предложение устарело или относится к другому контуру")
    return contour, sheet_id


def _snapshot(project_name):
    """One metadata lookup and one batch values read for the report."""
    contour, project, sheet_id = _report_target(project_name)
    book = sheets._gc().open_by_key(sheet_id)
    worksheets = book.worksheets()
    sections = ("этапы", "задачи", "журнал", "решения", "вопросы")
    tabs = {}
    for section in sections:
        matches = [w for w in worksheets if w.title.startswith(sheets.SECTIONS[section])]
        if len(matches) != 1:
            raise ValueError(f"Раздел {section}: нужен ровно один лист")
        tabs[section] = matches[0]
    # The journal has only eight columns; do not request beyond its grid.
    ranges = ["'" + tabs[k].title.replace("'", "''") + "'!" +
              ("A:H" if k == "журнал" else "A:Z") for k in sections]
    values = book.values_batch_get(ranges, params={"valueRenderOption": "FORMATTED_VALUE"}).get("valueRanges", [])
    if len(values) != len(sections):
        raise RuntimeError("Неполный ответ Google Sheets")
    grids = {k: v.get("values", []) for k, v in zip(sections, values)}
    for k in sections:
        if not grids[k]:
            raise ValueError(f"Раздел {k}: отсутствуют заголовки")
    return project, tabs, grids


def context_for(project_name):
    project, tabs, grids = _snapshot(project_name)
    contour, _, sheet_id = _report_target(project["Проект"])
    result = {"проект": project.get("Проект"), "project_id": sheet_id, "pult_id": contour.pult_id, "пульт": {
        "Статус": project.get("Статус"), "Текущий этап / период": project.get("Текущий этап / период")}}
    for section in ("этапы", "задачи", "журнал", "решения", "вопросы"):
        records = sheets._rows_as_dicts(grids[section])
        result[section] = records[-12:] if section == "журнал" else records
    try:
        ws = waiting_storage._target(result['проект'], sheet_id, contour.pult_id)
        current = waiting_storage.read(ws, datetime.datetime.now(ZoneInfo('Europe/Moscow')).date())
        result['ожидания'] = [{'event_id': k, 'expected_version': v[0], **__import__('dataclasses').asdict(v[1])} for k,v in current.items()]
        for item in result['ожидания']:
            for key in ('sent','response','resumed'):
                if item[key] is not None:
                    item[key] = item[key].isoformat()
    except Exception:
        result['ожидания'] = None
    return result


def _existing_task_titles(project_name, snapshot=None):
    if snapshot is None:
        snapshot = _snapshot(project_name)
    data = sheets._rows_as_dicts(snapshot[2]["задачи"])
    return {x.get("Задача", "").strip().casefold() for x in data}


def inspect_new_task(project_name, task: NewTask, snapshot=None):
    if not task.title.strip():
        raise ValueError("Пустое название задачи")
    if task.title.strip().casefold() in _existing_task_titles(project_name, snapshot):
        raise ValueError("Задача с таким названием уже существует")
    if len(task.title) > 180:
        raise ValueError("Название задачи слишком длинное")
    if any(x.lstrip().startswith("=") for x in (task.title, task.dependency, task.next_step, task.reason)):
        raise ValueError("Формулы в новых задачах запрещены")
    if task.reason and not task.reason.strip():
        raise ValueError("Не указано основание задачи")


def inspect_patch(project_name, patch: Patch, snapshot=None, allow_unchanged=False):
    if patch.column not in ALLOWED_FIELDS[patch.section]:
        raise ValueError(f"Запрещено изменять поле {patch.section}: {patch.column}")
    if patch.section == "задачи" and patch.column == "Статус" and patch.value not in TASK_STATUSES:
        raise ValueError("Недопустимый статус задачи")
    if patch.section == "задачи" and patch.column == "Статус" and patch.expected in {"Готово", "Отменена"} and patch.value != patch.expected:
        raise ValueError("Пересмотр закрытой задачи требует отдельного согласования")
    if patch.section == "вопросы" and patch.value not in {"Ожидаем", "Решён", "Закрыт без решения"}:
        raise ValueError("Недопустимый статус вопроса")
    if patch.section == "вопросы" and patch.expected in {"Решён", "Закрыт без решения"}:
        raise ValueError("Пересмотр закрытого вопроса требует отдельного согласования")
    if patch.section == "этапы":
        if patch.column == "Статус выполнения работ" and patch.value not in WORK_STATUSES:
            raise ValueError("Недопустимый производственный статус")
        if patch.column == "Статус документооборота" and patch.value not in DOCUMENT_STATUSES:
            raise ValueError("Подписание акта и закрытие этапа требуют отдельной процедуры")
    if snapshot is None:
        snapshot = _snapshot(project_name)
    ws = snapshot[1][patch.section]
    grid = snapshot[2][patch.section]
    head_idx = next((i for i, row in enumerate(grid) if patch.column in row), None)
    if head_idx is None:
        raise ValueError(f"Нет столбца «{patch.column}»")
    header = [x.strip() for x in grid[head_idx]]
    key = "№" if patch.section == "этапы" else "ID"
    if key not in header:
        raise ValueError(f"Нет ключевого столбца {key}")
    found = [(j, row) for j, row in enumerate(grid[head_idx + 1:], start=head_idx + 1)
             if len(row) > header.index(key) and row[header.index(key)].strip() == patch.record_id]
    if len(found) != 1:
        raise ValueError(f"Не найден единственный ID {patch.record_id} в {patch.section}")
    index, row = found[0]
    column = header.index(patch.column)
    actual = row[column] if len(row) > column else ""
    if actual != patch.expected:
        raise ValueError(f"Запись {patch.record_id} изменилась: поле «{patch.column}» сейчас «{actual}»")
    if patch.value.lstrip().startswith("="):
        raise ValueError("Формулы в управленческих правках запрещены")
    if not patch.value.strip() or (patch.value == actual and not allow_unchanged):
        raise ValueError("Новое значение пустое либо совпадает со старым")
    return ws, index + 1, column + 1


def _quote_matches(quote, source):
    return bool(quote and quote.strip() and quote.strip().casefold() in source.casefold())


def literal_completion_quote(quote, source):
    """Recover the exact source spelling for whitespace, case and ё/е variants only."""
    if not quote or not quote.strip():
        return ""
    # No word substitutions, omitted words or paraphrases. Exact substring wins.
    q = quote.strip().strip("«»“”\"").strip()
    if not q:
        return ""
    hit = re.search(re.escape(q), source, re.I)
    if hit:
        return hit.group(0)
    pattern = r"\s+".join(re.escape(word) for word in q.rstrip(".!?").split())
    pattern = re.sub("[еёЕЁ]", "[её]", pattern)
    hit = re.search(pattern, source, re.I) if pattern else None
    return hit.group(0) if hit else ""


def completion_diagnostic(quote, source):
    """Return a reason for rejection, or an empty string for valid evidence."""
    if not quote or not quote.strip():
        return "цитата не указана"
    if not _quote_matches(quote, source):
        return "цитата не совпадает дословно с исходным сообщением"
    q = quote.casefold().strip().replace("ё", "е")
    source = source.casefold().replace("ё", "е")
    # Inspect the sentence containing each literal occurrence as well as the
    # quote. An extracted fragment must not hide a preceding negation or plan.
    # A separate sentence can describe a future action without invalidating
    # an explicitly completed action in this sentence.
    negative = (
        r"\b(?:не|нет|почти|частично|пока|планирую|планируем|планируется|"
        r"предстоит|намерен\w*|собираюсь|собираемся|необходимо|нужно|надо|"
        r"буду|будем|будет|будут|хочу|хотим|осталось|остается|"
        r"попробую|если|когда|после получения|возможно|вероятно|предположительно|"
        r"кажется|похоже|предварительно|условно|якобы|вроде|наверное)\b"
    )
    generic_stage = r"\bэтап\w*[\s:№]+(?:[\w]+[\s:№]+){0,3}(?:заверш\w*|закры\w*|выполн\w*|готов\w*)"
    # Explicit past/perfective or short passive participle forms. Do not
    # accept infinitives, future tense, generic "готово", or mere initiation.
    completed = (
        r"\b(?:переда[лн]|отправи[лн]|разработа[лн]|закончи[лн]|"
        r"выполни[лн]|сдела[лн]|созда[лн]|подготови[лн]|"
        r"систематизирова[лн]|структурирова[лн]|"
        r"внес(?:л)?|собра[лн]|получи[лн]|согласова[лн]|утверди[лн]|"
        r"заверши[лн]|разложи[лн]|заполни[лн]|прове[лд]|"
        r"провери[лн]|загрузи[лн]|оформи[лн]|выда[лн])(?:а|о|и|ы|ен|ена|ено|ены)?\b"
        r"|\b(?:отправлен|выполнен|подготовлен|получен|утвержден|"
        r"завершен|разложен|проверен|загружен|оформлен|проведен|"
        r"заполнен|внесен)(?:а|о|ы)?\b"
        r"|\b(?:отработан|обсужден|принят|решен)(?:а|о|ы)?\b"
        r"|\b(?:отработал|обсудил|принял|решил)(?:а|о|и)?\b"
    )
    if re.search(generic_stage, q):
        return "общее завершение этапа не подтверждает конкретную задачу"
    if re.search(negative, q):
        return "цитата содержит отрицание, неполное выполнение или условие/будущее действие"
    if not re.search(completed, q):
        return "в цитате нет поддерживаемой формы завершённого действия"
    for hit in re.finditer(re.escape(q), source):
        left = max(source.rfind(".", 0, hit.start()), source.rfind("!", 0, hit.start()),
                   source.rfind("?", 0, hit.start()), source.rfind("\n", 0, hit.start())) + 1
        # A literal quotation may already include its terminal punctuation.
        # Searching from hit.end() alone would skip that delimiter and include
        # the next, unrelated sentence (e.g. a future payment condition).
        end = hit.end()
        if source[hit.start():end].rstrip().endswith((".", "!", "?")):
            right = end
        else:
            stops = [source.find(c, end) for c in ".!?\n"]
            right = min((i for i in stops if i >= 0), default=len(source))
        sentence = source[left:right]
        # Do not accept a question as confirmation of completed work.
        if sentence.rstrip().endswith("?") or (right < len(source) and source[right] == "?"):
            continue
        if not re.search(negative, sentence) and not re.search(generic_stage, sentence):
            return ""
    return "исходное предложение содержит отрицание, неполное выполнение, условие или общее завершение этапа"


def completion_evidence(quote, source):
    return not completion_diagnostic(quote, source)


def redundant_stage_note(patch, source, completion_quotes):
    """Suppress only demonstrably redundant append-only completion notes.

    Genuine changes to stage status, blockers and next steps remain eligible.
    """
    if patch.section != "этапы" or patch.column != "Блокер / примечание":
        return False
    if not patch.expected or not patch.value.startswith(patch.expected):
        return False
    addition = patch.value[len(patch.expected):].strip()
    if not addition:
        return False
    # Every added statement must duplicate the evidence for a proposed closure.
    # No guessing that other stage information is redundant.
    statements = [s.strip(" \t.;!?") for s in re.split(r"[.!?;\n]+", addition) if s.strip(" \t.;!?")]
    if not statements:
        return False
    normalized = [q.strip(" \t.;!?").casefold() for q in completion_quotes
                  if completion_evidence(q, source)]
    return all(any(statement.casefold() == q or statement.casefold() in q
                   for q in normalized) for statement in statements)


def grounded_dependency(value, quote, source):
    return (_quote_matches(quote, source)
            and _quote_matches(value, quote)
            and any(p in quote.casefold() for p in ("после ", "только после", "при условии", "зависит от", "когда ", "сначала ", "ожидаю", "жду ", "ожидаем")))


def advance_dependency_key(value):
    """Recognize only unqualified stage-advance conditions in known forms.

    Full-match grammars preserve any extra condition, negation, payer,
    deadline or changed scope for review. Unknown wording is not equivalent.
    """
    s = re.sub(r"\s+", " ", (value or "").casefold().replace("ё", "е")).strip().rstrip(".")
    stage = r"(?:этапа ([123])|([123]) этапа|(первого|второго|третьего) этапа)"
    patterns = (
        r"(?:ожидаем|ожидаю|ждем|жду) (?:оплаты|получения) аванса " + stage + r"(?: от заказчика)?",
        r"(?:к разработке стилистической концепции приступлю )?после (?:получения|оплаты) аванса " + stage + r"(?: от заказчика)?",
    )
    for pattern in patterns:
        match = re.fullmatch(pattern, s)
        if match:
            a, b, word = match.groups()
            return a or b or {"первого": "1", "второго": "2", "третьего": "3"}[word]
    return None


def redundant_advance_dependency(patch):
    if patch.section != "задачи" or patch.column != "Зависит от / ожидаем":
        return False
    old = advance_dependency_key(patch.expected)
    if old is not None and old == advance_dependency_key(patch.value):
        return True
    def relocation_key(value):
        norm = re.sub(r"\s+", " ", (value or "").casefold().replace("ё", "е")).strip().rstrip(".")
        pattern = (r"(?:дальнейшая работа )?зависит от выбора "
                   r"(?:нового объекта|новой квартиры|квартиры) "
                   r"(?:заказчиком|заказчицей) и согласования новых условий сотрудничества")
        return "relocation_and_terms" if re.fullmatch(pattern, norm) else None
    old = relocation_key(patch.expected)
    return old is not None and old == relocation_key(patch.value)


def question_evidence(patch, source):
    """Conservative explicit evidence; user still reviews the exact question."""
    q = patch.evidence.strip()
    if not q or not _quote_matches(q, source):
        return False
    if patch.value == "Решён":
        return completion_evidence(q, source)
    # Require the full standalone sentence, not an extracted fragment.
    sentences = re.split(r"(?<=[.!?])\s+|\n+", source.strip())
    if not any(x.strip().rstrip(".!").casefold() == q.rstrip(".!").casefold() for x in sentences):
        return False
    norm = q.casefold().replace("ё", "е")
    if "?" in norm or re.search(r"\b(?:если|возможно|вероятно|может|не|пока не)\b", norm):
        return False
    if patch.value == "Закрыт без решения":
        return bool(re.search(r"\b(?:потерял[аио]? актуальность|утратил[аио]? актуальность|неактуален|неактуальна|неактуально|отпала необходимость)\b", norm))
    if patch.value == "Ожидаем":
        return bool(re.search(r"\b(?:ожидаем|ожидаю|ждем|жду)\b", norm))
    return False


def decision_evidence(decision, source):
    q = decision.evidence.strip()
    if not q or not _quote_matches(q, source) or not completion_evidence(q, source):
        return False
    sentences = re.split(r"(?<=[.!?])\s+|\n+", source.strip())
    if not any(x.strip().rstrip(".!").casefold() == q.rstrip(".!").casefold() for x in sentences):
        return False
    norm = q.casefold().replace("ё", "е")
    return bool(re.search(r"\b(?:согласова[лн]|утверди[лн]|утвержден|приня[лт])(?:а|о|и|ы)?\b", norm))


def decision_key(value):
    return " ".join(re.findall(r"\w+", value.casefold().replace("ё", "е")))


def prepare_decision_content(decision, source):
    """Use verified complete source sentence in the preview, never a paraphrase."""
    if decision_evidence(decision, source):
        # Preserve the exact source spelling and punctuation rather than the
        # model's normalized quotation. Validation still runs before writing.
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", source.strip()):
            if sentence.strip().rstrip(".!").casefold() == decision.evidence.strip().rstrip(".!").casefold():
                decision.content = decision.evidence = sentence.strip()
                break
    return decision


def inspect_new_decision(decision, source, records):
    if not decision_evidence(decision, source):
        raise ValueError("Нет явного подтверждения согласованного решения")
    for value in (decision.topic, decision.content):
        if not value.strip() or value.lstrip().startswith("="):
            raise ValueError("Пустое поле или формула в решении")
    if len(decision.topic) > 180 or len(decision.content) > 1500:
        raise ValueError("Слишком длинная запись решения")
    if decision_key(decision.content) != decision_key(decision.evidence):
        raise ValueError("Содержание решения должно быть дословным фрагментом подтверждения")
    previous_id = getattr(decision, "previous_id", "")
    if previous_id:
        previous = [r for r in records if r.get("ID") == previous_id]
        if len(previous) != 1 or previous[0].get("Статус записи") != "Актуально":
            raise ValueError("Исходное решение отсутствует или уже не актуально")
        if previous[0].get("Решение / изменение") != decision.previous_content:
            raise ValueError("Исходное решение изменилось")
        if decision_key(previous[0].get("Тема", "")) != decision_key(decision.topic):
            raise ValueError("Тема изменения должна совпадать с исходным решением")
        if decision_key(decision.previous_content) == decision_key(decision.content):
            raise ValueError("Содержание решения не изменилось")
        if not re.search(r"\b(?:вместо|замен\w*|измен\w*|пересмотр\w*|поменя\w*)\b", decision.evidence.casefold()):
            raise ValueError("Нет явного указания на пересмотр решения")
    for record in records:
        if previous_id and (record.get("ID") == previous_id or record.get("Статус записи") in {"Заменено", "Отменено"}):
            continue
        if (decision_key(record.get("Тема", "")) == decision_key(decision.topic)
                or decision_key(record.get("Решение / изменение", "")) == decision_key(decision.content)):
            raise ValueError("Похожее решение уже записано; изменение требует отдельной процедуры")


def replace_decision_atomic(ws, grid, decision, record):
    """Update old status and append linked record in one Sheets batchUpdate."""
    header = grid[0]
    required = {"ID", "Статус записи", *record.keys()}
    if not required.issubset(header) or len(header) != len(set(header)):
        raise ValueError("Неожиданные заголовки реестра решений")
    matches = [i for i, row in enumerate(grid[1:], 1) if row and row[0] == decision.previous_id]
    if len(matches) != 1 or header[0] != "ID":
        raise ValueError("Не найден единственный исходный ID")
    prefix = re.fullmatch(r"(.*R-)(\d+)", decision.previous_id)
    if not prefix:
        raise ValueError("Неожиданный формат ID решения")
    ids = {row[0] for row in grid[1:] if row and row[0]}
    numbers = [int(x[len(prefix.group(1)):]) for x in ids if x.startswith(prefix.group(1)) and x[len(prefix.group(1)):].isdigit()]
    new_id = prefix.group(1) + str(max(numbers) + 1).zfill(len(prefix.group(2)))
    if new_id in ids:
        raise ValueError("Повторный ID решения")
    record = {**record, "ID": new_id}
    cell = lambda value: {"userEnteredValue": {"stringValue": value}}
    requests = [
        {"updateCells": {"start": {"sheetId": ws.id, "rowIndex": matches[0], "columnIndex": header.index("Статус записи")},
                         "rows": [{"values": [cell("Заменено")]}], "fields": "userEnteredValue"}},
        {"appendCells": {"sheetId": ws.id, "rows": [{"values": [cell(record.get(h, "")) for h in header]}],
                         "fields": "userEnteredValue"}},
    ]
    ws.spreadsheet.batch_update({"requests": requests})
    sheets._cache.clear()
    return [new_id]


def waiting_evidence(quote, source):
    if not _quote_matches(quote, source):
        return False
    sentences = re.split(r"(?<=[.!?])\s+|\n+", source.strip())
    q = quote.strip().rstrip(".!").casefold().replace("ё", "е")
    if not any(x.strip().rstrip(".!").casefold().replace("ё", "е") == q for x in sentences):
        return False
    if "?" in q or re.search(r"\b(?:не|возможно|вероятно|предположительно)\b", q):
        return False
    return bool(re.search(r"\b(?:ожидаем|ожидаю|ждем|жду|зависит от|зависят от|только после|после получения|после выбора|после согласования|находится в ожидании|находятся в ожидании|в статусе ожидания|перевести в ожидание)\b", q))


def prepare(proposal: Proposal, source_message: str = ""):
    """Keep independently safe edits; turn forbidden/conflicting edits into review items.

    Called when drafting, never writes to Google Sheets.
    """
    _check_proposal_target(proposal)
    snapshot = _snapshot(proposal.project)
    accepted = []
    rejected = []
    unchanged = []
    proposal.unchanged = []
    duplicate = set()
    completion_quotes = []
    for patch in proposal.patches:
        if patch.section == "задачи" and patch.column == "Статус" and patch.value == "Готово":
            exact = literal_completion_quote(patch.evidence, source_message)
            if exact:
                patch.evidence = exact
            if completion_evidence(patch.evidence, source_message):
                completion_quotes.append(patch.evidence)
    for patch in proposal.patches:
        key = (patch.section, patch.record_id, patch.column)
        if key in duplicate:
            rejected.append(f"{patch.section} #{patch.record_id}: повторная правка «{patch.column}» — проверить вручную")
            continue
        duplicate.add(key)
        if redundant_stage_note(patch, source_message, completion_quotes):
            continue
        if patch.section == "задачи" and patch.column == "Статус" and patch.value == "Готово":
            diagnostic = completion_diagnostic(patch.evidence, source_message)
            if diagnostic:
                rejected.append(f"Задача #{patch.record_id}: {diagnostic}. Цитата: «{patch.evidence[:100]}»")
                continue
        if patch.section == "задачи" and patch.column == "Зависит от / ожидаем":
            if not grounded_dependency(patch.value, patch.evidence, source_message):
                rejected.append(f"Задача #{patch.record_id}: новая зависимость не подтверждена текстом")
                continue
        if patch.section == "задачи" and patch.column == "Статус" and patch.value == "Ожидание" and not waiting_evidence(patch.evidence, source_message):
            rejected.append(f"Задача #{patch.record_id}: ожидание не подтверждено")
            continue
        if patch.section == "вопросы" and not question_evidence(patch, source_message):
            rejected.append(f"Вопрос #{patch.record_id}: нет явного основания для изменения статуса")
            continue
        if patch.column not in ALLOWED_FIELDS[patch.section]:
            rejected.append(
                f"{patch.section} #{patch.record_id}: изменение «{patch.column}» "
                f"с «{patch.expected}» на «{patch.value}» требует отдельного согласования; "
                "автоматическая запись запрещена"
            )
            continue
        try:
            # Read the actual cell even for no-ops; never trust expected alone.
            inspect_patch(proposal.project, patch, snapshot, allow_unchanged=True)
            if patch.value == patch.expected or redundant_advance_dependency(patch):
                unchanged.append(f"{patch.section} #{patch.record_id}: «{patch.column}» уже актуально")
                continue
            accepted.append(patch)
        except (ValueError, KeyError) as exc:
            rejected.append(
                f"{patch.section} #{patch.record_id}, «{patch.column}»: "
                f"не подготовлено к записи ({exc})"
            )
    proposal.patches = accepted
    unique_tasks = []
    existing = _existing_task_titles(proposal.project, snapshot)
    seen = set()
    for task in proposal.new_tasks:
        title = task.title.strip().casefold()
        if not title or title in existing or title in seen:
            rejected.append(f"Новая задача «{task.title}»: пустое имя или дублирование; запись пропущена")
            continue
        if task.dependency and not grounded_dependency(task.dependency, task.dependency_evidence, source_message):
            rejected.append(f"Новая задача «{task.title}»: зависимость требует уточнения; создание отложено")
            continue
        try:
            inspect_new_task(proposal.project, task, snapshot)
        except ValueError as exc:
            rejected.append(f"Новая задача «{task.title}»: {exc}")
            continue
        if task.status == "Ожидание" and (not task.dependency or not waiting_evidence(task.dependency_evidence, source_message)):
            rejected.append(f"Новая задача «{task.title}»: ожидание требует уточнения")
            continue
        seen.add(title)
        unique_tasks.append(task)
    proposal.new_tasks = unique_tasks
    records = sheets._rows_as_dicts(snapshot[2]["решения"])
    decisions = []
    for decision in proposal.new_decisions:
        try:
            prepare_decision_content(decision, source_message)
            inspect_new_decision(decision, source_message, records)
        except ValueError as exc:
            rejected.append(f"Решение «{decision.topic}»: {exc}")
            continue
        decisions.append(decision)
        records.append({"Тема": decision.topic, "Решение / изменение": decision.content})
    proposal.new_decisions = decisions
    if not proposal.waiting_actions:
        candidate = waiting_report.explicit_open_candidate(source_message)
        if candidate is not None:
            proposal.waiting_actions = [candidate]
        elif waiting_report.mentions_client_wait(source_message):
            rejected.append('Ожидание заказчика обнаружено, но событие не выделено однозначно. Уточни этап, материалы и дату передачи; срок автоматически не меняется.')
    if proposal.waiting_actions:
        # Waiting registration is opt-in and separate from ordinary patches.
        try:
            _waiting_build(proposal, source_message)
        except Exception as exc:
            rejected.append('Ожидания не подготовлены: ' + str(exc))
            proposal.waiting_actions = []
    proposal.unresolved.extend(rejected)
    proposal.unchanged = unchanged
    if not accepted and not unique_tasks and not decisions and not proposal.waiting_actions and not proposal.unresolved:
        proposal.summary = "Новых изменений не обнаружено. Актуальные сведения сохраняются."
    return proposal


def _waiting_build(proposal, source):
    today = datetime.datetime.now(ZoneInfo('Europe/Moscow')).date()
    ws = waiting_storage._target(proposal.project, proposal.project_id, proposal.pult_id)
    current = waiting_storage.read(ws, today)
    if len(proposal.waiting_actions) != 1:
        raise ValueError('Подтверждай по одному событию ожидания за отчёт')
    action = proposal.waiting_actions[0]
    report_date = datetime.date.fromisoformat(proposal.report_date) if proposal.report_date else None
    if report_date is not None and report_date > today:
        raise ValueError('Дата отчёта в будущем')
    version, event = waiting_report.build(action, source, current, today, proposal.project_id, report_date=report_date)
    return version, event, today


def validate(proposal: Proposal):
    _check_proposal_target(proposal)
    if not proposal.patches and not proposal.new_tasks and not proposal.new_decisions and not proposal.waiting_actions:
        raise ValueError("Нет конкретных изменений для записи")
    snapshot = _snapshot(proposal.project)
    completion_quotes = [patch.evidence for patch in proposal.patches
                         if patch.section == "задачи" and patch.column == "Статус" and patch.value == "Готово"]
    for patch in proposal.patches:
        if redundant_stage_note(patch, proposal.source_message, completion_quotes):
            raise ValueError("Повторное внесение выполненных задач в примечание этапа: подготовь новое предложение")
        if patch.section == "задачи" and patch.column == "Статус" and patch.value == "Готово" and not completion_evidence(patch.evidence, proposal.source_message):
            raise ValueError("Нет подтверждённого основания закрытия задачи")
        if patch.section == "задачи" and patch.column == "Зависит от / ожидаем" and not grounded_dependency(patch.value, patch.evidence, proposal.source_message):
            raise ValueError("Нет подтверждённого основания зависимости")
        if patch.section == "задачи" and patch.column == "Статус" and patch.value == "Ожидание" and not waiting_evidence(patch.evidence, proposal.source_message):
            raise ValueError("Нет подтверждения ожидания задачи")
        if patch.section == "вопросы" and not question_evidence(patch, proposal.source_message):
            raise ValueError("Нет подтверждённого основания изменения вопроса")
        inspect_patch(proposal.project, patch, snapshot)
        if redundant_advance_dependency(patch):
            raise ValueError("Условие аванса уже зафиксировано; переформулировка не требуется")
    for task in proposal.new_tasks:
        if task.dependency and not grounded_dependency(task.dependency, task.dependency_evidence, proposal.source_message):
            raise ValueError("Нет подтверждённого основания зависимости новой задачи")
        if task.status == "Ожидание" and (not task.dependency or not waiting_evidence(task.dependency_evidence, proposal.source_message)):
            raise ValueError("Нет подтверждения ожидания новой задачи")
        inspect_new_task(proposal.project, task, snapshot)
    records = sheets._rows_as_dicts(snapshot[2]["решения"])
    for decision in proposal.new_decisions:
        inspect_new_decision(decision, proposal.source_message, records)
        records.append({"Тема": decision.topic, "Решение / изменение": decision.content})
    if proposal.waiting_actions:
        _waiting_build(proposal, proposal.source_message)
    return True


def apply(proposal: Proposal):
    contour, spreadsheet_id = _check_proposal_target(proposal)
    # validate() already takes a fresh snapshot; do not read the entire project twice.
    # No blind bulk replacement. Stop on conflict and report what was already written.
    validate(proposal)
    changed = []
    log_items = []
    for patch in proposal.patches:
        try:
            _check_proposal_target(proposal)
            ws, row, col = inspect_patch(proposal.project, patch)
            ws.update_cell(row, col, patch.value)
            observed = ws.cell(row, col).value or ""
            if observed != patch.value:
                raise RuntimeError("Google Sheets не подтвердил запись")
            changed.append(f"{patch.section} {patch.record_id}: {patch.column}")
            log_items.append(f"{patch.section} #{patch.record_id}, {patch.column}: «{patch.expected}» → «{patch.value}»" + (f"; основание: {patch.evidence}" if patch.section == "вопросы" else ""))
            sheets._cache.clear()
        except Exception as exc:
            raise RuntimeError(
                "Частичное обновление: " + (", ".join(changed) or "ничего") +
                ". Ошибка: " + str(exc) + ". Не повторяй автоматически."
            ) from exc
    for task in proposal.new_tasks:
        try:
            _check_proposal_target(proposal)
            inspect_new_task(proposal.project, task)
            record = {
                "Этап": task.stage, "Задача": task.title, "Ответственный": task.responsible,
                "Приоритет": task.priority, "Статус": task.status,
                "Зависит от / ожидаем": task.dependency,
                "Следующий шаг": task.next_step,
                "Ссылка / примечание": "Источник: сообщение дизайнера; " + task.reason
            }
            ids = sheets.append_records(proposal.project, "задачи", [record], id_letter="T")
            if len(ids) != 1:
                raise RuntimeError("Не получен ID новой задачи")
            observed = sheets._rows_as_dicts(_snapshot(proposal.project)[2]["задачи"])
            matches = [r for r in observed if r.get("ID") == ids[0]]
            if len(matches) != 1 or any(matches[0].get(k, "") != v for k, v in record.items()):
                raise RuntimeError("Запись новой задачи требует сверки")
            label = ids[0]
            changed.append(f"Новая задача {label}")
            log_items.append(f"Добавлена задача {label}: {task.title}")
        except Exception as exc:
            raise RuntimeError(
                "Частичное обновление: " + (", ".join(changed) or "ничего") +
                ". Ошибка новой задачи: " + str(exc) + ". Не повторяй автоматически."
            ) from exc
    for decision in proposal.new_decisions:
        try:
            _check_proposal_target(proposal)
            snapshot = _snapshot(proposal.project)
            records = sheets._rows_as_dicts(snapshot[2]["решения"])
            inspect_new_decision(decision, proposal.source_message, records)
            record = {
                "Дата": datetime.datetime.now(ZoneInfo("Europe/Moscow")).strftime("%d.%m.%Y"),
                "Этап": decision.stage, "Тип записи": "Решение",
                "Тема": decision.topic, "Решение / изменение": decision.content,
                "Статус записи": "Актуально",
                "Источник / ссылка": "Подтверждённый отчёт: " + decision.evidence,
            }
            if decision.previous_id:
                record["Тип записи"] = "Изменение"
                record["Предыдущее решение ID"] = decision.previous_id
                ids = replace_decision_atomic(snapshot[1]["решения"], snapshot[2]["решения"], decision, record)
            else:
                ids = sheets.append_records(proposal.project, "решения", [record], id_letter="R")
            if len(ids) != 1:
                raise RuntimeError("Не получен ID решения")
            observed = sheets._rows_as_dicts(_snapshot(proposal.project)[2]["решения"])
            matches = [r for r in observed if r.get("ID") == ids[0]]
            if len(matches) != 1 or any(matches[0].get(k) != v for k, v in record.items()):
                raise RuntimeError("Запись решения не подтверждена")
            if decision.previous_id:
                prior = [r for r in observed if r.get("ID") == decision.previous_id]
                if len(prior) != 1 or prior[0].get("Статус записи") != "Заменено" or prior[0].get("Решение / изменение") != decision.previous_content:
                    raise RuntimeError("Замена исходного решения не подтверждена")
                log_items.append(f"Решение {decision.previous_id} заменено на {ids[0]}")
            changed.append(f"Новое решение {ids[0]}")
            log_items.append(f"Добавлено решение {ids[0]}: {decision.content}")
        except Exception as exc:
            raise RuntimeError("Запись решения требует сверки. Не повторяй автоматически. "
                               + str(exc) + "; предыдущие изменения: " + ", ".join(changed)) from exc
    if proposal.waiting_actions:
        try:
            version, event, today = _waiting_build(proposal, proposal.source_message)
            waiting_storage.apply_confirmed(proposal.project, proposal.project_id, proposal.pult_id, event, version, proposal.waiting_actions[0].evidence, today)
            changed.append('Ожидание ' + event.event_id)
        except Exception as exc:
            raise RuntimeError('Ожидание требует сверки; не повторять автоматически. Предыдущие изменения: ' + ', '.join(changed)) from exc
    if log_items:
        try:
            _check_proposal_target(proposal)
            sheets.append_records(proposal.project, "журнал", [{
                "Дата": datetime.datetime.now(ZoneInfo("Europe/Moscow")).strftime("%d.%m.%Y"),
                "Тип": "Изменение", "Содержание": "; ".join(log_items)[:3500],
                "Ответственный / участник": "Я / GPT-ассистент",
                "Источник": ("Подтверждённое сообщение в миграционном Telegram" if contour.name == "migration"
                             else "Подтверждённое сообщение в рабочем Telegram" if contour.name == "work"
                              else "Подтверждённое сообщение в тестовом Telegram"),
                "Комментарий": ("Исходное сообщение: " + proposal.source_message)[:2000],
            }])
        except Exception as exc:
            raise RuntimeError(
                "Изменения сохранены (" + ", ".join(changed) +
                "), НО запись в журнал не удалась: " + str(exc) +
                ". Не повторяй сохранение автоматически."
            ) from exc
    return changed
