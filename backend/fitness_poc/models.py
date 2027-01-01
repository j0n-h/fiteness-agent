"""姿態模型的下載與核對。

為什麼不讓 Sports2D 自己下載：Sports2D 0.8.35 在匯入時會全域關閉 HTTPS 憑證檢查
（Sports2D/process.py 的 ssl._create_default_https_context）。這裡先用正常的憑證檢查下載，
核對 SHA-256 後放進 rtmlib 的快取位置。Sports2D 之後只會讀快取，不再連網。
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import urllib.request
import zipfile
from pathlib import Path

BASE_URL = "https://huggingface.co/Tau-J/RTMPose/resolve/cd4d7095f5cfc9cfc4f46289bee91ea4a1e1d9fd/rtmposev1/onnx_sdk/"

# 檔名（不含副檔名）與 zip 的 SHA-256。模型組合與 rtmlib 0.0.16 的 BodyWithFeet.MODE 相同
MODELS = {
    "balanced": {
        "yolox_m_8xb8-300e_humanart-c2c7a14a":
            "a000224fd8ba283202bc62d4a5fcdfe353adb9f468777dbac1ea2ada2093adde",
        "rtmpose-m_simcc-body7_pt-body7-halpe26_700e-256x192-4d3e73dd_20230605":
            "55b81170e236040b59fc792ad0a8315301ac4c079a3bdb1095d838aad3088d18",
    },
    "lightweight": {
        "yolox_tiny_8xb8-300e_humanart-6f3252f9":
            "36e09ca555916253fa1b5d51bec01e48e98e1f0af966c51ce3e844d8c8fc4cfc",
        "rtmpose-s_simcc-body7_pt-body7-halpe26_700e-256x192-7f134165_20230605":
            "0b3d2545ab048c403c3824af8320f0842c52570f5bc1b6745087749f4fef3a28",
    },
}


def cache_dir() -> Path:
    """rtmlib 0.0.16 的快取位置（rtmlib/tools/file.py 的 _get_rtmhub_dir）。"""
    root = os.getenv("TORCH_HOME") or os.path.join(os.getenv("XDG_CACHE_HOME", "~/.cache"), "rtmlib")
    return Path(root).expanduser() / "hub" / "checkpoints"


def ensure_models(mode: str) -> list[dict]:
    """確認模型已在快取中，缺少時下載。回傳每個檔案的來源與是否本次下載。"""
    if mode not in MODELS:
        raise ValueError(f"不支援的模型模式：{mode}")
    target = cache_dir()
    target.mkdir(parents=True, exist_ok=True)
    report = []
    for name, expected in MODELS[mode].items():
        onnx = target / f"{name}.onnx"
        downloaded = not onnx.exists()
        if downloaded:
            print(f"下載模型 {name} …", flush=True)
            _download(f"{BASE_URL}{name}.zip", expected, onnx)
        report.append({"model": name, "zip_sha256": expected, "downloaded_now": downloaded})
    return report


def _download(url: str, expected_sha256: str, onnx: Path) -> None:
    with tempfile.TemporaryDirectory(dir=onnx.parent) as tmp:
        archive = Path(tmp) / "model.zip"
        digest = hashlib.sha256()
        with urllib.request.urlopen(url, timeout=60) as response, archive.open("wb") as out:
            while chunk := response.read(1 << 20):
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != expected_sha256:
            raise RuntimeError(f"模型雜湊不符，已停止：{url}")
        with zipfile.ZipFile(archive) as bundle:
            member = next(n for n in bundle.namelist() if n.endswith("end2end.onnx"))
            partial = Path(tmp) / "end2end.onnx"
            with bundle.open(member) as src, partial.open("wb") as out:
                while chunk := src.read(1 << 20):
                    out.write(chunk)
        partial.replace(onnx)  # 完整寫入後才就位，中斷不會留下壞檔
