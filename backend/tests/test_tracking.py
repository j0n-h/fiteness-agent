import numpy as np

from fitness_poc.pose import _main_person, _RecordingTracker


def person(score, points=26):
    return np.arange(points * 2, dtype=float).reshape(points, 2), np.full(points, score)


def test_unlikely_people_never_reach_the_id_assignment():
    """人離開畫面時，模型仍會輸出低可信度的假人，曾把本人的編號帶走。"""
    real, ghost = person(0.9), person(0.45)
    partly = (real[0], np.r_[np.full(6, 0.9), np.full(20, 0.1)])  # 只有 6 個點可信，不到三成
    frames = []
    tracker = _RecordingTracker(lambda _: tuple(map(np.array, zip(ghost, real, partly))), frames)
    keypoints, scores = tracker(None)
    assert len(keypoints) == 1 and scores[0].min() == 0.9
    assert len(frames[0][0]) == 3  # 原始結果仍完整保留


def test_empty_frame_is_passed_through():
    frames = []
    keypoints, scores = _RecordingTracker(lambda _: ([], []), frames)(None)
    assert len(keypoints) == 0 and len(frames) == 1


def people(frames, *rows):
    """每人一列（開始影格, 結束影格, 身高），回傳 Sports2D 選人時收到的座標陣列（影格 × 人 × 點）。"""
    x = np.full((frames, len(rows), 26), np.nan)
    y = x.copy()
    for i, (start, end, height) in enumerate(rows):
        x[start:end, i], y[start:end, i] = np.linspace(0, height / 3, 26), np.linspace(0, height, 26)
    return x, y


def test_person_in_the_first_seconds_is_followed():
    """路人走過鏡頭前會比本人大，以整段影片的大小選人曾經選到路人。"""
    assert list(_main_person(*people(600, (0, 600, 500), (240, 330, 900)), frames=150)) == [0]


def test_brief_passer_by_at_the_start_is_not_the_subject():
    assert list(_main_person(*people(600, (0, 20, 900), (0, 600, 500)), frames=150)) == [1]


def test_counting_starts_when_someone_appears():
    """先架好手機再走進畫面：從有人出現起算，不是從影片開頭。"""
    assert list(_main_person(*people(600, (450, 540, 900), (200, 600, 500)), frames=150)) == [1]
