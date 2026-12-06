"""
Самопроверка Буя №1 ред. 3 (правило (г) + НЕ ОПРЕДЕЛЕНО). Сеть не нужна.
Mark50-Judge, 06.12.2026.

  python3 buoy_1_selftest.py [путь к buoy_1_history.json]

Части:
  1. Правило (г) на известных и синтетических случаях.
  2. НЕ ОПРЕДЕЛЕНО при любом пропуске данных.
  3. Гистерезис: перенос подтверждённого, сброс серии, счётчик.
  4. Проигрывание всей истории по ред. 3 (записи до 06.12.2026 включительно —
     с ними сверены ожидания из черновика ред. 3; более поздние записи
     только печатаются).
  5. Сквозной прогон run() с подменой сетевых функций на копии истории:
     миграция, перенос при пропуске цены, B → НЕ ОПРЕДЕЛЕНО → B.
Боевые файлы не изменяются (работа во временной папке).
"""

import copy
import json
import os
import shutil
import sys
import tempfile

import buoy_1_stablecoin_radar as b

FAILS = []


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def code(label):
    return b.scenario_code(label)


# ---------------------------------------------------------------- 1. правило (г)
print("== 1. Правило (г)")
cand, raw, adj, tadj = b.rule_g_candidate(-6.76, -11.43, -19.71)   # Solana 06.12
check(tadj == 10.31, f"Solana 06.12: TVL с поправкой {tadj} = 10.31")
check(code(raw) == "NEUTRAL" and code(adj) == "B", f"Solana 06.12: сырой {code(raw)}, с поправкой {code(adj)}")
check(code(cand) == "NEUTRAL" and "зависит от доли токена" in cand, f"Solana 06.12: кандидат «{cand}»")

cand, raw, adj, tadj = b.rule_g_candidate(-6.0, 3.0, -20.0)        # пример черновика
check(tadj == 28.75 and code(cand) == "NEUTRAL", f"s −6, TVL +3, цена −20: поправка {tadj}, кандидат {code(cand)}")

cand, *_ = b.rule_g_candidate(6.0, 1.0, 0.5)                        # оба конца A
check(code(cand) == "A", f"s +6, TVL +1, цена +0.5: оба конца A → {code(cand)}")

cand, *_ = b.rule_g_candidate(7.0, 12.0, 4.0)                       # оба конца C
check(code(cand) == "C", f"s +7, TVL +12, цена +4: оба конца C → {code(cand)}")

cand, *_ = b.rule_g_candidate(7.0, 12.0, 9.0)                       # сырой C, с поправкой A
check(code(cand) == "NEUTRAL", f"s +7, TVL +12, цена +9: сырой C / поправка A → {code(cand)}")

# ---------------------------------------------------------------- 2. НЕ ОПРЕДЕЛЕНО
print("== 2. НЕ ОПРЕДЕЛЕНО")
for args, what in (((None, 1.0, 1.0), "стейблкоины"), ((1.0, None, 1.0), "TVL"),
                   ((1.0, 1.0, None), "цена"), ((None, None, None), "всё")):
    cand, *_ = b.rule_g_candidate(*args)
    check(code(cand) == b.UNDET and "НЕ ОПРЕДЕЛЕНО" in cand, f"пропуск: {what} → {code(cand)}")

# ---------------------------------------------------------------- 3. гистерезис
print("== 3. Гистерезис")


def seq(start, cands):
    conf, prev, out = start, None, []
    for c in cands:
        conf = b.apply_hysteresis(conf, prev, c)
        prev = c
        out.append(code(conf) if conf is not None else None)
    return out


check(seq("NEUTRAL", ["B", "B"]) == ["NEUTRAL", "B"], "B, B → подтверждено со 2-го")
check(seq("NEUTRAL", ["B", b.UNDET, "B"]) == ["NEUTRAL"] * 3, "B, НЕ ОПРЕДЕЛЕНО, B → не подтверждено (серия сброшена)")
check(seq("B", [b.UNDET, b.UNDET]) == ["B", "B"], "НЕ ОПРЕДЕЛЕНО переносит подтверждённый без изменений")
check(seq(None, [b.UNDET, b.UNDET]) == [None, None], "нет подтверждённого + НЕ ОПРЕДЕЛЕНО → по-прежнему нет")
check(seq("NEUTRAL", ["A"]) == ["NEUTRAL"], "одиночный A не засчитан")
check(b.undetermined_streak(["NEUTRAL", b.UNDET, b.UNDET]) == 2, "счётчик: 2 подряд")
check(b.undetermined_streak([b.UNDET, "NEUTRAL"]) == 0, "счётчик: обнуляется")

# ---------------------------------------------------------------- 4. история
print("== 4. История по ред. 3")
hist_path = sys.argv[1] if len(sys.argv) > 1 else "buoy_1_history.json"
hist = json.load(open(hist_path))
CUTOFF = "2026-12-06T23:59:59"
expected_changed = {   # кандидаты ред. 2 → другое по (г), только записи с ценой
    "Solana": {("2026-09-27", "A"), ("2026-11-19", "B"), ("2026-12-05", "B"), ("2026-12-06", "B")},
    "Base": {("2026-11-23", "B"), ("2026-11-26", "B")},
}
for chain in b.TARGET_CHAINS:
    runs_all = hist[chain]["runs"]
    runs = [r for r in runs_all if r["run_utc"] <= CUTOFF]
    conf, codes = b.replay_v3(runs)
    changed = {(r["run_utc"][:10], r["candidate"]) for r, c in zip(runs, codes)
               if c != b.UNDET and c != r["candidate"]}
    undet = [r["run_utc"][:10] for r, c in zip(runs, codes) if c == b.UNDET]
    nonneutral = [(r["run_utc"][:10], c) for r, c in zip(runs, codes) if c not in ("NEUTRAL", b.UNDET)]
    no_px = [r for r in runs if r.get("native_px_pct") is None]
    print(f"   {chain}: записей {len(runs)}, НЕ ОПРЕДЕЛЕНО {len(undet)} "
          f"({undet[0] if undet else '-'} … {undet[-1] if undet else '-'}), "
          f"не-NEUTRAL кандидатов {nonneutral or 'нет'}, подтверждён {conf}")
    print(f"   {chain}: изменённые кандидаты ред. 2 → (г): {sorted(changed)}")
    check(len(undet) == len(no_px), f"{chain}: НЕ ОПРЕДЕЛЕНО ровно у записей без цены ({len(no_px)})")
    check(changed == expected_changed[chain], f"{chain}: изменённые кандидаты совпали с пересчётом черновика")
    check(conf == "NEUTRAL", f"{chain}: подтверждённый на 06.12 по ред. 3 = NEUTRAL (ред. 2: {code(hist[chain]['confirmed_scenario'])})")
    if chain == "Solana":
        c_marks = [(r["run_utc"][:10], r["candidate"], c) for r, c in zip(runs, codes)
                   if r["run_utc"][:10] in ("2026-09-23", "2026-09-25")]
        check(len(c_marks) == 2 and all(old == "C" and new == b.UNDET for _, old, new in c_marks),
              f"Solana: C 23.09 / C 25.09 (backfill, без цены) → НЕ ОПРЕДЕЛЕНО {c_marks}")
    later = [r for r in runs_all if r["run_utc"] > CUTOFF]
    if later:
        conf_all, codes_all = b.replay_v3(runs_all)
        print(f"   {chain}: после 06.12 записей {len(later)}; подтверждён на конец истории {conf_all} (информация)")

# ---------------------------------------------------------------- 5. сквозной run()
print("== 5. Сквозной run() (сеть подменена)")
tmp = tempfile.mkdtemp(prefix="buoy_selftest_")
try:
    h0 = copy.deepcopy(hist)
    for chain in b.TARGET_CHAINS:   # обрезка до 06.12 — ожидания сверены на ней
        h0[chain]["runs"] = [r for r in h0[chain]["runs"] if r["run_utc"] <= CUTOFF]
        h0[chain].pop("rule_version", None)
    json.dump(h0, open(os.path.join(tmp, "h.json"), "w"))
    b.HISTORY_PATH = os.path.join(tmp, "h.json")
    b.OUTPUT_PATH = os.path.join(tmp, "o.json")

    FEED = {}   # chain -> (stable_pct, tvl_pct, px_pct or None)

    def fake_stable(chain, lookback_days=b.LOOKBACK_DAYS):
        s = FEED[chain][0]
        return (100.0, 100.0 * (1 + s / 100), s) if s is not None else (None, None, None)

    def fake_tvl(chain, lookback_days=b.LOOKBACK_DAYS):
        t = FEED[chain][1]
        if t is None:
            b.get_tvl_change.last_dates = (None, None)
            return None, None, None
        b.get_tvl_change.last_dates = (1, 2)
        fake_tvl.chain = chain
        return 100.0, 100.0 * (1 + t / 100), t

    def fake_price(coin, ts):
        p = FEED[fake_tvl.chain][2]
        if p is None or ts is None:
            return None
        return 100.0 if ts == 1 else 100.0 * (1 + p / 100)

    b.get_stablecoin_mcap_change = fake_stable
    b.get_tvl_change = fake_tvl
    b.get_price_at = fake_price
    b.get_dominance_snapshot = lambda chain: None

    import contextlib
    import io

    def go(feed):
        FEED.clear(); FEED.update(feed)
        with contextlib.redirect_stdout(io.StringIO()):
            b.run()
        return json.load(open(b.OUTPUT_PATH))["chains"], json.load(open(b.HISTORY_PATH))

    # 5a: данные 06.12 повторно — миграция, B Solana снимается
    o, h = go({"Solana": (-6.76, -11.43, -19.71), "Base": (4.18, -21.81, -19.3)})
    s = o["Solana"]
    check("migration_v3" in s and code(s["migration_v3"]["confirmed_before_v3"]) == "B",
          f"5a миграция: прежний подтверждённый Solana {code(s['migration_v3']['confirmed_before_v3'])}")
    check(code(s["scenario"]) == "NEUTRAL" and s["scenario_status"] == "ПОДТВЕРЖДЁН",
          f"5a Solana: {code(s['scenario'])}, статус «{s['scenario_status']}»")
    check(code(s["scenario_raw"]) == "NEUTRAL" and code(s["scenario_adj"]) == "B",
          "5a Solana: в выводе видны оба конца (сырой NEUTRAL, поправка B)")
    check(h["Solana"]["rule_version"] == 3 and h["Solana"]["runs"][-1]["rule_version"] == 3,
          "5a история: rule_version = 3")
    old_runs_same = h["Solana"]["runs"][:-1] == h0["Solana"]["runs"][-(len(h["Solana"]["runs"]) - 1):]
    check(old_runs_same, "5a история: старые записи не переписаны")

    # 5b: цена не получена — перенос, счётчик 1
    o, h = go({"Solana": (-6.76, -11.43, None), "Base": (None, None, None)})
    s = o["Solana"]
    check(code(s["scenario_candidate"]) == b.UNDET and code(s["scenario"]) == "NEUTRAL"
          and s["undetermined_streak"] == 1 and s["scenario_status"].startswith("ПЕРЕНЕСЁН"),
          f"5b Solana без цены: кандидат {code(s['scenario_candidate'])}, сценарий {code(s['scenario'])}, "
          f"счётчик {s['undetermined_streak']}, «{s['scenario_status']}»")
    check(o["Base"]["undetermined_streak"] == 1 and code(o["Base"]["scenario"]) == "NEUTRAL",
          "5b Base без всех данных: перенос NEUTRAL, счётчик 1")
    check("migration_v3" not in s and h["Solana"].get("confirmed_before_v3") is not None,
          "5b повторной миграции нет, след миграции в истории сохранён")

    # 5c: B (оба конца B), НЕ ОПРЕДЕЛЕНО, B — не подтверждается; затем B — подтверждается
    true_b = (-8.0, 9.0, 2.0)   # сырой TVL +9, поправка ≈ +6.86 → оба B
    o, _ = go({"Solana": true_b, "Base": true_b})
    check(code(o["Solana"]["scenario_candidate"]) == "B" and code(o["Solana"]["scenario"]) == "NEUTRAL"
          and o["Solana"]["undetermined_streak"] == 0,
          f"5c-1 B (оба конца) после НЕ ОПРЕДЕЛЕНО: кандидат B, подтверждён {code(o['Solana']['scenario'])}, счётчик 0")
    o, _ = go({"Solana": (None, 9.0, 2.0), "Base": true_b})
    check(code(o["Solana"]["scenario"]) == "NEUTRAL" and code(o["Base"]["scenario"]) == "B",
          "5c-2 Solana НЕ ОПРЕДЕЛЕНО → NEUTRAL сохранён; Base B, B → подтверждён B")
    o, _ = go({"Solana": true_b, "Base": true_b})
    check(code(o["Solana"]["scenario"]) == "NEUTRAL", "5c-3 Solana B, НЕ ОПРЕДЕЛЕНО, B → не подтверждён")
    o, _ = go({"Solana": true_b, "Base": true_b})
    check(code(o["Solana"]["scenario"]) == "B", "5c-4 Solana B, B → подтверждён")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print()
print("ИТОГ:", "ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ" if not FAILS else f"ПРОВАЛЕНО {len(FAILS)}")
sys.exit(1 if FAILS else 0)
