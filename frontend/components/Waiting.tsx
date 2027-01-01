"use client";

import { useState } from "react";
import { SIDE_LABEL, SIDES, type JobState } from "@/lib/types";

const DEVICE_LABEL = { cpu: "CPU", cuda: "顯示卡" };
const HINT = {
  cpu: "目前使用 CPU，兩段 10 秒的影片通常需要 1 分鐘以上。",
  cuda: "目前使用顯示卡加速。",
};

export function Waiting({ job, onCancel }: { job: JobState; onCancel: () => void }) {
  const [cancelling, setCancelling] = useState(false);
  return (
    <section className="card">
      <h2 aria-live="polite">{job.stage}</h2>
      {job.status === "queued" ? <p>前面的分析完成後就會開始。</p> : job.progress ? (
        <p>
          <progress aria-label="已處理的影格" value={job.progress.done} max={job.progress.total} /> 已處理 {job.progress.done} / {job.progress.total} 格
        </p>
      ) : <p>正在準備或整理資料，這個階段沒有進度數字。</p>}
      <p>已經過 {job.elapsed_s} 秒。{HINT[job.device]}可以關掉這一頁，之後從首頁的歷史紀錄打開。</p>
      <ul>
        {SIDES.map((side) => (
          <li key={side}>
            {SIDE_LABEL[side]}：{job.request[side].file_name}
            {job.timing[side] && `（完成，${job.timing[side].cached ? "沿用先前分析" : `${DEVICE_LABEL[job.timing[side].device]}，${job.timing[side].seconds} 秒`}）`}
          </li>
        ))}
      </ul>
      <button disabled={cancelling} onClick={() => { setCancelling(true); onCancel(); }}>{cancelling ? "正在取消…" : "取消分析"}</button>
    </section>
  );
}
