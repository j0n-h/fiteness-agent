"use client";

import { useState, type FormEvent } from "react";
import { api, SIDE_LABEL, SIDES, VIEW_NAME, type Job } from "@/lib/types";

const DETECT_EVERY = [["4", "每 4 格（最準，建議）"], ["8", "每 8 格"], ["12", "每 12 格（最快）"]] as const;

export function ImportForm({ names, onCreated }: { names: string[]; onCreated: (job: Job) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body = new FormData(event.currentTarget);
    setBusy(true);
    setError(null);
    try {
      onCreated(await api<Job>("/comparisons", { method: "POST", body }));
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <form className="card" onSubmit={submit}>
      <h2>新的比較</h2>
      <label className="toolbar">動作名稱（選填）
        <input name="exercise" maxLength={60} placeholder="例如：彈力繩面拉" list="past-names" />
      </label>
      <datalist id="past-names">{names.map((name) => <option key={name} value={name} />)}</datalist>
      <div className="columns">
        {SIDES.map((side) => (
          <fieldset key={side}>
            <legend>{SIDE_LABEL[side]}影片</legend>
            <input type="file" name={side} aria-label={`${SIDE_LABEL[side]}影片檔案`} accept="video/mp4,video/quicktime,video/webm,.mp4,.mov,.m4v,.webm" required />
            <label className="check">
              <input type="checkbox" name={`${side}_mirrored`} value="true" /> 這是左右相反的自拍鏡像影片
            </label>
          </fieldset>
        ))}
      </div>
      <fieldset>
        <legend>鏡頭拍到身體的哪一面？兩段必須相同</legend>
        <div className="choices">
          {Object.entries(VIEW_NAME).map(([value, label]) => (
            <label className="check" key={value}>
              <input type="radio" name="view" value={value} required /> {label}
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend>多久重新找一次人的位置</legend>
        <div className="choices">
          {DETECT_EVERY.map(([value, label]) => (
            <label className="check" key={value}>
              <input type="radio" name="detect_every" value={value} defaultChecked={value === "4"} /> {label}
            </label>
          ))}
        </div>
        <p className="hint">間隔越大分析越快，但被身體遮住的手肘、手腕較容易標偏。每一格都還是會標出關節。</p>
      </fieldset>
      <p className="hint">會以最先出現 5 秒內最大的人當作要分析的本人。請讓肩膀到髖部都入鏡，每段 2 分鐘以內。鏡頭最好固定，會動也能分析，但可比的項目較少。影片只留在這台電腦。</p>
      {error && <p className="notice bad" role="alert">{error}</p>}
      <button className="primary" disabled={busy}>{busy ? "正在讀取影片…" : "開始比較"}</button>
    </form>
  );
}
