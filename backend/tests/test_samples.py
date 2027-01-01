"""用真實影片驗收。需先執行 analyze samples；沒有素材時略過，不視為通過。"""

import json
from pathlib import Path

import pytest

from fitness_poc.compare import compare
from fitness_poc.measure import driver_candidates, find_phases, load_motion, select_range
from fitness_poc.pipeline import analyze_cached

INPUT = Path("/data/input")
PRESS, REP = "sample_press.webm", (0.9, 3.5)
pytestmark = pytest.mark.skipif(not all((INPUT / f"variant_{n}.mp4").exists() for n in ("rotated", "cropped")), reason="尚未準備範例影片")
ANNOTATED = json.loads((Path(__file__).parent / "sample_annotations.json").read_text(encoding="utf-8"))


def load(name, view="back", mirrored=False):
    return analyze_cached(INPUT / name, view, mirrored=mirrored)[0]


def false_differences(result):
    return [m["label"] for m in result["metrics"] if m["available"] and m["above_noise"] and m["unit"] != "秒"]


def test_self_comparison_is_zero():
    result = compare(load(PRESS), load(PRESS), REP, REP)
    measured = [m for m in result["metrics"] if m["available"]]
    assert len(measured) >= 20 and all(m["difference"] == 0 for m in measured)


@pytest.mark.parametrize("name, mirrored, user_range, scale", [
    ("variant_slow.mp4", False, (1.45, 5.6), 1.6),
    ("variant_mirror.mp4", True, REP, 1.0),
])
def test_same_clip_remade(name, mirrored, user_range, scale):
    result = compare(load(PRESS), load(name, mirrored=mirrored), REP, user_range)
    assert result["alignment"]["available"] and false_differences(result) == []
    reference, user = result["reference"]["phases"], result["user"]["phases"]
    for key in ("start_s", "peak_s", "end_s"):
        assert user[key] / scale == pytest.approx(reference[key], abs=0.1)


def test_variable_frame_rate():
    result = compare(load(PRESS), load("variant_vfr.mp4"), REP, (0.9, 4.9))
    assert false_differences(result) == []
    expected = lambda t: t if t < 2 else 2 + (t - 2) * 2  # 原片 2.0–3.5 秒放慢為兩倍
    for key in ("start_s", "peak_s", "end_s"):
        assert result["user"]["phases"][key] == pytest.approx(expected(result["reference"]["phases"][key]), abs=0.2)


def test_occluded_arm_is_not_judged():
    result = compare(load(PRESS), load("variant_occluded.mp4"), REP, REP)
    assert not result["comparable"] and result["metrics"] == []


def test_arm_outside_the_frame_is_not_judged():
    """右肘在終點時漏出畫面。可以整段不比，也可以只停用該項，但不能報出數字。"""
    result = compare(load(PRESS), load("variant_cropped.mp4"), REP, REP)
    judged = {m["id"] for m in result["metrics"] if m["available"]}
    assert not judged & {"peak_right_elbow_height", "peak_right_elbow_out", "peak_right_elbow_flexion"}
    assert false_differences(result) == []


def test_front_against_back_is_not_judged():
    result = compare(load(PRESS), load("sample_row.webm"), REP, (1.2, 3.6))
    assert not result["comparable"] and "正面" in result["reasons"][0]


def test_rotated_phone_video_matches_upright_one():
    result = compare(load("variant_pulldown_rep.mp4"), load("variant_rotated.mp4"))
    assert result["comparable"] and false_differences(result) == []


@pytest.mark.parametrize("item", ANNOTATED["reps"], ids=lambda i: f"{i['file']}-{i['range'][0]}")
def test_phases_against_manual_marks(item):
    motion = load_motion(load(item["file"], item["view"]))
    window = select_range(motion, *item["range"])
    found = driver_candidates(motion, window)
    driver = max(found, key=found.get)
    phases = find_phases(motion, window, driver)
    errors = {k: round(float(motion.time[getattr(phases, k)]) - item[k], 3) for k in ("start", "peak") }
    print(item["file"], driver, errors)
    assert max(map(abs, errors.values())) <= ANNOTATED["target_s"], errors


def test_matches_the_reference_machine():
    """和 Windows x64 實機的結果比對。換電腦或處理器架構後，差距應小於量測誤差。"""
    saved = json.loads((Path(__file__).parent / "reference_result.json").read_text(encoding="utf-8"))
    result = compare(load(PRESS), load("variant_pulldown_rep.mp4"), REP)
    now = {m["id"]: m for m in result["metrics"]}
    assert list(now) == list(saved["metrics"])
    for side in ("reference", "user"):
        for key, value in saved["phases"][side].items():
            assert result[side]["phases"][key] == pytest.approx(value, abs=0.1), (side, key)
    both = [k for k, old in saved["metrics"].items() if old and now[k]["available"] and now[k]["unit"] != "秒"]
    assert len(both) >= 0.8 * sum(old is not None for old in saved["metrics"].values())

    def gap(key):
        old_reference, old_user = saved["metrics"][key]
        if key.startswith("path_"):  # 有兩個時間點差得一樣多時，會挑到不同的那一個，所以只比差異的大小
            return abs(abs(now[key]["difference"]) - abs(old_user - old_reference))
        return max(abs(now[key]["reference"] - old_reference), abs(now[key]["user"] - old_user))

    gaps = {k: gap(k) for k in both}
    worst = max(gaps, key=gaps.get)
    print(f"比對 {len(both)} 項，最大差距 {gaps[worst]:.1f}（{now[worst]['label']}，{now[worst]['group']}）")
    assert gaps[worst] <= 5 * 2 ** 0.5
