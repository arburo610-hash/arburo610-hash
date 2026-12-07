"""Read-only comparison of stage baseline, contractual quota and actual state."""
from datetime import timedelta
from project_calendar import parse_date
from waiting_forecast import project_forecast, working_dates

def preview_stage(row, calendar, events, pauses, today):
    stage = int(row["№"])
    result = {"stage":stage,"plan_start":row.get("План: старт",""),
              "plan_finish":row.get("План: завершение",""),
              "stored_forecast":row.get("Прогноз: конец",""),
              "calculated_finish":None}
    actual = row.get("Факт: завершение")
    if actual:
        result.update(status="completed",actual_finish=parse_date(actual))
        return result
    if row.get("Статус выполнения работ")=="Работы выполнены" or row.get("Статус этапа") in ("Завершён","Завершен","Закрыт"):
        result["status"]="completed_without_date"
        return result
    if row.get("Аванс")!="Получен" or not row.get("Дата выполнения условий начала"):
        result["status"]="conditions_pending"
        return result
    if "следующий рабочий день" not in str(row.get("Основание начала отсчёта","")).casefold():
        result["status"]="start_rule_unverified"
        return result
    if events is None or pauses is None or calendar is None:
        result["status"]="sources_incomplete"
        return result
    try:
        start = parse_date(row["Дата выполнения условий начала"]) + timedelta(days=1)
        while not working_dates(calendar,start,start):
            start += timedelta(days=1)
        duration = int(row["Срок по соглашению, раб. дней"])
        calculation = project_forecast(start,duration,calendar,events,stage,today,formal_pauses=pauses)
        result["calculated_finish"]=calculation["finish"]
        result["calculated_start"]=start
        result["excluded_workdays"]=len(calculation["excluded_days"])
        result["status"]="review_required" if calculation["unresolved"] else "provisional" if calculation["provisional"] else "calculated_quota"
        if calculation["finish"] < today and not actual:
            result["status"]="remaining_work_required"
        result["operational_forecast"]=None
        # A contractual date is a separate, derived estimate, not an actual
        # completion commitment. Publish only when the sources are sufficient.
        result["contractual_projection"] = (
            calculation["finish"] if result["status"] in ("calculated_quota","provisional") else None
        )
        result["projection_provisional"] = calculation["provisional"]
        result["impact_unresolved"] = calculation["unresolved"]
    except (ValueError, KeyError, TypeError) as exc:
        result.update(status="calculation_unavailable",reason=str(exc))
    return result


def annotate_records(records, calendar, events, pause_grid, today):
    """Return display copies only; never replace plan, fact or stored forecast."""
    from project_calendar import formal_pauses
    notes = {
        "conditions_pending":"условия начала не подтверждены",
        "start_rule_unverified":"правило отсчёта не проверено",
        "sources_incomplete":"источники неполны",
        "review_required":"влияние ожидания требует проверки",
        "remaining_work_required":"нужна оценка остатка работ",
        "calculation_unavailable":"расчёт недоступен",
        "completed_without_date":"факт требует проверки",
    }
    output = []
    for row in records:
        copy = dict(row)
        try:
            pauses = formal_pauses(pause_grid,int(row["№"]),today) if pause_grid is not None else None
            result = preview_stage(row,calendar,events,pauses,today)
            status = result["status"]
            finish = result.get("contractual_projection")
            if status != "completed":
                copy["_contractual_projection"] = {
                    "start":result.get("calculated_start") if finish else None,
                    "finish":finish,
                    "note":("предварительно; открытая пауза" if status=="provisional" else
                            "договорный расчёт; исключено раб. дней: "+str(result["excluded_workdays"]) if finish else
                            notes.get(status,"требуется проверка"))
                }
        except (ValueError, KeyError, TypeError):
            copy["_contractual_projection"] = {"start":None,"finish":None,"note":"данные требуют проверки"}
        output.append(copy)
    return output
