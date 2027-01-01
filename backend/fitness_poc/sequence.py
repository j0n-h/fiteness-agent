"""發力順序：腿、軀幹、手臂各自從什麼時候開始動。

每個部位只和自己的活動幅度比，所以拍攝角度略有不同、身材不同時仍可比較。
"""

from __future__ import annotations

import numpy as np

from .measure import Motion, Phases

START_SHARE = 0.10     # 走完自己幅度的 10% 視為開始動
MIN_CHANGE = {"°": 10.0, "%軀幹": 15.0}  # 變化比這個小，視為沒有參與
SAME_TIME_S = 0.1      # 相差不到 0.1 秒視為同時
MIN_SEEN = 0.8         # 拉的過程至少八成影格看得到
PARTS = {"legs": ("腿", "{view}_knee_flexion", "膝蓋伸直"), "trunk": ("軀幹", "trunk_lean", "後仰"),
         "arms": ("手臂", "{view}_reach", "手拉近肩膀")}  # 不用肘角：側面拉到底時手肘常被身體遮住


def part_starts(motion: Motion, phases: Phases) -> dict[str, float]:
    """回傳看得到且有參與的部位，各自開始動的時間（秒）。"""
    window = slice(phases.before, phases.peak + 1)
    found = {}
    for key, (_, name, _) in PARTS.items():
        series = motion.series[name.format(view=motion.view)]
        values = series.values[window]
        seen = np.isfinite(values)
        if len(values) < 5 or seen.mean() < MIN_SEEN or not seen[-1]:
            continue
        index = np.arange(len(values))
        values = np.interp(index, index[seen], values[seen])
        away = np.abs(values - values[-1])      # 離終點姿勢多遠
        if away.max() < MIN_CHANGE[series.unit]:
            continue
        # 上一次的回程也在範圍內，所以從「離終點最遠」之後才開始算
        last = np.flatnonzero(away >= (1 - START_SHARE) * away.max())[-1]
        found[key] = float(motion.time[phases.before + last])
    return found


def compare_sequence(reps: dict[str, list]) -> dict:
    """reps 的每一項是 (Motion, Phases)。時間都從該次最早動的部位起算。"""
    result = {"available": False, "reasons": [], "parts": [], "order": {}, "same_time_s": SAME_TIME_S}
    if next(iter(reps.values()))[0][0].view in ("front", "back"):
        result["reasons"] = ["正面／背面拍攝看不出膝蓋與軀幹的前後變化，需側面影片"]
        return result

    starts = {side: [part_starts(*rep) for rep in items] for side, items in reps.items()}
    shared = [key for key in PARTS if all(2 * sum(key in s for s in starts[side]) >= len(starts[side]) for side in reps)]
    if len(shared) < 2:
        result["reasons"] = ["兩段影片都看得清楚、而且有參與動作的部位不到兩個，無法排順序"]
        return result

    delays = {}
    for side, items in starts.items():
        whole = [s for s in items if all(key in s for key in shared)]
        if not whole:
            result["reasons"] = ["沒有一次動作能同時看清楚各部位"]
            return result
        delays[side] = [{key: (s[key] - min(s[k] for k in shared), s[key]) for key in shared} for s in whole]

    for key, (label, _, what) in PARTS.items():
        row = {"id": key, "label": label, "what": what, "available": key in shared, "reason": None}
        if key not in shared:
            row["reason"] = "至少一段影片看不清楚，或這個部位幾乎沒有動"
            result["parts"].append(row)
            continue
        spread = 0.0
        for side in reps:
            values = sorted(d[key] for d in delays[side])
            middle = values[(len(values) - 1) // 2]
            row[side] = {"delay_s": round(middle[0], 2), "time_s": round(middle[1], 4)}
            spread += float(np.subtract(*np.percentile([v[0] for v in values], [75, 25]))) / 2
        row["difference"] = round(row["user"]["delay_s"] - row["reference"]["delay_s"], 2)
        row["above_noise"] = bool(abs(row["difference"]) >= max(SAME_TIME_S, spread))
        result["parts"].append(row)

    rows = {row["id"]: row for row in result["parts"] if row["available"]}
    for side in reps:
        groups, previous = [], None
        for key in sorted(shared, key=lambda k: rows[k][side]["delay_s"]):
            delay = rows[key][side]["delay_s"]
            if previous is not None and delay - previous < SAME_TIME_S:
                groups[-1].append(key)   # 幾乎同時，不硬分先後
            else:
                groups.append([key])
            previous = delay
        result["order"][side] = [[rows[key]["label"] for key in PARTS if key in group] for group in groups]
    result["reps"] = {side: len(delays[side]) for side in reps}
    result["available"] = True
    return result
