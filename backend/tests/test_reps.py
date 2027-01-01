"""多次動作取樣、分段判斷視角與發力順序。"""

import numpy as np
import pytest

from fitness_poc.compare import compare
from synthetic import hide, join, motion, rep, rowing


def metric(result, key):
    return next(m for m in result["metrics"] if m["id"] == key)


def part(result, key):
    return next(p for p in result["sequence"]["parts"] if p["id"] == key)


def test_every_rep_is_found_and_the_middle_value_is_used():
    user = join(*[motion(rep(), elbow_end=drop) for drop in (-0.14, -0.15, -0.40, -0.16, -0.15)])  # 第三次特別差
    result = compare(motion(rep()), user)
    assert result["comparable"], result["reasons"]
    assert len(result["user"]["reps"]) == 5 and len(result["reference"]["reps"]) == 1
    row = metric(result, "peak_right_elbow_height")
    assert row["difference"] == pytest.approx(-15, abs=1) and row["above_noise"]


def test_jump_time_shows_the_reported_value():
    """按下差異時跳到的畫面，必須就是表上那個數字的畫面。"""
    drops = (-0.05, -0.30, -0.15)
    result = compare(motion(rep()), join(*[motion(rep(), elbow_end=d) for d in drops]))
    row, third = metric(result, "peak_right_elbow_height"), result["user"]["reps"][2]
    assert row["user"] == pytest.approx(-15, abs=0.1)
    assert third["start_s"] < row["user_time_s"] < third["end_s"]


def test_difference_within_own_variation_is_not_flagged():
    user = motion(np.concatenate([rep(pull=p) for p in (0.6, 1.25, 2.1)]))
    row = metric(compare(motion(rep(pull=1.0)), user), "time_pull")
    assert abs(row["difference"]) > 0.1 and not row["above_noise"]


def test_half_a_rep_at_the_start_is_ignored():
    user = motion(np.r_[rep()[45:], rep(), rep()])
    result = compare(motion(rep()), user)
    assert result["comparable"] and len(result["user"]["reps"]) == 2


def test_reps_on_both_sides_of_a_gap_are_used():
    user = motion(np.concatenate([rep(), np.zeros(90), rep()]))
    first = len(rep())
    for name in user["keypoints"]:
        hide(user, name, first, first + 90)
    result = compare(motion(rep()), user)
    assert result["comparable"] and len(result["user"]["reps"]) == 2
    assert "unknown" in [slot["view"] for slot in result["user"]["view_slots"]]


def test_only_reps_from_the_chosen_view_are_used():
    """鏡頭中途轉到側面：背面的兩次可以比，側面那次要排除並標示。"""
    turned = motion(rep())
    for name in ("LShoulder", "RShoulder"):
        x = turned["keypoints"][name]["x"]
        turned["keypoints"][name]["x"] = [640 + (v - 640) * 0.2 for v in x]
    result = compare(motion(rep()), join(motion(rep()), motion(rep()), turned))
    assert result["comparable"], result["reasons"]
    assert [(r["view"], r["used"]) for r in result["user"]["reps"]] == [("back", True), ("back", True), ("side", False)]
    slots = [s["view"] for s in result["user"]["view_slots"]]
    assert len(slots) == 15 and slots[0] == "back" and slots[-1] == "side"


def test_side_view_survives_shoulders_opening_at_the_finish():
    """真實划船影片曾因拉到底時肩膀看起來變寬，被誤判成正面。"""
    result = compare(rowing(3), rowing(4))
    assert result["comparable"], result["reasons"]
    assert {r["view"] for r in result["user"]["reps"]} == {"side"} and len(result["user"]["reps"]) == 4


def test_sequence_times_match_the_known_motion():
    result = compare(rowing(3), rowing(3))
    assert result["sequence"]["available"], result["sequence"]["reasons"]
    assert result["sequence"]["order"]["user"] == [["腿"], ["軀幹"], ["手臂"]]
    # 餘弦曲線走到 10% 的時間是全程的 0.205。手到肩膀的距離和肘角不成正比，走到 10% 時肘角已走 27%（0.351）
    delay = lambda start, stop, share=0.205: start + share * (stop - start) - 0.205 * 0.6
    assert part(result, "legs")["user"]["delay_s"] == pytest.approx(0, abs=0.04)
    assert part(result, "trunk")["user"]["delay_s"] == pytest.approx(delay(0.3, 0.8), abs=0.07)
    assert part(result, "arms")["user"]["delay_s"] == pytest.approx(delay(0.6, 1.0, 0.351), abs=0.07)


def test_early_arms_are_reported():
    result = compare(rowing(3), rowing(3, arms=(0.05, 0.6), trunk=(0.5, 1.0)))
    assert result["sequence"]["order"]["reference"] == [["腿"], ["軀幹"], ["手臂"]]
    order = result["sequence"]["order"]["user"]
    assert order.index(next(g for g in order if "手臂" in g)) < order.index(["軀幹"])
    assert part(result, "arms")["above_noise"]


def test_sequence_is_unavailable_from_the_back():
    sequence = compare(motion(rep()), motion(rep()))["sequence"]
    assert not sequence["available"] and "側面" in sequence["reasons"][0]


def test_parts_that_start_together_are_not_ranked():
    result = compare(rowing(3), rowing(3, legs=(0.0, 0.6), trunk=(0.05, 0.65)))
    assert result["sequence"]["order"]["user"][0] == ["腿", "軀幹"]
    swapped = compare(rowing(3), rowing(3, legs=(0.05, 0.65), trunk=(0.0, 0.6)))
    assert swapped["sequence"]["order"]["user"][0] == ["腿", "軀幹"]


def test_mixed_exercises_are_pointed_out():
    small = motion(0.55 * rep())
    result = compare(join(motion(rep()), motion(rep()), small, small), motion(rep()))
    assert any("不同的練習" in w for w in result["warnings"])


def test_small_side_movement_is_not_counted_as_reps():
    """真實下拉影片中，手肘左右位移在一次動作內起伏兩下，曾被算成兩次動作。"""
    progress = rep()
    data = motion(progress)
    x = np.array(data["keypoints"]["RShoulder"]["x"]) + 200 * (0.12 + 1.2 * progress * (1 - progress))
    data["keypoints"]["RElbow"]["x"] = x.tolist()
    result = compare(data, data)
    assert len(result["user"]["reps"]) == 1 and "高度" in result["user"]["phases"]["driver"]


def test_wrong_view_is_named_even_when_no_rep_matches():
    wrong = motion(1 - rep(), view="front")
    wrong["view"] = "back"
    result = compare(motion(rep()), wrong)
    assert not result["comparable"] and "正面" in result["reasons"][0]


def test_reps_with_a_hidden_hand_are_listed_but_not_used():
    """真實划船影片中，手腕被遮住的三次原本完全沒有列出，看起來像少做了三次。"""
    user = hide(rowing(6), "RWrist", 4 * 96 + 20, 4 * 96 + 60)
    result = compare(rowing(3), user)
    reps = result["user"]["reps"]
    assert [(r["seen"], r["used"]) for r in reps] == [(True, True)] * 4 + [(False, False)] + [(True, True)]
    assert 4 * 3.2 < reps[4]["peak_s"] < 5 * 3.2
    assert result["user"]["reps"] == sorted(reps, key=lambda r: r["start_s"])


def test_body_sway_with_visible_hands_is_not_a_missed_rep():
    still = rowing(1, legs=(0.0, 0.6), arms=(0.6, 1.0))
    for name in ("RWrist", "RAnkle"):   # 手和腳都看得見，但沒有動
        for axis in "xy":
            still["keypoints"][name][axis] = [still["keypoints"][name][axis][0]] * 96
    result = compare(rowing(3), join(rowing(4), still))
    assert all(r["seen"] for r in result["user"]["reps"])
