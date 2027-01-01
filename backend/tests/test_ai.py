"""外部 AI：總開關、金鑰、連線與報告。對方是 fake_gemini.py，金鑰都是假的。"""

import json
import logging
import threading
import time

import pytest
from fastapi.testclient import TestClient

from fake_gemini import FakeGemini, reply
from fitness_poc import ai, api
from test_api import client, finish, home, send  # noqa: F401  共用測試環境
from test_report import answer, finding
from test_video import coded  # noqa: F401

KEY = "AQ.test-key-only-for-pytest-7788"


@pytest.fixture
def gemini(home, monkeypatch):  # noqa: F811
    server = FakeGemini()
    monkeypatch.setenv("GEMINI_API_ENDPOINT", server.url)
    monkeypatch.setattr(ai, "BACKOFF_S", 0.01)
    yield server
    server.close()


@pytest.fixture
def ready(gemini, client):  # noqa: F811
    """開關已開、金鑰已存。"""
    assert client.put("/api/ai/key", json={"key": KEY}).status_code == 200
    assert client.patch("/api/ai", json={"enabled": True}).json()["enabled"]
    return gemini


@pytest.fixture
def compared(client, coded):  # noqa: F811
    """本人那側比較慢的一筆比較。"""
    created = send(client, coded, name="王小明.mp4", exercise="面拉", user_mirrored="true").json()
    client.patch(f"/api/comparisons/{created['id']}", json={"note": "昨天肩膀痛", "sets": "3 組"})
    return finish(client, created["id"])


def write_report(client, job):  # noqa: F811
    return client.post(f"/api/comparisons/{job['id']}/reports", json={"basis": job["ai_request"]["basis"]})


def until(condition):
    for _ in range(200):
        if condition():
            return
        time.sleep(0.02)
    raise AssertionError("等不到預期的狀態")


# ---- 總開關 ----

def test_nothing_is_sent_while_the_switch_is_off(gemini, client, compared):  # noqa: F811
    client.put("/api/ai/key", json={"key": KEY})
    assert client.get("/api/ai").json()["enabled"] is False   # 有金鑰也不會自動開啟
    assert client.post("/api/ai/test").json()["status"] == "off"
    assert write_report(client, compared).status_code == 409
    assert gemini.requests == [] and compared["result"]["comparable"]


def test_switching_off_aborts_the_request_and_never_resends(ready, client, compared):  # noqa: F811
    ready.answering.clear()
    answers = []
    sending = threading.Thread(target=lambda: answers.append(write_report(client, compared)))
    sending.start()
    until(lambda: ready.requests)
    assert write_report(client, compared).status_code == 409   # 同一筆還在產生，不會重複送出
    began = time.monotonic()
    assert client.patch("/api/ai", json={"enabled": False}).json()["enabled"] is False
    sending.join(5)
    assert time.monotonic() - began < 3 and answers[0].status_code == 409 and "關閉" in answers[0].json()["detail"]
    ready.answering.set()
    client.patch("/api/ai", json={"enabled": True})
    time.sleep(0.3)
    assert len(ready.requests) == 1
    assert client.get(f"/api/comparisons/{compared['id']}").json()["reports"] == []


def test_switching_off_stops_a_pending_retry(ready, client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ai, "BACKOFF_S", 5)
    ready.replies = [(503, {"error": {"code": "service_unavailable", "message": "busy"}})]
    results = []
    testing = threading.Thread(target=lambda: results.append(client.post("/api/ai/test").json()))
    testing.start()
    until(lambda: ready.requests and not ready.replies)
    client.patch("/api/ai", json={"enabled": False})
    testing.join(3)
    assert results[0]["status"] == "off" and len(ready.requests) == 1


# ---- 金鑰 ----

def test_saved_key_is_encrypted_and_never_shown(ready, home, client, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    state = client.get("/api/ai")
    assert state.json()["key"] == {"source": "saved", "hint": "7788"}
    assert client.post("/api/ai/test").json()["status"] == "connected"
    assert KEY not in state.text + caplog.text
    files = [p for p in home.rglob("*") if p.is_file()]
    assert all(KEY.encode() not in p.read_bytes() for p in files)
    master = [p for p in files if p.parent.name == "secrets"]
    assert len(master) == 1 and master[0].read_bytes() not in api.DATABASE.read_bytes()


def test_settings_survive_a_restart(gemini, home):  # noqa: F811
    with TestClient(api.app) as first:
        first.put("/api/ai/key", json={"key": KEY})
        first.patch("/api/ai", json={"enabled": True, "model": "gemini-4-neon"})
    with TestClient(api.app) as second:
        state = second.get("/api/ai").json()
        assert state["enabled"] and state["model"] == "gemini-4-neon" and state["key"]["source"] == "saved"
        assert second.post("/api/ai/test").json()["status"] == "connected"
    assert gemini.requests[0]["headers"]["x-goog-api-key"] == KEY


def test_key_from_the_environment_is_used_until_one_is_saved(gemini, client, monkeypatch):  # noqa: F811
    assert client.get("/api/ai").json()["key"] is None
    client.patch("/api/ai", json={"enabled": True})
    assert client.post("/api/ai/test").json()["status"] == "no_key" and gemini.requests == []
    monkeypatch.setenv("GEMINI_API_KEY", "env-key-for-pytest-1234")
    assert client.get("/api/ai").json()["key"] == {"source": "env", "hint": "1234"}
    client.post("/api/ai/test")
    client.put("/api/ai/key", json={"key": f"  {KEY}\n"})   # 複製時多帶的空白會去掉
    client.post("/api/ai/test")
    client.put("/api/ai/key", json={"key": "replacement-key-for-pytest-5678"})
    assert client.get("/api/ai").json()["key"] == {"source": "saved", "hint": "5678"}
    client.post("/api/ai/test")
    assert client.delete("/api/ai/key").json()["key"]["source"] == "env"
    assert [r["headers"]["x-goog-api-key"] for r in gemini.requests] == [
        "env-key-for-pytest-1234", KEY, "replacement-key-for-pytest-5678"]


def test_lost_master_key_asks_for_the_key_again(ready, home, client):  # noqa: F811
    next((home / "secrets").iterdir()).unlink()
    assert client.get("/api/ai").json()["key"] == {"source": "unreadable", "hint": None}
    assert client.post("/api/ai/test").json()["status"] == "no_key" and ready.requests == []
    client.put("/api/ai/key", json={"key": KEY})
    assert client.post("/api/ai/test").json()["status"] == "connected"


@pytest.mark.parametrize("bad", ["", "short", "有中文的金鑰有中文的金鑰", "two words in the key", "x" * 501])
def test_malformed_keys_are_refused_without_repeating_them(gemini, client, bad):  # noqa: F811
    refused = client.put("/api/ai/key", json={"key": bad})
    assert refused.status_code == 422 and isinstance(refused.json()["detail"], str)
    assert not bad or bad not in refused.text
    assert client.get("/api/ai").json()["key"] is None


# ---- 連線測試 ----

def test_connection_test_only_reads_the_model_list(ready, client):  # noqa: F811
    result = client.post("/api/ai/test").json()
    assert result["status"] == "connected" and result["latency_ms"] >= 0
    # 語音、圖片、音樂與向量模型不能寫報告，不列出
    assert result["models"] == [{"id": "gemini-helium", "name": "Gemini Helium"}, {"id": "gemini-4-neon", "name": "Gemini 4 Neon"}]
    request = ready.requests[0]
    assert request["method"] == "GET" and request["body"] is None
    assert request["headers"]["x-goog-api-key"] == KEY and KEY not in request["path"]


def old_style(code, status, reason):
    return [{"error": {"code": code, "message": f"{reason} {KEY}", "status": status, "details": [{"reason": reason}]}}]


@pytest.mark.parametrize("status, body, expected, sent", [
    (400, old_style(400, "INVALID_ARGUMENT", "API_KEY_INVALID"), "key_invalid", 1),   # 實際收到的格式，外面多一層陣列
    (401, {"error": {"code": "authentication", "message": "expired"}}, "key_invalid", 1),
    (403, {"error": {"code": "permission_denied", "message": "no"}}, "forbidden", 1),
    (402, {"error": {"code": "payment_required", "message": "credit"}}, "quota", 1),
    (429, {"error": {"code": "quota_exceeded", "message": "daily"}}, "quota", 1),
    (429, {"error": {"code": "rate_limit_exceeded", "message": "slow down"}}, "rate_limited", 3),
    (503, {"error": {"code": "service_unavailable", "message": "busy"}}, "busy", 3),
    (500, "<html>不是 JSON</html>", "busy", 3),
    (400, {"error": {"code": "invalid_request", "message": f"bad {KEY}"}}, "other", 1),
])
def test_failures_are_told_apart(ready, client, status, body, expected, sent):  # noqa: F811
    ready.replies = [(status, body)] * 3
    result = client.post("/api/ai/test")
    assert result.json()["status"] == expected and result.json()["message"] and result.json()["models"] is None
    assert len(ready.requests) == sent and KEY not in result.text


def test_a_short_outage_is_retried(ready, client):  # noqa: F811
    ready.replies = [(503, {"error": {"code": "service_unavailable", "message": "busy"}})]
    assert client.post("/api/ai/test").json()["status"] == "connected" and len(ready.requests) == 2


def test_timeout_is_not_resent(ready, client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ai, "TIMEOUT_S", 0.3)
    ready.answering.clear()
    assert client.post("/api/ai/test").json()["status"] == "timeout"
    assert len(ready.requests) == 1   # 對方可能已經在處理，重送會重複計費


@pytest.mark.parametrize("status, code", [(503, "service_unavailable"), (404, "not_found")])
def test_model_problems_suggest_another_model(ready, client, compared, status, code):  # noqa: F811
    """實測：忙碌時常只有某個模型受影響，也有列在清單裡卻已停用的模型。"""
    ready.replies = [(status, {"error": {"code": code, "message": "model problem"}})] * 3
    assert "換一個模型" in write_report(client, compared).json()["detail"]


def test_no_network(ready, client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("GEMINI_API_ENDPOINT", "http://127.0.0.1:9")
    assert client.post("/api/ai/test").json()["status"] == "network"


def test_model_names_are_checked(client):  # noqa: F811
    assert client.patch("/api/ai", json={"model": "../../x?key=1"}).status_code == 422
    assert client.patch("/api/ai", json={"surprise": 1}).status_code == 422


# ---- 報告 ----

def test_report_sends_exactly_the_preview_and_is_kept(ready, home, client, compared):  # noqa: F811
    ready.replies = [(200, reply(answer(finding(), finding([("made_up", "higher")]))))]
    written = write_report(client, compared)
    assert written.status_code == 201
    request = ready.requests[0]
    body = request["body"]
    assert request["method"] == "POST" and request["path"] == "/v1beta/interactions" and body["model"] == "gemini-helium"
    assert body["store"] is False and body["input"] == compared["ai_request"]["text"]
    assert body["response_format"]["mime_type"] == "application/json"
    assert body["generation_config"]["thinking_level"] == "low"
    for private in ("王小明", "昨天肩膀痛", "3 組", compared["request"]["user"]["stored"]):
        assert private not in json.dumps(body, ensure_ascii=False)
    report = written.json()["reports"][0]
    assert report["model"] == "gemini-helium-001" and not report["stale"] and report["dropped"] == 1
    assert report["findings"][0]["evidence"][0]["label"] == "拉的時間" and report["created_at"] > 0
    assert client.get(f"/api/comparisons/{compared['id']}").json()["reports"] == [report]


def test_old_reports_are_marked_after_the_range_changes(ready, client, compared):  # noqa: F811
    ready.replies = [(200, reply(answer(finding())))]
    write_report(client, compared)
    base = f"/api/comparisons/{compared['id']}"
    changed = client.patch(base, json={"exercise": "划船"}).json()
    assert changed["reports"][0]["stale"]
    assert client.patch(base, json={"exercise": "面拉", "note": "備註不影響報告"}).json()["reports"][0]["stale"] is False
    blocked = client.post(f"{base}/ranges", json={"reference": [0, 0.2], "user": [None, None]}).json()
    assert blocked["ai_request"] is None and blocked["reports"][0]["stale"]
    assert blocked["reports"][0]["findings"][0]["evidence"][0]["user"]   # 當時的數字留在報告裡


def test_content_that_changed_after_the_preview_is_not_sent(ready, client, compared):  # noqa: F811
    client.patch(f"/api/comparisons/{compared['id']}", json={"exercise": "划船"})
    assert write_report(client, compared).status_code == 409 and ready.requests == []


@pytest.mark.parametrize("content, hint", [
    (reply("抱歉，我無法協助。"), "格式"),
    (reply(answer(finding([("made_up", "higher")]))), "核對"),
    (reply(answer(finding()), status="incomplete"), "沒有寫完"),
    ({"status": "completed"}, "格式"),
    ("不是 JSON", "格式"),
])
def test_bad_reports_are_refused_and_can_be_retried(ready, client, compared, content, hint):  # noqa: F811
    ready.replies = [(200, content), (200, reply(answer(finding())))]
    failed = write_report(client, compared)
    assert failed.status_code == 502 and hint in failed.json()["detail"]
    after = client.get(f"/api/comparisons/{compared['id']}").json()
    assert after["reports"] == [] and after["result"] == compared["result"]
    assert write_report(client, compared).status_code == 201 and len(ready.requests) == 2


def test_deleting_a_comparison_deletes_its_reports(ready, client, compared, coded):  # noqa: F811
    ready.replies = [(200, reply(answer(finding())))]
    write_report(client, compared)
    assert client.delete(f"/api/comparisons/{compared['id']}").status_code == 204
    again = send(client, coded, exercise="面拉", user_mirrored="true").json()   # 同樣的影片會得到同樣的編號
    assert again["id"] == compared["id"] and finish(client, again["id"])["reports"] == []


# ---- 其他網站 ----

def test_other_websites_cannot_trigger_anything(ready, client, compared):  # noqa: F811
    """不帶內容的 POST 不會先詢問，瀏覽器會直接送出，只靠 CORS 擋不住。"""
    for origin in ("https://example.com", "http://localhost:3000", "null"):
        foreign = {"Origin": origin}
        assert client.post("/api/ai/test", headers=foreign).status_code == 403
        assert client.post(f"/api/comparisons/{compared['id']}/rerun", headers=foreign).status_code == 403
        assert client.request("DELETE", "/api/ai/key", headers=foreign).status_code == 403
    assert ready.requests == []
    assert client.post("/api/ai/test", headers={"Origin": "http://localhost:3300"}).json()["status"] == "connected"
