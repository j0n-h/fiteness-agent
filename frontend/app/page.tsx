"use client";

import { useCallback, useEffect, useState } from "react";
import { History } from "@/components/History";
import { ImportForm } from "@/components/ImportForm";
import { Waiting } from "@/components/Waiting";
import { Workspace } from "@/components/Workspace";
import { api, apiUrl, isActive, type Job, type JobState } from "@/lib/types";

export default function Page() {
  const [id, setId] = useState<string | null>(); // undefined 代表還沒讀網址
  const [job, setJob] = useState<Job | null>(null);
  const [past, setPast] = useState<JobState[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [connection, setConnection] = useState(0);

  // 網址帶著紀錄編號，重新整理、上一頁與下一頁都能回到同一筆
  useEffect(() => {
    const sync = () => setId(new URLSearchParams(location.search).get("id"));
    sync();
    addEventListener("popstate", sync);
    return () => removeEventListener("popstate", sync);
  }, []);

  function open(next: string | null) {
    history.pushState(null, "", next ? `?id=${next}` : location.pathname);
    setId(next);
    scrollTo(0, 0);
  }

  const run = useCallback((request: Promise<Job>) => request.then(
    (next) => { setError(null); setJob(next); }, (e: Error) => setError(e.message)), []);
  const loadPast = useCallback(() => api<JobState[]>("/comparisons").then(setPast, (e: Error) => setError(e.message)), []);

  useEffect(() => {
    if (id === undefined) return;
    setJob(null);
    setError(null);
    loadPast();
    if (id) run(api<Job>(`/comparisons/${encodeURIComponent(id)}`));
  }, [id, run, loadPast]);

  // 進度由後端推送。瀏覽器會自動重連，放棄重連時改為重新查詢
  const waiting = !!job && isActive(job);
  useEffect(() => {
    if (!waiting || !id) return;
    const source = new EventSource(apiUrl(`/comparisons/${id}/events`));
    let timer: ReturnType<typeof setTimeout>;
    source.onmessage = (event) => {
      const state = JSON.parse(event.data) as JobState;
      setError(null);
      if (isActive(state)) return setJob((old) => old && { ...old, ...state });
      source.close();
      run(api<Job>(`/comparisons/${id}`));
    };
    source.onerror = () => {
      setError("連不上分析服務，正在自動重試。請確認 Docker 仍在執行");
      if (source.readyState === EventSource.CLOSED) timer = setTimeout(() => setConnection((n) => n + 1), 3000);
    };
    return () => { source.close(); clearTimeout(timer); };
  }, [id, waiting, connection, run]);

  const act = (action: "cancel" | "rerun") => run(api<Job>(`/comparisons/${id}/${action}`, { method: "POST" }));
  const names = [...new Set((past ?? []).map((item) => item.record.exercise).filter(Boolean))];

  return (
    <main>
      <header>
        <h1>{job?.record.exercise || "動作比較"}</h1>
        {id === null && <a className="button" href="/settings">AI 設定</a>}
        {id && (
          <div className="toolbar">
            {job && !waiting && <button onClick={() => act("rerun")}>重新分析</button>}
            <button onClick={() => open(null)}>回首頁</button>
          </div>
        )}
      </header>
      {error && <p className="notice bad" role="alert">{error}</p>}
      {id === null && <ImportForm names={names} onCreated={(next) => open(next.id)} />}
      {id === null && past && <History items={past} onOpen={open} onChange={loadPast} />}
      {id && job && waiting && <Waiting job={job} onCancel={() => act("cancel")} />}
      {job?.status === "failed" && <p className="notice bad" role="alert">{job.error}</p>}
      {job?.status === "cancelled" && <p className="notice">這次分析已取消。按「重新分析」可以再跑一次，已完成的影片不會重跑。</p>}
      {job?.status === "done" && (job.result
        ? <Workspace key={job.id} job={job} names={names} onChange={setJob} />
        : <p className="notice">這筆結果是舊版格式，請按「重新分析」。</p>)}
    </main>
  );
}
