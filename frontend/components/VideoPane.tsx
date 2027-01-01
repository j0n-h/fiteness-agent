"use client";

import { useCallback, useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";
import type { Skeleton } from "@/lib/types";

export interface PaneHandle {
  seek(time: number): void;
  play(): void;
  pause(): void;
  time(): number;
}

const CENTER = [["Head", "Neck"], ["Neck", "Hip"], ["LShoulder", "RShoulder"], ["LHip", "RHip"]];
const LIMB = [["Shoulder", "Elbow"], ["Elbow", "Wrist"], ["Shoulder", "Hip"], ["Hip", "Knee"], ["Knee", "Ankle"]];
const COLORS = { R: "#ffb020", L: "#35c4ff", center: "#ffffff" };
const BONES = [
  ...CENTER.map(([a, b]) => [a, b, COLORS.center]),
  ...LIMB.flatMap(([a, b]) => (["R", "L"] as const).map((s) => [s + a, s + b, COLORS[s]])),
];

/** 這個時間點正在顯示第幾格：最後一個不晚於 time 的影格。 */
export function frameAt(times: number[], time: number): number {
  let low = 0, high = times.length - 1;
  while (low < high) {
    const middle = (low + high + 1) >> 1;
    if (times[middle] <= time + 0.001) low = middle;
    else high = middle - 1;
  }
  return low;
}

function draw(canvas: HTMLCanvasElement, skeleton: Skeleton, frame: number) {
  const context = canvas.getContext("2d")!;
  context.clearRect(0, 0, canvas.width, canvas.height);
  const line = Math.max(3, Math.hypot(canvas.width, canvas.height) / 350);
  const at = (name: string) => {
    const p = skeleton.points[name];
    const x = p?.x[frame], y = p?.y[frame];
    return x == null || y == null ? null : { x, y, estimated: p.status[frame] === 2 };
  };
  context.lineCap = "round";
  for (const [from, to, color] of BONES) {
    const a = at(from), b = at(to);
    if (!a || !b) continue;
    context.setLineDash(a.estimated || b.estimated ? [line, line * 2.5] : []); // 虛線：補出來的位置
    for (const [style, width] of [["rgba(0,0,0,.55)", line * 2], [color, line]] as const) {
      context.strokeStyle = style;
      context.lineWidth = width;
      context.beginPath();
      context.moveTo(a.x, a.y);
      context.lineTo(b.x, b.y);
      context.stroke();
    }
  }
}

export function VideoPane({ ref, label, src, skeleton, showSkeleton }: {
  ref: Ref<PaneHandle>; label: string; src: string; skeleton: Skeleton; showSkeleton: boolean;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  // 有些 WebM 的時間不是從 0 起算，瀏覽器也不會歸零。用第一格的實際時間校正
  const offset = useRef(0);
  const [frame, setFrame] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [unplayable, setUnplayable] = useState(false);
  const times = skeleton.time_s;

  const goTo = useCallback((index: number) => {
    const i = Math.min(Math.max(index, 0), times.length - 1);
    // 落在影格顯示期間內而不是邊界上，避免捨入後停在前一格
    const length = (times[i + 1] ?? times[i] + 0.03) - times[i];
    if (video.current) video.current.currentTime = offset.current + times[i] + length * 0.3;
  }, [times]);

  useImperativeHandle(ref, () => ({
    seek: (time) => { video.current?.pause(); goTo(frameAt(times, time)); },
    play: () => void video.current?.play().catch(() => undefined),
    pause: () => video.current?.pause(),
    time: () => times[frameAt(times, (video.current?.currentTime ?? 0) - offset.current)],
  }), [goTo, times]);

  // 以瀏覽器實際送上螢幕的影格時間選骨架，不用播放器時鐘，播放中才不會前後錯開
  useEffect(() => {
    const element = video.current!;
    let handle = 0;
    if (!("requestVideoFrameCallback" in element)) {
      const update = () => setFrame(frameAt(times, (element as HTMLVideoElement).currentTime));
      const timer = setInterval(update, 30);
      return () => clearInterval(timer);
    }
    const onFrame: VideoFrameRequestCallback = (_, meta) => {
      if (element.currentTime === 0) offset.current = meta.mediaTime - times[0];
      setFrame(frameAt(times, meta.mediaTime - offset.current));
      handle = element.requestVideoFrameCallback(onFrame);
    };
    handle = element.requestVideoFrameCallback(onFrame);
    return () => element.cancelVideoFrameCallback(handle);
  }, [times]);

  useEffect(() => {
    if (!canvas.current) return;
    if (showSkeleton) draw(canvas.current, skeleton, frame);
    else canvas.current.getContext("2d")!.clearRect(0, 0, skeleton.width, skeleton.height);
  }, [frame, showSkeleton, skeleton]);

  return (
    <figure className="pane" data-frame={frame}>
      <figcaption>{label}<output>{times[frame].toFixed(2)} 秒</output></figcaption>
      <div className="stage">
        <div className="picture" style={{ aspectRatio: `${skeleton.width} / ${skeleton.height}` }}>
          <video
            ref={video} src={src} muted playsInline preload="auto"
            onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)}
            onSeeked={(e) => setFrame(frameAt(times, e.currentTarget.currentTime - offset.current))}
            onError={() => setUnplayable(true)}
            onLoadedMetadata={(e) => setUnplayable(!e.currentTarget.videoWidth)}
          />
          <canvas ref={canvas} width={skeleton.width} height={skeleton.height} aria-hidden />
        </div>
      </div>
      {unplayable && (
        <p className="notice">瀏覽器無法播放這種編碼（常見於 iPhone 的 HEVC）。差異數字仍然有效；要看畫面，請先轉成 H.264 的 MP4。</p>
      )}
      <div className="transport">
        <button aria-label={`${label}前一格`} onClick={() => { video.current?.pause(); goTo(frame - 1); }}>◀</button>
        <button aria-label={`${label}${playing ? "暫停" : "播放"}`}
          onClick={() => (playing ? video.current?.pause() : void video.current?.play().catch(() => undefined))}>
          {playing ? "暫停" : "播放"}
        </button>
        <button aria-label={`${label}後一格`} onClick={() => { video.current?.pause(); goTo(frame + 1); }}>▶</button>
        <input type="range" aria-label={`${label}播放位置`} min={0} max={times.length - 1} value={frame}
          onChange={(e) => { video.current?.pause(); goTo(Number(e.target.value)); }} />
      </div>
    </figure>
  );
}
