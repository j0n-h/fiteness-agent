import { VIEW_LABEL, type SideResult } from "@/lib/types";

/** 每段時間拍到哪一面，以及找到的每一次動作。按下可跳到該時間。 */
export function RepPicker({ label, side, onSeek }: { label: string; side: SideResult; onSeek: (time: number) => void }) {
  const slots = side.view_slots ?? [];
  const reps = side.reps ?? [];
  if (!slots.length) return null;
  const views = [...new Set(slots.map((s) => s.view))];
  return (
    <div className="reps">
      <strong>{label}</strong>
      <div className="slots">
        {slots.map((s) => (
          <button key={s.start_s} className={`slot ${s.view}`} onClick={() => onSeek(s.start_s)}
            title={`${s.start_s.toFixed(1)}–${s.end_s.toFixed(1)} 秒：${VIEW_LABEL[s.view]}`}
            aria-label={`${label} ${s.start_s.toFixed(1)} 到 ${s.end_s.toFixed(1)} 秒，${VIEW_LABEL[s.view]}`} />
        ))}
      </div>
      <p className="hint slot-legend">拍攝角度：{views.map((v) => <span key={v}><i className={`slot ${v}`} />{VIEW_LABEL[v]}</span>)}</p>
      <div className="toolbar">
        {reps.map((r, i) => (
          <button key={r.start_s} className={r.used ? "" : "unused"} onClick={() => onSeek(r.start_s)}>
            第 {i + 1} 次 {r.start_s.toFixed(1)} 秒{r.shown ? "（代表）" : r.used ? "" : `（${r.seen ? VIEW_LABEL[r.view] : "手看不清楚"}，未採用）`}
          </button>
        ))}
        {!reps.length && <span className="hint">沒有找到完整的動作</span>}
      </div>
    </div>
  );
}
