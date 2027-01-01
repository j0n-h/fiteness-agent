"""給 AI 的文字：只能有本機量到的數字，不能有影片與檔名。"""

import json

import pytest

from fitness_poc.compare import compare
from fitness_poc.report import ReportError, check_report, report_text, request_text
from synthetic import hide, motion, rep, rowing


def test_text_carries_the_measured_numbers_and_times():
    result = compare(motion(rep()), motion(rep(pull=2.0)))
    text = report_text(result)
    row = next(m for m in result["metrics"] if m["id"] == "time_pull")
    line = next(x for x in text.splitlines() if x.startswith("- 拉的時間"))
    for value in (row["reference"], row["user"], f"{row['difference']:+g}", f"{row['reference_time_s']:.2f}", f"{row['user_time_s']:.2f}"):
        assert str(value) in line
    assert "背面" in text and "不代表對錯" in text


def test_small_differences_are_kept_apart():
    text = report_text(compare(motion(rep()), motion(rep())))
    clear, unclear = text.split("## 差異不明顯")
    assert "- 拉的時間" not in clear and "- 拉的時間" in unclear


def test_file_names_are_left_out():
    text = report_text(compare(motion(rep(), name="王小明_健身房.mp4"), motion(rep(), name="IMG_1234.MOV")))
    assert "王小明" not in text and "IMG_1234" not in text


def test_limits_are_stated():
    text = report_text(compare(rowing(3), hide(rowing(6), "RWrist", 4 * 96 + 20, 4 * 96 + 60)))
    assert "看不清楚 1 次" in text and "腿 → 軀幹 → 手臂" in text
    assert "鏡頭如果沒有拿正" in text and "鏡頭如果沒有拿正" not in report_text(compare(motion(rep()), motion(rep())))
    assert "左臂各項指標" in text.split("## 無法判定")[1]


def test_pace_is_measured_locally():
    text = report_text(compare(rowing(3), rowing(4)))
    assert "本人每 3.2 秒一次（約每分鐘 19 次）" in text
    assert "每分鐘" not in report_text(compare(motion(rep()), motion(rep())))   # 只有一次動作，算不出頻率


def test_nothing_to_report_when_not_comparable():
    assert report_text(compare(motion(rep()), motion(rep(), view="front"))) is None


# ---- 程式直接送給 AI 的內容，與回傳內容的檢查 ----

SLOW = compare(motion(rep(), name="王小明.mp4"), motion(rep(pull=2.0), name="IMG_1234.MOV"))


def one(available, clear=None) -> tuple:
    """挑一項無法判定，或差異在誤差內的項目。"""
    m = next(m for m in SLOW["metrics"] if m["available"] is available and m["above_noise"] is clear)
    return m["id"], "higher" if (m["difference"] or 0) > 0 else "lower"


def finding(evidence=(("time_pull", "higher"),), **text) -> dict:
    return {"title": "拉得比較慢", "observation": "本人拉的時間比示範長。", "possible_reason": "可能刻意放慢。",
            "practice": "回看影片，比較拉的過程。", "evidence": [{"id": i, "user_is": d} for i, d in evidence]} | text


def answer(*findings, summary="本人拉得比示範慢。") -> str:
    return json.dumps({"summary": summary, "findings": list(findings)}, ensure_ascii=False)


def test_only_clear_differences_can_be_cited():
    text = request_text(SLOW, "面拉")
    assert "動作名稱：面拉" in text and "- [time_pull] 拉的時間：示範" in text
    _, rest = text.split("## 差異不明顯")
    assert "[" not in rest and "- " in rest
    assert "王小明" not in text and "IMG_1234" not in text
    assert "不要猜" in request_text(SLOW, "") and request_text(compare(motion(rep()), motion(rep(), view="front")), "面拉") is None


def test_numbers_and_times_come_from_the_measurement():
    checked = check_report(answer(finding()), SLOW)
    row = next(m for m in SLOW["metrics"] if m["id"] == "time_pull")
    assert checked["summary"] == "本人拉得比示範慢。" and checked["dropped"] == 0
    assert checked["findings"][0]["title"] == "拉得比較慢"
    assert checked["findings"][0]["evidence"] == [{k: row[k] for k in (
        "label", "group", "unit", "reference", "user", "difference", "reference_time_s", "user_time_s")}]


def test_order_of_body_parts_can_be_cited():
    result = compare(rowing(4), rowing(4, arms=(0.2, 0.9), trunk=(0.1, 0.9)))
    assert "- [sequence_arms] 手臂" in request_text(result, "划船")
    cited = check_report(answer(finding([("sequence_arms", "lower")])), result)["findings"][0]["evidence"][0]
    arms = next(p for p in result["sequence"]["parts"] if p["id"] == "arms")
    assert cited["user"] == arms["user"]["delay_s"] and cited["user_time_s"] == arms["user"]["time_s"]


@pytest.mark.parametrize("bad", [
    finding([("made_up", "higher")]),                          # 不存在的項目
    finding([one(available=False)]),                           # 無法判定的項目
    finding([one(available=True, clear=False)]),               # 差異在誤差內
    finding([("time_pull", "lower")]),                         # 方向講反
    finding([("time_pull", "higher"), ("made_up", "higher")]),  # 其中一項有問題
    finding([]),                                               # 沒有依據
    finding(observation="本人多花了 9.9 秒。"),                  # 編造的數字
    finding(practice="慢慢拉３５度。"),                          # 全形數字
    finding(observation="手肘多彎了三十度。"),                    # 國字數值
    finding(possible_reason="速度只有示範的兩成。"),
    finding(title=""),
    finding(observation="長" * 601),
    {"title": "少了其他欄位"},
    "不是物件",
])
def test_unsupported_points_are_dropped(bad):
    checked = check_report(answer(finding(), bad), SLOW)
    assert len(checked["findings"]) == 1 and checked["dropped"] == 1


def test_numbers_that_match_the_cited_item_are_kept():
    row = next(m for m in SLOW["metrics"] if m["id"] == "time_pull")
    text = f"示範 {row['reference']} 秒，本人 {row['user']} 秒，多了 {row['difference']:.1f} 秒。這是第一次嘗試。"
    assert check_report(answer(finding(observation=text)), SLOW)["dropped"] == 0


def test_a_summary_with_wrong_numbers_is_left_out():
    checked = check_report(answer(finding(), summary="整體慢了 80%。"), SLOW)
    assert checked["summary"] is None and len(checked["findings"]) == 1


def test_extra_points_are_cut_to_five():
    assert len(check_report(answer(*[finding()] * 8), SLOW)["findings"]) == 5


def test_no_clear_difference_still_gives_a_summary():
    same = compare(motion(rep()), motion(rep()))
    assert "沒有明顯的差異" in request_text(same, "面拉")
    assert check_report(answer(summary="兩邊很接近。"), same) == {"summary": "兩邊很接近。", "findings": [], "dropped": 0}


@pytest.mark.parametrize("text", ["抱歉，我無法協助。", "[]", '{"summary": "好"}', answer(finding([("made_up", "higher")])), answer()])
def test_useless_answers_are_refused(text):
    with pytest.raises(ReportError):
        check_report(text, SLOW)
