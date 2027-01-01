import subprocess
from importlib.metadata import PackageNotFoundError

import pytest

from fitness_poc import pipeline, pose


def pick(monkeypatch, installed: bool, listing: str | None, forced: str | None = None):
    def fake_version(_):
        if not installed:
            raise PackageNotFoundError
        return "1"

    def fake_run(command, **_):
        if listing is None:
            raise FileNotFoundError
        return subprocess.CompletedProcess(command, 0, stdout=listing)

    monkeypatch.setattr(pose, "version", fake_version)
    monkeypatch.setattr(pose.subprocess, "run", fake_run)
    monkeypatch.setenv("FITNESS_DEVICE", forced or "")
    pose.choose_device.cache_clear()
    try:
        return pose.choose_device()[0]
    finally:
        pose.choose_device.cache_clear()


def test_gpu_is_used_only_when_really_available(monkeypatch):
    card = "GPU 0: NVIDIA GeForce RTX 4060"
    assert pick(monkeypatch, True, card) == "cuda"
    assert pick(monkeypatch, False, card) == "cpu"           # CPU 版映像
    assert pick(monkeypatch, True, None) == "cpu"            # 容器沒有拿到顯示卡
    assert pick(monkeypatch, True, "No devices found") == "cpu"
    assert pick(monkeypatch, True, card, forced="cpu") == "cpu"


def test_only_three_detection_intervals(tmp_path):
    with pytest.raises(ValueError, match="找人頻率"):
        pose.analyze(tmp_path / "x.mp4", tmp_path, "back", detect_every=5)


def test_each_interval_has_its_own_cache(tmp_path):
    clip = tmp_path / "x.mp4"
    clip.write_bytes(b"x")
    folders = {pipeline.analysis_dir(clip, "back", "balanced", False, n).name for n in pose.DETECT_EVERY}
    assert len(folders) == 3
