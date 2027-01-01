"""產生座標已知的動作資料，格式與 standardized.json 相同。"""

import copy

import numpy as np

TORSO = 200.0


def rep(rest=0.5, pull=1.0, hold=0.3, back=1.2, fps=30.0) -> np.ndarray:
    """單次動作的進度曲線：0 是預備姿勢，1 是終點。"""
    ease = lambda n: (1 - np.cos(np.linspace(0, np.pi, n))) / 2
    count = lambda seconds: max(2, round(seconds * fps))
    return np.r_[np.zeros(count(rest)), ease(count(pull)), np.ones(count(hold)), ease(count(back))[::-1], np.zeros(count(rest))]


def motion(progress: np.ndarray, view="back", fps=30.0, size=1.0, shift=(0.0, 0.0), elbow_end=0.0, mirrored=False,
           name="synthetic.mp4", width=1280) -> dict:
    """面拉：手從前方拉到臉側。elbow_end 是終點時手肘比肩膀高多少（軀幹長的比例）。"""
    n, torso = len(progress), TORSO * size
    facing = 1 if view == "back" else -1       # 背面時，本人右側在畫面右邊
    zero = np.zeros(n)
    xy = {"Neck": (zero, zero), "Hip": (zero, zero + 1.0), "Head": (zero, zero - 0.45)}
    for side, sign in (("R", facing), ("L", -facing)):
        shoulder = (zero + sign * 0.27, zero)
        elbow = (shoulder[0] + sign * (0.12 + 0.28 * progress), 0.35 - (0.35 + elbow_end) * progress)
        wrist = (elbow[0] - sign * 0.10 * progress, elbow[1] - 0.05 - 0.40 * progress)
        xy |= {f"{side}Shoulder": shoulder, f"{side}Elbow": elbow, f"{side}Wrist": wrist,
               f"{side}Hip": (zero + sign * 0.15, zero + 1.0), f"{side}Knee": (zero + sign * 0.15, zero + 1.8),
               f"{side}Ankle": (zero + sign * 0.15, zero + 2.6)}
    keypoints, pixels = {}, {}
    for key, (x, y) in xy.items():
        px, py = 640 * width / 1280 + shift[0] + x * torso, 200 + shift[1] + y * torso
        pixels[key] = np.column_stack([px, py])
        if mirrored:
            px = width - px
        keypoints[key] = {"x": px.tolist(), "y": py.tolist(), "score": [0.9] * n, "status": [1] * n}
    angles = {}
    for prefix, side in (("R", "right"), ("L", "left")):
        a, b = pixels[f"{prefix}Shoulder"] - pixels[f"{prefix}Elbow"], pixels[f"{prefix}Wrist"] - pixels[f"{prefix}Elbow"]
        cosine = (a * b).sum(1) / np.linalg.norm(a, axis=1) / np.linalg.norm(b, axis=1)
        angles[f"{side}_elbow"] = {"values": (180 - np.degrees(np.arccos(np.clip(cosine, -1, 1)))).tolist()}
        angles[f"{side}_knee"] = {"values": [0.0] * n}
    angles["trunk"] = {"values": [90.0] * n}
    return {
        "video": {"video_id": name, "file_name": name, "width": width, "height": 960}, "view": view, "mirrored": mirrored,
        "frames": {"time_s": (np.arange(n) / fps).tolist()}, "keypoints": keypoints, "angles": angles,
        "analysis": {"tracking_coverage": 1.0},
    }


def join(*parts: dict) -> dict:
    """把幾段資料依時間接成一段影片。"""
    merged = copy.deepcopy(parts[0])
    for part in parts[1:]:
        step = merged["frames"]["time_s"][1] - merged["frames"]["time_s"][0]
        offset = merged["frames"]["time_s"][-1] + step
        merged["frames"]["time_s"] += [t + offset for t in part["frames"]["time_s"]]
        for name, k in merged["keypoints"].items():
            for key in k:
                k[key] = k[key] + part["keypoints"][name][key]
        for name, a in merged["angles"].items():
            a["values"] = a["values"] + part["angles"][name]["values"]
    return merged


def rowing(strokes=1, legs=(0.0, 0.6), trunk=(0.3, 0.8), arms=(0.6, 1.0), fps=30.0) -> dict:
    """右側面划船。每個部位給（開始, 完成）秒數，從開始蹬腿起算。回程順序相反。"""
    t = np.arange(round(3.2 * fps)) / fps - 0.5

    def curve(start, stop):
        ease = lambda x: (1 - np.cos(np.pi * np.clip(x, 0, 1))) / 2
        return ease((t - start) / (stop - start)) - ease((t - 1.2 - (1.0 - stop)) / (stop - start))

    knee, lean, elbow = (np.tile(c, strokes) for c in (120 - 115 * curve(*legs), -25 + 45 * curve(*trunk), 5 + 95 * curve(*arms)))
    n = len(knee)
    column = lambda x, y: np.column_stack([np.broadcast_to(x, n), np.broadcast_to(y, n)]).astype(float)
    half = 160 * np.cos(np.radians(knee / 2))
    ankle = column(1000, 640)
    hip, knee_xy = ankle - column(2 * half, 0), ankle - column(half, 160 * np.sin(np.radians(knee / 2)))
    neck = hip + TORSO * column(-np.sin(np.radians(lean)), -np.cos(np.radians(lean)))
    arm = 100 * np.cos(np.radians(elbow / 2))
    at = {"Hip": hip, "Neck": neck, "Head": neck - [0, 90], "RHip": hip, "LHip": hip + [20, 0], "RShoulder": neck,
          "LShoulder": neck + column(16 + 80 * np.tile(curve(*arms), strokes), 0),  # 拉到底時肩膀轉動，看起來變寬
          "RElbow": neck + column(arm, 100 * np.sin(np.radians(elbow / 2))), "RWrist": neck + column(2 * arm, 0),
          "RKnee": knee_xy, "RAnkle": ankle}
    data = motion(np.zeros(n), fps=fps)
    data["view"] = "right"
    for name, xy in at.items():
        data["keypoints"][name].update(x=xy[:, 0].tolist(), y=xy[:, 1].tolist())
    for name, values in (("right_knee", knee), ("right_elbow", elbow), ("trunk", 90 + lean)):
        data["angles"][name]["values"] = values.tolist()
    return data


def hide(data: dict, point: str, first: int, last: int, status=0) -> dict:
    """把某個點在一段影格內改成看不見（0）或插值（2）。"""
    k = data["keypoints"][point]
    for f in range(first, last):
        k["status"][f] = status
        if status == 0:
            k["x"][f] = k["y"][f] = None
    return data
