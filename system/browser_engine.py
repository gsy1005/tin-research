"""Browser-only Structure Lab engine.

Derived from the owner's validated local Python rules. Market records are
supplied by the page through Sina JSONP; no server, credentials or order routing.
"""
from __future__ import annotations
import json
import math
import re
from datetime import time as clock_time
from pathlib import Path
from typing import Any
import pandas as pd
import numpy as np

BROWSER_MARKET_DATA: dict[str, Any] = {}


TF_NAMES = {"day": "日线", "120m": "2 小时", "60m": "1 小时", "30m": "30 分钟", "15m": "15 分钟", "5m": "5 分钟", "3m": "3 分钟"}
def with_indicators(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["ma5"] = out.close.rolling(5).mean()
    out["ma10"] = out.close.rolling(10).mean()
    out["ma13"] = out.close.rolling(13).mean()
    out["ma21"] = out.close.rolling(21).mean()
    out["ma55"] = out.close.rolling(55).mean()
    out["ma60"] = out.close.rolling(60).mean()
    # Kaufman's adaptive moving average is used as a transparent AMA proxy.
    # It is an aid for the market-regime panel, not a claim that it reproduces
    # the proprietary formula used in any third-party chart template.
    change = (out.close - out.close.shift(10)).abs()
    volatility = out.close.diff().abs().rolling(10).sum()
    efficiency = (change / volatility.where(volatility.ne(0), float("nan"))).fillna(0.0)
    fast, slow = 2 / 3, 2 / 31
    smoothing = (efficiency * (fast - slow) + slow) ** 2
    # Using Python lists here avoids thousands of pandas .iloc assignments on
    # every four-timeframe page refresh; the recurrence is unchanged.
    closes = out["close"].astype(float).tolist()
    smooth_values = smoothing.fillna(0.0).astype(float).tolist()
    ama_values = closes[:]
    for i in range(1, len(ama_values)):
        ama_values[i] = ama_values[i - 1] + smooth_values[i] * (closes[i] - ama_values[i - 1])
    out["ama"] = ama_values
    ema12 = out.close.ewm(span=12, adjust=False).mean()
    ema26 = out.close.ewm(span=26, adjust=False).mean()
    out["dif"] = ema12 - ema26
    out["dea"] = out.dif.ewm(span=9, adjust=False).mean()
    out["hist"] = out.dif - out.dea
    previous_close = out.close.shift(1)
    tr = pd.concat([(out.high - out.low), (out.high - previous_close).abs(), (out.low - previous_close).abs()], axis=1).max(axis=1)
    out["atr14"] = tr.rolling(14).mean()
    out["hist_norm"] = out["hist"].abs() / out["atr14"].replace(0, pd.NA)
    # KDJ is an execution-timing aid only. It must not override a higher-level
    # structure or a pre-defined stop.
    low9 = out.low.rolling(9).min()
    high9 = out.high.rolling(9).max()
    out["rsv9"] = (out.close - low9) / (high9 - low9).where((high9 - low9).ne(0), float("nan")) * 100
    out["kdj_k"] = out.rsv9.ewm(alpha=1 / 3, adjust=False).mean()
    out["kdj_d"] = out.kdj_k.ewm(alpha=1 / 3, adjust=False).mean()
    out["kdj_j"] = 3 * out.kdj_k - 2 * out.kdj_d
    return out


def _fractals(work: pd.DataFrame) -> list[dict]:
    """Confirmed three-bar fractals; a mechanical candidate, not discretionary Chan theory."""
    points: list[dict] = []
    for i in range(1, len(work) - 1):
        left, now, right = work.iloc[i - 1], work.iloc[i], work.iloc[i + 1]
        if now.high > left.high and now.high >= right.high:
            points.append({"kind": "top", "index": i, "price": float(now.high), "time": str(now.timestamp), "dif": float(now.dif), "hist": float(now["hist"])})
        if now.low < left.low and now.low <= right.low:
            points.append({"kind": "bottom", "index": i, "price": float(now.low), "time": str(now.timestamp), "dif": float(now.dif), "hist": float(now["hist"])})
    filtered: list[dict] = []
    for point in points:
        if not filtered or point["kind"] != filtered[-1]["kind"]:
            filtered.append(point)
            continue
        # When consecutive same-side candidates occur, retain only the extreme.
        previous = filtered[-1]
        if (point["kind"] == "top" and point["price"] > previous["price"]) or (point["kind"] == "bottom" and point["price"] < previous["price"]):
            filtered[-1] = point
    return filtered


def _strokes(points: list[dict]) -> list[dict]:
    result: list[dict] = []
    for start, end in zip(points, points[1:]):
        if start["kind"] == end["kind"]:
            continue
        result.append({
            "direction": "up" if end["kind"] == "top" else "down",
            "start": start,
            "end": end,
            "high": max(start["price"], end["price"]),
            "low": min(start["price"], end["price"]),
        })
    return result


def _fmt(value: float | None) -> str:
    return "—" if value is None else f"{value:.4f}"


def level_structure(
    df: pd.DataFrame,
    timeframe: str,
    probability_data_dir: Path | None = None,
    include_probability: bool = True,
) -> dict:
    # Structural diagnostics use recent, confirmed pivots.  Keeping the most
    # recent 2,000 bars avoids letting a multi-year 1m file slow every report.
    work = with_indicators(df.tail(2000).reset_index(drop=True)).dropna(subset=["ma55", "ma21", "atr14", "dif", "dea"]).reset_index(drop=True)
    if len(work) < 65:
        raise ValueError(f"{TF_NAMES.get(timeframe, timeframe)} 数据不足，至少需要 65 根完整 K 线")
    last, previous = work.iloc[-1], work.iloc[-2]
    recent = work.iloc[-31:-1]
    points, strokes = _fractals(work), _strokes(_fractals(work))
    tops = [p for p in points if p["kind"] == "top"]
    bottoms = [p for p in points if p["kind"] == "bottom"]
    ma_slope = float(last.ma55 - work.iloc[-6].ma55)
    ma_up = last.close > last.ma55 and last.ma21 > last.ma55 and ma_slope > 0
    ma_down = last.close < last.ma55 and last.ma21 < last.ma55 and ma_slope < 0
    ama_slope = float(last.ama - work.iloc[-6].ama)
    ama_distance_atr = float(last.close - last.ama) / max(float(last.atr14), 1e-9)
    ama_position = "AMA 上方" if last.close >= last.ama else "AMA 下方"
    touched_ama = bool(last.low <= last.ama <= last.high)
    if last.close < last.ama and ama_slope <= 0:
        ama_context = (
            f"价格位于 AMA 下方（收盘 {_fmt(float(last.close))}，AMA={_fmt(float(last.ama))}，距 AMA {ama_distance_atr:.2f} ATR），且 AMA 下行。"
            + ("本根 K 线触及 AMA 后仍收在下方，属于反弹受阻候选；" if touched_ama else "当前反弹尚未有效收复 AMA；")
            + "按缠邦式环境过滤，先维持空头背景。若反弹到 AMA/中枢上沿后形成顶分型，再向下跌破反弹低点，可把它列为类一卖；若第一次下跌后再回抽 AMA 失败并形成更低顶，才升级为类二卖候选。"
        )
    elif last.close > last.ama and ama_slope >= 0:
        ama_context = (
            f"价格位于 AMA 上方（收盘 {_fmt(float(last.close))}，AMA={_fmt(float(last.ama))}，距 AMA {ama_distance_atr:.2f} ATR），且 AMA 上行。"
            + ("本根 K 线回踩 AMA 后仍收在上方，属于回踩守住候选；" if touched_ama else "当前价格仍有效站在 AMA 上；")
            + "按缠邦式环境过滤，先维持多头背景。若回踩 AMA/中枢下沿后形成底分型，再向上突破反弹高点，可把它列为类一买；若第一次上升后再回踩 AMA 守住并形成更高底，才升级为类二买候选。"
        )
    else:
        ama_context = (
            f"价格与 AMA 的方向未同步（收盘 {_fmt(float(last.close))}，AMA={_fmt(float(last.ama))}，AMA 最近 5 根变化 {_fmt(ama_slope)}）。"
            "这不是稳定趋势过滤环境；将 AMA 视为待确认的测试区，等待收盘站稳/跌回以及下一笔结构，而不是把一次穿越当作反转。"
        )
    lower_highs = len(tops) >= 2 and tops[-1]["price"] < tops[-2]["price"]
    lower_lows = len(bottoms) >= 2 and bottoms[-1]["price"] < bottoms[-2]["price"]
    higher_highs = len(tops) >= 2 and tops[-1]["price"] > tops[-2]["price"]
    higher_lows = len(bottoms) >= 2 and bottoms[-1]["price"] > bottoms[-2]["price"]
    if ma_down and lower_highs and lower_lows:
        direction, dow = "空", "道氏下降趋势确认：最近两个顶分型降低，最近两个底分型降低，且价格/MA21 位于下行 MA55 下方。"
    elif ma_up and higher_highs and higher_lows:
        direction, dow = "多", "道氏上升趋势确认：最近两个顶分型抬高，最近两个底分型抬高，且价格/MA21 位于上行 MA55 上方。"
    elif ma_down:
        direction, dow = "空", "均线为空头排列且 MA55 下行；但分型高低点尚未同时完成确认，按“空头候选”而非强趋势处理。"
    elif ma_up:
        direction, dow = "多", "均线为多头排列且 MA55 上行；但分型高低点尚未同时完成确认，按“多头候选”而非强趋势处理。"
    else:
        direction, dow = "震荡", "价格、MA21 与 MA55 未形成同向排列；道氏高低点也未给出一致趋势。"

    last_stroke = strokes[-1] if strokes else None
    latest = points[-1] if points else None
    if last_stroke:
        stroke_name = "上升笔" if last_stroke["direction"] == "up" else "下跌笔"
        chan_stroke = f"最近完成的规则化笔为{stroke_name}（{last_stroke['start']['time']} → {last_stroke['end']['time']}，{_fmt(last_stroke['start']['price'])} → {_fmt(last_stroke['end']['price'])}）。"
    else:
        chan_stroke = "可确认的规则化笔不足；不作笔级判断。"
    if latest:
        latest_name = "顶分型" if latest["kind"] == "top" else "底分型"
        fractal_text = f"最近确认的{latest_name}在 {latest['time']}，价位 {_fmt(latest['price'])}；它需由右侧 K 线确认，因此不是未收盘 K 线的预测。"
    else:
        fractal_text = "最近没有可确认的三 K 分型。"

    zone = None
    # Keep every programmatically-detected three-stroke overlap.  Besides the
    # latest centre, Su-theory force checks need a prior centre as a MACD-area
    # reference; one centre alone cannot establish "inside/outside" context.
    center_candidates = []
    for center_index in range(2, len(strokes)):
        center_trio = strokes[center_index - 2:center_index + 1]
        overlap_low = max(x["low"] for x in center_trio)
        overlap_high = min(x["high"] for x in center_trio)
        if overlap_low <= overlap_high:
            center_candidates.append({
                "low": float(overlap_low), "high": float(overlap_high),
                "start_i": center_trio[0]["start"]["index"], "end_i": center_trio[-1]["end"]["index"],
            })
    if len(strokes) >= 3:
        trio = strokes[-3:]
        zone_low, zone_high = max(x["low"] for x in trio), min(x["high"] for x in trio)
        if zone_low <= zone_high:
            zone = (zone_low, zone_high)
            chan_zone = f"最近三笔存在重叠中枢候选：{_fmt(zone_low)}–{_fmt(zone_high)}。离开中枢后，先观察回抽是否回到中枢；回到中枢通常表示离开失败。"
        else:
            chan_zone = "最近三笔没有价格重叠，暂未形成规则化中枢候选；以趋势笔/通道观察。"
    else:
        chan_zone = "笔数不足，暂不判定中枢。"

    # Compare the MACD area of two same-direction completed strokes.  This is a
    # repeatable proxy for the "力度" comparison used in the supplied notes;
    # it is deliberately labelled as a candidate, not a final discretionary
    # Chan/Su-theory segmentation.
    for stroke in strokes:
        segment = work.iloc[stroke["start"]["index"]:stroke["end"]["index"] + 1]
        red_area = float(segment["hist"].clip(lower=0).sum())
        green_area = float((-segment["hist"]).clip(lower=0).sum())
        # A price down-stroke can still occur while the MACD histogram is red:
        # MACD lags price and may be measuring a prior upward repair.  Keep both
        # polarities so a zero same-direction area is reported as "not comparable",
        # rather than pretending that price had no momentum.
        stroke["red_area"] = red_area
        stroke["green_area"] = green_area
        stroke["macd_area"] = green_area if stroke["direction"] == "down" else red_area
        stroke["macd_counter_area"] = red_area if stroke["direction"] == "down" else green_area
        stroke["macd_net_area"] = red_area - green_area
    same_direction = [x for x in strokes if last_stroke and x["direction"] == last_stroke["direction"]]
    divergence = "未形成可比较的同向两笔，暂不判背驰。"
    divergence_state = "无"
    back_divergence_candidate = False
    if len(same_direction) >= 2:
        older, newer = same_direction[-2], same_direction[-1]
        price_extended = newer["end"]["price"] < older["end"]["price"] if newer["direction"] == "down" else newer["end"]["price"] > older["end"]["price"]
        aligned_missing = max(older["macd_area"], newer["macd_area"]) <= 1e-9
        area_shrunk = newer["macd_area"] < older["macd_area"]
        direction_name = "下跌" if newer["direction"] == "down" else "上涨"
        aligned_name = "绿柱" if newer["direction"] == "down" else "红柱"
        counter_name = "红柱" if newer["direction"] == "down" else "绿柱"
        if aligned_missing:
            divergence_state = "MACD 极性错配，暂不比较背驰"
            divergence = (
                f"两段价格都是{direction_name}笔，但笔内 MACD 仍主要显示{counter_name}（MACD 对价格有滞后）；"
                f"按该笔方向应比较的{aligned_name}面积均为 0，因此不能以“0 对 0”判定没有背驰。"
                f"前段{counter_name}逆向面积 {_fmt(older['macd_counter_area'])}、净面积 {_fmt(older['macd_net_area'])}；"
                f"后段为 {_fmt(newer['macd_counter_area'])}、净面积 {_fmt(newer['macd_net_area'])}。"
                "等待同向柱体出现后再比较面积，或改以 DIF 极值、笔的平均推进和中枢离开/回驰作辅助验证。"
            )
        elif price_extended and area_shrunk:
            divergence_state = "底背驰候选" if newer["direction"] == "down" else "顶背驰候选"
            back_divergence_candidate = True
            divergence = f"{divergence_state}：同向后段价格{'创新低' if newer['direction'] == 'down' else '创新高'}，但同向{aligned_name}面积 {_fmt(newer['macd_area'])} 小于前段 {_fmt(older['macd_area'])}。这是力度衰竭候选，仍需反向笔、分型或零轴行为确认。"
        else:
            divergence = f"同向两笔的{aligned_name}面积：前段 {_fmt(older['macd_area'])}，后段 {_fmt(newer['macd_area'])}；{'价格未延伸' if not price_extended else '后段力度未缩小'}，不构成规则化背驰候选。逆向{counter_name}面积分别为 {_fmt(older['macd_counter_area'])}/{_fmt(newer['macd_counter_area'])}，仅作 MACD 滞后/修复背景记录。"

    top_divergences = 0
    for old, new in zip(tops[-4:], tops[-3:]):
        if new["price"] >= old["price"] and new["hist"] < old["hist"]:
            top_divergences += 1
    bottom_divergences = 0
    for old, new in zip(bottoms[-4:], bottoms[-3:]):
        if new["price"] <= old["price"] and new["hist"] > old["hist"]:
            bottom_divergences += 1
    if top_divergences:
        continuous_divergence = f"最近可比顶分型中有 {top_divergences} 次价格不低于前顶、MACD 柱体却减弱的持续顶背离候选。它是上行衰竭警报，不是立即做空指令；需等小级别死叉/破位。"
    elif bottom_divergences:
        continuous_divergence = f"最近可比底分型中有 {bottom_divergences} 次价格不高于前底、MACD 柱体却减弱的持续底背离候选。它是下行衰竭警报，不是立即做多指令；需等小级别金叉/突破。"
    else:
        continuous_divergence = "最近可比的顶/底分型没有连续背离候选。"

    if zone:
        zone_low, zone_high = zone
        earlier = work.iloc[-6:-1]
        now_inside = zone_low <= float(last.close) <= zone_high
        was_outside = bool(((earlier.close > zone_high) | (earlier.close < zone_low)).any())
        if now_inside and was_outside:
            retrace = f"中枢回驰候选：价格此前离开 { _fmt(zone_low) }–{ _fmt(zone_high) }，现又回到中枢内。离开未能站稳，原离开方向暂不确认；观察回驰后向哪一侧再次离开。"
        elif now_inside:
            retrace = f"价格在中枢候选 { _fmt(zone_low) }–{ _fmt(zone_high) } 内运行，属于中枢内部震荡；中部没有方向优势，不把金叉/死叉单独交易。"
        else:
            retrace = f"价格已{'向上' if last.close > zone_high else '向下'}离开中枢候选 { _fmt(zone_low) }–{ _fmt(zone_high) }；需等待回抽不回中枢，才把离开视为有效。"
    else:
        retrace = "尚无可比中枢候选，不能判定中枢回驰。"

    cross_up = last.dif > last.dea and previous.dif <= previous.dea
    cross_down = last.dif < last.dea and previous.dif >= previous.dea
    hist_expand_up = last["hist"] > previous["hist"]
    hist_expand_down = last["hist"] < previous["hist"]
    zero_side = "零轴上" if last.dif >= 0 else "零轴下"
    if cross_up:
        macd = f"MACD 在{zero_side}金叉；{'顺势加速信号' if direction == '多' and last.dif >= 0 else '逆大级别时仅按反弹修复看待'}。红绿柱变化需再由价格突破/分型确认。"
    elif cross_down:
        macd = f"MACD 在{zero_side}死叉；{'顺势加速信号' if direction == '空' and last.dif <= 0 else '逆大级别时仅按回调修复看待'}。"
    elif abs(float(last.hist_norm)) <= 0.08:
        macd = f"MACD 柱体收口（标准化值 {last.hist_norm:.3f}）：动能衰竭候选，不等于立即反转；等金叉/死叉、分型或突破三者之一确认。"
    elif hist_expand_up:
        macd = f"MACD 柱体向上扩张，DIF/DEA 为 {_fmt(float(last.dif))}/{_fmt(float(last.dea))}；若与上级方向相反，只说明反弹动能增强，不自动改变大级别趋势。"
    else:
        macd = f"MACD 柱体向下扩张，DIF/DEA 为 {_fmt(float(last.dif))}/{_fmt(float(last.dea))}；若与上级方向相反，只说明回调动能增强，不自动改变大级别趋势。"

    compression_value = float(last.hist_norm)
    if compression_value <= 0.04:
        compression = f"强收口：|柱体|/ATR = {compression_value:.3f}（≤0.040）。动力接近临界，但方向未知；等待交叉和价格结构给方向。"
    elif compression_value <= 0.08:
        compression = f"中等收口：|柱体|/ATR = {compression_value:.3f}（0.040–0.080）。可开始观察下一次金叉/死叉，尚不可提前交易。"
    elif compression_value <= 0.15:
        compression = f"轻度收口：|柱体|/ATR = {compression_value:.3f}（0.080–0.150）。动能仍存在，先以趋势/价格行为为主。"
    else:
        compression = f"未收口或正在扩张：|柱体|/ATR = {compression_value:.3f}（>0.150）。当前 MACD 动能尚强，不把它解释为转折。"
    compression = "系统自定义标准化收口值（非课程固定阈值）：" + compression
    zero_crosses_up = ((work.dif > 0) & (work.dif.shift(1) <= 0)).tail(120).sum()
    zero_crosses_down = ((work.dif < 0) & (work.dif.shift(1) >= 0)).tail(120).sum()
    if last.dif < 0:
        zero_axis = f"DIF 仍在零轴下方（{_fmt(float(last.dif))}）。不能预测它一定会上零轴；只有 DIF 上穿零轴并由价格突破确认，才代表反向动力升级。最近 120 根内上零轴 {int(zero_crosses_up)} 次、下零轴 {int(zero_crosses_down)} 次。"
    else:
        zero_axis = f"DIF 位于零轴上方（{_fmt(float(last.dif))}）。不能预测它一定守住零轴；若下穿零轴并伴随价格破位，反向动力才升级。最近 120 根内上零轴 {int(zero_crosses_up)} 次、下零轴 {int(zero_crosses_down)} 次。"
    up_events = [i for i in range(1, len(work)) if work.iloc[i].dif > 0 and work.iloc[i - 1].dif <= 0][-3:]
    down_events = [i for i in range(1, len(work)) if work.iloc[i].dif < 0 and work.iloc[i - 1].dif >= 0][-3:]
    def event_area(index: int, up: bool) -> float:
        part = work.iloc[index:min(index + 8, len(work))]["hist"]
        return float(part.clip(lower=0).sum()) if up else float((-part).clip(lower=0).sum())
    if direction == "空" and len(up_events) >= 2:
        first, second = event_area(up_events[-2], True), event_area(up_events[-1], True)
        inverse_cycle = f"逆向/逆驰过程观察：最近两次上零轴后的红柱面积为 {_fmt(first)} 与 {_fmt(second)}。第二次{'增强' if second > first else '未增强'}；它只说明反弹动力的变化，必须结合中枢回驰、顶分型和下级别破位，才能判断是否结束。"
    elif direction == "多" and len(down_events) >= 2:
        first, second = event_area(down_events[-2], False), event_area(down_events[-1], False)
        inverse_cycle = f"逆向/逆驰过程观察：最近两次下零轴后的绿柱面积为 {_fmt(first)} 与 {_fmt(second)}。第二次{'增强' if second > first else '未增强'}；它只说明回调动力的变化，必须结合中枢回驰、底分型和下级别突破，才能判断是否结束。"
    else:
        inverse_cycle = "逆向/逆驰过程观察：近期没有两次同向跨越零轴可比较；不强行贴“逆驰”标签。"

    # Su-theory force panel: compare the active reversal leg with the MACD
    # activity inside the preceding centre, then separate divergence from a
    # completed inverse-force reversal.  These are explicit rule proxies for
    # the course concepts, not a claim that software can replace discretionary
    # multi-level segmentation.
    active_start = latest["index"] if latest else (last_stroke["end"]["index"] if last_stroke else max(0, len(work) - 1))
    active_part = work.iloc[active_start:]
    active_up = bool(latest and latest["kind"] == "bottom")
    active_colour = "红柱" if active_up else "绿柱"
    active_area = float(active_part["hist"].clip(lower=0).sum()) if active_up else float((-active_part["hist"]).clip(lower=0).sum())
    preceding_centers = [x for x in center_candidates if x["end_i"] < active_start]
    reference_center = preceding_centers[-1] if preceding_centers else None
    if reference_center:
        reference_part = work.iloc[reference_center["start_i"]:reference_center["end_i"] + 1]
        reference_area = float(reference_part["hist"].clip(lower=0).sum()) if active_up else float((-reference_part["hist"]).clip(lower=0).sum())
        force_ratio = active_area / max(reference_area, 1e-9)
        area_compare = (
            f"当前逆向段从确认分型起的{active_colour}面积 {_fmt(active_area)}；前一中枢（{_fmt(reference_center['low'])}–{_fmt(reference_center['high'])}）"
            f"内同色面积 {_fmt(reference_area)}，当前/中枢基准={force_ratio:.2f}。"
            "面积比较用于观察反向动力是否足以摆脱前一中枢，不单独构成买卖信号。"
        )
    else:
        reference_area, force_ratio = None, None
        area_compare = f"当前逆向段从确认分型起的{active_colour}面积 {_fmt(active_area)}；此前没有已完成、可程序化对齐的中枢可作面积基准，因此不伪造“中枢红/绿柱比较”。"
    ma60_reclaimed = bool(last.close > last.ma60 and (work.iloc[max(0, len(work) - 6):].close <= work.iloc[max(0, len(work) - 6):].ma60).any())
    ma60_held = bool(last.close > last.ma60 and (work.iloc[max(0, len(work) - 3):].close > work.iloc[max(0, len(work) - 3):].ma60).all())
    ma60_below_held = bool(last.close < last.ma60 and (work.iloc[max(0, len(work) - 3):].close < work.iloc[max(0, len(work) - 3):].ma60).all())
    ma60_filter_ok = ma60_held if active_up else ma60_below_held
    directional_zero_cross = bool(last.dif > 0) if active_up else bool(last.dif < 0)
    macd_force_ok = bool(hist_expand_up and last.dif > last.dea) if active_up else bool(hist_expand_down and last.dif < last.dea)
    if zone:
        zone_low, zone_high = zone
        if active_up:
            center_retest_ok = bool(last.close > zone_high and (work.iloc[max(0, len(work) - 5):-1].low >= zone_low).all())
            center_retest_text = (
                f"向上离开当前中枢 {_fmt(zone_low)}–{_fmt(zone_high)} 后，"
                f"{'最近回踩未跌回中枢下沿，具备回驰买点的结构雏形' if center_retest_ok else '尚未完成“离开—回踩不回中枢—再上”的回驰买点结构'}。"
            )
        else:
            center_retest_ok = bool(last.close < zone_low and (work.iloc[max(0, len(work) - 5):-1].high <= zone_high).all())
            center_retest_text = (
                f"向下离开当前中枢 {_fmt(zone_low)}–{_fmt(zone_high)} 后，"
                f"{'最近反抽未回中枢上沿，具备回驰卖点的结构雏形' if center_retest_ok else '尚未完成“离开—反抽不回中枢—再下”的回驰卖点结构'}。"
            )
    else:
        center_retest_ok = False
        center_retest_text = "尚无规则化三笔中枢，不能判定中枢回驰买卖点。"
    ma60_text = (
        f"六零线（MA60）={_fmt(float(last.ma60))}；当前收盘 {_fmt(float(last.close))}。"
        + ("价格刚重新上到 MA60 上方；接下来要看能否连续守住，而不是把一次上穿当确认。" if ma60_reclaimed
           else "价格已连续 3 根位于 MA60 上方，MA60 的位置过滤通过。" if ma60_held
           else "尚未站稳 MA60 上方；按课程中的六零线过滤，逆向多头仍缺少关键确认。" if active_up
           else "价格已连续 3 根位于 MA60 下方，MA60 的位置过滤通过。" if ma60_below_held
           else "尚未站稳 MA60 下方；按六零线过滤，逆向空头仍缺少关键确认。")
    )
    inverse_checks = [
        ("背驰基础", back_divergence_candidate, "同向价格延伸、同向柱体面积缩小且快线极值配合"),
        ("逆向动力", macd_force_ok, f"{active_colour}扩张且 DIF/DEA 朝逆向排列"),
        ("动能线越零", directional_zero_cross, "DIF 已越过零轴，反向动力才升级"),
        ("六零线过滤", ma60_filter_ok, "价格回到并守在 MA60 正确一侧"),
        ("中枢回驰", center_retest_ok, "离开中枢后回踩/反抽不重新进入中枢"),
    ]
    check_text = "；".join(f"{name}：{'已满足' if ok else '待满足'}（{rule}）" for name, ok, rule in inverse_checks)
    if all(ok for _, ok, _ in inverse_checks):
        inverse_verdict = "逆驰/中枢回驰共振候选：五项程序化条件均已满足；仍应由下一小级别的收盘触发和结构止损执行。"
    elif macd_force_ok:
        inverse_verdict = "仅见逆向动力启动：它可以开始一笔反向尝试，但尚不能升级为“逆驰确认”或高质量中枢回驰买卖点。"
    else:
        inverse_verdict = "当前未出现足够的逆向动力；不把背驰、金叉/死叉或单次均线穿越称作逆驰。"
    su_dynamics_items = [
        area_compare,
        ma60_text,
        center_retest_text,
        "逆驰分层检查：" + check_text,
        inverse_verdict,
        "口径：课程中的逆驰/回驰需要跨级别结构确认。本页用已确认分型、MACD 面积/零轴、MA60 和规则化中枢构成可复核代理；条件不足时只显示候选。",
    ]

    k_cross_up = last.kdj_k > last.kdj_d and previous.kdj_k <= previous.kdj_d
    k_cross_down = last.kdj_k < last.kdj_d and previous.kdj_k >= previous.kdj_d
    k_zone = "超买区" if last.kdj_k >= 80 and last.kdj_d >= 80 else "超卖区" if last.kdj_k <= 20 and last.kdj_d <= 20 else "中性区"
    if k_cross_up:
        kdj = f"KDJ 金叉，K/D/J={last.kdj_k:.1f}/{last.kdj_d:.1f}/{last.kdj_j:.1f}，位于{k_zone}。它只用于更小级别的节奏确认；若与日线方向相反，默认按反弹看待。"
    elif k_cross_down:
        kdj = f"KDJ 死叉，K/D/J={last.kdj_k:.1f}/{last.kdj_d:.1f}/{last.kdj_j:.1f}，位于{k_zone}。它只用于更小级别的节奏确认；若与日线方向相反，默认按回调看待。"
    else:
        kdj = f"KDJ 未新发生交叉，K/D/J={last.kdj_k:.1f}/{last.kdj_d:.1f}/{last.kdj_j:.1f}，位于{k_zone}。不要把 KDJ 钝化本身当作反转信号。"

    # A DIF/DEA intersection is only an event.  Assess whether it is receiving
    # follow-through from price, histogram, zero-axis context and structure;
    # then separately state whether the event can alter the higher-level trend.
    cross_events = []
    for cross_i in range(1, len(work)):
        before, now = work.iloc[cross_i - 1], work.iloc[cross_i]
        if now.dif > now.dea and before.dif <= before.dea:
            cross_events.append((cross_i, "金叉"))
        elif now.dif < now.dea and before.dif >= before.dea:
            cross_events.append((cross_i, "死叉"))
    ma5_10_events = []
    for cross_i in range(1, len(work)):
        before, now = work.iloc[cross_i - 1], work.iloc[cross_i]
        if now["ma5"] > now["ma10"] and before["ma5"] <= before["ma10"]:
            ma5_10_events.append((cross_i, "金叉"))
        elif now["ma5"] < now["ma10"] and before["ma5"] >= before["ma10"]:
            ma5_10_events.append((cross_i, "死叉"))
    recent_cross_i, recent_cross_name = cross_events[-1] if cross_events else (None, None)
    cross_age = len(work) - 1 - recent_cross_i if recent_cross_i is not None else None
    recent_ma_i, recent_ma_name = ma5_10_events[-1] if ma5_10_events else (None, None)
    ma5_10_state = "MA5 上穿 MA10" if last["ma5"] > last["ma10"] else "MA5 下穿 MA10" if last["ma5"] < last["ma10"] else "MA5 与 MA10 重合"
    if recent_cross_i is None:
        cross_assessment = f"交叉真伪：最近可见 K 线内没有 DIF/DEA 交叉事件；当前 {ma5_10_state}，只评估柱体与结构延续，不把 DIF 在 DEA 上/下方误写成“刚金叉/死叉”。"
    elif cross_age > 8:
        ma_event = f"最近一次 MA5/MA10 {recent_ma_name}在 {len(work)-1-recent_ma_i} 根前" if recent_ma_i is not None else "近期没有 MA5/MA10 新交叉"
        cross_assessment = f"交叉真伪：最近一次 MACD {recent_cross_name}发生在 {cross_age} 根前，已不是新交叉；当前 {ma5_10_state}（{ma_event}）。请看它后续的价格结构是否延续，不能再把旧交叉当作新的入场理由。"
    else:
        at_cross = work.iloc[recent_cross_i]
        is_gold = recent_cross_name == "金叉"
        matching_ma_crosses = [i for i, name in ma5_10_events if name == recent_cross_name and abs(i - recent_cross_i) <= 5]
        ma5_10_confirmed = bool(matching_ma_crosses)
        ma5_10_text = (
            f"MA5/MA10 同向{recent_cross_name}已在 MACD 交叉前后 {abs(matching_ma_crosses[-1] - recent_cross_i)} 根内出现"
            if ma5_10_confirmed else
            f"MA5/MA10 未在 MACD {recent_cross_name}前后 5 根内同向交叉（当前 {ma5_10_state}）"
        )
        hist_follow = bool(last["hist"] > at_cross["hist"]) if is_gold else bool(last["hist"] < at_cross["hist"])
        price_follow = bool(last.close >= at_cross.close) if is_gold else bool(last.close <= at_cross.close)
        zero_support = bool(last.dif >= 0) if is_gold else bool(last.dif <= 0)
        ma_support = bool(last.close >= last.ma21 and last.ma21 >= last.ma55) if is_gold else bool(last.close <= last.ma21 and last.ma21 <= last.ma55)
        kdj_support = bool(last.kdj_k >= last.kdj_d) if is_gold else bool(last.kdj_k <= last.kdj_d)
        structure_support = (direction == "多") if is_gold else (direction == "空")
        confirmations = [
            ("MA5/MA10 同向交叉（核心）", ma5_10_confirmed), ("柱体跟进", hist_follow), ("价格跟进", price_follow),
            ("零轴同侧", zero_support), ("大级别均线环境", ma_support), ("KDJ 同向", kdj_support), ("道氏/笔结构同向", structure_support),
        ]
        passed = sum(ok for _, ok in confirmations)
        evidence = "、".join(name for name, ok in confirmations if ok) or "无"
        missing = "、".join(name for name, ok in confirmations if not ok) or "无"
        if not ma5_10_confirmed:
            cross_label = f"假{recent_cross_name}风险高 / 等待 MA5/MA10 同向交叉确认"
        elif passed >= 6:
            cross_label = f"MA5/MA10 已确认的有效{recent_cross_name}候选"
        elif passed >= 4:
            cross_label = "交叉有效性待确认"
        else:
            cross_label = "假交叉/震荡交叉风险高"
        trend_change = (
            "同级别趋势证据也同步，才可作为顺势延续证据；仍须等下一笔/关键位确认。"
            if structure_support and ma_support else
            "它与当前更大结构或均线环境冲突：即使交叉继续有效，也先按反弹/回调腿处理，不等同趋势反转。"
        )
        cross_assessment = (
            f"交叉真伪（以 MA5/MA10 为核心）：最近一次 MACD {recent_cross_name}在 {cross_age} 根前；{cross_label}（{passed}/7）。"
            f"{ma5_10_text}。已具备：{evidence}；缺少：{missing}。{trend_change}"
        )
    atr_percent = float(last.atr14) / max(abs(float(last.close)), 1e-9) * 100
    atr_detail = f"ATR(14)={_fmt(float(last.atr14))}，约为当前价格的 {atr_percent:.2f}%。ATR 衡量近 14 根 K 线的平均真实波动，不判断涨跌；它用于检查止损是否小到会被正常波动扫掉、以及按固定风险金额调整仓位。"

    # A transparent, repeatable bridge to the supplied dynamics material.  It
    # is intentionally a proxy rather than the author's full recursive model:
    # the latter requires discretionary multi-level segmentation and a custom
    # force indicator that is not available in the downloaded OHLC files.
    def force_proxy(stroke: dict | None) -> dict | None:
        if not stroke:
            return None
        start_i, end_i = stroke["start"]["index"], stroke["end"]["index"]
        period = max(1, end_i - start_i)
        standard = abs(float(stroke["end"]["price"]) - float(stroke["start"]["price"]))
        segment = work.iloc[start_i:end_i + 1]
        changes = segment.close.diff().fillna(0.0)
        resistance = float((-changes).clip(lower=0).sum()) if stroke["direction"] == "up" else float(changes.clip(lower=0).sum())
        resistance_ratio = resistance / max(standard, 1e-9)
        return {
            "direction": stroke["direction"], "standard": standard, "period": period,
            "sequence_quality_proxy": standard * period,
            "average_proxy": standard / period,
            "resistance_ratio": resistance_ratio,
            "adjusted_average_proxy": standard / (period * (1 + resistance_ratio)),
        }

    latest_force = force_proxy(last_stroke)
    previous_force = force_proxy(same_direction[-2]) if len(same_direction) >= 2 else None
    if latest_force and previous_force:
        if latest_force["adjusted_average_proxy"] > previous_force["adjusted_average_proxy"]:
            force_compare = "后段的可复算平均推进代理高于前一同向段，当前延伸效率没有因内部反向波动而明显恶化。"
        else:
            force_compare = "后段的可复算平均推进代理低于前一同向段，说明同样方向的位移更慢或内部反向阻力更大；它是力度衰减候选，仍须配合背驰、回驰或破位。"
    elif latest_force:
        force_compare = "当前只有一段可比同向笔；先记录其空间、周期与内部反向波动，等待下一段同向走势后才比较力度。"
    else:
        force_compare = "规则化笔不足，尚不能建立力度比较对象。"
    zone_quality_proxy = None
    if len(strokes) >= 3:
        zone_quality_proxy = sum(
            abs(float(s["end"]["price"]) - float(s["start"]["price"])) * max(1, s["end"]["index"] - s["start"]["index"])
            for s in strokes[-3:]
        )
    dynamics = {
        "force": latest_force,
        "previous_force": previous_force,
        "comparison": force_compare,
        "center_quality_proxy": zone_quality_proxy,
        "center_state": retrace,
        "note": "标准力度=一笔价格空间；平均推进代理=空间÷K线周期，并用内部逆向收盘波动作阻力修正。资料原式还要求递归计算反向序列质量与中枢质量；本工具未把该代理包装为原作者完整指标或胜率模型。",
    }

    high_30, low_30 = float(recent.high.max()), float(recent.low.min())
    bar_range = max(float(last.high - last.low), 1e-9)
    body_ratio = abs(float(last.close - last.open)) / bar_range
    close_location = (float(last.close) - float(last.low)) / bar_range
    upper_wick = (float(last.high) - max(float(last.open), float(last.close))) / bar_range
    lower_wick = (min(float(last.open), float(last.close)) - float(last.low)) / bar_range
    last_five = work.iloc[-5:]
    bull_closes = int((last_five.close > last_five.open).sum())
    bear_closes = int((last_five.close < last_five.open).sum())
    overlap_count = int(((last_five.low.iloc[1:].to_numpy() <= last_five.high.iloc[:-1].to_numpy()) & (last_five.high.iloc[1:].to_numpy() >= last_five.low.iloc[:-1].to_numpy())).sum())
    inside_bar = bool(last.high <= previous.high and last.low >= previous.low)
    outside_bar = bool(last.high >= previous.high and last.low <= previous.low)
    last_three = work.iloc[-3:]
    bull_micro_channel = bool((last_three.low.diff().iloc[1:] >= 0).all() and (last_three.high.diff().iloc[1:] >= 0).all())
    bear_micro_channel = bool((last_three.low.diff().iloc[1:] <= 0).all() and (last_three.high.diff().iloc[1:] <= 0).all())
    prior_high, prior_low = float(work.iloc[-31:-1].high.max()), float(work.iloc[-31:-1].low.min())
    range_atr = (high_30 - low_30) / max(float(last.atr14), 1e-9)
    bar_name = "多头趋势棒" if last.close > last.open and body_ratio >= 0.6 else "空头趋势棒" if last.close < last.open and body_ratio >= 0.6 else "犹豫/重叠棒"
    if last.close > prior_high:
        pa_environment = "向上突破前 30 根价格范围"
        entry_signal = "多头触发候选"
    elif last.close < prior_low:
        pa_environment = "向下跌破前 30 根价格范围"
        entry_signal = "空头触发候选"
    elif range_atr <= 6:
        pa_environment = "窄幅交易区间/压缩环境"
        entry_signal = "无触发"
    else:
        pa_environment = "宽幅区间或通道中的修复段"
        entry_signal = "无触发"

    zone_location = "尚无三笔重叠中枢候选"
    if zone:
        zone_low, zone_high = zone
        if last.close > zone_high:
            zone_location = f"价格已在中枢上沿 {_fmt(zone_high)} 上方；这是向上离开，需用回踩不收回中枢来验证"
        elif last.close < zone_low:
            zone_location = f"价格已在中枢下沿 {_fmt(zone_low)} 下方；这是向下离开，需用反抽不回中枢来验证"
        else:
            zone_location = f"价格仍在中枢 {_fmt(zone_low)}–{_fmt(zone_high)} 内；中部通常没有良好盈亏比"
    signal_text = (
        f"最新 K 线为{bar_name}：实体占全幅 {body_ratio:.0%}，收盘位于本根区间 {close_location:.0%} 处，"
        f"上/下影线约 {upper_wick:.0%}/{lower_wick:.0%}。近 5 根多/空实体为 {bull_closes}/{bear_closes}；"
        f"形态标记：{'内包棒（先等母棒两侧突破）' if inside_bar else '外包棒（先辨别是否吞没后跟进）' if outside_bar else '无内/外包棒'}。"
        "单根棒只提供触发质量，不能单独改变趋势判断。"
    )
    if overlap_count >= 3:
        pa_order_flow = "最近 5 根中至少 3 组相邻 K 线重叠，订单流更接近双向拍卖：突破的首根常失败，优先等边缘拒绝、收回或突破后的首次回测。"
    elif bull_micro_channel:
        pa_order_flow = "最近三根形成微型多头通道（高低点同步抬高）；若它发生在更大级别空头背景，只视为反弹腿，重点防守最近微型更高低点。"
    elif bear_micro_channel:
        pa_order_flow = "最近三根形成微型空头通道（高低点同步降低）；若它发生在更大级别多头背景，只视为回调腿，重点防守最近微型更低高点。"
    else:
        pa_order_flow = "最近几根没有稳定的微型通道，双方控制权尚未连续化；不要把一根较长 K 线直接翻译为趋势反转。"
    if active_up:
        second_entry = (
            "向上二次入场的观察法：第一次上冲后若出现两次向下试探，第二次不再创新低或在底分型/中枢上沿/MA60 上方被拒绝，"
            "再由强多头信号棒向上突破前一根高点，才记为 High 2 / 微型更高低点候选；当前没有该完整序列时只等，不追第一根。"
        )
    else:
        second_entry = (
            "向下二次入场的观察法：第一次下探后若出现两次向上反抽，第二次不再创新高或在顶分型/中枢下沿/MA60 下方受阻，"
            "再由强空头信号棒跌破前一根低点，才记为 Low 2 / 微型更低高点候选；当前没有该完整序列时只等，不追第一根。"
        )
    if direction == "空" and latest and latest["kind"] == "bottom":
        pa_path = (
            f"反转/反弹路径：已确认底分型 {_fmt(latest['price'])} 后，当前先按下跌背景中的反弹尝试读。"
            f"若日线继续收在中枢上沿 {_fmt(zone_high) if zone else high_30} 之上，回踩不重新进入中枢，"
            "并由 60m 形成更高低点、15m/5m 再向上突破信号棒，可把它升级为可执行的向上一笔候选；"
            f"若日线重新收回中枢或跌破底分型 {_fmt(latest['price'])}，该反弹/向上一笔候选失效。"
        )
    elif direction == "多" and latest and latest["kind"] == "top":
        pa_path = (
            f"回调路径：顶分型 {_fmt(latest['price'])} 后先观察回踩。若守住中枢下沿/最近更高低点，"
            "并由 60m、15m 出现向上突破和跟进，才是顺势恢复；若收盘跌回关键低点并出现失败突破，则取消多头预案。"
        )
    else:
        pa_path = (
            f"交易路径：{zone_location}。有效突破要求关键位外收盘、下一根不立刻收回，并优先等第一次回测；"
            "若刺破后回到原范围，再突破失败棒另一端，才把它视作失败突破的反向条件。"
        )
    price_action_items = [
        f"环境：{pa_environment}；近 30 根高/低 {_fmt(low_30)}–{_fmt(high_30)}，宽度约 {range_atr:.1f} ATR。价格行为先问“趋势、通道还是区间”，再讨论形态。",
        signal_text,
        f"订单流/微观结构：{pa_order_flow}",
        f"位置：{zone_location}；AMA={_fmt(float(last.ama))}，收盘 {_fmt(float(last.close))}。关键位是区域而非一条精确线，应用收盘与后续跟进判断是否被接受。",
        pa_path,
        second_entry,
        "执行纪律：不在区间中部追单；趋势棒必须有位置和跟进，吞没/针线/内包棒要结合前高低、AMA、中枢边缘或回撤位。止损放在结构被证伪处并留出 ATR 正常波动空间。",
    ]
    price_action = "价格行为：" + "；".join([pa_environment, zone_location, "等待收盘、跟进与回测确认，不把单根 K 线当预测"])

    if len(strokes) >= 2:
        impulse = strokes[-1]
        low, high = impulse["low"], impulse["high"]
        fib_values = [high - (high - low) * x for x in (0.382, 0.5, 0.618)] if impulse["direction"] == "up" else [low + (high - low) * x for x in (0.382, 0.5, 0.618)]
        fib = "本笔的 38.2%/50%/61.8% 回撤参考为 " + " / ".join(_fmt(x) for x in fib_values) + "。仅当它与中枢边缘、前高低点或分型重合时，才作为候选支撑/阻力。"
    else:
        fib = "笔数不足，无法以最近完成笔绘制客观回撤参考。"
    bars_from_major = len(work) - 1 - (latest["index"] if latest else len(work) - 1)
    gann = f"江恩观察：距最近确认分型约 {bars_from_major} 根 {TF_NAMES.get(timeframe, timeframe)} K 线；可关注 8/13/21/34/55 根时间窗口是否恰好与支撑阻力、分型或突破共振。时间计数单独不构成买卖点，因尚未通过独立稳健回测。"

    def pivot_pair(name: str, values: list[dict], relation: str) -> str:
        if len(values) < 2:
            return f"{name}分型不足两个，暂不能比较高低点。"
        return f"最近两个{name}分型：{values[-2]['time']} 的 {_fmt(values[-2]['price'])} → {values[-1]['time']} 的 {_fmt(values[-1]['price'])}，属于{relation}。"

    active_candidate_direction = None
    if direction == "空" and latest and latest["kind"] == "top":
        phase = "下降趋势背景下，最近反弹上升笔已完成；等待新的下跌笔确认"
        position_items = [
            f"反弹笔：{_fmt(last_stroke['start']['price'])} → {_fmt(last_stroke['end']['price'])}，终点是已确认顶分型 {_fmt(latest['price'])}。它是下跌背景中的反弹，不自动构成反转。",
            f"当前收盘 {_fmt(float(last.close))} 仍低于该顶分型；下一步要看价格是否跌破最近有效底部 {_fmt(bottoms[-1]['price']) if bottoms else '—'}，并形成新的底分型，才确认下跌笔重新展开。",
            f"若日线收盘有效站上 {_fmt(latest['price'])}，并且后续顶分型高于前一顶，则“顶分型降低”的空头证据被破坏，应撤销顺势做空预案并重新判定。",
        ]
    elif direction == "空" and latest and latest["kind"] == "bottom":
        zone_top = _fmt(zone[1]) if zone else _fmt(high_30)
        zone_bottom = _fmt(zone[0]) if zone else _fmt(low_30)
        macd_up = last.dif > last.dea and hist_expand_up
        active_candidate_direction = "多"
        phase = "下跌趋势背景下：底分型已确认，上一段下跌笔结束；新上升笔正在形成（尚未出现确认顶分型）"
        position_items = [
            f"已完成的下跌笔：{_fmt(last_stroke['start']['price'])} → {_fmt(last_stroke['end']['price'])}，终点是已确认底分型 {_fmt(latest['price'])}。底分型有右侧 K 线确认，所以它确实结束了这一下跌笔。",
            f"向上一笔可以从该底分型开始“形成中”；当前{'已' if macd_up else '尚未'}同时出现日线 DIF 高于 DEA 且柱体向上扩张。它支持反弹/向上一笔候选，不等于上升笔已经完成——完成仍需未来出现可确认的顶分型。",
            f"把候选升级为战术多头的条件：日线收盘守在 {zone_top} 上方，回踩不重新收回中枢 {zone_bottom}–{zone_top}；再看 60m 出现更高低点，15m/5m 以向上突破和跟进触发。这样是在区间套中用小止损验证，而不是仅凭金叉猜反转。",
            f"失效分层：日线收回中枢上沿 {zone_top} 下方，说明向上离开尚未确认；若再跌破底分型 {_fmt(latest['price'])}，该向上一笔候选失效，才恢复顺势空头的等待逻辑。",
        ]
    elif direction == "多" and latest and latest["kind"] == "bottom":
        active_candidate_direction = "多"
        phase = "上升趋势背景下，最近回调下跌笔已完成；等待新的上升笔确认"
        position_items = [
            f"回调笔：{_fmt(last_stroke['start']['price'])} → {_fmt(last_stroke['end']['price'])}，终点为已确认底分型 {_fmt(latest['price'])}。",
            f"当前收盘 {_fmt(float(last.close))} 高于该底分型；下一步观察是否突破最近有效顶部 {_fmt(tops[-1]['price']) if tops else '—'}，以确认上升笔恢复。",
            "若价格有效跌破该底分型并形成更低底，则取消顺势做多预案，重新评估日线结构。",
        ]
    elif direction == "多" and latest and latest["kind"] == "top":
        active_candidate_direction = "空"
        phase = "上升趋势背景下，最近上升笔已完成；不在高位追多，等待回调后再找多点"
        position_items = [
            f"最近完成上升笔：{_fmt(last_stroke['start']['price'])} → {_fmt(last_stroke['end']['price'])}，终点为已确认顶分型 {_fmt(latest['price'])}。",
            "上升笔末端容易出现 MACD 死叉和小级别回调；这首先是减速信号，不是直接反手做空理由。",
            "等待中级别回调在支撑区止跌，再由小级别底分型/向上突破确认后寻找多点。",
        ]
    else:
        phase = "震荡结构，等待方向选择" if direction == "震荡" else ("下跌趋势中的动力修复" if direction == "空" else "上涨趋势中的动力修复")
        position_items = [fractal_text, chan_stroke, "当前没有足够的已确认笔结构来给出更精确的中继判断；以区间边缘和下级别触发为准。"]

    macd_probability = (
        macd_cycle_probability(df, timeframe, probability_data_dir)
        if include_probability else {"available": False, "reason": "商品大盘联图不重复计算概率库。"}
    )
    if macd_probability.get("available"):
        probability_summary = (
            f"历史条件样本：{macd_probability['sample_n']} 段（完整历史同色段 {macd_probability['history_legs']} 段）。"
            f"当前连续 {macd_probability['current_age']} 根{macd_probability['colour']}，柱高 |MACD|/ATR={macd_probability['current_height']:.4f}，"
            f"处于去极值后历史 {macd_probability['height_percentile']:.1f}% 分位；柱龄处于历史 {macd_probability['age_percentile']:.1f}% 分位。"
            f"最常见的剩余同色柱为 {macd_probability['mode_remaining']} 根（样本占 {macd_probability['mode_share']:.1%}），"
            f"中位数 {macd_probability['median_remaining']} 根；75% 样本不超过 {macd_probability['q75_remaining']} 根后出现{macd_probability['next_cross']}。"
        )
        if macd_probability["at_leg_peak"]:
            peak_text = (
                f"当前是本轮迄今最高柱；条件样本中最终不会再超过当前柱高的比例为 {macd_probability['peak_probability']:.1%}。"
                "这是本轮柱峰已出现的条件频率，不是顶部/底部概率。"
            )
        else:
            peak_text = "本轮此前已出现更高同色柱，因此当前柱不是本轮最高柱；不做“最高柱”概率推断。"
        probability_items = [probability_summary, peak_text, macd_probability["method"]]
    else:
        probability_items = [f"历史 MACD 条件概率暂不可用：{macd_probability.get('reason', '数据不足')}。"]

    trend_items = [
        f"均线位置：收盘 {_fmt(float(last.close))}；AMA={_fmt(float(last.ama))}；MA21={_fmt(float(last.ma21))}；MA55={_fmt(float(last.ma55))}；MA60={_fmt(float(last.ma60))}；MA55 最近 5 根变化 {_fmt(ma_slope)}。",
        pivot_pair("顶", tops, "降低" if lower_highs else "抬高" if higher_highs else "未形成明确高低关系"),
        pivot_pair("底", bottoms, "降低" if lower_lows else "抬高" if higher_lows else "未形成明确高低关系"),
        f"结论：{dow}",
    ]
    structure_blocks = [
        {"title": "① 趋势背景：为什么判为" + ("下降" if direction == "空" else "上升" if direction == "多" else "震荡") + "结构", "items": trend_items},
        {"title": "② 当前位于哪一段：" + phase, "items": position_items},
        {"title": "③ 缠论/素论：分型、笔、中枢、离开与回驰", "items": [fractal_text, chan_stroke, chan_zone, retrace]},
        {"title": "④ 素论动力：背驰、持续背离、逆向过程与 MACD 零轴", "items": [divergence, continuous_divergence, inverse_cycle, zero_axis]},
        {"title": "⑤ 素论执行：中枢柱体比较、六零线、回驰与逆驰分层", "items": su_dynamics_items},
        {"title": "⑥ 价格行为：环境、信号棒、突破/失败与执行路径", "items": price_action_items},
        {"title": "⑦ 执行指标：MACD 收口、金叉/死叉真伪、KDJ 与 ATR", "items": [compression, macd, cross_assessment, kdj, atr_detail, "结论只有在收盘后成立；未收盘的分型、突破和 MACD/KDJ 交叉都不作为执行依据。"]},
        {"title": "⑧ 缠邦式 AMA 过滤：大盘/本级别环境 → 类一买卖 → 类二买卖", "items": [ama_context, "先看更大级别是否同向，再看本级别价格到 AMA 或中枢边缘是否受阻/守住，最后让更小级别的分型、笔和 MACD 给出触发。AMA 下方反弹并不自动是空点；AMA 上方回踩并不自动是多点。", "类一买/卖是第一次结构化转折候选；类二买/卖要求第一次反向笔后出现回抽/回踩失败，并形成更高底/更低顶。页面只会描述已满足或待满足的条件，不把“类”字当成已成交信号。"]},
        {"title": "⑨ 缠论动力学：走势力度、中枢质量与吸引域（可复算代理）", "items": [force_compare, dynamics["note"], f"中枢三笔质量代理：{_fmt(zone_quality_proxy) if zone_quality_proxy is not None else '—'}。数值越大只表示该三笔在空间×周期上的占用更大，不代表价格必然被吸回。", retrace]},
        {"title": "⑩ MACD 历史条件概率：柱龄、收口、交叉与后续跟进", "items": probability_items},
    ]
    structure = phase
    chart_start = max(0, len(work) - 140)
    chart_work = work.iloc[chart_start:]
    chart_strokes = [
        {
            "from_i": stroke["start"]["index"] - chart_start, "from_p": round(stroke["start"]["price"], 4),
            "to_i": stroke["end"]["index"] - chart_start, "to_p": round(stroke["end"]["price"], 4),
            "direction": stroke["direction"],
        }
        for stroke in strokes
        if stroke["start"]["index"] >= chart_start and stroke["end"]["index"] >= chart_start
    ]
    chart_strokes = chart_strokes[-12:]
    chart_zones = []
    for index in range(2, len(strokes)):
        trio = strokes[index - 2:index + 1]
        overlap_low, overlap_high = max(x["low"] for x in trio), min(x["high"] for x in trio)
        if overlap_low <= overlap_high and trio[-1]["end"]["index"] >= chart_start:
            chart_zones.append({
                "from_i": max(0, trio[0]["start"]["index"] - chart_start),
                "to_i": trio[-1]["end"]["index"] - chart_start,
                "low": round(overlap_low, 4), "high": round(overlap_high, 4),
            })
    chart_zones = chart_zones[-4:]
    chart_fractals = [
        {"i": point["index"] - chart_start, "kind": point["kind"], "price": round(point["price"], 4)}
        for point in points if point["index"] >= chart_start
    ]
    chart_bars = [
        {
            "t": str(row.timestamp), "o": round(float(row.open), 4), "h": round(float(row.high), 4),
            "l": round(float(row.low), 4), "c": round(float(row.close), 4),
            "ma21": round(float(row.ma21), 4), "ma55": round(float(row.ma55), 4),
            "ma60": round(float(row.ma60), 4), "ama": round(float(row.ama), 4),
            # Tongdaxin's displayed MACD column is the conventional
            # 2 × (DIF - DEA).  Internal diagnostics retain the unscaled
            # difference so their ATR-normalised historical comparisons do
            # not change; the chart alone uses the platform display scale.
            "dif": round(float(row.dif), 4), "dea": round(float(row.dea), 4), "hist": round(float(row.hist * 2), 4),
        }
        for row in chart_work.itertuples(index=False)
    ]
    return {
        "timeframe": timeframe,
        "label": TF_NAMES.get(timeframe, timeframe),
        "cutoff": str(last.timestamp),
        "direction": direction,
        "active_candidate_direction": active_candidate_direction,
        "latest_fractal_kind": latest["kind"] if latest else None,
        "latest_fractal_price": round(float(latest["price"]), 4) if latest else None,
        "structure": structure,
        "structure_blocks": structure_blocks,
        "dow": dow,
        "chan": f"{fractal_text} {chan_stroke} {chan_zone} {retrace}",
        "macd": macd,
        "macd_probability": macd_probability,
        "macd_detail": {"compression": compression, "zero_axis": zero_axis, "divergence": divergence, "continuous_divergence": continuous_divergence, "inverse_cycle": inverse_cycle, "cross_assessment": cross_assessment},
        "kdj": kdj,
        "atr_detail": atr_detail,
        "ama_context": ama_context,
        "ama": round(float(last.ama), 4),
        "ma60": round(float(last.ma60), 4),
        "dynamics": dynamics,
        "retrace": retrace,
        "price_action": price_action,
        "fibonacci": fib,
        "gann": gann,
        "entry_signal": entry_signal,
        "last_close": round(float(last.close), 4),
        "support": round(low_30, 4),
        "resistance": round(high_30, 4),
        "atr": float(last.atr14),
        "last_low": float(last.low),
        "last_high": float(last.high),
        "recent_stop_high": float(work.high.tail(10).max()),
        "recent_stop_low": float(work.low.tail(10).min()),
        "zone": [round(zone[0], 4), round(zone[1], 4)] if zone else None,
        "chart": {"bars": chart_bars, "fractals": chart_fractals, "strokes": chart_strokes, "zones": chart_zones},
        "macd_numbers": {"dif": round(float(last.dif), 4), "dea": round(float(last.dea), 4), "hist_norm": round(float(last.hist_norm), 4)},
        "indicator_numbers": {
            "hist_norm": round(compression_value, 4),
            "macd_cross": "金叉" if cross_up else "死叉" if cross_down else "无新交叉",
            "zero_side": zero_side,
            "kdj_k": round(float(last.kdj_k), 2), "kdj_d": round(float(last.kdj_d), 2), "kdj_j": round(float(last.kdj_j), 2),
            "kdj_cross": "金叉" if k_cross_up else "死叉" if k_cross_down else "无新交叉",
            "divergence": divergence_state,
            "atr": round(float(last.atr14), 4),
        },
    }

"""Options-course MACD cycle extensions for existing Structure Lab reports.

The input is the original rule-engine report.  This module does not alter its
Chan/Su/ChanBang calculations and never deletes or rewrites market data.
All pattern labels are mechanical candidates, not win-rate claims.
"""

from copy import deepcopy
from statistics import median
from typing import Any

SOURCE_NOTE = "依据用户所给《期权实战营》AI 生成图文笔记提炼；不是公众号原文逐字稿。六循环见 PDF 28–49、171–189 页，风洞/推土机/纠错见 5–27 页。"
PROXY_NOTE = "超买超卖以交叉前相邻同色柱段的 DIF 极值作相对代理；1/2 以交叉时 DIF 到零轴的修复进度作代理，并结合 21 线。W/M、A/V、持续与不规则背离均为规则候选，需人工看图复核。"


def _f(value: Any) -> float | None:
    try:
        value = float(value)
        return value if value == value and abs(value) != float("inf") else None
    except (TypeError, ValueError):
        return None


def _bars(level: dict) -> list[dict]:
    raw = level.get("chart", {}).get("bars", [])
    bars: list[dict] = []
    for source in raw:
        bar = {key: _f(source.get(key, source.get(short))) for key, short in (("open", "o"), ("high", "h"), ("low", "l"), ("close", "c"), ("dif", "dif"), ("dea", "dea"), ("hist", "hist"), ("ma21", "ma21"), ("ma55", "ma55"))}
        if any(bar.get(key) is None for key in ("high", "low", "close", "dif", "dea", "hist")):
            continue
        bar["time"] = str(source.get("time", source.get("t", "—")))
        bars.append(bar)
    closes = [row["close"] for row in bars]
    for period in (5, 13):
        for index, row in enumerate(bars):
            row[f"ma{period}"] = sum(closes[index - period + 1:index + 1]) / period if index >= period - 1 else None
    return bars


def _crosses(bars: list[dict]) -> list[dict]:
    result = []
    for index in range(1, len(bars)):
        before, now = bars[index - 1], bars[index]
        kind = "金叉" if before["dif"] <= before["dea"] and now["dif"] > now["dea"] else "死叉" if before["dif"] >= before["dea"] and now["dif"] < now["dea"] else None
        if not kind:
            continue
        sign = -1 if kind == "金叉" else 1
        cursor = index - 1
        extremes = []
        while cursor >= 0 and bars[cursor]["hist"] * sign >= 0:
            extremes.append(bars[cursor]["dif"] * sign)
            cursor -= 1
        reference = max(extremes) if extremes else None
        result.append({"index": index, "kind": kind, "time": now["time"], "dif": now["dif"], "dea": now["dea"], "reference": reference})
    return result


def _half(bars: list[dict], crosses: list[dict]) -> dict:
    if not crosses:
        return {"state": "待确认", "text": "样本内没有可核对的新交叉。", "passed": False, "progress": None}
    cross = crosses[-1]
    reference = cross["reference"]
    if not reference or abs(cross["dif"]) < 1e-12:
        return {"state": "待确认", "text": f"{cross['kind']}缺少交叉前同色柱段，1/2 暂不判定。", "passed": False, "progress": None, "cross": cross}
    progress = (bars[-1]["dif"] - cross["dif"]) / (0 - cross["dif"])
    passed = progress >= 0.5
    return {"state": "已过 1/2" if passed else "未过 1/2", "text": f"{cross['time']} {cross['kind']}后，DIF 向零轴修复约 {progress * 100:.0f}%；这是指标相对位置，不是价格腰斩。", "passed": passed, "progress": round(progress, 4), "cross": cross}


def _pivots(bars: list[dict], kind: str) -> list[dict]:
    points = []
    for index in range(2, len(bars) - 2):
        window = bars[index - 2:index + 3]
        price = bars[index]["high" if kind == "top" else "low"]
        values = [row["high" if kind == "top" else "low"] for row in window]
        if (kind == "top" and price >= max(values)) or (kind == "bottom" and price <= min(values)):
            if points and index - points[-1]["index"] < 3:
                if (kind == "top" and price > points[-1]["price"]) or (kind == "bottom" and price < points[-1]["price"]):
                    points[-1] = {"index": index, "price": price, "dif": bars[index]["dif"], "time": bars[index]["time"]}
                continue
            points.append({"index": index, "price": price, "dif": bars[index]["dif"], "time": bars[index]["time"]})
    return points


def _divergence(bars: list[dict]) -> dict:
    events = []
    irregular = None
    latest = None
    for kind in ("top", "bottom"):
        points = _pivots(bars, kind)
        for previous, current in zip(points, points[1:]):
            standard = current["price"] > previous["price"] and current["dif"] < previous["dif"] if kind == "top" else current["price"] < previous["price"] and current["dif"] > previous["dif"]
            non_extreme = current["price"] <= previous["price"] and current["dif"] <= previous["dif"] if kind == "top" else current["price"] >= previous["price"] and current["dif"] >= previous["dif"]
            if standard:
                event = {"kind": kind, "index": current["index"], "time": current["time"], "text": f"{current['time']} {'顶' if kind == 'top' else '底'}背离候选：价格创{'高' if kind == 'top' else '低'}，DIF 未同步。"}
                events.append(event)
                latest = event
            if non_extreme:
                irregular = {"kind": kind, "index": current["index"], "time": current["time"], "text": f"{current['time']} 不规则{'顶' if kind == 'top' else '底'}背离候选：价格与 DIF 均未再创新{'高' if kind == 'top' else '低'}。"}
    events.sort(key=lambda item: item["index"])
    consecutive = 0
    if events:
        last_kind = events[-1]["kind"]
        for event in reversed(events):
            if event["kind"] != last_kind:
                break
            consecutive += 1
    return {"events": events, "latest": latest, "continuous_count": consecutive, "irregular": irregular}


def _double_pattern(bars: list[dict]) -> dict:
    for kind in ("bottom", "top"):
        points = _pivots(bars, kind)[-2:]
        if len(points) < 2:
            continue
        first, second = points
        average = (abs(first["price"]) + abs(second["price"])) / 2
        if not average or abs(first["price"] - second["price"]) / average > 0.02:
            continue
        segment = bars[first["index"]:second["index"] + 1]
        neckline = max(row["high"] for row in segment) if kind == "bottom" else min(row["low"] for row in segment)
        confirmed = bars[-1]["close"] > neckline if kind == "bottom" else bars[-1]["close"] < neckline
        return {"kind": kind, "confirmed": confirmed, "text": f"{'W 底' if kind == 'bottom' else 'M 顶'}{'候选，颈线已越过' if confirmed else '候选，尚未越过颈线'}；两点价差在 2% 规则容差内。"}
    return {"kind": None, "confirmed": False, "text": "等待 W/M 或背离结构确认"}


def _shape(bars: list[dict], desired: str) -> bool:
    sample = bars[-36:]
    if len(sample) < 16:
        return False
    values = [row["close"] for row in sample]
    start, end = sum(values[:3]) / 3, sum(values[-3:]) / 3
    if desired == "V":
        extreme = min(values)
        position = values.index(extreme)
        return 3 <= position <= len(values) - 4 and start > extreme and end > extreme + (start - extreme) * 0.5
    extreme = max(values)
    position = values.index(extreme)
    return 3 <= position <= len(values) - 4 and start < extreme and end < extreme - (extreme - start) * 0.5


def _trend(bars: list[dict], offset: int = 0) -> dict:
    end = len(bars) - offset
    if end < 60:
        return {"direction": None, "sustained": False, "text": "均线样本不足"}
    now, before = bars[end - 1], bars[end - 6]
    keys = ("ma5", "ma13", "ma21", "ma55")
    if any(now.get(key) is None or before.get(key) is None for key in keys):
        return {"direction": None, "sustained": False, "text": "均线样本不足"}
    values = [now[key] for key in keys]
    rising = all(values[index] > values[index + 1] for index in range(3)) and all(now[key] > before[key] for key in keys)
    falling = all(values[index] < values[index + 1] for index in range(3)) and all(now[key] < before[key] for key in keys)
    direction = "up" if rising else "down" if falling else None
    return {"direction": direction, "sustained": bool(direction), "text": "5/13/21/55 多头且同步向上" if rising else "5/13/21/55 空头且同步向下" if falling else "四均线尚未同向发散"}


def _wind(bars: list[dict], crosses: list[dict]) -> dict:
    if len(crosses) < 2:
        return {"state": "待确认", "text": "交叉序列不足，未识别风洞。"}
    previous, latest = crosses[-2], crosses[-1]
    age = len(bars) - 1 - latest["index"]
    short = previous["kind"] == "金叉" and previous["dif"] > 0 and previous["dea"] > 0 and latest["kind"] == "死叉"
    long = previous["kind"] == "死叉" and previous["dif"] < 0 and previous["dea"] < 0 and latest["kind"] == "金叉"
    if short:
        formed = bars[-1]["dif"] < 0 and age <= 45
        return {"state": "已联动" if formed else "候选", "kind": "空头风洞", "text": f"水上金叉失败后再次死叉，{'DIF 已下零轴' if formed else '等待 DIF 下零轴'}。"}
    if long:
        formed = bars[-1]["dif"] > 0 and age <= 45
        return {"state": "已联动" if formed else "候选", "kind": "多头风洞", "text": f"水下死叉失败后再次金叉，{'DIF 已上零轴' if formed else '等待 DIF 上零轴'}。"}
    return {"state": "待确认", "text": "最近交叉序列未满足风洞前提。"}


def _bulldozer(bars: list[dict], trend: dict, crosses: list[dict]) -> dict:
    if len(bars) < 60:
        return {"state": "待确认", "text": "推土机样本不足。"}
    keys = ("ma5", "ma13", "ma21", "ma55")
    sample = bars[-30:]
    spreads = [(max(row[key] for key in keys) - min(row[key] for key in keys)) / row["close"] for row in sample if all(row.get(key) is not None for key in keys) and row["close"]]
    glued = bool(spreads) and min(spreads) <= 0.015
    expanding = bool(spreads) and spreads[-1] > min(spreads) * 1.15
    direction = trend["direction"]
    segments = [bars[index:index + 7] for index in range(len(bars) - 21, len(bars), 7)]
    highs = [max(row["high"] for row in segment) for segment in segments]
    lows = [min(row["low"] for row in segment) for segment in segments]
    progressing = direction == "up" and all(highs[index] < highs[index + 1] and lows[index] < lows[index + 1] for index in range(2)) or direction == "down" and all(highs[index] > highs[index + 1] and lows[index] > lows[index + 1] for index in range(2))
    if direction and glued and expanding:
        ma21_turned = bars[-1]["ma21"] < bars[-6]["ma21"] if direction == "up" else bars[-1]["ma21"] > bars[-6]["ma21"]
        ma55_turned = bars[-1]["ma55"] < bars[-6]["ma55"] if direction == "up" else bars[-1]["ma55"] > bars[-6]["ma55"]
        text = f"均线曾粘合后{('向上' if direction == 'up' else '向下')}发散，三段高低点{'同步递进' if progressing else '尚未同步递进'}；"
        text += "21 线已拐头，降至中性复核。" if ma21_turned else "55 线已拐头，原趋势需重新判定。" if ma55_turned else "21/55 尚未同步破坏，单次反向交叉不直接反手。"
        return {"state": "已联动" if progressing else "候选", "kind": "多头推土机" if direction == "up" else "空头推土机", "text": text}
    return {"state": "候选" if direction else "待确认", "text": "均线方向存在，但粘合后发散条件未齐。" if direction else "等待四均线粘合、发散与高低点递进共同确认。"}


def _true_cross(bars: list[dict], crosses: list[dict]) -> str:
    if not crosses:
        return "待定：没有近期交叉"
    cross = crosses[-1]
    age = len(bars) - 1 - cross["index"]
    if age > 8:
        return f"待定：最近{cross['kind']}已过去 {age} 根"
    now = bars[-1]
    aligned = now.get("ma5") is not None and now.get("ma13") is not None and ((cross["kind"] == "金叉" and now["ma5"] > now["ma13"] and now["hist"] > 0) or (cross["kind"] == "死叉" and now["ma5"] < now["ma13"] and now["hist"] < 0))
    return f"真{cross['kind']}候选：5/13 与 MACD 同向，仍需后续跟进" if aligned else f"{cross['kind']}待定：5/13 与 MACD 尚未同步"


def _level_context(level: dict) -> tuple[dict, dict]:
    bars = _bars(level)
    if len(bars) < 12:
        empty = {"timeframe": level["timeframe"], "label": level["label"], "zero_state": "样本不足", "cross_state": "样本不足", "ma_state": "样本不足", "overbought_oversold": "待确认", "half_position": "待确认", "true_cross": "待确认", "wind_tunnel": {"state": "待确认", "text": "样本不足"}, "bulldozer": {"state": "待确认", "text": "样本不足"}, "correction": "样本不足，不输出方向判断。"}
        return empty, {"bars": bars, "crosses": [], "half": {"passed": False}, "divergence": {"events": [], "continuous_count": 0}, "double": {"kind": None}, "trend": {"direction": None, "sustained": False}}
    crosses = _crosses(bars)
    half = _half(bars, crosses)
    divergence = _divergence(bars)
    double = _double_pattern(bars)
    trend = _trend(bars)
    wind = _wind(bars, crosses)
    bulldozer = _bulldozer(bars, trend, crosses)
    latest = bars[-1]
    cross_kind = crosses[-1]["kind"] if crosses else ("金叉状态" if latest["dif"] > latest["dea"] else "死叉状态")
    over = "待确认"
    if crosses and crosses[-1]["reference"]:
        cross = crosses[-1]
        deep = abs(cross["dif"]) >= cross["reference"] * 0.5
        over = ("超卖候选" if cross["kind"] == "金叉" else "超买候选") if deep else "未达到相对超买/超卖代理阈值"
    correction = f"纠错检查：{cross_kind}若被后续反向交叉证伪，或右侧跟进消失，立即撤销原预判；不得摊平。{wind['text']}"
    public = {
        "timeframe": level["timeframe"], "label": level["label"],
        "zero_state": f"DIF/DEA {'零上' if latest['dif'] > 0 and latest['dea'] > 0 else '零下' if latest['dif'] < 0 and latest['dea'] < 0 else '零轴附近/分居两侧'}",
        "cross_state": f"{cross_kind}；DIF {latest['dif']:.4g} / DEA {latest['dea']:.4g}",
        "ma_state": trend["text"], "overbought_oversold": over,
        "half_position": half["text"], "true_cross": _true_cross(bars, crosses),
        "wind_tunnel": wind, "bulldozer": bulldozer, "correction": correction,
    }
    return public, {"bars": bars, "crosses": crosses, "half": half, "divergence": divergence, "double": double, "trend": trend}


def _link_status(linked: bool, candidate: bool) -> str:
    return "已联动" if linked else "候选" if candidate else "待确认"


def _evaluate_cycle(cycle_id: str, higher: dict, lower: dict) -> dict:
    hb, lb = higher["bars"], lower["bars"]
    empty = {"status": "待确认", "evidence": "样本不足，等待结构确认。"}
    if len(hb) < 12 or len(lb) < 12:
        return empty
    hc = higher["crosses"][-1] if higher["crosses"] else None
    hnow, lnow = hb[-1], lb[-1]
    ld = lower["divergence"]

    def recent(event: dict | None, maximum_age: int = 45) -> bool:
        return bool(event and len(lb) - 1 - event["index"] <= maximum_age)

    if cycle_id == "1":
        up = hnow["dif"] > hnow["dea"]
        linked = (up and lnow["dif"] > 0 and lnow["dea"] > 0) or (not up and lnow["dif"] < 0 and lnow["dea"] < 0)
        return {"status": _link_status(linked, bool(hc)), "evidence": f"高级别{'金叉' if up else '死叉'}状态；低级别 DIF/DEA {'已上零轴' if lnow['dif'] > 0 and lnow['dea'] > 0 else '已下零轴' if lnow['dif'] < 0 and lnow['dea'] < 0 else '尚未同侧越零轴'}。"}
    if cycle_id == "2":
        event = ld["latest"]
        if not event:
            return empty
        up = hnow["dif"] > hnow["dea"]
        linked = recent(event) and ((event["kind"] == "bottom" and up) or (event["kind"] == "top" and not up))
        return {"status": _link_status(linked, True), "evidence": f"低级别{event['text']} 高级别当前{'金叉' if up else '死叉'}状态；背离时间{'在' if recent(event) else '超出'}近 45 根核对窗。"}
    if cycle_id == "3":
        if not hc:
            return empty
        required_over = "超买候选" if hc["kind"] == "死叉" else "超卖候选"
        over_ok = higher["public"]["overbought_oversold"] == required_over
        ma21 = hnow.get("ma21")
        ma21_not_passed = ma21 is not None and ((hc["kind"] == "死叉" and hnow["close"] >= ma21) or (hc["kind"] == "金叉" and hnow["close"] <= ma21))
        premise = over_ok and not higher["half"]["passed"] and ma21_not_passed
        desired = "V" if hc["kind"] == "死叉" else "A"
        shaped = _shape(lb, desired)
        return {"status": _link_status(premise and shaped, premise), "evidence": f"高级别{hc['kind']}；前提={required_over if over_ok else '超买/超卖待确认'}，{higher['half']['state']}，21 线{'未有效越过' if ma21_not_passed else '已越过或缺失'}；低级别 {desired} 型{'候选已出现' if shaped else '等待结构确认'}。"}
    if cycle_id == "4":
        if not hc or not higher["half"]["passed"]:
            return empty
        expected = "bottom" if hc["kind"] == "死叉" else "top"
        divergence = ld["latest"] and ld["latest"]["kind"] == expected and recent(ld["latest"])
        double = lower["double"]["kind"] == expected
        linked = bool(divergence or double)
        return {"status": _link_status(linked, True), "evidence": f"高级别{hc['kind']}且{higher['half']['state']}；低级别{'W 底/底背离' if expected == 'bottom' else 'M 顶/顶背离'}{'候选已出现' if linked else '等待结构确认'}。{lower['double']['text']}"}
    if cycle_id == "5":
        direction = higher["trend"]["direction"]
        zero_ok = direction == "up" and hnow["dif"] > 0 or direction == "down" and hnow["dif"] < 0
        expected = "top" if direction == "up" else "bottom"
        count = ld["continuous_count"] if ld["latest"] and ld["latest"]["kind"] == expected and recent(ld["latest"]) else 0
        linked = bool(direction and zero_ok and count >= 2)
        candidate = bool(direction and zero_ok) or count >= 2
        return {"status": _link_status(linked, candidate), "evidence": f"高级别{higher['trend']['text']}；低级别最近连续同向{'顶' if expected == 'top' else '底'}背离候选 {count} 次（近 45 根内至少 2 次才联动）。"}
    if not hc:
        return empty
    previous_trend = _trend(hb, len(hb) - hc["index"] + 1)
    direction = "up" if hc["kind"] == "死叉" else "down"
    zero_before = hc["dif"] > 0 if direction == "up" else hc["dif"] < 0
    irregular = ld["irregular"]
    expected = "top" if direction == "up" else "bottom"
    recent_hist = [abs(row["hist"]) for row in hb[-8:]]
    contracting = len(recent_hist) >= 6 and median(recent_hist[-3:]) < median(recent_hist[:3]) * 0.9
    irregular_ok = bool(irregular and irregular["kind"] == expected and recent(irregular))
    linked = bool(previous_trend["direction"] == direction and zero_before and contracting and irregular_ok)
    candidate = bool((previous_trend["direction"] == direction or contracting) and irregular_ok)
    evidence = irregular["text"] if irregular_ok else "低级别近 45 根内最后一次价格不再创新极值的不规则背离仍待确认"
    return {"status": _link_status(linked, candidate), "evidence": f"高级别持续走势={previous_trend['direction'] == direction}，收口={contracting}，最新交叉={hc['kind']}；{evidence}"}


CYCLE_DEFINITIONS = [
    ("1", "零轴传导", "大周期金叉，小周期上零轴；大周期死叉，小周期下零轴。", "28–30"),
    ("2", "背离共振", "小周期底背离需大周期金叉配合；小周期顶背离需大周期死叉配合。", "28–30"),
    ("3", "AV 反转", "先超买/超卖；大周期交叉不过 1/2 或 21 线，小周期观察 V 底/A 顶。", "28–49"),
    ("4", "过半修复", "大周期交叉后超过 1/2，小周期观察 W/M 或相应背离；越靠零轴越标准。", "171–176"),
    ("5", "油条 · 持续背离", "大周期持续上涨/下跌，小周期至少两次持续顶/底背离，重点是“不停”。", "176–181"),
    ("6", "茄子 · 不规则背离", "持续走势后收口并交叉；低级别最后一次价格也不再创新高/低。", "178–189"),
]


def build_options_macd(report: dict) -> dict:
    public_levels, contexts = [], []
    for level in report.get("levels", []):
        public, context = _level_context(level)
        public["public"] = public  # internal only; removed below
        context["public"] = public
        public_levels.append(public)
        contexts.append(context)
    cycles = []
    for cycle_id, title, original_rule, pages in CYCLE_DEFINITIONS:
        links = []
        for index in range(len(contexts) - 1):
            higher, lower = contexts[index], contexts[index + 1]
            result = _evaluate_cycle(cycle_id, higher, lower)
            links.append({"higher": higher["public"]["label"], "lower": lower["public"]["label"], **result})
        rank = {"已联动": 2, "候选": 1, "待确认": 0, "不适用": -1}
        best = max(links, key=lambda item: rank[item["status"]], default={"status": "不适用", "evidence": "缺少相邻级别。", "higher": "—", "lower": "—"})
        cycles.append({"id": cycle_id, "title": title, "original_rule": original_rule, "status": best["status"], "evidence": best["evidence"], "higher": best["higher"], "lower": best["lower"], "source_pages": pages, "links": links})
    for public in public_levels:
        public.pop("public", None)
    linked = sum(cycle["status"] == "已联动" for cycle in cycles)
    candidates = sum(cycle["status"] == "候选" for cycle in cycles)
    return {"source_note": SOURCE_NOTE, "proxy_note": PROXY_NOTE, "levels": public_levels, "cycles": cycles, "summary": f"六循环逐相邻级别核对：{linked} 条已联动、{candidates} 条候选、其余待确认。状态是规则匹配，不是胜率或收益预测。"}


def enrich_report(report: dict) -> dict:
    result = deepcopy(report)
    result["options_macd"] = build_options_macd(result)
    return result



import math
from typing import Any

import pandas as pd


MA_PRESETS = {
    "trend": {"label": "趋势 20 / 60 / 120", "periods": (20, 60, 120)},
    "swing": {"label": "波段 10 / 30 / 60", "periods": (10, 30, 60)},
    "agile": {"label": "灵敏 5 / 20 / 60", "periods": (5, 20, 60)},
}


def _number(value: Any) -> float | None:
    if value is None or pd.isna(value):
        return None
    result = float(value)
    return result if math.isfinite(result) else None


def _rounded(value: Any) -> float | None:
    number = _number(value)
    return round(number, 4) if number is not None else None


def enrich_ma_level(level: dict, frame: pd.DataFrame, periods: tuple[int, int, int]) -> None:
    """Attach a transparent SMA regime and matching chart series to one level."""
    fast_n, middle_n, slow_n = periods
    work = frame.copy().sort_values("timestamp").reset_index(drop=True)
    work["ma_fast"] = work.close.rolling(fast_n).mean()
    work["ma_middle"] = work.close.rolling(middle_n).mean()
    work["ma_slow"] = work.close.rolling(slow_n).mean()
    previous_close = work.close.shift(1)
    tr = pd.concat([
        work.high - work.low,
        (work.high - previous_close).abs(),
        (work.low - previous_close).abs(),
    ], axis=1).max(axis=1)
    work["ma_atr"] = tr.rolling(14).mean()

    by_time = {}
    for row in work.itertuples(index=False):
        by_time[str(row.timestamp)] = {
            "ma_fast": _rounded(row.ma_fast),
            "ma_middle": _rounded(row.ma_middle),
            "ma_slow": _rounded(row.ma_slow),
        }
    for bar in level.get("chart", {}).get("bars", []):
        bar.update(by_time.get(str(bar.get("t")), {"ma_fast": None, "ma_middle": None, "ma_slow": None}))

    last = work.iloc[-1]
    fast, middle, slow = (_number(last[key]) for key in ("ma_fast", "ma_middle", "ma_slow"))
    close = float(last.close)
    atr = _number(last.ma_atr)
    lookback = min(5, len(work) - 1)
    middle_previous = _number(work.ma_middle.iloc[-1 - lookback])
    slow_previous = _number(work.ma_slow.iloc[-1 - lookback])
    middle_slope = middle - middle_previous if middle is not None and middle_previous is not None else None
    slow_slope = slow - slow_previous if slow is not None and slow_previous is not None else None

    state = "样本不足"
    direction = "wait"
    if all(value is not None for value in (fast, middle, slow, middle_slope, slow_slope)):
        if close > fast > middle > slow and middle_slope > 0 and slow_slope >= 0:
            state, direction = "多头排列", "long"
        elif close < fast < middle < slow and middle_slope < 0 and slow_slope <= 0:
            state, direction = "空头排列", "short"
        elif fast > middle > slow:
            state = "均线多头·价格未确认"
        elif fast < middle < slow:
            state = "均线空头·价格未确认"
        else:
            state = "均线缠绕 / 过渡"

    cross = "无新交叉"
    if len(work) >= 2:
        previous = work.iloc[-2]
        previous_fast, previous_middle = _number(previous.ma_fast), _number(previous.ma_middle)
        if None not in (fast, middle, previous_fast, previous_middle):
            if previous_fast <= previous_middle and fast > middle:
                cross = "快线金叉中线"
            elif previous_fast >= previous_middle and fast < middle:
                cross = "快线死叉中线"

    near_value = False
    pullback_state = "样本不足"
    if atr is not None and atr > 0 and fast is not None and middle is not None:
        distance = min(abs(close - fast), abs(close - middle))
        near_value = distance <= atr * 0.5
        pullback_state = f"距离快线/中线 {distance:.4f}，{'已进入' if near_value else '尚未进入'} 0.5×ATR 回踩观察区"

    level["ma_system"] = {
        "periods": [fast_n, middle_n, slow_n],
        "fast": _rounded(fast), "middle": _rounded(middle), "slow": _rounded(slow),
        "middle_slope": _rounded(middle_slope), "slow_slope": _rounded(slow_slope),
        "state": state, "direction": direction, "cross": cross,
        "near_value": near_value, "pullback_state": pullback_state,
        "price_side": "收盘位于快线上方" if fast is not None and close > fast else "收盘位于快线下方" if fast is not None and close < fast else "收盘贴近快线",
    }


def build_ma_system(
    direction: str,
    levels: dict[str, dict],
    equity: float,
    spec: dict,
    risk_pct: float,
    preset: str,
) -> dict:
    config = MA_PRESETS.get(preset, MA_PRESETS["trend"])
    fast_n, middle_n, slow_n = config["periods"]
    ma_levels = [levels[timeframe]["ma_system"] for timeframe in ("day", "60m", "15m")]
    day, middle, execution = (levels[timeframe] for timeframe in ("day", "60m", "15m"))
    day_ma, middle_ma, execution_ma = day["ma_system"], middle["ma_system"], execution["ma_system"]
    day_ok = direction != "wait" and day_ma["direction"] == direction
    middle_ok = direction != "wait" and middle_ma["direction"] == direction
    execution_ok = direction != "wait" and execution_ma["direction"] == direction
    aligned = sum(item["direction"] == direction for item in ma_levels) if direction != "wait" else 0
    summary = f"{config['label']}：{aligned}/3 个级别与{('做多' if direction == 'long' else '做空' if direction == 'short' else '观望')}同向。日线权限 {'通过' if day_ok else '未通过'}，60m 位置 {'通过' if middle_ok else '未通过'}，15m 触发环境 {'通过' if execution_ok else '未通过'}。"

    setup = {
        "eligible": False, "entry": None, "moving_average_stop": None, "stop": None,
        "atr_buffer": None, "target1": None, "target2": None, "next_structure": None,
        "space_r": None, "per_lot_risk": None, "max_lots": None, "planned_risk": None,
        "risk_budget": equity * risk_pct if direction != "wait" else 0.0,
        "risk_pct": risk_pct, "reason": "", "conditions": [], "management": [],
        "at_pullback_zone": bool(execution_ma.get("near_value")),
    }
    if direction not in ("long", "short"):
        setup["reason"] = "方向未明，不生成均线交易票据。"
        return {"preset": preset, "preset_label": config["label"], "periods": list(config["periods"]), "levels": ma_levels, "summary": summary, "environment_ready": False, "setup": setup}

    atr = _number(execution.get("atr"))
    fast, middle_value = _number(execution_ma.get("fast")), _number(execution_ma.get("middle"))
    entry = stop = moving_average_stop = target1 = target2 = next_structure = space_r = None
    if atr is not None and atr > 0 and fast is not None and middle_value is not None:
        buffer_value = atr * 0.25
        if direction == "long":
            entry = max(float(execution["last_high"]), fast)
            moving_average_stop = middle_value
            stop = middle_value - buffer_value
            candidates = [float(level[key]) for level in (execution, middle, day) for key in ("resistance",) if level.get(key) is not None and float(level[key]) > entry]
            next_structure = min(candidates) if candidates else None
        else:
            entry = min(float(execution["last_low"]), fast)
            moving_average_stop = middle_value
            stop = middle_value + buffer_value
            candidates = [float(level[key]) for level in (execution, middle, day) for key in ("support",) if level.get(key) is not None and float(level[key]) < entry]
            next_structure = max(candidates) if candidates else None
        risk = abs(entry - stop)
        if stop > 0 and risk > 1e-9:
            target1 = entry + risk if direction == "long" else entry - risk
            target2 = entry + 2 * risk if direction == "long" else entry - 2 * risk
            space_r = abs(next_structure - entry) / risk if next_structure is not None else None
        else:
            entry = stop = moving_average_stop = None
        setup.update({
            "entry": entry, "moving_average_stop": moving_average_stop, "stop": stop,
            "atr_buffer": buffer_value, "target1": target1, "target2": target2,
            "next_structure": next_structure, "space_r": space_r,
        })

    tick, multiplier = spec.get("tick"), spec.get("multiplier")
    if entry is not None and stop is not None:
        entry = round(entry / tick) * tick if tick else entry
        if tick:
            entry = math.ceil(entry / tick - 1e-10) * tick if direction == "long" else math.floor(entry / tick + 1e-10) * tick
            stop = math.floor(stop / tick + 1e-10) * tick if direction == "long" else math.ceil(stop / tick - 1e-10) * tick
        for key in ("moving_average_stop", "target1", "target2", "next_structure"):
            value = setup.get(key)
            setup[key] = round(value / tick) * tick if value is not None and tick else value
        setup.update({"entry": entry, "stop": stop})
        risk = abs(entry - stop)
        setup["space_r"] = abs(setup["next_structure"] - entry) / risk if setup.get("next_structure") is not None and risk > 0 else None
        environment_ready = day_ok and middle_ok and execution_ok
        setup["eligible"] = bool(environment_ready and execution_ma.get("near_value") and setup["space_r"] is not None and setup["space_r"] >= 1.5)
        if multiplier and tick:
            per_lot = risk * multiplier + 2 * tick * multiplier
            lots = math.floor(setup["risk_budget"] / per_lot) if per_lot > 0 and setup["eligible"] else 0
            setup.update({"per_lot_risk": per_lot, "max_lots": lots, "planned_risk": lots * per_lot})
        else:
            setup["reason"] = "该品种合约乘数或最小跳动尚未核验，只输出价格规则，不输出手数。"
    else:
        setup["reason"] = "慢线、ATR 或执行级别样本不足，暂不生成均线价格票据。"

    if direction == "long" and day_ma["direction"] == "short" or direction == "short" and day_ma["direction"] == "long":
        setup["eligible"] = False
        setup["max_lots"] = 0 if setup.get("per_lot_risk") is not None else None
        setup["planned_risk"] = 0 if setup.get("per_lot_risk") is not None else None
        setup["reason"] = "日线均线方向相反，不允许把 15m 反弹/回落直接升级为均线趋势单。"
    elif not setup["eligible"] and not setup["reason"]:
        missing = []
        if not day_ok:
            missing.append("日线未形成同向完整排列")
        if not middle_ok:
            missing.append("60m 未形成同向完整排列")
        if not execution_ok:
            missing.append("15m 尚未同向确认")
        if not execution_ma.get("near_value"):
            missing.append("价格不在 15m 快线/中线回踩区")
        if setup.get("space_r") is None or setup.get("space_r", 0) < 1.5:
            missing.append("下一结构不足 1.5R 或缺失")
        setup["reason"] = "；".join(missing) + "。条件未齐时手数为 0，不用缩窄止损凑盈亏比。"

    side = "上方" if direction == "long" else "下方"
    reverse_side = "下方" if direction == "long" else "上方"
    setup["conditions"] = [
        f"日线与 60m 必须同时保持{'多头' if direction == 'long' else '空头'}完整排列：收盘、MA{fast_n}、MA{middle_n}、MA{slow_n} 顺序正确，且中线与慢线斜率不反向。",
        f"15m 先回踩 MA{fast_n} / MA{middle_n} 的 0.5×ATR 观察区，但不允许收盘持续失守 MA{middle_n}；在均线缠绕区不追单。",
        f"等待 15m 重新{'突破最近一根完整 K 线高点' if direction == 'long' else '跌破最近一根完整 K 线低点'}才触发；参考价 {entry if entry is not None else '—'}，实际触发时必须重新计算均线和票据。",
        f"初始止损放在 15m MA{middle_n} 的{reverse_side}再加 0.25×ATR 缓冲；下一结构至少保留 1.5R，否则放弃。",
        f"结构主干与 MACD 不得给出明确反向失效；均线只增加趋势与节奏过滤，不覆盖缠论/素论结构止损。",
    ]
    setup["management"] = [
        f"到 1R 且 15m 收盘仍在 MA{fast_n} {side}，减仓约 1/3；只有出现新的同向 15m 更高底/更低顶后，余仓止损才向入场价收紧。",
        f"到 2R 再减约 1/3；余仓以最新 15m MA{middle_n} 与最近同向结构位中更靠近价格者跟踪，并保留当时 0.25×ATR 缓冲。",
        f"15m 连续两根收盘失守 MA{middle_n}，或快线反向穿越中线，退出余仓；60m 收盘反向突破中线则不等第二根，直接按失效处理。",
        "移动止损只能降低风险：多单只上移、空单只下移；均线或 ATR 反向变化时不得放宽。三类交易票据同品种只能选一种，不得重复计算仓位。",
    ]
    environment_ready = day_ok and middle_ok and execution_ok
    return {
        "preset": preset, "preset_label": config["label"], "periods": list(config["periods"]),
        "levels": ma_levels, "summary": summary, "environment_ready": environment_ready,
        "setup": setup,
        "method_note": f"简单移动平均线 SMA；排列、5 根斜率、快/中线交叉和 0.5×ATR 回踩区均由已收盘 K 线计算。金叉/死叉只作状态提示，不能单独触发开仓。",
    }



from itertools import combinations


def _line_value(intercept: float, slope: float, index: int) -> float:
    return intercept + slope * index


def _candidate_lines(level: dict, kind: str) -> list[dict]:
    chart = level.get("chart", {})
    bars = chart.get("bars", [])
    fractals = chart.get("fractals", [])
    atr = float(level.get("atr") or 0)
    if len(bars) < 12 or atr <= 0:
        return []
    point_kind = "bottom" if kind == "rising" else "top"
    opposite_kind = "top" if kind == "rising" else "bottom"
    points = [point for point in fractals if point.get("kind") == point_kind][-10:]
    opposites = [point for point in fractals if point.get("kind") == opposite_kind]
    last_index = len(bars) - 1
    tolerance = atr * 0.35
    results = []
    for first, second in combinations(points, 2):
        i1, i2 = int(first["i"]), int(second["i"])
        p1, p2 = float(first["price"]), float(second["price"])
        span = i2 - i1
        if span < 4 or span > 120:
            continue
        slope = (p2 - p1) / span
        if kind == "rising" and slope <= 0 or kind == "falling" and slope >= 0:
            continue
        intercept = p1 - slope * i1
        # Confirmed closes before the latest bar must not repeatedly invalidate the line.
        violations = 0
        for index in range(i2 + 1, last_index):
            close = float(bars[index]["c"])
            value = _line_value(intercept, slope, index)
            if kind == "rising" and close < value - atr * 0.75:
                violations += 1
            if kind == "falling" and close > value + atr * 0.75:
                violations += 1
        if violations:
            continue
        touches = 2
        for point in points:
            index = int(point["i"])
            if index in (i1, i2) or index < i1:
                continue
            if abs(float(point["price"]) - _line_value(intercept, slope, index)) <= tolerance:
                touches += 1
        steep = abs(slope) > atr * 0.25
        recency = i2 / max(last_index, 1)
        score = touches * 4 + min(span, 60) / 20 + recency * 2 - (1.5 if steep else 0)
        channel = None
        channel_points = [point for point in opposites if i1 <= int(point["i"]) <= last_index]
        if channel_points:
            if kind == "rising":
                anchor = max(channel_points, key=lambda point: float(point["price"]) - slope * int(point["i"]))
            else:
                anchor = min(channel_points, key=lambda point: float(point["price"]) - slope * int(point["i"]))
            channel_i = int(anchor["i"])
            channel_intercept = float(anchor["price"]) - slope * channel_i
            channel = {
                "from_i": channel_i, "from_p": round(float(anchor["price"]), 4),
                "to_i": last_index, "to_p": round(_line_value(channel_intercept, slope, last_index), 4),
                "current": round(_line_value(channel_intercept, slope, last_index), 4),
            }
        current = _line_value(intercept, slope, last_index)
        previous = _line_value(intercept, slope, last_index - 1)
        close = float(bars[-1]["c"])
        previous_close = float(bars[-2]["c"])
        buffer_value = atr * 0.25
        if kind == "rising":
            breakout = "收盘跌破·趋势预警" if previous_close >= previous - buffer_value and close < current - buffer_value else "位于支撑线下方" if close < current - buffer_value else "支撑线尚未跌破"
            distance = close - current
        else:
            breakout = "收盘突破·趋势预警" if previous_close <= previous + buffer_value and close > current + buffer_value else "位于压力线上方" if close > current + buffer_value else "压力线尚未突破"
            distance = current - close
        results.append({
            "kind": kind,
            "from_i": i1, "from_p": round(p1, 4), "to_i": last_index, "to_p": round(current, 4),
            "slope": round(slope, 6), "current": round(current, 4), "touches": touches,
            "status": "三点以上验证" if touches >= 3 and not steep else "两点候选" if touches < 3 else "候选·斜率偏陡",
            "steep": steep, "break_state": breakout,
            "distance_atr": round(distance / atr, 3), "channel": channel,
            "anchor_times": [str(bars[i1]["t"]), str(bars[i2]["t"])],
            "score": score,
        })
    return results


def enrich_trendlines(level: dict) -> None:
    """Add deterministic reaction-pivot trendlines and parallel channel candidates."""
    lines = []
    for kind in ("rising", "falling"):
        candidates = _candidate_lines(level, kind)
        if candidates:
            best = max(candidates, key=lambda item: item["score"])
            best.pop("score", None)
            lines.append(best)
    level.setdefault("chart", {})["trendlines"] = lines
    level["trendlines"] = lines
    if not lines:
        summary = "当前没有同时满足方向、间距和未失效约束的斜线，不强行连线。"
    else:
        parts = []
        for line in lines:
            name = "上升支撑线" if line["kind"] == "rising" else "下降压力线"
            channel_text = f"，平行通道 {line['channel']['current']}" if line.get("channel") else ""
            parts.append(f"{name} {line['current']}（{line['status']}，{line['touches']} 个锚点/触点，{line['break_state']}{channel_text}）")
        summary = "；".join(parts)
    level["trendline_reading"] = {
        "summary": summary,
        "rules": [
            "上升趋势线连接至少两个抬升的确认底分型；下降趋势线连接至少两个降低的确认顶分型。两点只是候选，第三触点才增强有效性。",
            "平行通道由主趋势线斜率投影到对面反应高/低点；通道代表区域，不是必然反转的精确价格。",
            "斜率过陡时降级为候选；锚点过近、方向不符或历史中继收盘已失效的线直接舍弃。",
            "突破按已收盘 K 线与 0.25×ATR 缓冲识别，只作趋势预警；仍须结构、水平支撑压力和 MACD/均线共同确认，不单独开仓。",
        ],
        "method": "使用本级别已确认分型自动搜索候选线；评分优先触点数量、锚点间距和近端有效性，不承诺唯一人工画法。",
    }


"""Higher-timeframe location + lower-timeframe central-zone divergence scan.

This is a deterministic research checklist, not a reversal or win-rate claim.
Both directions are always scanned. A conditional ticket exists only when
location, a 15m central zone and the matching two-stroke MACD divergence all
exist; a fresh closed-bar price trigger is still required before execution.
"""

import math
from typing import Any


POSITION_TOLERANCE_ATR = 0.5
STOP_BUFFER_ATR = 0.25
MIN_SPACE_R = 1.5
RISK_PCT = 0.001


def _round_tick(value: float | None, tick: float | None, mode: str = "nearest") -> float | None:
    if value is None:
        return None
    if not tick:
        return round(float(value), 6)
    units = float(value) / tick
    if mode == "up":
        result = math.ceil(units - 1e-10)
    elif mode == "down":
        result = math.floor(units + 1e-10)
    else:
        result = round(units)
    return round(result * tick, 6)


def _points(level: dict, kind: str) -> list[dict]:
    points = [point for point in level.get("chart", {}).get("fractals", []) if point.get("kind") == kind]
    return sorted(points, key=lambda point: int(point.get("i", 0)))


def _number(value: Any) -> float | None:
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def _position_pool(direction: str, levels: dict[str, dict], tolerance: float) -> list[dict]:
    """Collect valid daily/60m locations and rank by distance, never by story."""
    execution = levels["15m"]
    close = _number(execution.get("last_close"))
    if close is None:
        return []
    pool: list[dict] = []
    for timeframe, label in (("day", "日线"), ("60m", "60m")):
        level = levels[timeframe]
        horizontal_key = "support" if direction == "long" else "resistance"
        horizontal = _number(level.get(horizontal_key))
        if horizontal is not None:
            pool.append({
                "price": horizontal, "timeframe": timeframe, "kind": "水平位置",
                "source": f"{label}近 30 根{'支撑' if direction == 'long' else '压力'}",
                "detail": "本级别近 30 根已完成 K 线的水平边界；只是位置，不预测反转。",
                "distance_atr": abs(close - horizontal) / tolerance * POSITION_TOLERANCE_ATR if tolerance > 0 else None,
            })
        zone = level.get("zone")
        if isinstance(zone, (list, tuple)) and len(zone) == 2:
            low, high = _number(zone[0]), _number(zone[1])
            boundary = low if direction == "long" else high
            if boundary is not None:
                pool.append({
                    "price": boundary, "timeframe": timeframe, "kind": "中枢边界",
                    "source": f"{label}中枢{'下沿' if direction == 'long' else '上沿'}",
                    "detail": f"{label}当前三笔重叠中枢 {low}–{high}，取靠近价格的一侧作为反应位置。",
                    "distance_atr": abs(close - boundary) / tolerance * POSITION_TOLERANCE_ATR if tolerance > 0 else None,
                })
        wanted_kind = "rising" if direction == "long" else "falling"
        broken_text = "位于支撑线下方" if direction == "long" else "位于压力线上方"
        for line in level.get("trendlines", []):
            if line.get("kind") != wanted_kind or broken_text in str(line.get("break_state", "")):
                continue
            price = _number(line.get("current"))
            if price is None:
                continue
            pool.append({
                "price": price, "timeframe": timeframe, "kind": "趋势线",
                "source": f"{label}{'上升支撑线' if direction == 'long' else '下降压力线'}",
                "detail": f"{line.get('status', '候选')}，{line.get('touches', 0)} 个锚点/触点；{line.get('break_state', '状态未知')}。",
                "distance_atr": abs(close - price) / tolerance * POSITION_TOLERANCE_ATR if tolerance > 0 else None,
            })
    # A location far on the wrong side is not a valid reaction location.
    if direction == "long":
        pool = [item for item in pool if item["price"] <= close + tolerance]
    else:
        pool = [item for item in pool if item["price"] >= close - tolerance]
    return sorted(pool, key=lambda item: (item["distance_atr"], 0 if item["timeframe"] == "day" else 1))


def _trigger(direction: str, execution: dict) -> dict:
    bars = execution.get("chart", {}).get("bars", [])
    close = _number(execution.get("last_close"))
    previous_close = _number(bars[-2].get("c")) if len(bars) >= 2 else None
    trigger_kind = "top" if direction == "long" else "bottom"
    stop_kind = "bottom" if direction == "long" else "top"
    trigger_points = _points(execution, trigger_kind)
    stop_points = _points(execution, stop_kind)
    entry = _number(trigger_points[-1].get("price")) if trigger_points else None
    structure_stop = _number(stop_points[-1].get("price")) if stop_points else None
    fresh = False
    state = "分型不足，暂不定义触发价"
    if entry is not None and close is not None:
        if direction == "long":
            fresh = previous_close is not None and previous_close <= entry < close
            state = "最新 15m 收盘刚上破最近确认顶分型" if fresh else "价格已在触发价上方，但非本根新突破；不追价，等回抽" if close > entry else "等待 15m 收盘上破最近确认顶分型"
        else:
            fresh = previous_close is not None and previous_close >= entry > close
            state = "最新 15m 收盘刚下破最近确认底分型" if fresh else "价格已在触发价下方，但非本根新突破；不追价，等反抽" if close < entry else "等待 15m 收盘下破最近确认底分型"
    return {
        "entry_raw": entry, "structure_stop_raw": structure_stop, "triggered": fresh,
        "state": state, "trigger_time": str(execution.get("cutoff", "")),
        "trigger_fractal_index": int(trigger_points[-1]["i"]) if trigger_points else None,
        "stop_fractal_index": int(stop_points[-1]["i"]) if stop_points else None,
    }


def _target(direction: str, entry: float | None, levels: dict[str, dict]) -> tuple[float | None, str]:
    if entry is None:
        return None, ""
    targets: list[tuple[float, str]] = []
    key = "resistance" if direction == "long" else "support"
    for timeframe, label in (("15m", "15m"), ("60m", "60m"), ("day", "日线")):
        level = levels[timeframe]
        value = _number(level.get(key))
        if value is not None:
            targets.append((value, f"{label}近 30 根{'压力' if direction == 'long' else '支撑'}"))
        zone = level.get("zone")
        if isinstance(zone, (list, tuple)) and len(zone) == 2:
            boundary = _number(zone[1] if direction == "long" else zone[0])
            if boundary is not None:
                targets.append((boundary, f"{label}中枢{'上沿' if direction == 'long' else '下沿'}"))
    valid = [item for item in targets if item[0] > entry if direction == "long"] if direction == "long" else [item for item in targets if item[0] < entry]
    if not valid:
        return None, ""
    return (min(valid, key=lambda item: item[0]) if direction == "long" else max(valid, key=lambda item: item[0]))


def _scan_direction(direction: str, levels: dict[str, dict], equity: float, spec: dict, requested: str) -> dict:
    execution = levels["15m"]
    close = _number(execution.get("last_close"))
    atr = _number(execution.get("atr"))
    tolerance = atr * POSITION_TOLERANCE_ATR if atr is not None and atr > 0 else 0.0
    pool = _position_pool(direction, levels, tolerance) if tolerance > 0 and close is not None else []
    nearby = [item for item in pool if item["distance_atr"] <= POSITION_TOLERANCE_ATR + 1e-9]
    nearest = nearby[0] if nearby else pool[0] if pool else None
    position_ok = bool(nearby)
    position_detail = "；".join(f"{item['source']} {item['price']:g}（距现价 {item['distance_atr']:.2f}×ATR15）" for item in nearby)
    if not position_ok:
        position_detail = f"最近可见位置为{nearest['source']} {nearest['price']:g}，距现价 {nearest['distance_atr']:.2f}×ATR15，超过 0.50 容忍区。" if nearest else "日线与 60m 没有可用的同向支撑/压力、中枢边界或未失效趋势线。"

    zone = execution.get("zone")
    zone_ok = isinstance(zone, (list, tuple)) and len(zone) == 2 and _number(zone[0]) is not None and _number(zone[1]) is not None
    zone_detail = f"15m 当前三笔重叠中枢 {zone[0]}–{zone[1]}；仍须确认当前背驰段与该结构对应。" if zone_ok else "15m 当前没有三笔重叠中枢，不能把普通 MACD 背离冒充中枢背驰。"

    expected = "底背驰候选" if direction == "long" else "顶背驰候选"
    divergence = str(execution.get("indicator_numbers", {}).get("divergence", "无"))
    divergence_ok = divergence == expected
    divergence_detail = str(execution.get("macd_detail", {}).get("divergence", "")) or f"当前状态：{divergence}。"
    if not divergence_ok:
        continuous = str(execution.get("macd_detail", {}).get("continuous_divergence", ""))
        divergence_detail = f"需要“{expected}”，当前为“{divergence}”。{continuous + '；' if continuous else ''}持续背离或单根柱体缩短不计入本模块。"

    trigger = _trigger(direction, execution)
    structural_ready = position_ok and zone_ok and divergence_ok
    missing = []
    if not position_ok:
        missing.append("大级别位置未进入 0.50×ATR15 容忍区")
    if not zone_ok:
        missing.append("15m 三笔重叠中枢缺失")
    if not divergence_ok:
        missing.append(f"15m {expected}缺失")
    if structural_ready and not trigger["triggered"]:
        missing.append("最新 15m 收盘尚未形成新的反向价格触发")

    entry = stop = target = structure_stop = None
    target_source = ""
    space_r = per_lot = planned_risk = None
    max_lots = None
    invalidated = False
    risk_budget = equity * RISK_PCT
    tick, multiplier = spec.get("tick"), spec.get("multiplier")
    if structural_ready:
        raw_entry = trigger["entry_raw"]
        structure_stop = trigger["structure_stop_raw"]
        buffer_value = atr * STOP_BUFFER_ATR if atr is not None else None
        if raw_entry is not None and structure_stop is not None and buffer_value is not None:
            raw_stop = structure_stop - buffer_value if direction == "long" else structure_stop + buffer_value
            entry = _round_tick(raw_entry, tick, "up" if direction == "long" else "down")
            stop = _round_tick(raw_stop, tick, "down" if direction == "long" else "up")
            target, target_source = _target(direction, entry, levels)
            target = _round_tick(target, tick, "nearest")
            risk = abs(entry - stop) if entry is not None and stop is not None else 0.0
            space_r = abs(target - entry) / risk if target is not None and entry is not None and risk > 0 else None
            if close is not None and stop is not None:
                invalidated = close < stop if direction == "long" else close > stop
            if risk > 0 and multiplier and tick:
                per_lot = risk * multiplier + 2 * tick * multiplier
                max_lots = math.floor(risk_budget / per_lot) if per_lot > 0 else 0
                if invalidated or space_r is None or space_r < MIN_SPACE_R:
                    max_lots = 0
                planned_risk = max_lots * per_lot
            elif max_lots is not None:
                max_lots = 0

    ticket_valid = structural_ready and entry is not None and stop is not None and not invalidated and space_r is not None and space_r >= MIN_SPACE_R
    if not position_ok:
        stage = "位置观察"
    elif not structural_ready:
        stage = "结构候选"
    elif trigger["triggered"]:
        stage = "价格触发已出现"
    else:
        stage = "等待触发"

    reasons = list(missing)
    if structural_ready and not ticket_valid:
        if invalidated:
            reasons.append("当前收盘已越过结构极值外 0.25×ATR15 的失效位，票据取消")
        if space_r is None or space_r < MIN_SPACE_R:
            reasons.append("对面结构目标缺失或空间不足 1.5R，条件手数固定为 0")
    if structural_ready and not multiplier:
        reasons.append("该品种合约乘数或最小跳动未核验，不输出手数")

    evidence = [
        {"key": "position", "title": "① 大级别位置", "passed": position_ok, "detail": position_detail},
        {"key": "zone", "title": "② 15m 中枢", "passed": zone_ok, "detail": zone_detail},
        {"key": "divergence", "title": "③ 同向段背驰", "passed": divergence_ok, "detail": divergence_detail},
        {"key": "trigger", "title": "④ 15m 价格触发", "passed": trigger["triggered"], "detail": trigger["state"] if structural_ready else "前三项未齐，价格触发不能单独补救。"},
    ]
    return {
        "direction": direction, "label": "做多" if direction == "long" else "做空",
        "matches_requested": requested == "auto" or requested == direction,
        "stage": stage, "structural_ready": structural_ready, "triggered": trigger["triggered"],
        "ticket_valid": ticket_valid, "missing": missing, "reason": "；".join(reasons),
        "evidence": evidence, "nearby_positions": nearby, "nearest_position": nearest,
        "zone": list(zone) if zone_ok else None, "divergence": divergence,
        "entry": entry, "structure_stop": structure_stop, "stop": stop,
        "atr_buffer": atr * STOP_BUFFER_ATR if atr is not None else None,
        "target": target, "target_source": target_source, "space_r": space_r,
        "risk_pct": RISK_PCT, "risk_budget": risk_budget, "per_lot_risk": per_lot,
        "max_lots": max_lots, "planned_risk": planned_risk,
        "trigger_state": trigger["state"], "trigger_time": trigger["trigger_time"],
        "conditions": [
            f"日线/60m 位置距 15m 收盘不超过 0.50×ATR15；当前{'已到位置' if position_ok else '未到位置'}。",
            f"15m 必须同时存在三笔重叠中枢与{expected}；连续背离、单根柱缩短或其他方向背驰均不算。",
            "前三项齐全后，仍等最新 15m 收盘突破最近反向分型；早已越过触发价不追，改等回抽/反抽。",
            "止损取背驰结构极值外 0.25×ATR15，第一目标取最近对面结构；不足 1.5R 或结构已失效则 0 手。",
        ],
    }


def build_confluence(levels: dict[str, dict], equity: float, spec: dict, requested: str = "auto") -> dict:
    directions = {direction: _scan_direction(direction, levels, equity, spec, requested) for direction in ("long", "short")}
    structural_count = sum(1 for item in directions.values() if item["structural_ready"])
    trigger_count = sum(1 for item in directions.values() if item["triggered"] and item["structural_ready"])
    return {
        "directions": directions, "structural_count": structural_count, "trigger_count": trigger_count,
        "position_tolerance_atr": POSITION_TOLERANCE_ATR, "stop_buffer_atr": STOP_BUFFER_ATR,
        "min_space_r": MIN_SPACE_R, "risk_pct": RISK_PCT,
        "summary": f"多头：{directions['long']['stage']}；空头：{directions['short']['stage']}。完整结构 {structural_count} 个，最新 K 线新触发 {trigger_count} 个；均不等于已成交。",
        "method_note": "大级别只使用日线/60m 水平支撑压力、当前中枢边界和未失效趋势线；小级别固定 15m。背驰沿用原引擎同向两笔价格延伸而 MACD 对应柱面积缩小的精确定义。0.50×ATR15 是位置容差，0.25×ATR15 是结构外止损缓冲，都是本系统的可复算规则，不是市场定律。",
        "management": [
            "本模式属于早期反转/战术试错，无论用户选择什么方向都固定 C 类 0.10% 风险；与 A/B/C 其他票据只选其一，不叠加。",
            "只有最新已收盘 15m K 线刚突破反向分型才算新触发；若只是仍站在旧触发价之外，等待回抽/反抽，不用市价追入。",
            "到 1R 且 15m 收盘仍沿交易方向，减仓约 1/3；只有形成新的同向 15m 结构后才把止损移到新结构外 0.25×ATR15。",
            "到 2R 再减约 1/3；余仓以新 60m 结构跟踪。多单止损只上移、空单只下移，ATR 增大也不能放宽原风险。",
            "大级别边界被反向收盘突破、15m 中枢回驰推翻原离开，或结构止损被触及，均取消/退出；不摊平、不把背驰当成必然反转。",
        ],
    }


def confluence_planned_risk(item: dict) -> float:
    directions = item.get("confluence_system", {}).get("directions", {})
    return max((float(setup.get("planned_risk") or 0) for setup in directions.values()), default=0.0)


ENDPOINTS = {
    "day": "getDailyKLine?symbol={symbol}",
    "60m": "getFewMinLine?symbol={symbol}&type=60",
    "15m": "getFewMinLine?symbol={symbol}&type=15",
}
NAMES = {
    "SN": "沪锡", "AG": "沪银", "AU": "沪金", "CU": "沪铜", "AL": "沪铝",
    "ZN": "沪锌", "PB": "沪铅", "NI": "沪镍", "SS": "不锈钢", "RB": "螺纹钢",
    "HC": "热卷", "I": "铁矿石", "J": "焦炭", "JM": "焦煤", "EG": "乙二醇",
    "EB": "苯乙烯", "PG": "液化石油气", "PP": "聚丙烯", "L": "塑料",
    "V": "PVC", "TA": "PTA", "MA": "甲醇", "FG": "玻璃", "SA": "纯碱",
    "UR": "尿素", "SF": "硅铁", "SM": "锰硅", "SC": "原油", "FU": "燃料油",
    "BU": "沥青", "RU": "橡胶", "SP": "纸浆", "M": "豆粕", "Y": "豆油",
    "P": "棕榈油", "C": "玉米", "CF": "棉花", "SR": "白糖", "JD": "鸡蛋",
    "LH": "生猪", "LC": "碳酸锂", "SI": "工业硅", "PS": "多晶硅",
}
SPECS = {
    "SN": {"multiplier": 1, "tick": 10, "unit": "元/吨"},
    "AG": {"multiplier": 15, "tick": 1, "unit": "元/千克"},
    "EG": {"multiplier": 10, "tick": 1, "unit": "元/吨"},
}
ALIASES = {
    "锡": "SN", "沪锡": "SN", "白银": "AG", "沪银": "AG", "黄金": "AU", "沪金": "AU",
    "铜": "CU", "沪铜": "CU", "乙二醇": "EG", "螺纹": "RB", "螺纹钢": "RB",
    "铁矿": "I", "铁矿石": "I", "甲醇": "MA", "玻璃": "FG", "纯碱": "SA",
}
DIRECTIONS = {"auto", "long", "short"}

def normalize_symbol(raw: Any) -> tuple[str, str, str]:
    text = str(raw or "").strip().upper().replace("NF_", "")
    if not text or len(text) > 32:
        raise ValueError("请输入品种或合约代码")
    alias = ALIASES.get(str(raw or "").strip())
    if alias:
        return alias + "0", alias, NAMES[alias]
    if "#" in text:
        text = text.split("#", 1)[1]
    text = re.sub(r"L8$", "", text)
    match = re.fullmatch(r"([A-Z]{1,3})(?:0|\d{3,4})?", text)
    if not match:
        raise ValueError("代码格式无法识别；可输入 SN、AG2702、EG 或 30#SNL8")
    base = match.group(1)
    if base not in NAMES:
        raise ValueError(f"暂未建立 {base} 的品种映射，请改用交易所品种代码")
    return base + "0", base, NAMES[base]


def pivots(level: dict, kind: str) -> list[dict]:
    return [item for item in level.get("chart", {}).get("fractals", []) if item.get("kind") == kind]


def rounded(value: float, tick: float | None, mode: str) -> float:
    if not tick:
        return round(value, 6)
    units = value / tick
    result = math.ceil(units - 1e-10) if mode == "up" else math.floor(units + 1e-10) if mode == "down" else round(units)
    return round(result * tick, 6)


def automatic_direction(levels: dict[str, dict]) -> str:
    day, hour = levels["day"]["direction"], levels["60m"]["direction"]
    if day == "多" and hour != "空":
        return "long"
    if day == "空" and hour != "多":
        return "short"
    if hour == "多":
        return "long"
    if hour == "空":
        return "short"
    return "wait"


def custom_checks(text: str, direction: str, execution: dict) -> list[dict]:
    if not text.strip():
        return []
    checks = []
    bullish = direction == "long"
    macd = execution.get("macd_numbers", {})
    if "AMA" in text.upper():
        close, ama = execution.get("last_close"), execution.get("ama")
        passed = None if close is None or ama is None else (close > ama if bullish else close < ama)
        checks.append({"rule": "AMA 环境过滤", "passed": passed, "detail": f"要求 15m 收盘位于 AMA {'上方' if bullish else '下方'}；当前收盘 {close}，AMA {ama}。"})
    if "均线" in text:
        ma = execution.get("ma_system", {})
        expected = direction
        passed = ma.get("direction") == expected if ma else None
        checks.append({"rule": "均线排列过滤", "passed": passed, "detail": f"要求 15m 均线形成完整{'多头' if bullish else '空头'}排列；当前状态为 {ma.get('state', '暂无')}，交叉状态为 {ma.get('cross', '暂无')}。"})
    if "MACD" in text.upper() or "金叉" in text or "死叉" in text:
        dif, dea = macd.get("dif"), macd.get("dea")
        passed = None if dif is None or dea is None else (dif > dea if bullish else dif < dea)
        checks.append({"rule": "MACD 同向过滤", "passed": passed, "detail": f"要求 15m DIF {'高于' if bullish else '低于'} DEA；当前 DIF {dif} / DEA {dea}。单次交叉仍需价格触发。"})
    for keyword, rule, detail in (
        ("中枢", "中枢位置复核", "必须明确当前中枢、离开方向及回抽是否回驰；中枢中部不追单。"),
        ("回驰", "中枢回驰确认", "若离开后重新回到原中枢，原离开先按未确认处理，等待再次离开与 15m 触发。"),
        ("背离", "背离只作预警", "顶/底背离候选不能代替价格破位；仍需相应高级别状态与低级别结构触发。"),
        ("突破", "突破与跟进", "要求执行级别收盘突破，且随后不能立即收回原区间。"),
        ("回踩", "回踩确认", "多头突破后回踩不破才观察更高底；回踩失守则取消。"),
        ("反抽", "反抽确认", "空头跌破后反抽不回才观察更低顶；反抽收复失效位则取消。"),
    ):
        if keyword in text:
            checks.append({"rule": rule, "passed": None, "detail": detail})
    if not checks:
        checks.append({"rule": "人工附加条件", "passed": None, "detail": "该自由文本未命中可自动核验关键词；保留为人工必检项，不能覆盖结构、止损和组合风险规则。"})
    return checks


def build_setup(direction: str, levels: dict[str, dict], custom_logic: str) -> dict:
    execution = levels["15m"]
    middle = levels["60m"]
    spec_tick = None
    top = pivots(execution, "top")[-1]["price"] if pivots(execution, "top") else None
    bottom = pivots(execution, "bottom")[-1]["price"] if pivots(execution, "bottom") else None
    atr = execution.get("atr")
    buffer_value = float(atr) * 0.25 if atr is not None else None
    entry = stop = structure_stop = target1 = target2 = next_structure = space_r = None
    if direction in ("long", "short") and top is not None and bottom is not None and buffer_value is not None:
        if direction == "long":
            entry, structure_stop = top, bottom
            stop = structure_stop - buffer_value
            target1 = entry + (entry - stop)
            target2 = entry + 2 * (entry - stop)
            candidates = [value for value in (middle.get("resistance"), execution.get("resistance")) if value is not None and value > entry]
            next_structure = min(candidates) if candidates else None
        else:
            entry, structure_stop = bottom, top
            stop = structure_stop + buffer_value
            target1 = entry - (stop - entry)
            target2 = entry - 2 * (stop - entry)
            candidates = [value for value in (middle.get("support"), execution.get("support")) if value is not None and value < entry]
            next_structure = max(candidates) if candidates else None
        if stop <= 0 or abs(entry - stop) < 1e-9:
            entry = stop = target1 = target2 = None
        elif next_structure is not None:
            space_r = abs(next_structure - entry) / abs(entry - stop)
    if direction == "long":
        conditions = [
            "日线不得已经出现反向失效；若逆日线，只按 C 类战术仓处理。",
            "60m 向上突破最近结构或中枢后，回踩不回到原失效区；若中枢回驰，原离开降级为未确认。",
            "15m 形成确认底分型或更高底，再突破其后首个反弹高点；以真实触发价重算全部票据。",
            "15m 收盘保持在 AMA 上方，均线排列与 DIF/DEA 不跟价格触发冲突；冲突时等待，不提前猜。",
        ]
    elif direction == "short":
        conditions = [
            "日线不得已经出现反向失效；若逆日线，只按 C 类战术仓处理。",
            "60m 向下跌破最近结构或中枢后，反抽不回到原失效区；若中枢回驰，原离开降级为未确认。",
            "15m 形成确认顶分型或更低顶，再跌破反抽后的回落低点；以真实触发价重算全部票据。",
            "15m 收盘保持在 AMA 下方，均线排列与 DIF/DEA 不跟价格触发冲突；冲突时等待，不提前猜。",
        ]
    else:
        conditions = ["日线与 60m 均未给出可用方向，保持观望；等待任一侧完成突破、回抽和小级别二次确认。"]
    return {
        "conditions": conditions, "entry_reference": entry, "structure_stop": structure_stop,
        "atr_15": atr, "atr_buffer": buffer_value, "stop": stop, "target1": target1,
        "target2": target2, "next_structure": next_structure, "space_r": space_r,
        "entry_note": "价格仅是按当前已确认分型生成的预算参考，不是挂单建议；未来结构或触发价变化后必须重算。",
        "management": [
            "到 1R 且 15m 收盘仍沿入场方向，减仓约 1/3；只有形成新的同向 15m/60m 结构，才收紧余仓止损。",
            "到 2R 再减约 1/3；余仓用新 60m 结构位加/减当时 0.25×ATR15 跟踪。",
            "移动止损只能降低风险：多单只能上移、空单只能下移；ATR 增大也不能反向放宽。",
            "若收盘重新回到原区间或触发结构止损，退出且不摊平；跳空和流动性可能使实际损失超过模型。",
        ],
        "custom_logic": custom_logic,
        "custom_checks": custom_checks(custom_logic, direction, execution),
    }


def build_reaction(direction: str, levels: dict[str, dict], equity: float, spec: dict) -> dict:
    """A separate support/resistance reaction ticket; never a market order."""
    execution, middle, day = levels["15m"], levels["60m"], levels["day"]
    result = {"eligible": False, "reason": "", "zone_low": None, "zone_high": None,
              "entry": None, "stop": None, "target": None, "space_r": None,
              "at_zone": False, "risk_pct": 0.001, "risk_budget": equity * 0.001,
              "per_lot_risk": None, "max_lots": None, "planned_risk": None,
              "conditions": [], "source_level": "15m"}
    if direction not in ("long", "short"):
        result["reason"] = "方向未明，不生成支撑压力反应单。"
        return result
    opposite_day = (direction == "long" and day["direction"] == "空") or (direction == "short" and day["direction"] == "多")
    opposite_mid = (direction == "long" and middle["direction"] == "空") or (direction == "short" and middle["direction"] == "多")
    if opposite_day or opposite_mid:
        result["reason"] = "当前属于逆日线或逆 60m 的摸顶/抄底；不允许仅凭触碰支撑压力直接入场，必须回到突破—回抽—二次触发模式。"
        return result
    atr = execution.get("atr")
    close = execution.get("last_close")
    if atr is None or close is None:
        result["reason"] = "15m ATR 或收盘价不足，无法定义反应区外止损。"
        return result
    buffer_value = float(atr) * 0.25
    candidates: list[tuple[float, str, float | None, float | None]] = []
    for level_name, level in (("15m", execution), ("60m", middle), ("日线", day)):
        if direction == "long" and level.get("support") is not None and level["support"] <= close + buffer_value:
            candidates.append((float(level["support"]), level_name, None, None))
        if direction == "short" and level.get("resistance") is not None and level["resistance"] >= close - buffer_value:
            candidates.append((float(level["resistance"]), level_name, None, None))
        zone = level.get("zone")
        if zone:
            low, high = float(zone[0]), float(zone[1])
            if direction == "long" and close >= low - buffer_value:
                candidates.append((low, f"{level_name}中枢下沿", low, high))
            if direction == "short" and close <= high + buffer_value:
                candidates.append((high, f"{level_name}中枢上沿", low, high))
    fractal_kind = "bottom" if direction == "long" else "top"
    for level_name, level in (("15m", execution), ("60m", middle)):
        points = pivots(level, fractal_kind)
        if points:
            price = float(points[-1]["price"])
            if (direction == "long" and price <= close + buffer_value) or (direction == "short" and price >= close - buffer_value):
                candidates.append((price, f"{level_name}最近确认{'底' if direction == 'long' else '顶'}分型", None, None))
    if not candidates:
        result["reason"] = "当前价格附近没有可复算的支撑/压力或中枢边界，不强行画线。"
        return result
    # Nearest valid boundary, not the most convenient one for a desired story.
    price, source, zone_low, zone_high = (max(candidates, key=lambda item: item[0]) if direction == "long" else min(candidates, key=lambda item: item[0]))
    entry = price
    stop = price - buffer_value if direction == "long" else price + buffer_value
    targets = []
    for level in (execution, middle, day):
        target = level.get("resistance") if direction == "long" else level.get("support")
        if target is not None and ((direction == "long" and target > entry) or (direction == "short" and target < entry)):
            targets.append(float(target))
    target = min(targets) if direction == "long" and targets else max(targets) if targets else None
    tick, multiplier = spec.get("tick"), spec.get("multiplier")
    entry = rounded(entry, tick, "nearest")
    stop = rounded(stop, tick, "down" if direction == "long" else "up")
    target = rounded(target, tick, "nearest") if target is not None else None
    risk = abs(entry - stop)
    space_r = abs(target - entry) / risk if target is not None and risk > 0 else None
    at_zone = abs(close - entry) <= float(atr) * 0.5
    eligible = target is not None and risk > 0 and space_r is not None and space_r >= 1.5
    result.update({"zone_low": zone_low, "zone_high": zone_high, "entry": entry, "stop": stop,
                   "target": target, "space_r": space_r, "at_zone": at_zone,
                   "source_level": source, "eligible": eligible})
    result["conditions"] = [
        f"价格到达 {source} 后才启用；当前{'已在 0.5×ATR15 反应区内' if at_zone else '尚未到达反应区，不得提前追入'}。",
        f"{'多单' if direction == 'long' else '空单'}止损固定在边界{'下方' if direction == 'long' else '上方'} 0.25×ATR15；触及即失效，不补仓。",
        "此模式不等待新分型，因此始终只按 C 类 0.10% 风险；若出现反向 60m 收盘突破边界，票据立即取消。",
        "第一目标看最近的对面结构；不足 1.5R 就不做，不在区间中部开仓。",
    ]
    if not eligible:
        result["reason"] = "边界已找到，但对面结构空间不足 1.5R 或目标缺失，反应单仍不允许开仓。"
    elif multiplier and tick:
        per_lot = risk * multiplier + 2 * tick * multiplier
        lots = math.floor(result["risk_budget"] / per_lot) if per_lot > 0 else 0
        result.update({"per_lot_risk": per_lot, "max_lots": lots, "planned_risk": lots * per_lot})
    else:
        result["reason"] = "反应区与止损已生成；合约乘数或最小跳动未核验，暂不输出手数。"
    return result


def analyse_one(item: dict, equity: float, now: pd.Timestamp, ma_preset: str = "trend") -> dict:
    raw = item.get("symbol", "")
    requested = item.get("direction", "auto")
    logic = str(item.get("logic", "") or "").strip()[:500]
    try:
        if requested not in DIRECTIONS:
            raise ValueError("方向只能是自动、做多或做空")
        if ma_preset not in MA_PRESETS:
            raise ValueError("均线参数只能选择趋势、波段或灵敏预设")
        remote, base, name = normalize_symbol(raw)
        levels: dict[str, dict] = {}
        ranges, dropped, urls = {}, {}, {}
        for timeframe in ENDPOINTS:
            frame, url, removed = fetch_bars(remote, timeframe, now)
            levels[timeframe] = level_structure(frame, timeframe, include_probability=False)
            enrich_trendlines(levels[timeframe])
            enrich_ma_level(levels[timeframe], frame, MA_PRESETS[ma_preset]["periods"])
            complete_end = frame.timestamp.iloc[-1] + pd.Timedelta(minutes=int(timeframe.removesuffix("m"))) if timeframe != "day" else frame.timestamp.iloc[-1]
            ranges[timeframe] = {"first": str(frame.timestamp.iloc[0]), "last": str(frame.timestamp.iloc[-1]), "complete_end": str(complete_end), "count": len(frame)}
            dropped[timeframe] = removed
            urls[timeframe] = url
        auto = automatic_direction(levels)
        direction = auto if requested == "auto" else requested
        day_dir, mid_dir, exec_dir = (levels[tf]["direction"] for tf in ("day", "60m", "15m"))
        opposite_day = (direction == "long" and day_dir == "空") or (direction == "short" and day_dir == "多")
        risk_pct = 0.001 if opposite_day or direction == "wait" else 0.002
        risk_class = "C 类 · 逆日线/战术" if opposite_day else "B 类 · 条件结构" if direction != "wait" else "观望"
        same_mid = (direction == "long" and mid_dir == "多") or (direction == "short" and mid_dir == "空")
        same_exec = (direction == "long" and exec_dir == "多") or (direction == "short" and exec_dir == "空")
        macd = levels["15m"].get("macd_numbers", {})
        macd_ok = direction in ("long", "short") and ((macd.get("dif", 0) > macd.get("dea", 0)) if direction == "long" else (macd.get("dif", 0) < macd.get("dea", 0)))
        ama = levels["15m"].get("ama")
        close = levels["15m"].get("last_close")
        ama_ok = ama is not None and close is not None and ((close > ama) if direction == "long" else (close < ama) if direction == "short" else False)
        ma_execution_ok = direction != "wait" and levels["15m"]["ma_system"]["direction"] == direction
        ready = direction != "wait" and not opposite_day and same_mid and same_exec and macd_ok and ama_ok and ma_execution_ok
        direction_cn = {"long": "做多", "short": "做空", "wait": "观望"}[direction]
        if direction == "wait":
            headline = "目前没有足够方向权限"
        elif ready:
            headline = f"{direction_cn}环境已同向，但仍须等待实际触发"
        elif opposite_day:
            headline = f"只能按逆日线战术{direction_cn}，不升级为波段仓"
        else:
            headline = f"暂不符合立即{direction_cn}，等待下列开仓标准"
        setup = build_setup(direction, levels, logic)
        spec = SPECS.get(base, {"multiplier": None, "tick": None, "unit": ""})
        tick = spec["tick"]
        if setup["entry_reference"] is not None:
            setup["entry_reference"] = rounded(setup["entry_reference"], tick, "up" if direction == "long" else "down")
            setup["stop"] = rounded(setup["stop"], tick, "down" if direction == "long" else "up")
            setup["target1"] = rounded(setup["target1"], tick, "nearest")
            setup["target2"] = rounded(setup["target2"], tick, "nearest")
            if setup["next_structure"] is not None and setup["stop"] is not None and abs(setup["entry_reference"] - setup["stop"]) > 0:
                setup["space_r"] = abs(setup["next_structure"] - setup["entry_reference"]) / abs(setup["entry_reference"] - setup["stop"])
        multiplier = spec["multiplier"]
        risk_budget = equity * risk_pct if direction != "wait" else 0.0
        per_lot = max_lots = planned_risk = None
        sizing_note = ""
        if setup["entry_reference"] is not None and setup["stop"] is not None and multiplier and tick:
            per_lot = abs(setup["entry_reference"] - setup["stop"]) * multiplier + 2 * tick * multiplier
            max_lots = math.floor(risk_budget / per_lot) if per_lot > 0 else 0
            if setup["space_r"] is None or setup["space_r"] < 1.5:
                max_lots = 0
                sizing_note = "下一结构缺失或空间不足 1.5R，本票据不允许开仓；不得靠缩窄止损伪造盈亏比。"
            planned_risk = (max_lots or 0) * per_lot
        elif direction != "wait":
            sizing_note = "结构价格不足，或该品种尚未核验合约乘数/最小跳动；只输出技术研究，不生成手数。"
        reaction = build_reaction(direction, levels, equity, spec)
        confluence = build_confluence(levels, equity, spec, requested)
        options = build_options_macd({"levels": [levels[tf] for tf in ("day", "60m", "15m")]})
        ma_system = build_ma_system(direction, levels, equity, spec, risk_pct, ma_preset)
        return {
            "status": "ok", "input": raw, "name": name, "base": base, "research_symbol": remote,
            "contract_note": f"用户输入 {raw}；本次统一映射到 {remote} 主连做连续结构研究。主连不是直接下单合约，实际下单月份、乘数与跳动须在交易端复核。",
            "requested_direction": requested, "direction": direction, "direction_label": direction_cn,
            "auto_direction": auto, "ready": ready, "headline": headline,
            "diagnosis": f"日线 {day_dir} / 60m {mid_dir} / 15m {exec_dir}；AMA 过滤 {'通过' if ama_ok else '未通过'}，15m MACD 同向过滤 {'通过' if macd_ok else '未通过'}，15m 均线排列 {'通过' if ma_execution_ok else '未通过'}。这是规则状态，不是盈利概率。",
            "risk_class": risk_class, "risk_pct": risk_pct, "risk_budget": risk_budget,
            "spec": spec, "per_lot_risk": per_lot, "max_lots": max_lots,
            "planned_risk": planned_risk, "sizing_note": sizing_note,
            "levels": [levels[tf] for tf in ("day", "60m", "15m")], "options_macd": options,
            "ma_system": ma_system,
            "setup": setup, "reaction_setup": reaction, "confluence_system": confluence,
            "ranges": ranges, "dropped_forming_bars": dropped,
            "source": "新浪财经期货主连公开 K 线", "source_urls": urls,
        }
    except Exception as exc:  # isolate failures by instrument
        return {"status": "error", "input": raw, "requested_direction": requested, "custom_logic": logic, "error": str(exc)}

def fetch_bars(symbol: str, timeframe: str, now: pd.Timestamp) -> tuple[pd.DataFrame, str, int]:
    records = BROWSER_MARKET_DATA.get(f"{symbol}|{timeframe}")
    url = f"browser-jsonp:{symbol}:{timeframe}"
    if isinstance(records, dict) and records.get("error"):
        raise ValueError(f"{symbol} {timeframe}：{records['error']}")
    if not isinstance(records, list) or not records:
        raise ValueError(f"{symbol} {timeframe} 没有返回 K 线")
    frame = pd.DataFrame(records).rename(columns={
        "d": "timestamp", "o": "open", "h": "high", "l": "low", "c": "close",
        "v": "volume", "p": "open_interest", "s": "settlement",
    })
    required = {"timestamp", "open", "high", "low", "close"}
    if not required.issubset(frame.columns):
        raise ValueError(f"{symbol} {timeframe} 缺少 OHLC 字段")
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")
    for column in ("open", "high", "low", "close", "volume", "open_interest", "settlement"):
        if column in frame:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    if "volume" not in frame:
        frame["volume"] = 0.0
    frame = frame.dropna(subset=["timestamp", "open", "high", "low", "close"])
    frame = frame.drop_duplicates("timestamp", keep="last").sort_values("timestamp").reset_index(drop=True)
    before = len(frame)
    if timeframe == "day":
        keep = frame.timestamp.dt.normalize() < now.normalize()
        if now.time() >= clock_time(15, 10):
            keep |= frame.timestamp.dt.normalize() == now.normalize()
        frame = frame.loc[keep].copy()
    else:
        minutes = int(timeframe.removesuffix("m"))
        frame = frame.loc[frame.timestamp + pd.Timedelta(minutes=minutes) <= now].copy()
    dropped = before - len(frame)
    frame = frame.reset_index(drop=True)
    if len(frame) < 70:
        raise ValueError(f"{symbol} {timeframe} 完整 K 线仅 {len(frame)} 根，至少需要 70 根")
    return frame, url, dropped


def browser_analyse(payload_json: str, market_json: str, now_iso: str) -> str:
    global BROWSER_MARKET_DATA
    try:
        payload = json.loads(payload_json)
        BROWSER_MARKET_DATA = json.loads(market_json)
        items = payload.get("instruments", [])
        if not isinstance(items, list) or not 1 <= len(items) <= 8:
            raise ValueError("请填写 1–8 个品种")
        equity = float(payload.get("account_equity", 10_000_000))
        if not math.isfinite(equity) or not 10_000 <= equity <= 1_000_000_000_000:
            raise ValueError("账户权益需在 1 万至 1 万亿元之间")
        now = pd.Timestamp(now_iso)
        ma_preset = str(payload.get("ma_preset", "trend"))
        if ma_preset not in MA_PRESETS:
            raise ValueError("均线参数只能选择 trend、swing 或 agile")
        results = [analyse_one(item, equity, now, ma_preset) for item in items]
        portfolio_limit = equity * 0.008
        planned = sum(max(item.get("planned_risk") or 0, item.get("reaction_setup", {}).get("planned_risk") or 0, item.get("ma_system", {}).get("setup", {}).get("planned_risk") or 0, confluence_planned_risk(item)) for item in results if item.get("status") == "ok")
        output = {
            "generated_at": str(now), "account_equity": equity, "results": results,
            "portfolio": {"risk_limit_pct": 0.008, "risk_limit": portfolio_limit, "planned_risk": planned, "within_limit": planned <= portfolio_limit},
            "method_note": "日线 → 60m → 15m；缠论/素论笔中枢为主干，AMA、三级别均线与 MACD 六循环作过滤。新浪 JSONP 获取截至生成时已收盘 K 线，全部计算在当前浏览器本地完成；任一品种失败不影响其他品种，也不回退旧数据。",
            "risk_note": "突破单 B 类单笔 0.20%，逆日线、支撑压力反应单、大小级别中枢背驰组合与逆日线均线单均为 C 类 0.10%，组合模型风险上限 0.80%。组合汇总按每个品种四类票据的最高风险计算，同一品种四类票据不得叠加。每手风险含 2 个最小跳动成本预留；该预留不是实际费用承诺。本工具不自动下单。",
        }
        for item in results:
            if item.get("status") == "ok":
                item["source"] = "新浪财经期货主连公开 K 线 · 浏览器本地复算"
        return json.dumps(output, ensure_ascii=False, allow_nan=False, default=str)
    except Exception as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)
