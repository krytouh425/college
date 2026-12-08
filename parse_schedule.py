#!/usr/bin/env python3
"""Скачивает расписание РГКРИПТ, достаёт одну группу и сохраняет schedule.json.
Использование: python parse_schedule.py [путь_к_xls]  (без аргумента — скачивает с сайта)"""
import json, re, sys
import xlrd

PAGE_DATE = None
GROUP = "ПО-33к"
PAGE = "https://rgkript.ru/raspisanie-zanyatiy"
DAYS = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота"]
TIME = re.compile(r"^\d\d\.\d\d-\d\d\.\d\d$")


def get_retry(session, url, tries=8):
    """GET с повторами: сайт иногда не пускает серверы GitHub с первого раза."""
    import time, requests
    for i in range(tries):
        try:
            return session.get(url, timeout=(10, 40)).text if url == PAGE else session.get(url, timeout=(10, 60))
        except requests.RequestException as e:
            print(f"попытка {i + 1}/{tries} не удалась: {type(e).__name__}")
            if i == tries - 1:
                raise
            time.sleep(30 * (i + 1))


def make_session():
    """Сессия с пройденной cookie-проверкой сайта. Возвращает (session, html страницы)."""
    import requests
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0"
    html = get_retry(s, PAGE)
    # сайт защищён cookie-редиректом: ставим cookie и повторяем запрос
    m = re.search(r"document\.cookie\s*=\s*[\"']([^=\"']+)=([^;\"']+)", html)
    if m and ".xls" not in html:
        s.cookies.set(m.group(1), m.group(2), domain="rgkript.ru")
        html = get_retry(s, PAGE)
    return s, html


def download():
    """Открывает страницу, находит ссылку на .xls/.xlsx, скачивает файл."""
    from urllib.parse import urljoin
    s, html = make_session()
    global PAGE_DATE
    m = re.search(r"занятий\s+с\s+(\d\d)\.(\d\d)\.(\d{4})", html.replace("&nbsp;", " ").replace("\xa0", " "))
    PAGE_DATE = f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else None
    links = re.findall(r'href=["\']([^"\']+\.xlsx?)["\']', html, re.I)
    if not links:
        raise SystemExit("Не нашёл ссылку на .xls на странице")
    url = urljoin(PAGE, links[0])
    path = "schedule.xls"
    open(path, "wb").write(s.get(url, timeout=60).content)
    return path


def parse(path):
    wb = xlrd.open_workbook(path)
    sh = wb.sheet_by_name("Учебные группы")
    cell = lambda r, c: str(sh.cell_value(r, c)).strip()

    start = next((r for r in range(sh.nrows) if cell(r, 1) == GROUP), None)
    if start is None:
        raise SystemExit(f"Группа {GROUP} не найдена")

    # заголовок блока: «с 01.12.26 г. (нижняя неделя)»
    head = " ".join(cell(r, c) for r in range(max(0, start - 6), start) for c in range(0, 4))
    d = re.search(r"с\s+(\d{1,2})\.(\d{2})\.(\d{2,4})", head)
    if d:
        y = d.group(3)
        y = y if len(y) == 4 else "20" + y
        week_start = f"{y}-{d.group(2)}-{int(d.group(1)):02d}"
    else:
        week_start = None
    if not week_start:
        week_start = PAGE_DATE
    week_type = re.search(r"\((\w+ неделя)\)", head)

    days = {n: [] for n in DAYS}
    r = start + 2                      # пропускаем строку с названиями дней
    slot = None
    slots = []
    while r < sh.nrows and not cell(r, 0).startswith("Дата вручения"):
        t = cell(r, 0)
        if TIME.match(t):
            slot = {"time": t, "cells": {c: [] for c in range(1, 7)}}
            slots.append(slot)
        if slot:
            for c in range(1, 7):
                v = " ".join(cell(r, c).split())
                if v:
                    slot["cells"][c].append(v)
        r += 1

    for i, slot in enumerate(slots, 1):
        for c in range(1, 7):
            parts = slot["cells"][c]
            rooms = [p for p in parts if p.startswith("а.")]
            subj = [p for p in parts if not p.startswith("а.")]
            if subj:
                days[DAYS[c - 1]].append({
                    "num": i, "time": slot["time"],
                    "subject": " / ".join(subj),
                    "room": ", ".join(re.findall(r"а\.\s*(\S+)", " ".join(rooms))),
                })
    # номер пары = порядковый номер временного слота (1 = 08.00, 2 = 09.40 ...)
    return {"group": GROUP, "week_start": week_start,
            "week_type": week_type.group(1) if week_type else None,
            "days": days}


if __name__ == "__main__":
    data = parse(sys.argv[1] if len(sys.argv) > 1 else download())
    json.dump(data, open("schedule.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("OK:", {k: len(v) for k, v in data["days"].items()}, data["week_start"])