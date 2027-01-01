"use client";

import { useState, type FormEvent } from "react";
import { api, type Job, type TrainingRecord } from "@/lib/types";

const FIELDS = [["exercise", "動作名稱", "例如：划船機"], ["sets", "組次", "例如：3 組 × 12 下"], ["load", "重量或阻力", "例如：20 公斤、紅色彈力繩"]] as const;

export function RecordForm({ job, names, onChange }: { job: Job; names: string[]; onChange: (job: Job) => void }) {
  const [record, setRecord] = useState<TrainingRecord>(job.record);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const changed = JSON.stringify(record) !== JSON.stringify(job.record);
  const set = (key: keyof TrainingRecord, value: string) => setRecord((old) => ({ ...old, [key]: value }));

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const saved = await api<Job>(`/comparisons/${job.id}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(record),
      });
      setRecord(saved.record);
      onChange(saved);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card record" onSubmit={save}>
      <h2>訓練紀錄</h2>
      <div className="fields">
        {FIELDS.map(([key, label, example]) => (
          <label key={key}>{label}
            <input value={record[key]} maxLength={60} placeholder={example} list={key === "exercise" ? "exercise-names" : undefined}
              onChange={(e) => set(key, e.target.value)} />
          </label>
        ))}
      </div>
      <datalist id="exercise-names">{names.map((name) => <option key={name} value={name} />)}</datalist>
      <label>備註
        <textarea rows={2} value={record.note} maxLength={2000} onChange={(e) => set("note", e.target.value)} />
      </label>
      {error && <p className="notice bad" role="alert">{error}</p>}
      <div className="toolbar">
        <button className="primary" disabled={busy || !changed}>{busy ? "儲存中…" : "儲存"}</button>
        <span role="status" className="hint">{changed ? "有修改還沒儲存" : "已儲存在這台電腦"}</span>
      </div>
    </form>
  );
}
