"use client";

import { useEffect, useRef, useState } from "react";
import { AiReport } from "@/components/AiReport";
import { RecordForm } from "@/components/RecordForm";
import { RepPicker } from "@/components/RepPicker";
import { Results } from "@/components/Results";
import { VideoPane, type PaneHandle } from "@/components/VideoPane";
import { api, apiUrl, SIDE_LABEL, SIDES, type Job, type Range, type Side, type Skeleton, type Times } from "@/lib/types";

export function Workspace({ job, names, onChange }: { job: Job; names: string[]; onChange: (job: Job) => void }) {
  const result = job.result!;
  const panes = { reference: useRef<PaneHandle>(null), user: useRef<PaneHandle>(null) };
  const [skeletons, setSkeletons] = useState<Record<Side, Skeleton> | null>(null);
  const [showSkeleton, setShowSkeleton] = useState(true);
  const [ranges, setRanges] = useState<Record<Side, Range>>({
    reference: result.reference.selected_range_s, user: result.user.selected_range_s,
  });
  const [aligned, setAligned] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all(SIDES.map((side) => api<Skeleton>(`/comparisons/${job.id}/skeleton/${side}`)))
      .then(([reference, user]) => setSkeletons({ reference, user }), (e: Error) => setError(e.message));
  }, [job.id]);

  function jump(times: Times) {
    for (const side of SIDES) panes[side].current?.seek(times[side]);
  }

  function setEdge(side: Side, edge: 0 | 1) {
    const time = panes[side].current?.time() ?? null;
    setRanges((old) => ({ ...old, [side]: edge === 0 ? [time, old[side][1]] : [old[side][0], time] }));
  }

  async function recompare(next: Record<Side, Range>) {
    setBusy(true);
    setError(null);
    try {
      const updated = await api<Job>(`/comparisons/${job.id}/ranges`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(next),
      });
      setRanges(next);
      setAligned(0);
      onChange(updated);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const phases = { reference: result.reference.phases, user: result.user.phases };
  const pairs = result.alignment.reference_to_user;

  return (
    <>
      <section className="viewer">
        {error && <p className="notice bad" role="alert">{error}</p>}
        {!skeletons ? <p>載入骨架資料…</p> : (
          <div className="columns">
            {SIDES.map((side) => (
              <VideoPane key={side} ref={panes[side]} skeleton={skeletons[side]} showSkeleton={showSkeleton}
                label={SIDE_LABEL[side]} src={apiUrl(`/comparisons/${job.id}/video/${side}`)} />
            ))}
          </div>
        )}
        <div className="toolbar">
          <button onClick={() => {
            if (phases.reference && phases.user) jump({ reference: phases.reference.start_s, user: phases.user.start_s });
            for (const side of SIDES) panes[side].current?.play();
          }}>{phases.reference ? "從動作起點一起播放（原速）" : "一起播放（原速）"}</button>
          <button onClick={() => SIDES.forEach((side) => panes[side].current?.pause())}>一起暫停</button>
          <label className="check">
            <input type="checkbox" checked={showSkeleton} onChange={(e) => setShowSkeleton(e.target.checked)} /> 顯示骨架
          </label>
          <span className="legend"><i className="r" />身體右側<i className="l" />身體左側<i className="d" />虛線為推估位置</span>
        </div>
        {result.alignment.available && pairs ? (
          <label className="align">
            動作進度對齊
            <input type="range" min={0} max={pairs.time_s.length - 1} value={aligned}
              onChange={(e) => {
                const i = Number(e.target.value);
                setAligned(i);
                jump({ reference: pairs.time_s[i], user: pairs.matched_time_s[i] });
              }} />
          </label>
        ) : result.comparable && <p className="hint">無法對齊：{result.alignment.reasons.join("；")}</p>}
      </section>

      <section className="card">
        <h2>比較範圍</h2>
        <p className="hint">
          系統會自動找出每一次動作，取中間值來比較。影片裡有不同的練習時，把影片停在想要的位置，再用按鈕選出同一種動作。
        </p>
        {SIDES.map((side) => (
          <RepPicker key={side} label={SIDE_LABEL[side]} side={result[side]}
            onSeek={(time) => panes[side].current?.seek(time)} />
        ))}
        <div className="columns">
          {SIDES.map((side) => (
            <div className="toolbar" key={side}>
              <strong>{SIDE_LABEL[side]}</strong>
              <span>{ranges[side][0]?.toFixed(2) ?? "開頭"} ～ {ranges[side][1]?.toFixed(2) ?? "結尾"}</span>
              <button aria-label={`${SIDE_LABEL[side]}從目前位置開始`} onClick={() => setEdge(side, 0)}>從這裡開始</button>
              <button aria-label={`${SIDE_LABEL[side]}到目前位置結束`} onClick={() => setEdge(side, 1)}>到這裡結束</button>
            </div>
          ))}
        </div>
        <div className="toolbar">
          <button className="primary" disabled={busy} onClick={() => recompare(ranges)}>{busy ? "計算中…" : "用這個範圍比較"}</button>
          <button disabled={busy} onClick={() => recompare({ reference: [null, null], user: [null, null] })}>改回整段影片</button>
        </div>
      </section>

      <Results result={result} onJump={jump} />
      <RecordForm job={job} names={names} onChange={onChange} />
      {(job.ai_text || job.reports.length > 0) && <AiReport job={job} onChange={onChange} onJump={jump} />}
    </>
  );
}
