"""比較兩段影片：找出每一次動作、檢查能不能比、對齊、列出差異與可跳轉的時間。"""

from __future__ import annotations

import numpy as np

from . import SCHEMA_VERSION
from .measure import (VIEW_NAMES, Motion, NotMeasurable, Phases, driver_candidates, fill_short_gaps, find_reps,
                      load_motion, pull_direction, select_range, unseen_reps, view_slots)
from .sequence import compare_sequence

YAW_TOLERANCE = 0.25      # 肩寬／軀幹長相差超過 25%，視為拍攝方位不同
MAX_STALL = 0.5           # 單一影格對到對方該階段一半以上時，對齊不可靠
# 小於此值的差異可能只是量測誤差。同一段影片改成鏡像、慢速、變速後重測，95% 的差距在 3%軀幹、3° 以內
# （右臂全程可見時），被身體遮到一部分的左臂約 5。鏡頭擺位造成的差異不包含在內
NOISE = {"°": 5.0, "%軀幹": 5.0, "秒": 0.1}
RANGE_NOISE = 2 ** 0.5    # 活動幅度是兩個時間點相減，誤差約為單一時間點的 √2 倍
MAIN_MOVEMENT = 0.6       # 只用幅度達到最大曲線六成的曲線分段，次要的晃動不算動作
ENOUGH_REPS = 3           # 兩邊都有這麼多次動作時，改挑幅度最大的曲線來分段
MIXED_REPS = 0.25         # 各次幅度的差距超過中位數的 25%，可能混了不同的練習
TYPICAL_DURATION = 0.25   # 時間和中位數相差 25% 以內的動作才拿來當代表
SIDES = ("reference", "user")
SIDE_LABEL = {"reference": "示範", "user": "本人"}


class _Rep:
    """一次動作。長度單位與視角只看這一次，鏡頭移動或縮放時不受其他段影響。"""

    def __init__(self, data: dict, phases: Phases):
        self.phases = phases
        self.motion = load_motion(data, slice(phases.start, phases.end + 1))

    @property
    def seconds(self) -> float:
        return float(self.motion.time[self.phases.end] - self.motion.time[self.phases.start])


def compare(reference: dict, user: dict, reference_range=(None, None), user_range=(None, None)) -> dict:
    result = {
        "schema_version": SCHEMA_VERSION,
        "method": {
            "alignment": "tslearn.metrics.dtw_path，依拉、停留、回程分段",
            "distance_is_not_a_score": "DTW 距離只用於對應時間，不代表正確率",
            "noise_floor": NOISE,
        },
        "reference": _describe(reference, reference_range),
        "user": _describe(user, user_range),
        "comparable": False,
        "reasons": [],
        "warnings": [],
        "metrics": [],
        "alignment": {"available": False, "reasons": []},
        "sequence": {"available": False, "reasons": [], "parts": [], "order": {}},
    }
    data, selected = {"reference": reference, "user": user}, {"reference": reference_range, "user": user_range}
    if reference["view"] != user["view"]:
        return _blocked(result, f"視角不符：示範是{VIEW_NAMES[reference['view']]}，本人是{VIEW_NAMES[user['view']]}")
    try:
        whole, windows = {}, {}
        for side in SIDES:
            windows[side] = select_range(load_motion(data[side]), *selected[side])
            whole[side] = load_motion(data[side], windows[side])
            result[side]["view_slots"] = view_slots(whole[side], windows[side])
        shared = _shared_reps(whole, windows)
        found = {s: [_Rep(data[s], p) for p in phases] for s, phases in shared.items()}
        unseen = {s: [_Rep(data[s], p) for p in unseen_reps(whole[s], windows[s], shared[s])] for s in SIDES}
    except NotMeasurable as error:
        # 找不到動作常是因為視角選錯，先說這個原因
        wrong = [_view_problem(s, whole[s].view, [whole[s].measured_view]) for s in SIDES
                 if s in whole and {whole[s].view, whole[s].measured_view} == {"front", "back"}]
        return _blocked(result, *(wrong or [str(error)]))

    usable = {side: _usable_reps(found[side]) for side in SIDES}
    problems = [_view_problem(side, data[side]["view"], [r.motion.measured_view for r in found[side]])
                for side in SIDES if not usable[side]]
    if problems:
        for side in SIDES:
            result[side]["reps"] = [_describe_rep(r, r in usable[side], False) for r in found[side]]
        return _blocked(result, *problems)

    usable["user"], same_yaw = _closest_view(usable["reference"], usable["user"])
    if not same_yaw:
        result["warnings"].append("兩段影片的拍攝方位差距較大，已停用會受方位影響的角度與左右位移")
    for side in SIDES:
        sizes = [r.phases.amplitude for r in usable[side]]
        if np.subtract(*np.percentile(sizes, [75, 25])) > MIXED_REPS * np.median(sizes):
            result["warnings"].append(f"{SIDE_LABEL[side]}影片中各次動作的幅度差很多，可能混了不同的練習。"
                                      "請用下方的比較範圍選出同一種動作，結果會更準")
    shown = _representative(usable)
    motions, phases = ({s: getattr(shown[s], part) for s in SIDES} for part in ("motion", "phases"))
    for side in SIDES:
        result[side].update(
            measured_view=motions[side].measured_view, shoulder_to_torso_ratio=round(motions[side].shoulder_ratio, 3),
            reps=sorted([_describe_rep(r, r in usable[side], r is shown[side]) for r in found[side]]
                        + [_describe_rep(r, False, False, seen=False) for r in unseen[side]], key=lambda r: r["start_s"]))

    result["comparable"] = True
    for side in SIDES:
        result[side]["phases"] = _phase_times(motions[side], phases[side])
    alignment, pairs = _align(motions, phases, same_yaw)
    result["alignment"] = alignment
    result["metrics"] = (
        _timing_metrics(usable)
        + _value_metrics(usable, same_yaw)
        + _path_metrics(motions, pairs, same_yaw)
        + _disabled_metrics(motions["reference"])
    )
    result["sequence"] = compare_sequence({s: [(r.motion, r.phases) for r in usable[s]] for s in SIDES})
    order = list(dict.fromkeys(m["group"] for m in result["metrics"]))
    result["metrics"].sort(key=lambda m: order.index(m["group"]))
    return result


def _describe(data: dict, selected) -> dict:
    return {
        "video_id": data["video"]["video_id"],
        "file_name": data["video"]["file_name"],
        "view": data["view"],
        "selected_range_s": list(selected),
        "tracking_coverage": data["analysis"]["tracking_coverage"],
    }


def _blocked(result: dict, *reasons: str) -> dict:
    result["reasons"] = list(reasons)
    result["alignment"]["reasons"] = ["無法比較，保留兩段影片原速回放"]
    return result


def _usable_reps(reps: list[_Rep]) -> list[_Rep]:
    """優先用符合所選視角的動作。都不符合但有斜向的，仍可比時間與高度。"""
    view = reps[0].motion.view
    expected = view if view in ("front", "back") else "side"
    return ([r for r in reps if r.motion.measured_view == expected]
            or [r for r in reps if r.motion.measured_view == "oblique"])


def _view_problem(side: str, chosen: str, views: list[str]) -> str:
    return (f"{SIDE_LABEL[side]}影片選擇「{VIEW_NAMES[chosen]}」，"
            f"但畫面量到的是「{VIEW_NAMES[max(set(views), key=views.count)]}」")


def _closest_view(reference: list[_Rep], user: list[_Rep]) -> tuple[list[_Rep], bool]:
    """本人只留拍攝方位和示範接近的動作。一次都沒有時全部保留，並回報方位不同。"""
    if any(r.motion.measured_view == "oblique" for r in reference + user):
        return user, False
    if reference[0].motion.view in ("left", "right"):
        return user, True
    target = float(np.median([r.motion.shoulder_ratio for r in reference]))
    near = [r for r in user if abs(r.motion.shoulder_ratio - target) <= YAW_TOLERANCE * max(r.motion.shoulder_ratio, target)]
    return near or user, bool(near)


def _representative(reps: dict[str, list[_Rep]]) -> dict[str, _Rep]:
    """並排播放與對齊用的那一次：時間不特別長或短，而且兩邊拍攝方位最接近。"""
    typical = {}
    for side in SIDES:
        middle = float(np.median([r.seconds for r in reps[side]]))
        typical[side] = [r for r in reps[side] if abs(r.seconds - middle) <= TYPICAL_DURATION * middle] or reps[side]
    pairs = [(a, b) for a in typical["reference"] for b in typical["user"]]
    best = min(pairs, key=lambda p: abs(p[0].motion.shoulder_ratio - p[1].motion.shoulder_ratio))
    return dict(zip(SIDES, best))


def _describe_rep(rep: _Rep, used: bool, shown: bool, seen: bool = True) -> dict:
    at = lambda index: round(float(rep.motion.time[index]), 4)
    return {"start_s": at(rep.phases.start), "peak_s": at(rep.phases.peak), "end_s": at(rep.phases.end),
            "view": rep.motion.measured_view, "used": used, "shown": shown, "seen": seen}


def _shared_reps(motions: dict, windows: dict) -> dict[str, list[Phases]]:
    """兩段影片必須用同一條曲線分段，才是在比同一件事。先求找得到夠多次，再挑幅度最大的曲線。"""
    amplitudes = {s: driver_candidates(motions[s], windows[s]) for s in SIDES}
    both = {name: min(amplitudes[s][name] for s in SIDES) for name in set(amplitudes["reference"]) & set(amplitudes["user"])}
    shared = sorted(name for name, size in both.items() if size >= MAIN_MOVEMENT * max(both.values()))
    if not shared:
        raise NotMeasurable("動作範圍內，兩段影片沒有共同看得清楚、而且有明顯移動的手肘或手腕")
    options, problems = [], []
    for name in shared:
        direction = pull_direction(motions["reference"], windows["reference"], name)
        reps = {s: find_reps(motions[s], windows[s], name, direction) for s in SIDES}
        if all(reps.values()):
            enough = min(ENOUGH_REPS, *(len(r) for r in reps.values()))
            options.append((enough, both[name], reps))
        elif reps["reference"] and find_reps(motions["user"], windows["user"], name, -direction):
            problems.append("兩段動作的方向相反，請確認都從同樣的預備姿勢開始")
        else:
            missing = "與".join(SIDE_LABEL[s] for s in SIDES if not reps[s])
            problems.append(f"{missing}影片找不到完整的一來一回，請讓範圍從預備姿勢開始、回到預備姿勢結束")
    if not options:
        raise NotMeasurable(max(set(problems), key=problems.count))
    return max(options, key=lambda o: o[:2])[2]


def _phase_times(motion: Motion, phases: Phases) -> dict:
    at = lambda index: round(float(motion.time[index]), 4)
    return {
        "driver": motion.series[phases.driver].label,
        "start_s": at(phases.start), "pull_end_s": at(phases.pull_end), "peak_s": at(phases.peak),
        "return_start_s": at(phases.return_start), "end_s": at(phases.end),
    }


# ---- 對齊 ----

def _align(motions: dict, phases: dict, same_yaw: bool) -> tuple[dict, list[tuple[int, int, str]]]:
    from tslearn.metrics import dtw_path

    span = {s: slice(phases[s].start, phases[s].end + 1) for s in SIDES}
    features = {}
    for name, series in motions["reference"].series.items():
        if (series.yaw_sensitive and not same_yaw) or not name.startswith(("left_", "right_", "trunk")):
            continue
        both = [fill_short_gaps(motions[s].series[name].values[span[s]]) for s in SIDES]
        if any(v is None for v in both):
            continue
        spread = np.ptp(np.concatenate(both))
        if spread > 2 * NOISE[series.unit]:
            features[name] = [v / spread for v in both]  # 共用尺度，保留兩人幅度差異
    if len(features) < 2:
        return {"available": False, "reasons": ["可用來對齊的曲線少於兩條，保留原速回放"]}, []

    stacked = [np.column_stack([v[i] for v in features.values()]) for i in range(2)]
    pairs, distances = [], {}
    bounds = [("拉", "start", "pull_end"), ("停留", "pull_end", "return_start"), ("回程", "return_start", "end")]
    for label, first, last in bounds:
        cuts = [(getattr(phases[s], first), getattr(phases[s], last)) for s in SIDES]
        parts = [stacked[i][cuts[i][0] - span[s].start: cuts[i][1] - span[s].start + 1] for i, s in enumerate(SIDES)]
        path, distance = dtw_path(*parts)
        distances[label] = round(float(distance) / len(path), 4)
        steps = np.array(path)
        if label != "停留":  # 停留長短本來就可能差很多，不檢查
            for i in range(2):
                longest = np.bincount(steps[:, i]).max() / len(parts[1 - i])
                if min(map(len, parts)) >= 6 and longest > MAX_STALL:
                    return {"available": False, "reasons": [f"{label}的過程找不到可靠對應，保留原速回放"]}, []
        pairs += [(cuts[0][0] + a, cuts[1][0] + b, label) for a, b in path]

    pairs = list(dict.fromkeys(pairs))
    reference_time, user_time = motions["reference"].time, motions["user"].time
    return {
        "available": True,
        "reasons": [],
        "features": [motions["reference"].series[n].label for n in features],
        "mean_step_distance": distances,
        "reference_to_user": _index(pairs, 0, reference_time, user_time),
        "user_to_reference": _index(pairs, 1, user_time, reference_time),
    }, pairs


def _index(pairs: list, own: int, own_time: np.ndarray, other_time: np.ndarray) -> dict:
    """每個己方影格對應的對方影格。一對多時取中間那格。"""
    matches: dict[int, list[int]] = {}
    for pair in pairs:
        matches.setdefault(pair[own], []).append(pair[1 - own])
    frames = sorted(matches)
    other = [sorted(matches[f])[len(matches[f]) // 2] for f in frames]
    return {
        "frame": frames, "time_s": [round(float(own_time[f]), 4) for f in frames],
        "matched_frame": other, "matched_time_s": [round(float(other_time[f]), 4) for f in other],
    }


# ---- 差異 ----

def _metric(key, label, group, unit, values, times, reason=None, noise=1.0) -> dict:
    available = reason is None and all(v is not None and np.isfinite(v) for v in values)
    digits = 2 if unit == "秒" else 1
    reference, user = (round(float(v), digits) if v is not None and np.isfinite(v) else None for v in values)
    difference = round(user - reference, digits) if available else None
    return {
        "id": key, "label": label, "group": group, "unit": unit, "available": available,
        "reference": reference, "user": user, "difference": difference,
        "above_noise": bool(abs(difference) >= NOISE[unit] * noise) if available else None,
        "reference_time_s": round(float(times[0]), 4) if times[0] is not None else None,
        "user_time_s": round(float(times[1]), 4) if times[1] is not None else None,
        "reason": None if available else reason,
    }


def _middle(samples: list[tuple]) -> tuple[float | None, float | None, float]:
    """多次動作取中間那一次的值與時間，按下時看到的就是表上的數字。另回傳各次之間的差距。"""
    seen = sorted((float(v), float(t)) for v, t in samples if v is not None and np.isfinite(v))
    if 2 * len(seen) < len(samples) or not seen:
        return None, float(samples[0][1]), 0.0
    spread = float(np.subtract(*np.percentile([v for v, _ in seen], [75, 25])))
    return *seen[(len(seen) - 1) // 2], spread


def _middle_metric(key, label, group, unit, samples: dict, reason=None, noise=1.0) -> dict:
    values, times, spreads = zip(*(_middle(samples[s]) for s in SIDES))
    metric = _metric(key, label, group, unit, values, times, reason, noise)
    # 差異要大於自己每次動作之間的變化，才算真的不同
    if metric["above_noise"] and abs(metric["difference"]) <= sum(spreads) / 2:
        metric["above_noise"] = False
    metric["spread"] = {s: round(v, 2 if unit == "秒" else 1) for s, v in zip(SIDES, spreads)}
    return metric


def _timing_metrics(reps: dict) -> list[dict]:
    rows = [("pull", "拉的時間", "start", "pull_end"), ("hold", "停留時間（終點 10% 幅度內）", "pull_end", "return_start"),
            ("return", "回程時間", "return_start", "end"), ("total", "整次時間", "start", "end")]
    output = []
    for key, label, first, last in rows:
        samples = {}
        for side in SIDES:
            bounds = [(r.motion.time[getattr(r.phases, first)], r.motion.time[getattr(r.phases, last)]) for r in reps[side]]
            samples[side] = [(end - start, start) for start, end in bounds]
        output.append(_middle_metric(f"time_{key}", label, "節奏", "秒", samples))
    return output


def _value_metrics(reps: dict, same_yaw: bool) -> list[dict]:
    output = []
    for name, series in reps["reference"][0].motion.series.items():
        blocked = _yaw_reason(series, same_yaw)
        peaks, ranges = {}, {}
        for side in SIDES:
            curves = [(r.motion.series[name].measured, r.phases, r.motion.time) for r in reps[side]]
            peaks[side] = [(c[p.peak], t[p.peak]) for c, p, t in curves]
            ranges[side] = [(_range_of(c[p.start: p.end + 1]), t[p.peak]) for c, p, t in curves]
        output.append(_middle_metric(f"peak_{name}", series.label, "拉到終點時", series.unit, peaks,
                                     blocked or _missing(peaks, series.reason)))
        if name.endswith("_gap"):
            continue
        reason = blocked or (_missing(ranges, "") and f"動作過程超過一成時間無法量測：{series.reason}")
        output.append(_middle_metric(f"range_{name}", series.label, "整次活動幅度", series.unit, ranges, reason,
                                     noise=RANGE_NOISE))
    return output


def _range_of(part: np.ndarray) -> float | None:
    return float(np.nanmax(part) - np.nanmin(part)) if np.isfinite(part).mean() >= 0.9 else None


def _missing(samples: dict, reason: str) -> str | None:
    missing = [SIDE_LABEL[s] for s in SIDES if _middle(samples[s])[0] is None]
    return f"{'與'.join(missing)}影片：{reason}" if missing else None


def _path_metrics(motions: dict, pairs: list, same_yaw: bool) -> list[dict]:
    """拉與回程中，對齊後差異最大的時間點。

    手臂快速移動時，對齊只要差一個影格就會出現 8° 的假差異。因此每一點都和對方前後各一個影格比，
    取差距最小的那格，只留下差一格也解釋不了的差異。
    """
    output = []
    for phase in ("拉", "回程"):
        moving = np.array([(a, b) for a, b, label in pairs if label == phase])
        if not len(moving):
            continue
        for name, series in motions["reference"].series.items():
            if _yaw_reason(series, same_yaw):
                continue
            other = motions["user"].series[name].measured
            nearby = np.clip(moving[:, 1:] + np.array([[0, -1, 1]]), 0, len(other) - 1)
            gaps = other[nearby] - series.measured[moving[:, 0]][:, None]
            seen = np.isfinite(gaps[:, 0])
            if seen.mean() < 0.9:
                continue  # 缺太多時，最大值可能剛好落在看不到的地方
            size = np.where(np.isfinite(gaps), np.abs(gaps), np.inf)
            best = size.argmin(axis=1)
            k = int(np.argmax(np.where(seen, size.min(axis=1), -1)))
            a, b = moving[k, 0], nearby[k, best[k]]
            output.append(_metric(f"path_{phase}_{name}", series.label, f"{phase}的過程差最多的時間點", series.unit,
                                  [series.measured[a], other[b]], [motions["reference"].time[a], motions["user"].time[b]]))
    return output


def _disabled_metrics(motion: Motion) -> list[dict]:
    return [_metric(f"disabled_{key}", label, "這個視角無法判定", "%軀幹", [None, None], [None, None], reason)
            for key, (label, reason) in motion.disabled.items()]


def _yaw_reason(series, same_yaw: bool) -> str | None:
    return "兩段影片的拍攝方位差距較大，此項不可比" if series.yaw_sensitive and not same_yaw else None
