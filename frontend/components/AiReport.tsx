"use client";

import { useEffect, useState } from "react";
import { api, send, type AiState, type Job, type Report, type Times } from "@/lib/types";

interface Props { job: Job; onChange: (job: Job) => void; onJump: (times: Times) => void }

/** 直接產生的報告，以及給使用者自己貼到其他 AI 的文字。 */
export function AiReport({ job, onChange, onJump }: Props) {
  const [latest, ...older] = job.reports;
  return (
    <section className="card report">
      <h2>AI 評估報告</h2>
      {job.ai_request && <Generate job={job} onChange={onChange} />}
      {latest && <ReportView report={latest} onJump={onJump} />}
      {older.length > 0 && (
        <details>
          <summary>較早的報告（{older.length} 份）</summary>
          {older.map((report) => <ReportView key={report.id} report={report} onJump={onJump} />)}
        </details>
      )}
      {job.ai_text && <CopyText text={job.ai_text} exercise={job.record.exercise} />}
    </section>
  );
}

function Generate({ job, onChange }: Omit<Props, "onJump">) {
  const [ai, setAi] = useState<AiState | null>(null);
  const [busy, setBusy] = useState(false);
  const [waited, setWaited] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!busy) return;
    setWaited(0);
    const timer = setInterval(() => setWaited((n) => n + 1), 1000);
    return () => clearInterval(timer);
  }, [busy]);

  // 在設定頁或另一個分頁改過之後，回到這裡要看到最新的狀態
  useEffect(() => {
    const load = () => { api<AiState>("/ai").then(setAi, (e: Error) => setError(e.message)); };
    load();
    addEventListener("pageshow", load);
    addEventListener("focus", load);
    return () => { removeEventListener("pageshow", load); removeEventListener("focus", load); };
  }, []);

  async function write() {
    setBusy(true);
    setError(null);
    try {
      onChange(await send<Job>("POST", `/comparisons/${job.id}/reports`, { basis: job.ai_request!.basis }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const ready = ai?.enabled && ai.key;
  return (
    <>
      {ai && !ready && (
        <p className="hint">
          {ai.enabled ? "還沒有設定金鑰。" : "外部 AI 目前關閉。"}想直接在這裡產生報告，請到 <a href="/settings">AI 設定</a>。
        </p>
      )}
      {ai && ready && (
        <>
          <p className="hint">
            按下後，會把下面的文字傳給 Google（{ai.model}）。不含影片、畫面、檔名和備註。
            {!job.record.exercise && "還沒填動作名稱，先在上方「訓練紀錄」填寫並儲存，報告會更準。"}
          </p>
          <div className="toolbar">
            <button className="primary" onClick={write} disabled={busy}>
              {busy ? "產生中…" : job.reports.length ? "重新產生報告" : "用 AI 產生報告"}
            </button>
            <span className="hint">{busy && `已等 ${waited} 秒。Google 忙碌時可能要一兩分鐘，可以先看影片`}</span>
          </div>
          <details>
            <summary>查看會送出的內容</summary>
            <textarea readOnly value={job.ai_request!.text} aria-label="會送給 Google 的內容" />
          </details>
        </>
      )}
      {error && <p className="notice bad" role="alert">{error}</p>}
    </>
  );
}

function ReportView({ report, onJump }: { report: Report; onJump: (times: Times) => void }) {
  return (
    <article>
      {report.stale && <p className="notice">這份報告依據的是先前的範圍或動作名稱，和現在的結果不同。可以重新產生一份。</p>}
      <p className="summary">{report.summary ?? "總結裡有無法核對的數字，沒有顯示。"}</p>
      <ol>
        {report.findings.map((finding, i) => (
          <li key={i}>
            <h3>{finding.title}</h3>
            <p>{finding.observation}</p>
            <ul className="evidence">
              {finding.evidence.map((e) => (
                <li key={e.group + e.label}>
                  <button className="link" onClick={() => onJump({ reference: e.reference_time_s, user: e.user_time_s })}>{e.label}</button>
                  ：示範 {e.reference}，本人 {e.user}，差 <strong>{e.difference > 0 ? "+" : ""}{e.difference}</strong> {e.unit}
                  <small>（{e.group}，{e.reference_time_s.toFixed(2)} 秒 ↔ {e.user_time_s.toFixed(2)} 秒）</small>
                </li>
              ))}
            </ul>
            <p><strong>可能原因（推測）：</strong>{finding.possible_reason}</p>
            <p><strong>可以試試：</strong>{finding.practice}</p>
          </li>
        ))}
      </ol>
      {report.dropped > 0 && <p className="hint">另有 {report.dropped} 點和量測結果核對不上，沒有顯示。</p>}
      <p className="hint">
        AI 生成，可能有錯。數字和時間由本機量測填入，文字請對照影片確認。{report.model}，{new Date(report.created_at * 1000).toLocaleString("zh-TW", { dateStyle: "medium", timeStyle: "short" })}
      </p>
    </article>
  );
}

/** 可以貼給其他 AI 的文字。由使用者自己決定要貼到哪裡。 */
function CopyText({ text, exercise }: { text: string; exercise: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const [open, setOpen] = useState(false);
  const full = `動作名稱：${exercise || "我沒有填寫，請先問我，不要猜"}\n\n${text}`;

  useEffect(() => setState("idle"), [full]); // 內容變了，先前複製的就不是最新的

  async function copy() {
    try {
      await navigator.clipboard.writeText(full);
      setState("copied");
    } catch {
      setState("failed");
      setOpen(true);
    }
  }

  return (
    <div className="copy">
      <h3>貼給其他 AI</h3>
      <p className="hint">把同樣的結果和寫報告的規則整理成文字，讓你貼給自己常用的 AI。貼上後，內容會傳給那家 AI 服務。</p>
      <div className="toolbar">
        <button onClick={copy}>複製給 AI</button>
        <span role="status" className="hint">
          {state === "copied" && "已複製，請到 AI 對話中貼上。"}
          {state === "failed" && "瀏覽器不允許自動複製。請點一下下方文字，再按 Ctrl+C（Mac 為 ⌘C）。"}
        </span>
      </div>
      <details open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
        <summary>查看會複製的內容</summary>
        <textarea readOnly value={full} aria-label="會複製給 AI 的內容" onFocus={(e) => e.currentTarget.select()} />
      </details>
    </div>
  );
}
