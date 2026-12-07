"""Read-only, phone-friendly Gantt. Dates come from project stage records."""
import datetime as dt
import io
import math

def date(value):
    if not value:
        return None
    try:
        return dt.datetime.strptime(str(value).strip(), "%d.%m.%Y").date()
    except ValueError:
        return None

def collect(records, today, pauses=None, waiting=None, incomplete=False):
    pauses = pauses or []
    rows = []
    for record in records:
        name = str(record.get("Этап", "")).strip()
        if not name:
            continue
        label = str(record.get("№", "")).strip() + ". " + name
        status = record.get("Статус этапа", "")
        for kind, a, b in (
            ("План", "План: старт", "План: завершение"),
            ("Прогноз", "Прогноз: старт", "Прогноз: конец"),
            ("Факт", "Факт: старт", "Факт: завершение"),
        ):
            start, end = date(record.get(a)), date(record.get(b))
            note = ""
            if kind == "План" and "условн" in str(record.get("Статус прогноза", "")).lower():
                note = "предварительно"
            if kind == "Факт" and start and not end and status == "В работе":
                end = max(start, today)
                note = "по сегодня; не завершено"
            if start and end and end < start:
                start = end = None
                note = "некорректный период"
            rows.append((label, kind, start, end, note))
        projection = record.get("_contractual_projection")
        if projection is not None:
            rows.append((label, "Расчёт", projection.get("start"), projection.get("finish"), projection["note"]))
        intervals = []
        for pause in pauses:
            if str(pause.get("Этап №", "")) != str(record.get("№", "")):
                continue
            state = pause.get("Статус")
            if state not in ("Активна", "Завершена"):
                continue
            start = date(pause.get("Начало паузы"))
            resume = date(pause.get("Дата возобновления"))
            end = today if state == "Активна" else (resume - dt.timedelta(days=1) if resume else None)
            if start and end and start <= end:
                intervals.append((label, "Ожидание", start, end,
                    "открыто" if state == "Активна" else "зафиксировано"))
        for event in waiting or ():
            if str(event.stage) != str(record.get("№", "")):
                continue
            end = event.resumed or today
            note = {"waiting":"ждём ответ", "response_received":"ответ получен", "resumed":"работа возобновлена"}[event.status]
            impact = ("блокировка подтверждена" if event.blocks_stage is True and event.contract_excludes is True
                      else "без автоматического сдвига")
            intervals.append((label, "Ожидание", event.sent, end,
                              event.material + " · " + note + " · " + impact))
        rows.extend(intervals or [(label, "Ожидание", None, None,
                                   "данные неполны" if incomplete else "нет записей")])
        if record.get("Акт") == "Подписан" and date(record.get("Факт подтверждения")):
            stamp = date(record.get("Факт подтверждения"))
            rows.append((label, "Акт", stamp, stamp, "этап подтверждён"))
    return rows

def bounds(rows, today):
    dates = [today] + [v for row in rows for v in row[2:4] if v]
    first = min(dates).replace(day=1)
    last = max(dates)
    last = (last.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    return first, last

def render(projects, today):
    """projects: list of (name, stage records). No I/O except in-memory PNG."""
    from PIL import Image, ImageDraw, ImageFont
    colors = {"План": "#477DB3", "Прогноз": "#8771B3", "Факт": "#36875C", "Ожидание": "#D2A13B", "Акт": "#9275BD", "Расчёт": "#258A9C"}
    fonts = "/usr/share/fonts/truetype/dejavu/DejaVuSans"
    def font(n, bold=False):
        for path in (fonts + ("-Bold.ttf" if bold else ".ttf"), "DejaVuSans.ttf"):
            try:
                return ImageFont.truetype(path, n)
            except OSError:
                pass
        raise RuntimeError("Нет шрифта с поддержкой кириллицы")
    body, small, heading = font(27), font(23), font(32, True)
    sets = [(p[0], collect(p[1], today, p[2] if len(p)>2 else None, p[3] if len(p)>3 else None, p[4] if len(p)>4 else False)) for p in projects]
    all_rows = [r for _, rows in sets for r in rows]
    first, last = bounds(all_rows, today)
    span = (last-first).days
    width, left, right = 1200, 245, 1140
    height = 180 + sum(85 + max(1,len(rows))*100 + sum(1 for r in rows if r[1]=="План")*50 for _,rows in sets)
    if height > 9000:
        raise ValueError("Слишком много этапов; выбери отдельный проект")
    im = Image.new("RGB",(width,height),"#FFFFFF")
    draw=ImageDraw.Draw(im)
    def x(d):
        return left+(d-first).days/span*(right-left)
    def fit(text, maxw, f):
        text = str(text)
        while text and draw.textlength(text, font=f)>maxw:
            text=text[:-1]
        return text
    draw.text((40,24),"ГРАФИК ПРОЕКТОВ",font=heading,fill="#183044")
    draw.text((40,73),"На "+today.strftime("%d.%m.%Y")+" · только чтение",font=small,fill="#53616C")
    step = max(1,math.ceil(span/31/7))
    m=first
    i=0
    while m<last:
        if i%step==0:
            xx=x(m)
            draw.text((xx,120),m.strftime("%m.%y"),font=small,fill="#53616C")
            
        m=(m.replace(day=28)+dt.timedelta(days=4)).replace(day=1)
        i+=1
    y=170
    for name, rows in sets:
        draw.text((40,y),fit(name,1120,heading),font=heading,fill="#183044")
        y+=65
        if not rows:
            draw.text((40,y),"Нет данных по этапам",font=body,fill="#53616C")
            y+=70
        for index,(label,kind,start,end,note) in enumerate(rows):
            if kind=="План":
                draw.text((40,y),fit(label,1120,body),font=body,fill="#183044")
                y+=50
            draw.text((40,y+6),kind,font=body,fill="#53616C")
            draw.line((x(today),y+3,x(today),y+31),fill="#B54747",width=2)
            if start and end:
                draw.rounded_rectangle((x(start),y+5,max(x(start)+4,x(end+dt.timedelta(days=1))),y+30),radius=6,fill=colors[kind])
                dates=start.strftime("%d.%m.%y")+" – "+end.strftime("%d.%m.%y")
            elif start or end:
                d=start or end
                draw.ellipse((x(d)-5,y+10,x(d)+5,y+20),fill=colors[kind])
                dates=("Старт " if start else "Финиш ")+d.strftime("%d.%m.%y")+"; период не задан"
            else:
                dates=("Данные неполны" if note=="данные неполны" else "Нет записей") if kind=="Ожидание" else "Нет дат"
            draw.text((left,y+34),fit(dates,right-left,small),font=small,fill="#53616C")
            if note and not (kind=="Ожидание" and not start):
                # Preserve status before material; long material titles may be shortened.
                parts = note.split(" · ")
                if kind=="Ожидание" and len(parts)==3:
                    note = " · ".join(parts[1:]+parts[:1])
                text = fit(note,right-left-24,small)
                if text != note:
                    text += "…"
                draw.text((left,y+63),text,font=small,fill="#53616C")
            y+=100
        y+=20
    
    draw.text((40,height-34),"Факт — календарный интервал, не учёт отработанных дней.",font=small,fill="#53616C")
    out=io.BytesIO()
    im.save(out,format="PNG")
    out.seek(0)
    out.name="gantt.png"
    return out
