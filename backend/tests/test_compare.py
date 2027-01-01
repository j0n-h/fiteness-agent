import copy

import numpy as np
import pytest

from fitness_poc.compare import compare
from fitness_poc.measure import NotMeasurable, find_phases, load_motion, select_range
from synthetic import hide, motion, rep


def metric(result, key):
    return next(m for m in result["metrics"] if m["id"] == key)


def test_same_motion_has_zero_difference():
    data = motion(rep())
    result = compare(data, copy.deepcopy(data))
    assert result["comparable"] and result["alignment"]["available"]
    measured = [m for m in result["metrics"] if m["available"]]
    assert len(measured) > 20
    assert all(m["difference"] == 0 for m in measured)


def test_slow_motion_aligns_but_keeps_real_duration():
    result = compare(motion(rep(pull=1.0, hold=0.3, back=1.0)), motion(rep(pull=2.0, hold=0.6, back=2.0)))
    total = metric(result, "time_total")
    assert total["above_noise"] and total["user"] / total["reference"] == pytest.approx(2, abs=0.05)
    shape = [m for m in result["metrics"] if m["available"] and m["unit"] != "秒"]
    assert not [m["label"] for m in shape if m["above_noise"]]
    peak = result["user"]["phases"]["peak_s"]
    index = result["alignment"]["reference_to_user"]
    nearest = int(np.argmin(np.abs(np.array(index["time_s"]) - result["reference"]["phases"]["peak_s"])))
    assert index["matched_time_s"][nearest] == pytest.approx(peak, abs=0.2)


def test_longer_hold_is_reported():
    row = metric(compare(motion(rep(hold=0.2)), motion(rep(hold=1.2))), "time_hold")
    assert row["difference"] == pytest.approx(1.0, abs=0.05) and row["above_noise"]


def test_body_size_and_position_do_not_matter():
    result = compare(motion(rep()), motion(rep(), size=1.6, shift=(-150, 40)))
    assert max(abs(m["difference"]) for m in result["metrics"] if m["available"]) <= 0.1


def test_known_elbow_drop_has_right_size_sign_and_time():
    result = compare(motion(rep()), motion(rep(), elbow_end=-0.15))
    row = metric(result, "peak_right_elbow_height")
    assert row["difference"] == pytest.approx(-15, abs=0.1) and row["above_noise"]
    assert row["reference_time_s"] == pytest.approx(result["reference"]["phases"]["peak_s"])


def test_mirrored_selfie_matches_the_original():
    result = compare(motion(rep()), motion(rep(), mirrored=True))
    assert all(m["difference"] == 0 for m in result["metrics"] if m["available"])


def test_hidden_wrist_is_unavailable_not_guessed():
    user = motion(rep())
    hide(user, "RWrist", 30, 75)
    row = metric(compare(motion(rep()), user), "peak_right_wrist_height")
    assert not row["available"] and row["difference"] is None and row["user"] is None
    assert "本人影片" in row["reason"]
    assert metric(compare(motion(rep()), user), "peak_left_wrist_height")["available"]


def test_interpolated_points_are_not_reported_as_measurements():
    user = hide(motion(rep()), "RElbow", 40, 60, status=2)
    row = metric(compare(motion(rep()), user), "peak_right_elbow_height")
    assert not row["available"] and row["reason"]


def test_flickering_point_is_not_trusted():
    user = motion(rep())
    for frame in range(30, 75, 2):
        hide(user, "RElbow", frame, frame + 1, status=2)
    assert not metric(compare(motion(rep()), user), "peak_right_elbow_height")["available"]


def test_joint_at_the_frame_edge_is_not_trusted():
    user = motion(rep())
    elbow = user["keypoints"]["RElbow"]
    user["video"]["width"] = int(max(elbow["x"])) + 2  # 終點時手肘貼著畫面右緣
    result = compare(motion(rep()), user)
    assert not metric(result, "peak_right_elbow_out")["available"]
    assert metric(result, "peak_left_elbow_out")["difference"] == 0


def test_everything_hidden_blocks_comparison():
    user = motion(rep())
    for point in ("RElbow", "LElbow", "RWrist", "LWrist"):
        hide(user, point, 30, 80)
    result = compare(motion(rep()), user)
    assert not result["comparable"] and result["metrics"] == [] and result["reasons"]


def test_different_views_are_blocked():
    result = compare(motion(rep(), view="back"), motion(rep(), view="front"))
    assert not result["comparable"] and "視角不符" in result["reasons"][0]


def test_wrong_declared_view_is_caught():
    wrong = motion(rep(), view="front")
    wrong["view"] = "back"
    result = compare(motion(rep(), view="back"), wrong)
    assert not result["comparable"] and "正面" in result["reasons"][0]


def test_range_limits_which_reps_are_used():
    twice = motion(np.r_[rep(), rep()])
    assert len(compare(motion(rep()), twice)["user"]["reps"]) == 2
    assert len(compare(motion(rep()), twice, user_range=(0, 3.4))["user"]["reps"]) == 1


def test_opposite_direction_is_reported():
    result = compare(motion(rep()), motion(1 - rep()))
    assert not result["comparable"] and result["reasons"]


def test_no_movement_is_rejected():
    still = motion(np.zeros(90))
    result = compare(motion(rep()), still)
    assert not result["comparable"]


def test_phase_times_match_the_known_curve():
    # 預備 0.5、拉 1.0、停 0.3、回 1.2 秒。餘弦曲線在 5% 與 90% 幅度的時間可直接算出
    data = load_motion(motion(rep()))
    phases = find_phases(data, select_range(data, None, None), "right_wrist_height")
    ease = lambda share: np.arccos(1 - 2 * share) / np.pi
    expected = [0.5 + ease(0.05), 0.5 + ease(0.9), 1.8 + 1.2 * ease(0.1), 1.8 + 1.2 * ease(0.95)]
    found = [data.time[i] for i in (phases.start, phases.pull_end, phases.return_start, phases.end)]
    assert found == pytest.approx(expected, abs=0.07)


def test_range_that_starts_while_still_reaching_up():
    # 選取範圍時手還在往預備姿勢移動，起點仍應是真正開始拉的時間
    reach = (1 + np.cos(np.linspace(0, np.pi, 20))) / 2 * 0.12
    data = load_motion(motion(np.r_[reach, rep()]))
    phases = find_phases(data, select_range(data, None, None), "right_wrist_height")
    assert data.time[phases.start] == pytest.approx(20 / 30 + 0.5 + 0.14, abs=0.07)


def test_too_short_range():
    data = load_motion(motion(rep()))
    with pytest.raises(NotMeasurable):
        select_range(data, 1.0, 1.1)


# ---- 側面視角 ----

def side_motion(lean_end, view="right", reach_end=0.1):
    """側面面拉：手由前方拉回，同時軀幹後仰 lean_end 度。"""
    progress = rep()
    data = motion(progress, view="back")
    data["view"] = view
    forward, prefix = (1, "R") if view == "right" else (-1, "L")
    lean, hip = np.radians(lean_end * progress), np.array([640.0, 420.0])
    neck = np.column_stack([hip[0] - forward * 200 * np.sin(lean), hip[1] - 200 * np.cos(lean)])
    at = {"Hip": np.tile(hip, (len(progress), 1)), "Neck": neck, "Head": neck + [0, -90],
          "RShoulder": neck, "LShoulder": neck + [8, 0]}
    reach = 0.9 - (0.9 - reach_end) * progress
    wrist = neck + np.column_stack([forward * reach * 200, np.full(len(progress), 5.0)])
    elbow = neck + np.column_stack([forward * (reach / 2) * 200, 40 + 60 * progress])
    at |= {f"{prefix}Elbow": elbow, f"{prefix}Wrist": wrist}
    for name, xy in at.items():
        data["keypoints"][name].update(x=xy[:, 0].tolist(), y=xy[:, 1].tolist())
    a, b = neck - elbow, wrist - elbow
    cosine = (a * b).sum(1) / np.linalg.norm(a, axis=1) / np.linalg.norm(b, axis=1)
    data["angles"]["right_elbow" if view == "right" else "left_elbow"]["values"] = (180 - np.degrees(np.arccos(cosine))).tolist()
    data["angles"]["trunk"]["values"] = (90 + lean_end * progress).tolist()
    return data


@pytest.mark.parametrize("view", ["right", "left"])
def test_side_view_reports_lean_and_reach(view):
    result = compare(side_motion(2, view), side_motion(14, view, reach_end=0.3))
    assert result["comparable"], result["reasons"]
    assert metric(result, "peak_trunk_lean")["difference"] == pytest.approx(12, abs=0.2)
    assert metric(result, f"peak_{view}_wrist_out")["difference"] == pytest.approx(20, abs=0.5)
    assert not metric(result, "disabled_elbow_height_gap")["available"]
