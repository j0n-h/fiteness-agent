"""命令列入口：docker compose run --rm analyze <子指令>"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

VIEWS = ["front", "back", "left", "right"]
MODES = ["balanced", "lightweight"]
INPUT = Path("/data/input")
DETECT_HELP = "每幾格重新找一次人。數字越大越快，被遮住的部位越容易偏掉"


def main() -> None:
    parser = argparse.ArgumentParser(prog="analyze", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("samples", help="下載範例影片並製作測試片段")

    video = commands.add_parser("video", help="只分析一段影片")
    video.add_argument("name", help="data/input 內的檔名")
    video.add_argument("--view", required=True, choices=VIEWS, help="鏡頭拍到身體的哪一面")
    video.add_argument("--mode", default="balanced", choices=MODES)
    video.add_argument("--detect-every", type=int, default=4, choices=[4, 8, 12], help=DETECT_HELP)
    video.add_argument("--mirrored", action="store_true", help="影片是自拍鏡像，左右相反")
    video.add_argument("--output", type=Path, help=argparse.SUPPRESS)

    both = commands.add_parser("compare", help="分析並比較兩段影片")
    both.add_argument("reference", help="示範影片，data/input 內的檔名")
    both.add_argument("user", help="本人影片，data/input 內的檔名")
    both.add_argument("--view", required=True, choices=VIEWS, help="兩段影片共同的視角")
    both.add_argument("--reference-range", nargs=2, type=float, metavar=("起", "訖"), default=(None, None), help="秒")
    both.add_argument("--user-range", nargs=2, type=float, metavar=("起", "訖"), default=(None, None), help="秒")
    both.add_argument("--mode", default="balanced", choices=MODES)
    both.add_argument("--detect-every", type=int, default=4, choices=[4, 8, 12], help=DETECT_HELP)
    both.add_argument("--reference-mirrored", action="store_true")
    both.add_argument("--user-mirrored", action="store_true")

    arguments = parser.parse_args()
    {"samples": _samples, "video": _video, "compare": _compare}[arguments.command](arguments)


def _samples(_) -> None:
    from . import samples
    samples.download(INPUT)
    for path in samples.make_variants(INPUT):
        print(f"已製作 {path.name}")


def _video(arguments) -> None:
    from .pipeline import analysis_dir
    from .pose import analyze
    path = INPUT / arguments.name  # 傳入絕對路徑時，pathlib 會直接採用
    target = arguments.output or analysis_dir(path, arguments.view, arguments.mode, arguments.mirrored,
                                               arguments.detect_every)
    analysis = analyze(path, target, arguments.view, arguments.mode, arguments.mirrored,
                       arguments.detect_every)["analysis"]
    print(f"\n結果位置：{target}")
    print(f"有效追蹤比例：{analysis['tracking_coverage']:.1%}（{analysis['tracking_coverage_definition']}）")
    print(f"使用裝置：{'GPU' if analysis['device'] == 'cuda' else 'CPU'}，每 {arguments.detect_every} 格找一次人")
    print(f"耗時（秒）：{analysis['timing_s']}　峰值記憶體：{analysis['peak_memory_mb']} MB")


def _compare(arguments) -> None:
    from .pipeline import analyze_cached, run_comparison
    data = {}
    for side in ("reference", "user"):
        name = getattr(arguments, side)
        started = time.perf_counter()
        data[side], cached = analyze_cached(
            INPUT / name, arguments.view, arguments.mode, getattr(arguments, f"{side}_mirrored"),
            arguments.detect_every)
        print(f"{name}：{'沿用先前分析' if cached else '分析完成'}，{time.perf_counter() - started:.1f} 秒", flush=True)
    name = f"{Path(arguments.reference).stem}__{Path(arguments.user).stem}"
    result = run_comparison(data["reference"], data["user"], arguments.reference_range, arguments.user_range, name)
    print_result(result)
    print(f"\n完整結果：data/output/comparisons/{name}/comparison.json")


def print_result(result: dict) -> None:
    if not result["comparable"]:
        print("\n無法比較：")
        for reason in result["reasons"]:
            print(f"  - {reason}")
        return
    for warning in result["warnings"]:
        print(f"注意：{warning}")
    for side, label in (("reference", "示範"), ("user", "本人")):
        p = result[side]["phases"]
        print(f"{label}（秒）：開始 {p['start_s']:.2f}｜到達終點 {p['pull_end_s']:.2f}｜頂點 {p['peak_s']:.2f}"
              f"｜開始回程 {p['return_start_s']:.2f}｜結束 {p['end_s']:.2f}　（依{p['driver']}分段）")
    alignment = result["alignment"]
    print("對齊：" + ("可用" if alignment["available"] else "不可用，" + "；".join(alignment["reasons"])))
    group = None
    for metric in result["metrics"]:
        if metric["group"] != group:
            group = metric["group"]
            print(f"\n〔{group}〕")
        if metric["available"]:
            note = "" if metric["above_noise"] else "　（在量測誤差內）"
            print(f"  {metric['label']}：示範 {metric['reference']}，本人 {metric['user']}，"
                  f"差 {metric['difference']:+}{metric['unit']}　@ {metric['reference_time_s']:.2f}s ↔ "
                  f"{metric['user_time_s']:.2f}s{note}")
        else:
            print(f"  {metric['label']}：無法判定。{metric['reason']}")


if __name__ == "__main__":
    main()
