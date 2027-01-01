"""把比較結果整理成給 AI 的文字，並檢查 AI 寫回來的內容。

這裡不連任何外部服務。數字全部來自本機量測，不含影片、影格與檔名。

- report_text：使用者自己複製，貼到任何 AI。
- request_text：由 ai.py 送出。每項差異附編號，AI 只能引用編號，數字由 check_report 在本機填入。
"""

from __future__ import annotations

import json
import re
from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, Field, StringConstraints, ValidationError

from .compare import NOISE, SIDE_LABEL, SIDES
from .measure import VIEW_NAMES

MIN_INTERVALS = 2      # 至少連續三次動作，才算得出每分鐘幾次

RULES = """請用繁體中文，根據下面的量測結果，寫一份一般健身者看得懂的動作評估報告。

## 寫報告的規則
1. 只能引用下面列出的數字，不要自行估算或補上沒有的數字。
2. 差異是「本人 − 示範」，只代表兩人不同，不代表對錯。示範只是一個人的做法，不是唯一標準。
3. 先寫一句總結，再挑 3 到 5 項最值得注意的差異，重要的在前。每項寫出兩邊的數字、可能的意思、可以怎麼練，以及要回看影片的第幾秒。
4. 分清楚哪些是量測結果，哪些是你依一般知識的推論。
5. 列在「無法判定」的項目不要下結論。不要打總分，不要評論受傷風險或肌肉有沒有出力。
6. 最後列出這份資料看不出來的事，以及怎麼重拍會更準。
7. 不確定是什麼動作時，先問我，不要猜。"""

REQUEST_RULES = """你負責把健身動作的量測結果，寫成一般人看得懂的重點。請用繁體中文，依下面的資料填寫指定格式。

## 規則
1. 差異是「本人 − 示範」，只代表兩人不同，不代表對錯。示範只是一個人的做法，不是唯一標準。
2. summary 用一到兩句話總結。findings 從「明顯的差異」與「發力順序」挑 3 到 5 項最值得注意的，重要的在前。相關的差異可以合成一項。不到 3 項時，有幾項寫幾項，沒有就留空。
3. evidence 列出依據，id 只能用方括號裡的編號，要完全相同。user_is 依「差」的正負填寫：正數填 higher，負數填 lower。
4. 所有文字都不要寫數值，也不要用國字寫（例如「三十度」「一秒」「兩倍」）。程式會把量到的數字放在旁邊。用「比較慢」「幅度較小」這樣的說法，也不要寫出編號。
5. observation 只描述量到的差異。possible_reason 是依一般知識的推測。practice 是下次可以試的練習，或回看影片時該注意的地方。
6. 「無法判定」和「差異不明顯」的項目不要下結論。不要打分數，不要評論受傷風險、肌肉有沒有出力或器材重量。
7. 沒有動作名稱時，不要猜是什麼動作。"""
MAX_FINDINGS = 5

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]


class Evidence(BaseModel):
    id: str = Field(description="方括號裡的編號")
    user_is: Literal["higher", "lower"] = Field(description="差是正數填 higher，負數填 lower")


class Finding(BaseModel):
    title: Text = Field(description="十五個字以內的標題")
    observation: Text = Field(description="量到的差異，不寫數值")
    possible_reason: Text = Field(description="可能的原因，這是推測")
    practice: Text = Field(description="可以怎麼練，或回看影片時該注意什麼")
    evidence: list[Evidence] = Field(min_length=1)


class Draft(BaseModel):
    """要求 AI 回傳的格式。"""
    summary: Text = Field(description="一到兩句總結，不寫數值")
    findings: list[Finding]


class ReportError(ValueError):
    """AI 的回覆不能用，訊息直接顯示給使用者。"""


def report_text(result: dict | None) -> str | None:
    """無法比較時回傳 None，避免 AI 對著沒有依據的內容寫報告。"""
    if not result or not result["comparable"]:
        return None
    return "\n".join([RULES, "", *_data_lines(result)]) + "\n"


def request_text(result: dict | None, exercise: str) -> str | None:
    if not result or not result["comparable"]:
        return None
    name = exercise or "沒有填寫，不要猜是什麼動作，只描述身體部位的差異"
    return "\n".join([REQUEST_RULES, "", f"動作名稱：{name}", "", *_data_lines(result, numbered=True)]) + "\n"


def _data_lines(result: dict, numbered=False) -> list[str]:
    measured = [m for m in result["metrics"] if m["available"]]
    clear, unclear = ([m for m in measured if m["above_noise"] is wanted] for wanted in (True, False))
    lines = ["## 影片與限制", *_conditions(result), "", "## 明顯的差異"]
    for group in dict.fromkeys(m["group"] for m in clear):
        lines += ["", f"### {group}"]
        if "過程" in group:
            lines.append("只比較兩邊各一次代表動作，在同一進度下差最多的時間點。")
        lines += [_metric_line(m, numbered) for m in clear if m["group"] == group]
    if not clear:
        lines.append("沒有明顯的差異。")
    lines += ["", "## 發力順序", *_sequence_lines(result["sequence"], numbered)]
    if unclear:
        lines += ["", "## 差異不明顯（在誤差內，不要當成差異）", *[f"{_metric_line(m)}〔{m['group']}〕" for m in unclear]]
    blocked = [f"- {m['label']}（{m['group']}）：{m['reason']}" for m in result["metrics"] if not m["available"]]
    return [*lines, "", "## 無法判定", *(blocked or ["- 沒有"]), "- 立體關節角度、肩胛動作、肌肉出力、器材重量：單一鏡頭量不到"]


def _conditions(result: dict) -> list[str]:
    lines = [
        f"- 拍攝面：{VIEW_NAMES[result['reference']['view']]}。角度是畫面上看到的角度，不是立體的關節角度。",
        "- 「%軀幹」以肩膀到髖部的長度為 100%。每項取各次動作的中間值。",
        f"- 量測誤差約 {NOISE['%軀幹']:g}% 軀幹、{NOISE['°']:g}°、{NOISE['秒']:g} 秒。",
        f"- 動作依「{result['reference']['phases']['driver']}」的變化分成拉、停留、回程。",
    ]
    if result["reference"]["view"] in ("left", "right"):
        lines.append("- 鏡頭如果沒有拿正，軀幹後仰角會跟著偏，程式無法檢查。引用後仰角時請提醒我先確認畫面。")
    for side in SIDES:
        info, name = result[side], SIDE_LABEL[side]
        start, end = info["selected_range_s"]
        chosen = "整段影片" if start is None and end is None else \
            f"{'影片開頭' if start is None else f'第 {start:.1f} 秒'}到{'影片結尾' if end is None else f'第 {end:.1f} 秒'}"
        reps = info["reps"]
        used, hidden = sum(r["used"] for r in reps), sum(not r["seen"] for r in reps)
        turned = len(reps) - used - hidden
        skipped = "、".join(text for count, text in (
            (turned, f"拍攝角度不符 {turned} 次"), (hidden, f"看不清楚 {hidden} 次")) if count)
        lines.append(f"- {name}：比較{chosen}，採用 {used} 次動作" + (f"，另有{skipped}沒有採用" if skipped else "")
                     + f"。整段影片的有效追蹤比例 {info['tracking_coverage']:.0%}。")
        if pace := _pace(reps):
            lines.append(f"- {name}每 {pace:.1f} 秒一次（約每分鐘 {60 / pace:.0f} 次）。")
    return lines + [f"- 注意：{warning}" for warning in result["warnings"]]


def _pace(reps: list[dict]) -> float | None:
    """相鄰兩次開始時間的間隔，取中間值。中途停下來或人離開畫面，不會影響結果。"""
    starts = [r["start_s"] for r in reps if r["seen"]]
    return float(np.median(np.diff(starts))) if len(starts) > MIN_INTERVALS else None


def _metric_line(m: dict, numbered=False) -> str:
    unit = m["unit"] if m["unit"] == "°" else f" {m['unit']}"
    spread = m.get("spread") or {}
    varies = f"各次動作之間的變化：示範 {spread['reference']:g}、本人 {spread['user']:g}；" if spread else ""
    tag = f"[{m['id']}] " if numbered else ""
    return (f"- {tag}{m['label']}：示範 {m['reference']:g}，本人 {m['user']:g}，差 {m['difference']:+g}{unit}"
            f"（{varies}回看示範 {m['reference_time_s']:.2f} 秒、本人 {m['user_time_s']:.2f} 秒）")


def _sequence_lines(sequence: dict, numbered=False) -> list[str]:
    if not sequence["available"]:
        return [f"- 無法判定：{'；'.join(sequence['reasons'])}"]
    lines = [f"- {SIDE_LABEL[s]}：{' → '.join('＋'.join(group) for group in sequence['order'][s])}" for s in SIDES]
    lines.append(f"- 「＋」代表相差不到 {sequence['same_time_s']:g} 秒，視為同時。秒數從最早動的部位起算，會隨判定標準變動約 0.1 秒。")
    for part in sequence["parts"]:
        if part["available"]:
            a, b = part["reference"], part["user"]
            tag = f"[sequence_{part['id']}] " if numbered and part["above_noise"] else ""
            lines.append(f"- {tag}{part['label']}（{part['what']}）開始：示範 +{a['delay_s']:.2f} 秒，本人 +{b['delay_s']:.2f} 秒，差 {part['difference']:+.2f} 秒"
                         f"{'' if part['above_noise'] else '，差異不明顯'}（回看示範 {a['time_s']:.2f} 秒、本人 {b['time_s']:.2f} 秒）")
        else:
            lines.append(f"- {part['label']}：{part['reason']}")
    return lines


# ---- 檢查 AI 的回覆 ----

NUMBER = re.compile(r"\d+(?:\.\d+)?")
# 用國字寫的數值。「一成不變」這類說法不算
SPELLED = re.compile(r"[零一二兩三四五六七八九十百半]\s*(?:度|秒|倍|公分)|[二兩三四五六七八九]成|百分之")


def check_report(text: str, result: dict) -> dict:
    """逐點檢查。沒有依據、方向講反或數字對不上的重點不採用，採用的重點由本機填入數字與時間。"""
    try:
        draft = json.loads(text)
        summary, drafts = draft["summary"], draft["findings"]
        if not isinstance(summary, str) or not isinstance(drafts, list):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        raise ReportError("AI 回覆的格式不符，請再試一次") from None
    known = _citable(result)
    findings = [checked for item in drafts if (checked := _check_finding(item, known))]
    summary = summary.strip()[:600]
    if not _numbers_match(summary, known.values()):
        summary = None
    if not findings and (known or not summary):
        raise ReportError("AI 寫的重點都無法和量測結果核對，沒有採用。請再試一次或換一個模型")
    return {"summary": summary or None, "findings": findings[:MAX_FINDINGS], "dropped": len(drafts) - len(findings)}


def _citable(result: dict) -> dict[str, dict]:
    """只有明顯的差異能當依據。"""
    fields = ("label", "group", "unit", "reference", "user", "difference", "reference_time_s", "user_time_s")
    items = {m["id"]: {key: m[key] for key in fields} for m in result["metrics"] if m["available"] and m["above_noise"]}
    for part in result["sequence"]["parts"]:
        if part["available"] and part["above_noise"]:
            a, b = part["reference"], part["user"]
            items[f"sequence_{part['id']}"] = dict(zip(fields, (
                f"{part['label']}開始動的時間", "發力順序", "秒", a["delay_s"], b["delay_s"], part["difference"], a["time_s"], b["time_s"])))
    return items


def _check_finding(item, known: dict[str, dict]) -> dict | None:
    try:
        finding = Finding.model_validate(item)
    except ValidationError:
        return None
    cited = [known.get(e.id) for e in finding.evidence]
    if not all(row and (row["difference"] > 0) == (e.user_is == "higher") for row, e in zip(cited, finding.evidence)):
        return None
    words = finding.model_dump(exclude={"evidence"})
    return {**words, "evidence": cited} if _numbers_match(" ".join(words.values()), cited) else None


def _numbers_match(text: str, rows) -> bool:
    """AI 被要求不寫數字。寫了的話，只接受和依據相同（四捨五入後）的數字。"""
    values = [abs(row[key]) for row in rows for key in ("reference", "user", "difference", "reference_time_s", "user_time_s")]
    matches = lambda token: any(round(v, len(token.partition(".")[2])) == float(token) for v in values)
    return not SPELLED.search(text) and all(matches(token) for token in NUMBER.findall(text))
