"""用畫面內容編號的影片，核對 OpenCV（Sports2D 使用）與 PyAV 的影格順序和時間。"""

import subprocess

import av
import cv2
import numpy as np
import pytest

from fitness_poc.video import VideoError, read_video

BITS, CELL = 8, 32


def coded_frame(index: int) -> np.ndarray:
    row = np.repeat([255 if index >> b & 1 else 0 for b in range(BITS)], CELL).astype(np.uint8)
    return np.repeat(np.tile(row, (CELL * 2, 1))[:, :, None], 3, axis=2)


def decode(frame: np.ndarray) -> int:
    middle = frame[frame.shape[0] // 2, CELL // 2:: CELL, 0]
    return sum(1 << b for b, v in enumerate(middle[:BITS]) if v > 127)


@pytest.fixture(scope="module")
def coded(tmp_path_factory):
    """60 格、含 B-frame。前 30 格 30 fps，後 30 格 15 fps。"""
    folder = tmp_path_factory.mktemp("coded")
    raw = folder / "raw.bgr"
    raw.write_bytes(b"".join(coded_frame(i).tobytes() for i in range(60)))
    path = folder / "coded.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{BITS * CELL}x{CELL * 2}",
                    "-r", "30", "-i", str(raw), "-vf", "setpts='if(lt(N,30),N,30+(N-30)*2)/30/TB'", "-fps_mode", "passthrough",
                    "-c:v", "libx264", "-bf", "3", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def test_opencv_and_pyav_agree_on_frame_order(coded):
    capture, seen = cv2.VideoCapture(str(coded)), []
    while (item := capture.read())[0]:
        seen.append(decode(item[1]))
    with av.open(str(coded)) as container:
        order = [decode(f.to_ndarray(format="bgr24")) for f in container.decode(video=0)]
    assert seen == order == list(range(60))


def test_variable_frame_rate_times_are_real(coded):
    info, times = read_video(coded)
    expected = np.r_[np.arange(30), 30 + np.arange(30) * 2] / 30
    assert info.variable_frame_rate and info.frame_count == 60
    assert np.abs(times - expected).max() < 0.002


def test_rotation_is_applied_like_opencv(coded, tmp_path):
    path = tmp_path / "rotated.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(coded), "-c", "copy", "-metadata:s:v:0", "rotate=270", str(path)], check=True)
    info, _ = read_video(path)
    frame = cv2.VideoCapture(str(path)).read()[1]
    assert (info.width, info.height) == (frame.shape[1], frame.shape[0]) == (CELL * 2, BITS * CELL)


def test_unreadable_file(tmp_path):
    path = tmp_path / "bad.mp4"
    path.write_bytes(b"not a video")
    with pytest.raises(VideoError):
        read_video(path)
