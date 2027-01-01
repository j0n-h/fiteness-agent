"""代替 Sports2D 的假分析程式，參數與 fitness_poc.cli video 相同。用來測試排隊、取消、失敗與重啟。

FAKE_ANALYSIS=fail 模擬失敗，hang 模擬跑到一半。
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

from fitness_poc import SCHEMA_VERSION
from fitness_poc.pose import screen_view, sports2d_config
from synthetic import motion, rep

parser = argparse.ArgumentParser()
parser.add_argument("video", type=Path)
parser.add_argument("--view")
parser.add_argument("--mode")
parser.add_argument("--detect-every", type=int)
parser.add_argument("--output", type=Path)
parser.add_argument("--mirrored", action="store_true")
arguments = parser.parse_args()

with (arguments.output.parent / "calls.jsonl").open("a") as calls:
    calls.write(json.dumps({"pid": os.getpid(), "detect_every": arguments.detect_every}) + "\n")

behaviour = os.environ.get("FAKE_ANALYSIS")
if behaviour == "fail":
    sys.exit("fitness_poc.pose.PoseError: 影片中找不到可持續追蹤的人")
if behaviour == "hang":
    print("\r 20%|██        | 12/60 [00:01<00:04, 11.50it/s]", end="", file=sys.stderr, flush=True)
    time.sleep(0.6)
    print("\n" + "模型載入時的其他訊息" * 40, flush=True)
    time.sleep(60)

# 設為鏡像的那一側動作比較慢，讓兩側有差異可以比
data = motion(rep(pull=2.0 if arguments.mirrored else 1.0), view=arguments.view)
data["schema_version"] = SCHEMA_VERSION
data["video"]["mean_fps"] = 30.0
data["analysis"] |= {"device": "cpu", "settings": sports2d_config(
    arguments.video, arguments.output, screen_view(arguments.view, arguments.mirrored), arguments.mode, 30.0,
    arguments.detect_every)}
(arguments.output / "standardized.json").write_text(json.dumps(data), encoding="utf-8")
