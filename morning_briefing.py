"""
Брифинг JARVIS — MEXC public API + Telegram delivery.
Запускается по расписанию через GitHub Actions (см. .github/workflows/morning-briefing.yml).

Требует два секрета в переменных окружения (задаются как GitHub Secrets):
  TELEGRAM_BOT_TOKEN — токен бота от @BotFather
  TELEGRAM_CHAT_ID   — твой личный chat_id (см. инструкцию в README)

Правь список SYMBOLS и уровни POSITIONS под актуальные открытые позиции.

[ПРАВКА 06.12.2026] Золото добавлено отдельным блоком, не через SYMBOLS:
SYMBOLS ходит в MEXC, а инструмент исполнения золота — PAXG/USDT спот BingX
(сделки G1 24.11, G2 02.12). Канон цены золота — TradingView XAUUSD (SAXO)
[RATIFIED 09.11.2026, §2.8 строка Ш2]; он снимается кадром и в API недоступен,
поэтому строка PAXG печатается с явной пометкой «не канон». HYPE убран из
DERIVATIVES_SYMBOLS (решение Viktor 06.12).
"""

import json
import os
import sys
from datetime import date, datetime, timezone
import requests
import derivatives_block_v1 as deriv

MEXC_BASE = "https://api.mexc.com/api/v3"

# --- Золото ---------------------------------------------------------------
# Канон цены золота — TV XAUUSD (SAXO) [RATIFIED 09.11.2026, §2.8 Ш2]:
# снимается кадром, в API отсутствует. Ниже — PAXG/USDT спот BingX, это
# ИНСТРУМЕНТ ИСПОЛНЕНИЯ, не канон. Расхождение PAXG с каноном пишется
# в карточку сделки; замер спреда в будни не сделан (ПРИЛОЖЕНИЕ A40 (б)).
BINGX_SPOT_BASE = "https://open-api.bingx.com/openApi/spot/v1"
GOLD_SPOT_SYMBOL = "PAXG-USDT"   # BingX использует дефис в тикере, не PAXGUSDT
# ---------------------------------------------------------------------------

# §7.5 вторичный триггер DXY: расчётный DXY ЕЦБ [RATIFIED 18.10.2026], файл пишет dxy-ecb-collector.yml
DXY_FILE = "dxy_ecb_output.json"
DXY_STALE_DAYS = 5   # пн видит фиксинг пт (3 дня); праздники TARGET дают до 5

# --- Настрой под свои текущие открытые позиции ---
SYMBOLS = ["BTCUSDT"]

POSITIONS = {
    # Позиция BTCUSDT закрыта 20.08.2026 (+4.86R), экспозиция FLAT.
    # Добавляй запись сюда при открытии новой позиции.
}
# ---------------------------------------------------


def fetch_ticker_24hr(symbol: str) -> dict:
    resp = requests.get(f"{MEXC_BASE}/ticker/24hr", params={"symbol": symbol}, timeout=10)
    resp.raise_for_status()
    return resp.json()


def format_position_line(symbol: str, price: float) -> str:
    pos = POSITIONS.get(symbol)
    if not pos:
        return ""
    entry = pos["entry"]
    stop = pos["stop"]
    side = pos["side"]

    if side == "long":
        pnl_pct = (price - entry) / entry * 100
        to_stop_pct = (price - stop) / price * 100
    else:
        pnl_pct = (entry - price) / entry * 100
        to_stop_pct = (stop - price) / price * 100

    risk = abs(entry - stop)
    r_multiple = (price - entry) / risk if side == "long" else (entry - price) / risk

    return (
        f"  Позиция ({side}): entry {entry} | стоп {stop}\n"
        f"  От entry: {pnl_pct:+.2f}% | До стопа: {to_stop_pct:.2f}% | R: {r_multiple:+.2f}"
    )

DERIVATIVES_SYMBOLS = ["BTC", "ETH"]  # HYPE убран 06.12.2026 (решение Viktor)

SCENARIO_ICONS = {
    "A_HEALTHY_TREND": "🔵",
    "B_SQUEEZE_SETUP": "🔴",
    "SHORT_SQUEEZE_RISK": "🔴",
    "NEUTRAL": "⚪",
    "INSUFFICIENT_DATA": "⚪",
}


def format_derivatives_section(symbols=None) -> str:
    symbols = symbols or DERIVATIVES_SYMBOLS
    lines = ["📊 *Derivatives / Positioning (Section 10)*\n"]
    for symbol in symbols:
        try:
            block = deriv.build_asset_block(symbol)
        except Exception as e:
            lines.append(f"*{symbol}*: ошибка сбора данных ({e})")
            continue

        if "error" in block:
            lines.append(f"*{symbol}*: [ДАННЫЕ НЕ ПРЕДОСТАВЛЕНЫ — {block['error']}]")
            continue

        scenario_raw = block.get("scenario", "N/A")
        icon = SCENARIO_ICONS.get(scenario_raw, "⚪")
        lines.append(f"{icon} *{symbol}* — {scenario_raw.replace('_', ' ')}")

        if block.get("source") == "hyperliquid_native":
            lines.append(
                f"  OI: {block['openInterest_tokens']:,.0f} токенов | "
                f"Funding: {block['funding_pct_8h']:+.4f}%/8ч"
            )
        else:
            oi_change = block.get("oi_change_daily_close_pct")
            oi_bar_date = block.get("oi_bar_date")
            oi_z = block.get("oi_zscore_30d")
            funding = block.get("funding_now_pct_8h")
            spr = block.get("spot_perp_volume_ratio")
            lines.append(
                f"  OI Δ24ч (закр. бар{' ' + oi_bar_date if oi_bar_date else ''}): "
                f"{oi_change if oi_change is not None else 'н/д'}% "
                f"(Z: {oi_z if oi_z is not None else 'н/д'}) | "
                f"Funding: {funding if funding is not None else 'н/д'}%/8ч"
            )
            if spr is not None:
                warn = " ⚠️ деривативы доминируют" if block.get("spot_perp_dominated_warning") else ""
                lines.append(f"  Spot/Perp vol ratio: {spr}{warn}")

        note = block.get("note")
        if note:
            lines.append(f"  _{note}_")
        lines.append("")

    return "\n".join(lines)


def fetch_bingx_spot_24hr(symbol: str) -> dict:
    """Публичный спот-тикер BingX, ключ не требуется.

    Разбор защитный: схема ответа с раннера не проверялась (контейнер Judge
    режет open-api.bingx.com), поэтому допускаются обе формы — data как
    список и как объект. Если имена полей у BingX окажутся иными, исключение
    уйдёт в строку брифинга текстом KeyError с именем поля — это и будет
    диагностика для правки, а не тихое н/д.
    """
    resp = requests.get(f"{BINGX_SPOT_BASE}/ticker/24hr", params={"symbol": symbol}, timeout=10)
    resp.raise_for_status()
    payload = resp.json()

    code = payload.get("code")
    if code not in (0, "0", None):
        raise ValueError(f"BingX code={code} msg={payload.get('msg')}")

    data = payload.get("data", payload)
    if isinstance(data, list):
        if not data:
            raise ValueError("BingX вернул пустой data")
        data = data[0]
    if not isinstance(data, dict):
        raise ValueError(f"BingX: неожиданный тип data — {type(data).__name__}")
    return data


def format_gold_line() -> str:
    """Золото: PAXG/USDT спот BingX — инструмент исполнения, НЕ канон.

    Канон цены золота — TV XAUUSD (SAXO) [RATIFIED 09.11.2026], снимается
    кадром вручную и в API недоступен ни в каком виде. Поэтому блок печатает
    цену токена с жёсткой пометкой о статусе источника — иначе строка
    прочитается как канон (ровно тот дефект, из-за которого 09.11 разошлись
    две записи о каноне, JE-71).

    Процент за 24ч считается из openPrice/lastPrice, а НЕ берётся из поля
    priceChangePercent: формат этого поля у BingX не подтверждён (у MEXC
    это доля и требует ×100, у BingX может быть строка со знаком %).
    """
    try:
        d = fetch_bingx_spot_24hr(GOLD_SPOT_SYMBOL)
        last = float(d["lastPrice"])
        high = float(d["highPrice"])
        low = float(d["lowPrice"])
        opn = float(d["openPrice"])
    except Exception as e:
        return (
            f"🥇 *PAXG/USDT* (BingX спот): "
            f"[ДАННЫЕ НЕ ПОЛУЧЕНЫ — {type(e).__name__}: {e}]\n"
        )

    chg_s = f"{(last - opn) / opn * 100:+.2f}%" if opn else "н/д"
    return (
        f"🥇 *PAXG/USDT* (BingX спот)\n"
        f"  Цена: {last:,.2f} | 24ч: {chg_s}\n"
        f"  24ч диапазон: {low:,.2f} — {high:,.2f}\n"
        f"  _Инструмент исполнения, НЕ канон. Канон золота — TV XAUUSD (SAXO), кадр._\n"
        f"  _Спред PAXG к XAUUSD не замерен (ПРИЛОЖЕНИЕ A40 б)._\n"
    )


def format_dxy_line() -> str:
    try:
        with open(DXY_FILE, encoding="utf-8") as f:
            d = json.load(f)
    except Exception as e:
        return f"⚪ *DXY ЕЦБ*: нет данных ({type(e).__name__})\n"
    try:
        age = (datetime.now(timezone.utc).date() - date.fromisoformat(d["date"])).days
    except Exception:
        age = None
    stale = " ⚠ STALE" if age is None or age > DXY_STALE_DAYS else ""
    d5 = d.get("d5_pct")
    d5s = f"{d5:+.2f}%" if isinstance(d5, (int, float)) else "—"
    trig = d.get("trigger") is True
    icon = "🔴" if trig else "🟢"
    verdict = "СРАБОТАЛ → карантин §7.5" if trig else "нет"
    return (f"{icon} *DXY ЕЦБ* {d.get('dxy_ecb', 0):.2f} · Δ5 {d5s} (порог +{d.get('threshold_pct', 1.5)}%) · триггер: {verdict}\n"
            f"  фиксинг {d.get('date', '?')}{stale}\n")


def build_message() -> str:
    lines = ["🌅 *Утренний брифинг JARVIS*\n"]
    for symbol in SYMBOLS:
        try:
            data = fetch_ticker_24hr(symbol)
        except Exception as e:
            lines.append(f"*{symbol}*: ошибка получения данных ({e})")
            continue

        price = float(data["lastPrice"])
        change_pct = float(data["priceChangePercent"]) * 100
        high = float(data["highPrice"])
        low = float(data["lowPrice"])

        lines.append(f"*{symbol}*")
        lines.append(f"  Цена: {price:,.2f} | 24ч: {change_pct:+.2f}%")
        lines.append(f"  24ч диапазон: {low:,.2f} — {high:,.2f}")

        pos_line = format_position_line(symbol, price)
        if pos_line:
            lines.append(pos_line)
        lines.append("")
    lines.append(format_gold_line())
    lines.append(format_dxy_line())
    lines.append(format_derivatives_section())

    return "\n".join(lines)


def send_telegram(message: str) -> None:
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    resp = requests.post(
        url,
        json={"chat_id": chat_id, "text": message, "parse_mode": "Markdown"},
        timeout=10,
    )
    resp.raise_for_status()


def main():
    message = build_message()
    print(message)  # видно в логах GitHub Actions для отладки
    send_telegram(message)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"FATAL: {e}", file=sys.stderr)
        sys.exit(1)
