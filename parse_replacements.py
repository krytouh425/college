#!/usr/bin/env python3
"""Скачивает PDF с заменами на завтра, достаёт строки группы и обновляет replacements.json.
Использование:
  python parse_replacements.py                # скачать замены на завтра (по Москве)
  python parse_replacements.py файл.pdf       # разобрать готовый PDF
  python parse_replacements.py файл.pdf --group "ПО-42к"   # проверка на другой группе"""
import json, os, re, sys, datetime
from urllib.parse import urljoin
import pdfplumber
from parse_schedule import make_session, get_retry, GROUP, PAGE

OUT = "replacements.json"
KEEP_DAYS = 10


def msk_today():
    try:
        from zoneinfo import ZoneInfo
        return datetime.datetime.now(ZoneInfo("Europe/Moscow")).date()
    except Exception:
        return (datetime.datetime.utcnow() + datetime.timedelta(hours=3)).date()


def candidate_urls(html, target):
    """Адреса PDF: сначала ссылки со страницы, потом угаданные по дате."""
    ds = target.strftime("%d.%m.%y")
    found = re.findall(r'href=["\']([^"\']*zameny[^"\']*\.pdf)["\']', html, re.I)
    urls = [urljoin(PAGE, u) for u in found if ds in u]
    today = msk_today()
    months = {(target.year, target.month), (today.year, today.month)}
    for y, m in sorted(months, reverse=True):
        urls.append(f"https://rgkript.ru/wp-content/uploads//{y}/{m:02d}/ZAMENY-{ds}-g.pdf")
    return list(dict.fromkeys(urls))


def download(target):
    """Возвращает путь к PDF или None, если файла на эту дату ещё нет."""
    s, html = make_session()
    for url in candidate_urls(html, target):
        r = get_retry(s, url)
        if r.status_code == 200 and r.content[:4] == b"%PDF":
            open("zameny.pdf", "wb").write(r.content)
            return "zameny.pdf", url
    return None, None


def parse_pairs(text):
    """'1п-2п' -> [1, 2];  '3п' -> [3]"""
    nums = [int(n) for n in re.findall(r"\d+", text)]
    if len(nums) >= 2 and "-" in text:
        return list(range(nums[0], nums[-1] + 1))
    return nums


def classify(orig, repl):
    """Возвращает (kind, teacher, subject)."""
    r = repl.strip()
    if re.fullmatch(r"б\s*/\s*з\.?", r, re.I):
        return "cancel", "", ""
    subj = ""
    m = re.search(r"\(([^)]*)\)", r)
    if m:
        subj = m.group(1).strip()
        r = (r[:m.start()] + r[m.end():]).strip()
    if "сам" in subj.lower() and "раб" in subj.lower():
        return "selfstudy", r, ""
    if orig.strip().lower().startswith("дополнительно"):
        return "extra", r, subj
    return "replace", r, subj


def norm_group(x):
    """'ПО-33к', 'ПО-33', 'ПО 33 К' -> 'по-33' (в заменах букву «к» часто не пишут)."""
    x = re.sub(r"[\s\u00a0]+", "", x.casefold())
    x = re.sub(r"[\u2010-\u2015\u2212]", "-", x).replace(" ", "")
    return re.sub(r"[кk]$", "", x)


def parse_pdf(path, group):
    items, date = [], None
    g = norm_group(group)
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            if date is None:
                m = re.search(r"(\d\d)\.(\d\d)\.(\d{4})", page.extract_text() or "")
                if m:
                    date = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
            # ищем группу во ВСЕХ таблицах всех страниц, курс не важен
            for table in page.extract_tables():
                for row in table:
                    cells = [(c or "").replace("\n", " ").strip() for c in row]
                    if len(cells) < 4 or norm_group(cells[0]) != g:
                        continue
                    room = cells[4] if len(cells) > 4 else ""
                    kind, teacher, subj = classify(cells[2], cells[3])
                    items.append({"pairs": parse_pairs(cells[1]), "kind": kind,
                                  "teacher": teacher, "subject": subj, "room": room,
                                  "orig_teacher": cells[2]})
    # убираем дубли (если группу по ошибке вписали в два курса)
    uniq, seen = [], set()
    for it in items:
        key = json.dumps(it, sort_keys=True, ensure_ascii=False)
        if key not in seen:
            seen.add(key)
            uniq.append(it)
    return date, uniq


def load():
    if os.path.exists(OUT):
        return json.load(open(OUT, encoding="utf-8"))
    return {"group": GROUP, "days": {}}


if __name__ == "__main__":
    args = sys.argv[1:]
    group = GROUP
    if "--group" in args:
        i = args.index("--group");
        group = args[i + 1];
        del args[i:i + 2]
    pdf_path = args[0] if args else None

    data = load()
    data["group"] = group
    today = msk_today()
    if pdf_path:
        date, items = parse_pdf(pdf_path, group)
        key = date or (today + datetime.timedelta(days=1)).isoformat()
        data["days"][key] = {"status": "ok", "items": items, "source": None}
        print(f"OK {key}: найдено строк для {group}: {len(items)}")
    else:
        # завтра — как раньше; сегодня — только если там всё ещё нет «ok» (после сбоя вчера)
        targets = [today + datetime.timedelta(days=1)]
        if data["days"].get(today.isoformat(), {}).get("status") != "ok":
            targets.insert(0, today)
        for target in targets:
            key = target.isoformat()
            try:
                p, url = download(target)
            except Exception as e:  # сайт не отвечает — дальше не пробуем, чтобы не ждать вдвое дольше
                print("сайт недоступен:", type(e).__name__)
                for t in targets[targets.index(target):]:
                    if data["days"].get(t.isoformat(), {}).get("status") != "ok":
                        data["days"][t.isoformat()] = {"status": "not_published", "items": []}
                break
            if not p:
                if data["days"].get(key, {}).get("status") != "ok":
                    data["days"][key] = {"status": "not_published", "items": []}
                print("PDF на", key, "ещё не опубликован")
            else:
                date, items = parse_pdf(p, group)
                data["days"][date or key] = {"status": "ok", "items": items, "source": url}
                print(f"OK {date or key}: найдено строк для {group}: {len(items)}")

    limit = (msk_today() - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    data["days"] = {k: v for k, v in sorted(data["days"].items()) if k >= limit}
    json.dump(data, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)