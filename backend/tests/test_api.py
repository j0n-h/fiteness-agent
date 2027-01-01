import json
import os
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fitness_poc import api, pipeline
from test_video import coded  # noqa: F401  共用測試影片

BOTH = ("reference", "user")


@pytest.fixture
def home(tmp_path, monkeypatch):
    """每個測試用自己的資料夾。分析換成假程式，其他流程都是真的。"""
    monkeypatch.setattr(api, "UPLOADS", tmp_path / "uploads")
    monkeypatch.setattr(api, "DATABASE", tmp_path / "db" / "fitness.db")
    monkeypatch.setattr(api, "SECRETS", tmp_path / "secrets")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_ENDPOINT", "http://127.0.0.1:9")  # 測試絕不連到外部
    monkeypatch.setattr(pipeline, "OUTPUT", tmp_path / "output")
    monkeypatch.setattr(pipeline, "ANALYZE", (sys.executable, str(Path(__file__).with_name("fake_analysis.py"))))
    return tmp_path


@pytest.fixture
def client(home):
    with TestClient(api.app) as opened:
        yield opened


def send(client, path, name="face pull.mp4", **form):
    return client.post("/api/comparisons", data={"view": "back", **form},
                       files={s: (name, path.read_bytes(), "video/mp4") for s in BOTH})


def wait(client, job_id, *statuses, ready=lambda body: True):
    for _ in range(1200):  # 第一次要等對齊套件編譯完成
        body = client.get(f"/api/comparisons/{job_id}").json()
        if body["status"] in statuses and ready(body):
            return body
        time.sleep(0.05)
    raise AssertionError(f"沒有等到 {statuses}，目前是 {body['status']}：{body['error']}")


def finish(client, job_id):
    return wait(client, job_id, "done", "failed", "cancelled")


def calls(home):
    log = home / "output" / "videos" / "calls.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def running(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


# ---- 比較 ----

def test_full_flow(client, coded):  # noqa: F811
    created = send(client, coded, exercise=" 面拉 ")
    assert created.status_code == 202
    body = finish(client, created.json()["id"])
    assert body["status"] == "done" and body["result"]["comparable"]
    assert body["request"]["user"]["file_name"] == "face pull.mp4" and body["record"]["exercise"] == "面拉"
    assert "拉的時間" in body["ai_text"] and "face pull" not in body["ai_text"]
    base = f"/api/comparisons/{body['id']}"
    bones = client.get(f"{base}/skeleton/user").json()
    assert len(bones["points"]["RElbow"]["x"]) == len(bones["time_s"])
    part = client.get(f"{base}/video/user", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and len(part.content) == 100
    narrowed = client.post(f"{base}/ranges", json={"reference": [0, 0.2], "user": [None, None]}).json()
    assert not narrowed["result"]["comparable"] and narrowed["ai_text"] is None


def test_detection_interval_reaches_the_analysis(client, home, coded):  # noqa: F811
    ids = {finish(client, send(client, coded, **form).json()["id"])["id"] for form in ({}, {"detect_every": "12"})}
    # 不同頻率是不同的比較，不會混用結果。兩側是同一段影片時只分析一次
    assert [c["detect_every"] for c in calls(home)] == [4, 12] and len(ids) == 2
    assert send(client, coded, detect_every="5").status_code == 422


def test_bad_input(client, coded, tmp_path):  # noqa: F811
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"not a video")
    assert send(client, broken).status_code == 422
    assert send(client, coded, name="movie.avi").status_code == 415
    assert send(client, coded, view="top").status_code == 422
    assert not list(api.UPLOADS.glob("*.part"))
    assert client.get("/api/comparisons/none").status_code == 404
    assert client.get("/api/comparisons").json() == []


# ---- 排隊、取消、重啟 ----

def test_result_and_range_survive_a_restart(home, coded):  # noqa: F811
    with TestClient(api.app) as client:
        job_id = finish(client, send(client, coded).json()["id"])["id"]
        client.post(f"/api/comparisons/{job_id}/ranges", json={"reference": [0.1, 3.0], "user": [None, None]})
    with TestClient(api.app) as client:
        body = client.get(f"/api/comparisons/{job_id}").json()  # 不必等待，直接就是完成的結果
        assert body["status"] == "done" and body["result"]["reference"]["selected_range_s"] == [0.1, 3.0]
        assert client.get(f"/api/comparisons/{job_id}/skeleton/user").status_code == 200
        again = client.post(f"/api/comparisons/{job_id}/rerun")
        assert again.status_code == 202
        assert finish(client, job_id)["result"]["reference"]["selected_range_s"] == [0.1, 3.0]
    assert len(calls(home)) == 1


def test_work_interrupted_by_a_restart_continues_by_itself(home, coded, monkeypatch):  # noqa: F811
    monkeypatch.setenv("FAKE_ANALYSIS", "hang")
    with TestClient(api.app) as client:
        job_id = send(client, coded).json()["id"]
        wait(client, job_id, "running", ready=lambda body: body["progress"])
    assert not running(calls(home)[0]["pid"])
    monkeypatch.delenv("FAKE_ANALYSIS")
    with TestClient(api.app) as client:
        assert finish(client, job_id)["status"] == "done"


def test_cancelling_stops_the_analysis_and_it_can_run_again(client, home, coded, monkeypatch):  # noqa: F811
    monkeypatch.setenv("FAKE_ANALYSIS", "hang")
    job_id = send(client, coded).json()["id"]
    body = wait(client, job_id, "running", ready=lambda body: body["progress"])
    assert body["progress"] == {"done": 12, "total": 60} and body["stage"] == "分析示範影片"
    time.sleep(1.2)  # 後面印出的其他訊息不會讓進度消失
    assert client.get(f"/api/comparisons/{job_id}").json()["progress"] == {"done": 12, "total": 60}
    assert client.delete(f"/api/comparisons/{job_id}").status_code == 409  # 執行中不能刪除
    assert client.post(f"/api/comparisons/{job_id}/cancel").status_code == 200
    assert wait(client, job_id, "cancelled")["error"] is None
    assert not running(calls(home)[0]["pid"])
    monkeypatch.delenv("FAKE_ANALYSIS")
    client.post(f"/api/comparisons/{job_id}/rerun")
    assert finish(client, job_id)["status"] == "done"


def test_cancelling_a_queued_job_leaves_the_running_one_alone(client, coded, monkeypatch):  # noqa: F811
    monkeypatch.setenv("FAKE_ANALYSIS", "hang")
    first = send(client, coded).json()["id"]
    wait(client, first, "running")
    second = send(client, coded, detect_every="8").json()
    assert second["status"] == "queued"
    assert client.post(f"/api/comparisons/{second['id']}/cancel").json()["status"] == "cancelled"
    assert client.get(f"/api/comparisons/{first}").json()["status"] == "running"


def test_failure_is_shown_and_can_be_retried(client, coded, monkeypatch):  # noqa: F811
    monkeypatch.setenv("FAKE_ANALYSIS", "fail")
    body = finish(client, send(client, coded).json()["id"])
    assert body["status"] == "failed" and "分析示範影片" in body["error"] and "找不到可持續追蹤的人" in body["error"]
    monkeypatch.delenv("FAKE_ANALYSIS")
    assert finish(client, send(client, coded).json()["id"])["status"] == "done"  # 重新選同樣的影片也會重跑


def test_events_report_every_stage_and_then_end(client, coded):  # noqa: F811
    job_id = send(client, coded).json()["id"]
    with client.stream("GET", f"/api/comparisons/{job_id}/events") as stream:
        assert stream.headers["content-type"].startswith("text/event-stream")
        events = [json.loads(line[5:]) for line in stream.iter_lines() if line.startswith("data:")]
    assert events[-1]["status"] == "done" and "result" not in events[-1]
    assert client.get("/api/comparisons/none/events").status_code == 404


# ---- 歷史紀錄 ----

def test_history_lists_newest_first_and_can_be_edited(client, coded):  # noqa: F811
    old = finish(client, send(client, coded).json()["id"])["id"]
    new = finish(client, send(client, coded, detect_every="8").json()["id"])["id"]
    edited = client.patch(f"/api/comparisons/{old}", json={"exercise": "划船", "sets": "3 組 × 12", "load": "20 公斤", "note": "肩膀緊"})
    assert edited.json()["record"] == {"exercise": "划船", "sets": "3 組 × 12", "load": "20 公斤", "note": "肩膀緊"}
    listed = client.get("/api/comparisons").json()
    assert [item["id"] for item in listed] == [new, old] and listed[1]["record"]["exercise"] == "划船"
    assert "result" not in listed[0] and listed[0]["created_at"] >= listed[1]["created_at"]
    assert client.patch(f"/api/comparisons/{old}", json={"exercise": "長" * 61}).status_code == 422
    assert client.patch(f"/api/comparisons/{old}", json={"status": "done"}).status_code == 422
    # 再選一次同樣的影片會回到原紀錄，沒填動作名稱時不會清掉已寫的內容
    assert send(client, coded).json()["record"]["note"] == "肩膀緊"


def test_deleting_removes_files_only_when_nothing_else_uses_them(client, home, coded):  # noqa: F811
    first = finish(client, send(client, coded).json()["id"])["id"]
    second = finish(client, send(client, coded, detect_every="8").json()["id"])["id"]
    stored = next(api.UPLOADS.iterdir())
    bystander = home / "output" / "videos" / "someone_else"
    bystander.mkdir()
    assert client.delete(f"/api/comparisons/{first}").status_code == 204
    assert stored.exists() and client.get(f"/api/comparisons/{second}/skeleton/user").status_code == 200
    assert client.delete(f"/api/comparisons/{second}").status_code == 204
    assert not stored.exists() and not list((home / "output" / "comparisons").iterdir())
    assert [p for p in (home / "output" / "videos").iterdir() if p.is_dir()] == [bystander]
    assert client.get("/api/comparisons").json() == [] and client.delete(f"/api/comparisons/{second}").status_code == 404


def test_phase0_comparisons_move_into_the_history(home, coded):  # noqa: F811
    with TestClient(api.app) as client:
        body = finish(client, send(client, coded).json()["id"])
        client.post(f"/api/comparisons/{body['id']}/ranges", json={"reference": [0.1, 3.0], "user": [None, None]})
    # 還原成 Phase 0 的樣子：沒有資料庫，設定存在 request.json，也沒有找人頻率
    api.DATABASE.unlink()
    folder = home / "output" / "comparisons" / body["id"]
    old = {"view": "back", **{s: body["request"][s] for s in BOTH}}
    (folder / "request.json").write_text(json.dumps(old), encoding="utf-8")
    (home / "output" / "comparisons" / "from_command_line").mkdir()
    for _ in range(2):  # 第二次啟動不會重複匯入
        with TestClient(api.app) as client:
            listed = client.get("/api/comparisons").json()
            assert [item["id"] for item in listed] == [body["id"]] and listed[0]["status"] == "done"
            moved = client.get(f"/api/comparisons/{body['id']}").json()
            assert moved["result"]["reference"]["selected_range_s"] == [0.1, 3.0]
            client.post(f"/api/comparisons/{body['id']}/rerun")
            assert finish(client, body["id"])["result"]["reference"]["selected_range_s"] == [0.1, 3.0]


# ---- 只留在本機 ----

def test_only_the_local_page_can_read_results(client):
    allowed = lambda origin: client.get("/api/health", headers={"Origin": origin}).headers.get("access-control-allow-origin")
    assert allowed("http://localhost:3300") == "http://localhost:3300"
    assert allowed("https://example.com") is None and allowed("http://localhost:3000") is None   # 3000 是這台電腦上的其他網頁
    asks = lambda origin: client.options("/api/comparisons/x", headers={"Origin": origin, "Access-Control-Request-Method": "DELETE"})
    assert asks("http://localhost:3300").status_code == 200 and asks("https://example.com").status_code == 400


def test_telemetry_stays_off():
    """ONNX Runtime 預設會連線到微軟。這個設定消失時，資料留在本機的承諾就不成立。"""
    assert os.environ.get("ORT_DISABLE_TELEMETRY") == "1"
