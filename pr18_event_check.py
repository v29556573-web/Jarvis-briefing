"""
PR-18 — ежедневная сверка журнала событий «скью, сторона коллов»
===================================================================
Mark50-Judge, 07.12.2026 [решение Viktor 07.12.2026: сверка журнала PR-18
каждый день вместе с утренним Оком — мера против JE-103: событие 26.11
не было внесено в журнал, нашлось только сверкой 07.12].

Правила — предрегистрация PR-18 (ЗАМОРОЖЕНА 06.11.2026), §1:
  - источник — skew_verdict_history.json, ПЕРВЫЙ снимок суток;
  - событие: z_detrended ≤ −1.608964 (независимо от классической ноги);
  - непересечение: D ≥ D_пред + 2;
  - в счёт — только D ≥ 2026-11-07.
Файл ТОЛЬКО фиксирует события. Пороги исхода (C[D−1] ± ATR(D−1) по канону
BYBIT:BTCUSDT.P) и сами исходы ведёт Judge в журнале §5 — здесь цен нет.

Выход: pr18_journal_output.json. HARD RULE: нет истории → "ДАННЫЕ НЕ ПОЛУЧЕНЫ".
"""
import hashlib
import json
import os
from datetime import date, datetime, timezone

HISTORY_PATH = "skew_verdict_history.json"
OUTPUT_PATH = "pr18_journal_output.json"
Z_EVENT = -1.608964
FREEZE_FROM = "2026-11-07"
NO_DATA = "ДАННЫЕ НЕ ПОЛУЧЕНЫ"


def first_snapshots(history):
    first = {}
    for e in history:
        d = e.get("date")
        if d is None:
            continue
        if d not in first or str(e.get("snapshot_utc", "")) < str(first[d].get("snapshot_utc", "")):
            first[d] = e
    return first


def find_events(first, freeze_from=FREEZE_FROM):
    days = sorted(d for d in first if d >= freeze_from)
    events, last = [], None
    for d in days:
        z = first[d].get("z_detrended")
        if z is None or z > Z_EVENT:
            continue
        if last is not None and (date.fromisoformat(d) - date.fromisoformat(last)).days < 2:
            continue
        events.append(d)
        last = d
    return days, events


def missing_days(days):
    if not days:
        return []
    d0, d1 = date.fromisoformat(days[0]), date.fromisoformat(days[-1])
    have = set(days)
    return [date.fromordinal(o).isoformat() for o in range(d0.toordinal(), d1.toordinal() + 1)
            if date.fromordinal(o).isoformat() not in have]


def build(history, raw_sha, today):
    first = first_snapshots(history)
    days, events = find_events(first)
    ev = [{
        "n": i + 1,
        "date": d,
        "snapshot_utc": first[d].get("snapshot_utc"),
        "z_detrended": round(first[d]["z_detrended"], 4),
        "z_classical": round(first[d]["z_classical"], 4) if first[d].get("z_classical") is not None else None,
        "verdict": first[d].get("verdict"),
    } for i, d in enumerate(events)]
    today_rec = first.get(today)
    if today_rec is None:
        today_block = {"date": today, "status": "НЕТ СНИМКА ЗА СЕГОДНЯ", "is_event": None}
    else:
        z = today_rec.get("z_detrended")
        is_ev = today in events
        if is_ev:
            reason = f"z_detr {z:.4f} ≤ {Z_EVENT} — СОБЫТИЕ PR-18 №{events.index(today) + 1}: Judge вносит в журнал §5 пороги по C[D−1] ± ATR(D−1), исход — по C[D+1]"
        elif z is not None and z <= Z_EVENT:
            reason = f"z_detr {z:.4f} ≤ {Z_EVENT}, но пересечение окна с предыдущим событием (D < D_пред + 2) — не засчитывается"
        else:
            reason = f"z_detr {z:.4f} > {Z_EVENT} — события нет"
        today_block = {"date": today, "snapshot_utc": today_rec.get("snapshot_utc"),
                       "z_detrended": round(z, 4) if z is not None else NO_DATA,
                       "is_event": is_ev, "event_n": (events.index(today) + 1) if is_ev else None,
                       "reason": reason}
    return {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rule": "PR-18 ред. 1 (заморожена 06.11.2026), §1: первый снимок суток, z_detrended ≤ −1.608964, D ≥ D_пред + 2, D ≥ 2026-11-07",
        "source": HISTORY_PATH,
        "source_sha256_16": raw_sha,
        "days_checked": len(days),
        "range": [days[0], days[-1]] if days else NO_DATA,
        "missing_days": missing_days(days),
        "events_count": len(ev),
        "events": ev,
        "today": today_block,
        "note": "Только фиксация событий. Пороги исхода и исходы — журнал §5 предрегистрации (Judge). Пропуск суток в истории — сообщить Viktor.",
    }


def run():
    today = datetime.now(timezone.utc).date().isoformat()
    if not os.path.exists(HISTORY_PATH):
        out = {"generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               "status": NO_DATA, "reason": f"{HISTORY_PATH} не найден"}
    else:
        raw = open(HISTORY_PATH, "rb").read()
        out = build(json.loads(raw), hashlib.sha256(raw).hexdigest()[:16], today)
    with open(OUTPUT_PATH, "w") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    run()
