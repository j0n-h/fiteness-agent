"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, send, type AiCheck, type AiState } from "@/lib/types";

/** 外部 AI 的開關、金鑰與模型。金鑰只送到這台電腦的後端，不存在瀏覽器。 */
export default function Settings() {
  const [ai, setAi] = useState<AiState | null>(null);
  const [check, setCheck] = useState<AiCheck | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [testing, setTesting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const act = useCallback(async (request: Promise<AiState>) => {
    setBusy(true);
    setError(null);
    try {
      setAi(await request);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => { act(api<AiState>("/ai")); }, [act]);

  async function saveKey(event: FormEvent) {
    event.preventDefault();
    if (await act(send<AiState>("PUT", "/ai/key", { key: draft }))) {
      setDraft("");
      setCheck(null);
    }
  }

  async function test() {
    setTesting(true);
    setError(null);
    try {
      setCheck(await send<AiCheck>("POST", "/ai/test"));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setTesting(false);
    }
  }

  const models = check?.models ?? [];
  return (
    <main>
      <header>
        <h1>AI 設定</h1>
        {/* 首頁依網址決定內容，整頁載入最單純 */}
        {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
        <a className="button" href="/">回首頁</a>
      </header>
      {error && <p className="notice bad" role="alert">{error}</p>}
      {ai && (
        <>
          <section className="card">
            <h2>外部 AI</h2>
            <label className="check switch">
              <input type="checkbox" role="switch" checked={ai.enabled} disabled={busy}
                onChange={(e) => { setCheck(null); act(send<AiState>("PATCH", "/ai", { enabled: e.target.checked })); }} />
              啟用外部 AI（{ai.enabled ? "已開啟" : "已關閉"}）
            </label>
            <p className="hint">
              關閉時不會連到任何 AI 服務，影片比較照常使用。開啟後也不會自動送出，只有在結果頁按下「用 AI 產生報告」才會送。
            </p>
            <ul className="hint">
              <li>會送出：動作名稱、量測數字和限制說明。送出前看得到完整內容。</li>
              <li>不會送出：影片、畫面、檔名、組次、重量和備註。</li>
              <li>收件人是 Google。每次都要求 Google 不要保存對話。</li>
              <li><strong>免費方案的內容會被 Google 用來改進產品，付費方案不會。</strong>程式查不到你的金鑰是哪一種，請到 Google AI Studio 確認。</li>
            </ul>
          </section>

          <section className="card">
            <h2>Google Gemini 金鑰</h2>
            <p role="status">{keyStatus(ai)}</p>
            <form className="toolbar" onSubmit={saveKey}>
              <input type="password" value={draft} autoComplete="off" spellCheck={false} aria-label="Gemini 金鑰"
                placeholder="貼上金鑰" onChange={(e) => setDraft(e.target.value)} />
              <button className="primary" disabled={busy || !draft.trim()}>{ai.key?.source === "saved" ? "更換金鑰" : "儲存金鑰"}</button>
              {(ai.key?.source === "saved" || ai.key?.source === "unreadable") && (
                <button type="button" disabled={busy} onClick={() => { setCheck(null); act(send<AiState>("DELETE", "/ai/key")); }}>清除金鑰</button>
              )}
            </form>
            <p className="hint">
              金鑰會加密後存在這台電腦，之後只顯示末四碼。到 <a href="https://aistudio.google.com/apikey" target="_blank" rel="noreferrer">Google AI Studio</a> 可以建立或停用金鑰。
            </p>
          </section>

          <section className="card">
            <h2>連線與模型</h2>
            <div className="toolbar">
              <button onClick={test} disabled={testing || !ai.enabled || !ai.key}>{testing ? "測試中…" : "測試連線"}</button>
              <span className="hint">{!ai.enabled ? "請先啟用外部 AI" : !ai.key ? "請先設定金鑰" : "只讀取模型清單，不會送出量測內容"}</span>
            </div>
            <p role="status" className={check ? `notice ${check.status === "connected" ? "good" : "bad"}` : ""}>
              {check && (check.status === "connected"
                ? `已連線，${check.latency_ms} 毫秒，可用模型 ${models.length} 個。${models.some((m) => m.id === ai.model) ? "" : `目前選的 ${ai.model} 不在清單裡，請換一個。`}`
                : check.message)}
            </p>
            <label className="check">模型
              <select value={ai.model} disabled={busy} onChange={(e) => act(send<AiState>("PATCH", "/ai", { model: e.target.value }))}>
                {!models.some((m) => m.id === ai.model) && <option value={ai.model}>{ai.model}</option>}
                {models.map((m) => <option key={m.id} value={m.id}>{m.name}（{m.id}）</option>)}
              </select>
            </label>
            <p className="hint">{models.length ? "預設是 Gemini Helium。選了會立刻儲存。" : "測試連線後，這裡會列出可以選的模型。"}</p>
          </section>
        </>
      )}
    </main>
  );
}

function keyStatus({ key }: AiState): string {
  if (!key) return "尚未設定。";
  if (key.source === "unreadable") return "存下的金鑰解不開，可能是 data/secrets 資料夾換過。請重新輸入。";
  if (key.source === "env") return `使用 .env 裡的金鑰（末四碼 ${key.hint}）。在這裡另外儲存一把，會優先使用。要移除請修改 .env，再重新啟動。`;
  return `已儲存（末四碼 ${key.hint}）。`;
}
