"use client";

import { useState } from "react";
import { api, isActive, SIDES, VIEW_NAME, type JobState } from "@/lib/types";

const STATUS = { queued: "排隊中", running: "分析中", done: "完成", failed: "失敗", cancelled: "已取消" };
const when = new Intl.DateTimeFormat("zh-Hant", { year: "numeric", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });

export function History({ items, onOpen, onChange }: {
  items: JobState[]; onOpen: (id: string) => void; onChange: () => void;
}) {
  const [search, setSearch] = useState("");
  const [exercise, setExercise] = useState("");
  const [deleting, setDeleting] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const names = [...new Set(items.map((item) => item.record.exercise).filter(Boolean))];
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = items.filter((item) => {
    const text = [...Object.values(item.record), ...SIDES.map((side) => item.request[side].file_name)].join(" ").toLowerCase();
    return (!exercise || item.record.exercise === exercise) && words.every((word) => text.includes(word));
  });

  async function remove(id: string) {
    setError(null);
    try {
      await api(`/comparisons/${id}`, { method: "DELETE" });
    } catch (e) {
      setError((e as Error).message);
    }
    setDeleting(null);
    onChange();
  }

  return (
    <section className="card">
      <h2>歷史紀錄</h2>
      {!items.length ? <p className="hint">還沒有紀錄。完成第一次比較後會出現在這裡。</p> : (
        <div className="toolbar">
          <input type="search" aria-label="搜尋紀錄" placeholder="搜尋動作、備註或檔名" value={search} onChange={(e) => setSearch(e.target.value)} />
          {names.length > 0 && (
            <select aria-label="只看某個動作" value={exercise} onChange={(e) => setExercise(e.target.value)}>
              <option value="">全部動作</option>
              {names.map((name) => <option key={name}>{name}</option>)}
            </select>
          )}
        </div>
      )}
      {error && <p className="notice bad" role="alert">{error}</p>}
      {items.length > 0 && !shown.length && <p>沒有符合的紀錄。</p>}
      <ul className="history">
        {shown.map((item) => (
          <li key={item.id}>
            <div>
              <button className="link" onClick={() => onOpen(item.id)}>{item.record.exercise || "未命名動作"}</button>
              <span className="hint"> {when.format(item.created_at * 1000)}・{VIEW_NAME[item.request.view]}・{STATUS[item.status]}</span>
              {(item.record.sets || item.record.load) && <p>{[item.record.sets, item.record.load].filter(Boolean).join("，")}</p>}
              {item.record.note && <p className="note">{item.record.note}</p>}
              <p className="hint">示範 {item.request.reference.file_name}｜本人 {item.request.user.file_name}</p>
            </div>
            {deleting === item.id ? (
              <div className="confirm" role="alertdialog" aria-label="確認刪除">
                <p>影片、骨架和結果會從這台電腦刪除，無法復原。其他紀錄還在用的影片會保留。</p>
                <button className="danger" onClick={() => remove(item.id)}>確定刪除</button>{" "}
                <button autoFocus onClick={() => setDeleting(null)}>保留</button>
              </div>
            ) : (
              <button disabled={isActive(item)} title={isActive(item) ? "分析中，請先開啟並取消" : undefined}
                aria-label={`刪除 ${item.record.exercise || "未命名動作"}`} onClick={() => setDeleting(item.id)}>刪除</button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
