"""由統一格式計算可比較的指標曲線，找出每一次動作、它的階段與拍攝視角。

角度沿用 Sports2D 的 MOT。只有兩種情況改用 TRC 座標：
- MOT 沒有的量：肘、腕相對肩膀的高度與位移，左右高度差。
- MOT 定義不適用：正面／背面時 Sports2D 會把單側 x 座標變號，使跨左右的「肩線角」失真。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

SEGMENT_MIN = 0.25        # 上臂或前臂的投影長度低於軀幹的 25% 時，肘角不可靠
ANGLE_AGREEMENT = 10.0    # MOT 肘角與畫面骨架相差超過 10° 時不採用
REST_EDGE = 0.05          # 離預備姿勢 5% 幅度內，視為尚未開始或已回到定位
HOLD_EDGE = 0.10          # 離終點 10% 幅度內，視為停留
MIN_AMPLITUDE = 15.0      # 動作幅度至少為軀幹長的 15%，否則無法可靠分段
MAX_MISSING = 0.10        # 用來分段或對齊的曲線，缺值不得超過 10%

# 關節出鏡時，模型仍會以高可信度把它標在畫面邊緣。實測離邊緣不到軀幹長的 4% 時，誤差由 3% 升到 14%
EDGE_MARGIN = 0.05

# 插值與忽隱忽現的點只供分段和對齊，不拿來報差異。同片重複量測時，這些點的誤差可達軀幹長的 10%
STEADY_WINDOW_S = 0.1     # 前後各看 0.1 秒
STEADY_SHARE = 0.8        # 其中至少八成影格直接偵測到，才算穩定看得見

# 看「最窄的時候」：面向或背對鏡頭的人，肩寬不會變窄；側面的人拉到底時，肩膀卻會看起來變寬。
# 實測最窄 10% 的肩寬／軀幹長：正面與背面 0.45–0.55，側面 0.10–0.17
FRONTAL_RATIO = 0.42      # 最窄時仍達此值，視為正面或背面
SIDE_RATIO = 0.30         # 最窄時低於此值，視為側面
NARROWEST = 10            # 取最窄的 10%，避免單一影格跳動
VIEW_SLOTS = 15           # 把選取範圍平均切成幾段，各自判斷視角
SLOT_SPAN_S = 4.0         # 一段太短時看不到完整動作，至少取前後共 4 秒來判斷

MAX_JOIN_S = 0.3          # 缺口超過這個長度就分開找動作，不跨缺口拼湊
COMPLETE_REP = 0.5        # 幅度不到其他次的一半，視為只做一半
MIN_KNOWN_REPS = 3        # 至少有三次可對照，才用其他曲線指出看不清楚的動作

SIDE_NAMES = {"right": "右", "left": "左"}
VIEW_NAMES = {"front": "正面", "back": "背面", "left": "左側面", "right": "右側面", "oblique": "斜向", "side": "側面",
              "unknown": "看不到人"}


@dataclass
class Series:
    label: str
    unit: str
    values: np.ndarray      # 含短缺口插值，供分段與對齊
    measured: np.ndarray    # 只留穩定看得見的影格，供報告差異
    yaw_sensitive: bool     # 拍攝方位不同就不能比較
    reason: str             # 缺值時的說明


@dataclass
class Motion:
    """一段影片的全部曲線。長度單位與視角只看指定的影格範圍，鏡頭遠近改變時各次動作有自己的尺。"""
    time: np.ndarray
    view: str
    measured_view: str
    shoulder_ratio: float
    shoulders: np.ndarray   # 每格的左右肩水平距離／當格軀幹長，面向鏡頭為正
    torso_px: float
    series: dict[str, Series]
    disabled: dict[str, tuple[str, str]] = field(default_factory=dict)  # 指標 -> (名稱, 停用原因)


@dataclass
class Phases:
    driver: str
    start: int
    pull_end: int       # 到達終點附近
    peak: int
    return_start: int   # 開始離開終點
    end: int
    direction: int
    amplitude: float
    before: int = 0     # 上一次的頂點，或這段追蹤的開頭。發力順序從這裡開始找


class NotMeasurable(ValueError):
    """這個範圍無法可靠分段，訊息說明原因。"""


def load_motion(data: dict, window: slice = slice(None)) -> Motion:
    points = {
        name: np.column_stack([np.array(k["x"], float), np.array(k["y"], float)])
        for name, k in data["keypoints"].items()
    }
    if data["mirrored"]:  # 疊圖沿用畫面座標，量測時翻回真實方向
        for xy in points.values():
            xy[:, 0] = data["video"]["width"] - xy[:, 0]
    trunk_length = np.linalg.norm(points["Neck"] - points["Hip"], axis=1)
    if not np.isfinite(trunk_length[window]).any():
        raise NotMeasurable("整段影片都看不到完整軀幹，請讓肩膀到髖部入鏡")
    torso = float(np.nanmedian(trunk_length[window]))
    view = data["view"]
    time = np.array(data["frames"]["time_s"], float)
    limit = np.array([data["video"]["width"], data["video"]["height"]]) - EDGE_MARGIN * torso
    for xy in points.values():
        with np.errstate(invalid="ignore"):
            xy[((xy < EDGE_MARGIN * torso) | (xy > limit)).any(axis=1)] = np.nan
    steady = {name: _steady(np.array(k["status"]) == 1, time) for name, k in data["keypoints"].items()}

    def series(label, unit, values, needs, yaw_sensitive, reason):
        seen = np.logical_and.reduce([steady[n] for n in needs])
        return Series(label, unit, values, np.where(seen, values, np.nan), yaw_sensitive, reason)

    shoulders = (points["LShoulder"][:, 0] - points["RShoulder"][:, 0]) / trunk_length
    seen_shoulders = shoulders[window][np.isfinite(shoulders[window])]
    ratio = float(np.median(np.abs(seen_shoulders))) if len(seen_shoulders) else 0.0

    motion = Motion(time, view, judge_view(shoulders[window]), ratio, shoulders, torso, {})
    frontal = view in ("front", "back")
    for side in ("right", "left") if frontal else (view,):
        _arm_series(motion, points, data["angles"], side, frontal, series)
    if frontal:
        for part, label in (("elbow_height", "手肘"), ("wrist_height", "手腕")):
            left, right = motion.series[f"left_{part}"].values, motion.series[f"right_{part}"].values
            joint = part.split("_")[0].capitalize()
            motion.series[f"{part}_gap"] = series(
                f"{label}左右高度差（右減左）", "%軀幹", right - left,
                ("LShoulder", "RShoulder", f"L{joint}", f"R{joint}"), False, f"至少一側{label}看不清楚")
        motion.series["shoulder_gap"] = series(
            "肩膀左右高度差（右減左）", "%軀幹", (points["LShoulder"][:, 1] - points["RShoulder"][:, 1]) / torso * 100,
            ("LShoulder", "RShoulder"), False, "至少一側肩膀看不清楚")
        motion.disabled["trunk_lean"] = ("軀幹後仰角", "正面／背面拍攝看不出前後傾斜，需側面影片")
    else:
        trunk = np.array(data["angles"]["trunk"]["values"], float)
        motion.series["trunk_lean"] = series(
            "軀幹後仰角（正值為後仰）", "°", _wrap(trunk - 90), ("Neck", "Hip"), True, "軀幹看不清楚")
        prefix, name = view[0].upper(), SIDE_NAMES[view]
        leg = [f"{prefix}{part}" for part in ("Hip", "Knee", "Ankle")]
        motion.series[f"{view}_knee_flexion"] = series(
            f"{name}膝彎曲角度（畫面投影）", "°", _flexion(data["angles"][f"{view}_knee"], *(points[n] for n in leg), torso),
            leg, True, f"{name}腿被遮住、出鏡或朝向鏡頭")
        reach = np.linalg.norm(points[f"{prefix}Wrist"] - points[f"{prefix}Shoulder"], axis=1)
        motion.series[f"{view}_reach"] = series(
            f"{name}手腕到肩膀的距離（變短代表手臂在拉）", "%軀幹", reach / torso * 100,
            (f"{prefix}Wrist", f"{prefix}Shoulder"), True, f"{name}手腕或肩膀看不清楚")
        travel = points[f"{prefix}Wrist"][:, 0] - points[f"{prefix}Ankle"][:, 0]
        motion.series[f"{view}_wrist_travel"] = series(
            f"{name}手腕離腳踝的水平距離（向前為正）", "%軀幹", travel * (1 if view == "right" else -1) / torso * 100,
            (f"{prefix}Wrist", f"{prefix}Ankle"), True, f"{name}手腕或腳踝看不清楚")
        other = "left" if view == "right" else "right"
        motion.disabled[f"{other}_arm"] = (f"{SIDE_NAMES[other]}臂各項指標", "側面拍攝時，遠側手臂被身體遮住")
        motion.disabled["elbow_height_gap"] = ("手肘左右高度差", "側面拍攝無法比較左右，需正面或背面影片")
    motion.series["head_height"] = series(
        "頭頂到肩線的高度（變小可能是聳肩或低頭）", "%軀幹",
        (points["Neck"][:, 1] - points["Head"][:, 1]) / torso * 100, ("Neck", "Head"), False, "頭部看不清楚")
    return motion


def _steady(detected: np.ndarray, time: np.ndarray) -> np.ndarray:
    first = np.searchsorted(time, time - STEADY_WINDOW_S - 1e-6)
    last = np.searchsorted(time, time + STEADY_WINDOW_S + 1e-6)
    total = np.r_[0, np.cumsum(detected)]
    return detected & ((total[last] - total[first]) / (last - first) >= STEADY_SHARE)


def judge_view(shoulders: np.ndarray) -> str:
    """由每格的肩寬比例判斷拍攝視角。"""
    seen = shoulders[np.isfinite(shoulders)]
    if len(seen) < 3:
        return "unknown"
    narrowest = np.percentile(np.abs(seen), NARROWEST)
    if narrowest >= FRONTAL_RATIO:
        return "front" if np.median(seen) > 0 else "back"   # 面向鏡頭時，本人的左肩在畫面右邊
    return "side" if narrowest <= SIDE_RATIO else "oblique"


def view_slots(motion: Motion, window: slice) -> list[dict]:
    """把選取範圍平均切成 15 段，各自判斷視角。鏡頭中途移動時，看得出哪一段變了。"""
    first, last = float(motion.time[window][0]), float(motion.time[window][-1])
    edges = np.linspace(first, last, VIEW_SLOTS + 1)
    inside = np.zeros(len(motion.time), dtype=bool)
    inside[window] = True
    slots = []
    for start, end in zip(edges, edges[1:]):
        reach = max((end - start) / 2, SLOT_SPAN_S / 2)
        near = inside & (np.abs(motion.time - (start + end) / 2) <= reach + 1e-6)
        own = inside & (motion.time >= start - 1e-6) & (motion.time <= end + 1e-6)
        present = np.isfinite(motion.shoulders[own]).mean() >= 0.2 if own.any() else False
        slots.append({"start_s": round(float(start), 3), "end_s": round(float(end), 3),
                      "view": judge_view(motion.shoulders[near]) if present else "unknown"})
    return slots


def _flexion(angle: dict, start: np.ndarray, joint: np.ndarray, end: np.ndarray, torso: float) -> np.ndarray:
    """MOT 的關節彎曲角。0° 為伸直，畫面上太短或和骨架不符時不採用。

    MOT 角度帶正負號且可能繞圈（實測出現 394.8°），折回 0–180°。
    """
    flexion = np.abs(_wrap(np.array(angle["values"], float)))
    a, b = start - joint, end - joint
    lengths = np.linalg.norm(a, axis=1), np.linalg.norm(b, axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        drawn = 180 - np.degrees(np.arccos(np.clip((a * b).sum(axis=1) / (lengths[0] * lengths[1]), -1, 1)))
        usable = (np.minimum(*lengths) >= SEGMENT_MIN * torso) & (np.abs(flexion - drawn) <= ANGLE_AGREEMENT)
    return np.where(usable, flexion, np.nan)


def _arm_series(motion: Motion, points: dict, angles: dict, side: str, frontal: bool, series) -> None:
    prefix, name = side[0].upper(), SIDE_NAMES[side]
    shoulder, elbow, wrist = (points[f"{prefix}{part}"] for part in ("Shoulder", "Elbow", "Wrist"))
    scale = 100 / motion.torso_px

    if frontal:  # 往身體外側為正
        outward = (1 if side == "right" else -1) * (1 if motion.view == "back" else -1)
        direction, across = outward, "向外"
    else:        # 往臉朝的方向為正
        direction, across = (1 if side == "right" else -1), "向前"

    hidden = "{}被遮住、出鏡或可信度不足"
    for part, label, joint in (("elbow", "手肘", elbow), ("wrist", "手腕", wrist)):
        needs, reason = (f"{prefix}Shoulder", f"{prefix}{part.capitalize()}"), hidden.format(name + label)
        motion.series[f"{side}_{part}_height"] = series(
            f"{name}{label}相對肩膀高度", "%軀幹", (shoulder[:, 1] - joint[:, 1]) * scale, needs, False, reason)
        motion.series[f"{side}_{part}_out"] = series(
            f"{name}{label}{across}距離", "%軀幹", (joint[:, 0] - shoulder[:, 0]) * direction * scale, needs, True, reason)

    motion.series[f"{side}_elbow_flexion"] = series(
        f"{name}手肘彎曲角度（畫面投影）", "°", _flexion(angles[f"{side}_elbow"], shoulder, elbow, wrist, motion.torso_px),
        (f"{prefix}Shoulder", f"{prefix}Elbow", f"{prefix}Wrist"), True,
        f"{name}臂朝向鏡頭或被遮住，畫面上的長度太短，角度不可靠")


def _wrap(angle: np.ndarray) -> np.ndarray:
    return (angle + 180) % 360 - 180


def select_range(motion: Motion, start_s: float | None, end_s: float | None) -> slice:
    start = 0 if start_s is None else int(np.searchsorted(motion.time, start_s - 1e-6))
    end = len(motion.time) if end_s is None else int(np.searchsorted(motion.time, end_s + 1e-6))
    if end - start < 10:
        raise NotMeasurable("選取的範圍不足 10 個影格，請確認起訖時間")
    return slice(start, end)


def fill_short_gaps(values: np.ndarray) -> np.ndarray | None:
    """分段與對齊需要連續曲線。缺值超過 10% 或端點缺值時不補，回傳 None。"""
    missing = ~np.isfinite(values)
    if missing[0] or missing[-1] or missing.mean() > MAX_MISSING:
        return None
    if not missing.any():
        return values
    index = np.arange(len(values))
    return np.interp(index, index[~missing], values[~missing])


def driver_candidates(motion: Motion, window: slice) -> dict[str, float]:
    """可用來分段的位移曲線與它的幅度。單位都是軀幹長的百分比，能直接比幅度。"""
    kinds = ("elbow_height", "wrist_height", "elbow_out", "wrist_out", "wrist_travel")
    found = {}
    for name, series in motion.series.items():
        if name.split("_", 1)[-1] in kinds and name.startswith(("left_", "right_")):
            seen = series.values[window][np.isfinite(series.values[window])]
            if len(seen) >= 10 and (spread := float(np.ptp(np.percentile(seen, [2, 98])))) >= MIN_AMPLITUDE:
                found[name] = spread
    return found


def pull_direction(motion: Motion, window: slice, driver: str) -> int:
    """影片開頭是預備姿勢，動作往另一頭走。1 表示數值變大是「拉」，-1 相反。"""
    values = motion.series[driver].values[window]
    seen = values[np.isfinite(values)]
    low, high = np.percentile(seen, [2, 98])
    return 1 if np.median(seen[:5]) - low <= high - np.median(seen[:5]) else -1


def find_reps(motion: Motion, window: slice, driver: str, direction: int) -> list[Phases]:
    """找出範圍內每一次完整的一來一回。追蹤中斷處前後分開找。"""
    from scipy.signal import find_peaks

    curve = direction * motion.series[driver].values
    frames = np.arange(len(curve))[window]
    frames = frames[np.isfinite(curve[frames])]
    if len(frames) < 10:
        return []
    needed = max(MIN_AMPLITUDE, float(np.ptp(np.percentile(curve[frames], [2, 98]))) / 2)
    reps = []
    for run in np.split(frames, np.flatnonzero(np.diff(motion.time[frames]) > MAX_JOIN_S) + 1):
        first = int(run[0])
        values = np.interp(np.arange(first, run[-1] + 1), run, curve[run])
        peaks = find_peaks(np.r_[values[0], values, values[-1]], prominence=needed)[0] - 1
        if not len(peaks):
            continue
        rests = [int(values[: peaks[0] + 1].argmin())]
        rests += [int(a + values[a: b + 1].argmin()) for a, b in zip(peaks, np.r_[peaks[1:], len(values) - 1])]
        for i, (start, end) in enumerate(zip(rests, rests[1:])):
            if end - start < 10:
                continue
            try:
                phases = find_phases(motion, slice(first + start, first + end + 1), driver)
            except NotMeasurable:
                continue
            if phases.direction == direction:
                phases.before = first + (int(peaks[i - 1]) if i else 0)
                reps.append(phases)
    typical = np.median([r.amplitude for r in reps]) if reps else 0
    return [r for r in reps if r.amplitude >= COMPLETE_REP * typical]


def unseen_reps(motion: Motion, window: slice, found: list[Phases]) -> list[Phases]:
    """手看不清楚而沒算到的動作，只用來提示，不拿來計算。

    改看軀幹等其他曲線。那條曲線必須和已找到的每一次動作一一對應，才相信它在其他時段也代表同一種動作。
    """
    if len(found) < MIN_KNOWN_REPS:
        return []
    hand = np.isfinite(motion.series[found[0].driver].values)
    best, missed = 0.0, []
    for name, series in motion.series.items():
        seen = float(np.isfinite(series.values[window]).mean())
        if name == found[0].driver or seen <= best:
            continue
        for direction in (1, -1):
            others = find_reps(motion, window, name, direction)
            if all(sum(r.start <= o.peak <= r.end for o in others) == 1 for r in found):
                best = seen
                missed = [o for o in others if not any(r.start <= o.peak <= r.end for r in found)
                          and hand[o.start: o.end + 1].mean() < 1 - MAX_MISSING]
    return missed


def find_phases(motion: Motion, window: slice, driver: str) -> Phases:
    """單次動作：起點 → 到達終點 → 停留 → 開始回程 → 結束。"""
    from scipy.signal import find_peaks

    values = fill_short_gaps(motion.series[driver].values[window])
    if values is None:
        raise NotMeasurable("動作範圍內的追蹤缺口太多")
    first, last = float(np.median(values[:3])), float(np.median(values[-3:]))
    offset = values - (first + last) / 2
    peak = int(np.argmax(np.abs(offset)))
    direction = 1 if offset[peak] > 0 else -1
    rise, fall = direction * (values[peak] - first), direction * (values[peak] - last)
    amplitude = min(rise, fall)
    if amplitude < MIN_AMPLITUDE:
        raise NotMeasurable("看不到完整的一來一回，請讓範圍從預備姿勢開始、回到預備姿勢結束")

    peaks, _ = find_peaks(direction * np.r_[first, values, last], prominence=amplitude / 2)
    if len(peaks) > 1:
        times = "、".join(f"{motion.time[window][min(max(p - 1, 0), len(values) - 1)]:.2f}" for p in peaks)
        raise NotMeasurable(f"範圍內有 {len(peaks)} 次動作（頂點約在 {times} 秒），請縮小到一次")

    # 基準取頂點前後最接近預備姿勢的位置，不用範圍的第一格：選取範圍時，手可能還在往預備姿勢移動
    signed = direction * values
    rest_before, rest_after = signed[: peak + 1].min(), signed[peak:].min()
    before = np.flatnonzero(signed[: peak + 1] <= rest_before + REST_EDGE * (signed[peak] - rest_before))
    after = np.flatnonzero(signed[peak:] <= rest_after + REST_EDGE * (signed[peak] - rest_after))
    near = signed >= signed[peak] - HOLD_EDGE * amplitude
    left, right = peak, peak
    while left > 0 and near[left - 1]:
        left -= 1
    while right < len(values) - 1 and near[right + 1]:
        right += 1
    start, end = int(before[-1]), peak + int(after[0])
    base = window.start
    return Phases(driver, base + start, base + left, base + peak, base + right, base + end, direction, amplitude)
