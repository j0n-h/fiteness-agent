"""下載可合法使用的範例影片，並製作驗收用的衍生片段。

影片不放進版本庫，只記錄來源、授權與 SHA-256。
"""

from __future__ import annotations

import hashlib
import subprocess
import time
import urllib.request
from pathlib import Path

COMMONS = "https://upload.wikimedia.org/wikipedia/commons/"
SOURCES = {
    "sample_press.webm": {
        "url": COMMONS + "6/69/Shoulder_press_-_exercise_demonstration_video.webm",
        "sha256": "c0ffde36fca4e9702460ffe35ce2dea50f4c0a5ad9ef426d134466a45d0e3b7a",
        "author": "FitnessScape", "license": "CC BY 3.0",
        "page": "https://commons.wikimedia.org/wiki/File:Shoulder_press_-_exercise_demonstration_video.webm",
    },
    "sample_pulldown.webm": {
        "url": COMMONS + "0/03/Common_Lat_Pulldown_Mistakes.webm",
        "sha256": "0765784da54e2bf0ec32bc0def3014a729b009b54d39533b135dc64a312efcf5",
        "author": "Andrew Kwong", "license": "CC BY 3.0（維基共享資源標示待授權複查）",
        "page": "https://commons.wikimedia.org/wiki/File:Common_Lat_Pulldown_Mistakes.webm",
    },
    "sample_row.webm": {
        "url": COMMONS + "b/b2/Bent-over_row_-_exercise_demonstration_video.webm",
        "sha256": "f6b90f2f72e9020dcc261fadb09725913fa31719a8614de26fab372826987f62",
        "author": "FitnessScape", "license": "CC BY 3.0",
        "page": "https://commons.wikimedia.org/wiki/File:Bent-over_row_-_exercise_demonstration_video.webm",
    },
}


def download(folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, source in SOURCES.items():
        path = folder / name
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != source["sha256"]:
            data = _fetch(source["url"])
            if hashlib.sha256(data).hexdigest() != source["sha256"]:
                raise RuntimeError(f"{name} 內容與紀錄不符，已停止")
            path.write_bytes(data)
        print(f"{name}｜{source['author']}｜{source['license']}｜{source['page']}")
        paths.append(path)
    return paths


def _fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "fitness-poc-samples/0.1"})
    for wait in (5, 20, 60, None):  # 維基共享資源會限流，間隔加長後重試
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code != 429 or wait is None:
                raise
            print(f"伺服器限流，{wait} 秒後重試", flush=True)
            time.sleep(wait)
    raise AssertionError


def make_variants(folder: Path) -> list[Path]:
    """由肩推範例製作已知答案的測試片段。"""
    press, pulldown = folder / "sample_press.webm", folder / "sample_pulldown.webm"
    encode = ["-an", "-c:v", "libx264", "-crf", "16", "-preset", "fast", "-pix_fmt", "yuv420p"]
    jobs = {
        # 慢 1.6 倍，影格相同、時間拉長
        "variant_slow.mp4": ["-i", press, "-vf", "setpts=1.6*PTS", "-fps_mode", "passthrough", *encode],
        # 只把中段放慢 2 倍，形成可變幀率
        "variant_vfr.mp4": ["-i", press, "-vf",
                            "setpts='if(lt(T,2),PTS,if(lt(T,3.5),PTS+(T-2)/TB,PTS+1.5/TB))'",
                            "-fps_mode", "passthrough", *encode],
        # 左右鏡像
        "variant_mirror.mp4": ["-i", press, "-vf", "hflip", "-fps_mode", "passthrough", *encode],
        # 2.0–3.5 秒以色塊遮住右前臂與手（畫面右側手臂）
        "variant_occluded.mp4": ["-i", press, "-vf",
                                 "drawbox=x=520:y=60:w=170:h=400:color=gray:t=fill:enable='between(t,2,3.5)'",
                                 "-fps_mode", "passthrough", *encode],
        # 裁掉畫面右側，手臂放低時手肘與手腕會漏出畫面
        "variant_cropped.mp4": ["-i", press, "-vf", "crop=600:720:0:0", "-fps_mode", "passthrough", *encode],
        # 取另一人的單次下拉，畫面為直式
        "variant_pulldown_rep.mp4": ["-ss", "7.6", "-i", pulldown, *encode],
    }
    outputs = []
    for name, arguments in jobs.items():
        path = folder / name
        subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, arguments), str(path)], check=True)
        outputs.append(path)
    # 手機直拍常見：像素橫放，靠旋轉資訊（顯示矩陣 -90°）轉正
    rotated = folder / "variant_rotated.mp4"
    turned = folder / "_turned.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(folder / "variant_pulldown_rep.mp4"),
                    "-vf", "transpose=cclock", *encode, str(turned)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(turned),
                    "-c", "copy", "-metadata:s:v:0", "rotate=270", str(rotated)], check=True)
    turned.unlink()
    return [*outputs, rotated]
