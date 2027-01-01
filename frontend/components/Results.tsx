"use client";

import { useState } from "react";
import { SIDE_LABEL, SIDES, type Metric, type Phases, type Result, type Sequence, type Times } from "@/lib/types";

const PHASES: [Exclude<keyof Phases, "driver">, string][] = [
  ["start_s", "開始"], ["pull_end_s", "到達終點"], ["peak_s", "頂點"], ["return_start_s", "開始回程"], ["end_s", "結束"],
];

export function Results({ result, onJump }: { result: Result; onJump: (times: Times) => void }) {
  const [everything, setEverything] = useState(false);
  const { reference, user } = { reference: result.reference.phases, user: result.user.phases };

  if (!result.comparable || !reference || !user) {
    return (
      <section className="card">
        <h2>這次無法判定</h2>
        <ul>{result.reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>
        <p className="hint">不會顯示猜測的數字。可以調整上面的比較範圍，或換一段影片。</p>
      </section>
    );
  }

  const measured = result.metrics.filter((m) => m.available);
  const shown = everything ? measured : measured.filter((m) => m.above_noise);
  const missing = result.metrics.filter((m) => !m.available);
  const groups = [...new Set(shown.map((m) => m.group))];
  const counts = SIDES.map((s) => result[s].reps?.filter((r) => r.used).length ?? 1);

  return (
    <>
      <section className="card">
        <h2>動作階段（示範與本人各選一次代表）</h2>
        {result.warnings.map((w) => <p className="notice" key={w}>{w}</p>)}
        <table>
          <thead><tr><th>階段（按下可跳到該時間）</th><th>示範</th><th>本人</th></tr></thead>
          <tbody>
            {PHASES.map(([key, label]) => (
              <tr key={key}>
                <th scope="row"><button className="link" onClick={() => onJump({ reference: reference[key], user: user[key] })}>{label}</button></th>
                <td>{reference[key].toFixed(2)} 秒</td>
                <td>{user[key].toFixed(2)} 秒</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="hint">
          依「{reference.driver}」的變化分段。有效追蹤比例：{SIDES.map((s) => `${SIDE_LABEL[s]} ${(result[s].tracking_coverage * 100).toFixed(0)}%`).join("、")}。
        </p>
      </section>

      <SequenceCard sequence={result.sequence} onJump={onJump} />

      <section className="card">
        <h2>差異</h2>
        <p className="hint">
          這裡列出和示範不同的地方，不代表對錯。「%軀幹」以肩膀到髖部的長度為 100%。角度是畫面上看到的角度，不是立體的關節角度。
          每項取各次動作的中間值（示範 {counts[0]} 次、本人 {counts[1]} 次），按下會跳到那一次。
        </p>
        <label className="check">
          <input type="checkbox" checked={everything} onChange={(e) => setEverything(e.target.checked)} />
          也顯示差異不明顯的項目（在量測誤差內，或小於每次動作之間的變化；{measured.length - measured.filter((m) => m.above_noise).length} 項）
        </label>
        {!shown.length && <p>沒有明顯的差異。</p>}
        {groups.map((group) => <MetricTable key={group} group={group} rows={shown.filter((m) => m.group === group)} onJump={onJump} />)}
        {missing.length > 0 && (
          <details>
            <summary>無法判定的項目（{missing.length} 項）</summary>
            <ul>{missing.map((m) => <li key={m.id}><strong>{m.label}</strong>（{m.group}）：{m.reason}</li>)}</ul>
          </details>
        )}
      </section>
    </>
  );
}

function SequenceCard({ sequence, onJump }: { sequence: Sequence; onJump: (times: Times) => void }) {
  const parts = sequence.parts.filter((p) => p.available);
  const missing = sequence.parts.filter((p) => !p.available);
  return (
    <section className="card">
      <h2>發力順序</h2>
      {!sequence.available ? <p className="hint">無法判定：{sequence.reasons.join("；")}</p> : (
        <>
          {SIDES.map((side) => (
            <p key={side}><strong>{SIDE_LABEL[side]}</strong>：{sequence.order[side]!.map((g) => g.join("＋")).join(" → ")}</p>
          ))}
          <p className="hint">「＋」代表幾乎同時（相差不到 0.1 秒）。時間從最早動的部位起算，走完自己幅度的 10% 算開始動。</p>
          <table>
            <thead><tr><th>部位（按下可跳到開始動的畫面）</th><th>示範</th><th>本人</th><th>本人 − 示範</th></tr></thead>
            <tbody>
              {parts.map((p) => (
                <tr key={p.id} className={p.above_noise ? "" : "quiet"}>
                  <th scope="row">
                    <button className="link" onClick={() => onJump({ reference: p.reference!.time_s, user: p.user!.time_s })}>{p.label}</button>
                    <small>{p.what}</small>
                  </th>
                  <td>+{p.reference!.delay_s.toFixed(2)} 秒</td>
                  <td>+{p.user!.delay_s.toFixed(2)} 秒</td>
                  <td className="difference">{p.difference! > 0 ? "+" : ""}{p.difference!.toFixed(2)} 秒</td>
                </tr>
              ))}
            </tbody>
          </table>
          {missing.map((p) => <p className="hint" key={p.id}>{p.label}：{p.reason}</p>)}
        </>
      )}
    </section>
  );
}

function MetricTable({ group, rows, onJump }: { group: string; rows: Metric[]; onJump: (times: Times) => void }) {
  return (
    <table>
      <caption>{group}</caption>
      <thead><tr><th>項目（按下可跳到兩邊的對應畫面）</th><th>示範</th><th>本人</th><th>本人 − 示範</th><th>單位</th></tr></thead>
      <tbody>
        {rows.map((m) => (
          <tr key={m.id} className={m.above_noise ? "" : "quiet"}>
            <th scope="row">
              <button className="link" onClick={() => onJump({ reference: m.reference_time_s!, user: m.user_time_s! })}>{m.label}</button>
              <small>{m.reference_time_s!.toFixed(2)} 秒 ↔ {m.user_time_s!.toFixed(2)} 秒</small>
            </th>
            <td>{m.reference}</td>
            <td>{m.user}</td>
            <td className="difference">{m.difference! > 0 ? "+" : ""}{m.difference}</td>
            <td>{m.unit}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
