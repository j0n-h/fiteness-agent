export type Side = "reference" | "user";
export const SIDES: Side[] = ["reference", "user"];
export const SIDE_LABEL: Record<Side, string> = { reference: "示範", user: "本人" };

export type Range = [number | null, number | null];
export type Times = Record<Side, number>;

export interface Metric {
  id: string;
  label: string;
  group: string;
  unit: string;
  available: boolean;
  reference: number | null;
  /** 按下產生報告時會送出的完整內容，無法比較時沒有 */
  ai_request: { text: string; basis: string } | null;
  /** 新的在前面 */
  reports: Report[];
  user: number | null;
  difference: number | null;
  above_noise: boolean | null;
  reference_time_s: number | null;
  user_time_s: number | null;
  reason: string | null;
}

export interface Phases {
  driver: string;
  start_s: number;
  pull_end_s: number;
  peak_s: number;
  return_start_s: number;
  end_s: number;
}

export type MeasuredView = "front" | "back" | "side" | "oblique" | "unknown";
export const VIEW_LABEL: Record<MeasuredView, string> = {
  front: "正面", back: "背面", side: "側面", oblique: "斜向", unknown: "看不到人",
};

export interface Rep {
  start_s: number;
  peak_s: number;
  end_s: number;
  view: MeasuredView;
  used: boolean;
  shown: boolean;
  /** false 代表手看不清楚，只從身體擺動推測有這一次 */
  seen: boolean;
}

export interface PartTime { delay_s: number; time_s: number }

export interface SequencePart {
  id: string;
  label: string;
  what: string;
  available: boolean;
  reason: string | null;
  reference?: PartTime;
  user?: PartTime;
  difference?: number;
  above_noise?: boolean;
}

export interface Sequence {
  available: boolean;
  reasons: string[];
  parts: SequencePart[];
  order: Partial<Record<Side, string[][]>>;
}

export interface SideResult {
  view_slots?: { start_s: number; end_s: number; view: MeasuredView }[];
  reps?: Rep[];
  file_name: string;
  selected_range_s: Range;
  tracking_coverage: number;
  phases?: Phases;
}

export interface Result {
  comparable: boolean;
  reasons: string[];
  warnings: string[];
  metrics: Metric[];
  sequence: Sequence;
  reference: SideResult;
  user: SideResult;
  alignment: {
    available: boolean;
    reasons: string[];
    reference_to_user?: { time_s: number[]; matched_time_s: number[] };
  };
}

export type Device = "cpu" | "cuda";

/** 使用者自己填的內容 */
export interface TrainingRecord { exercise: string; sets: string; load: string; note: string }

export type View = "front" | "back" | "left" | "right";
export const VIEW_NAME: Record<View, string> = { front: "正面", back: "背面", left: "左側面", right: "右側面" };

/** 清單與進度用的狀態，不含比較結果 */
export interface JobState {
  id: string;
  /** Unix 秒數 */
  created_at: number;
  device: Device;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  stage: string;
  error: string | null;
  elapsed_s: number;
  /** 實際數到的影格。有些階段沒有數字 */
  progress: { done: number; total: number } | null;
  record: TrainingRecord;
  request: { view: View; detect_every: number } & Record<Side, { file_name: string; mirrored: boolean }>;
  timing: Partial<Record<Side, { seconds: number; cached: boolean; device: Device }>>;
}

export const isActive = (job: JobState) => job.status === "queued" || job.status === "running";

export interface Job extends JobState {
  result: Result | null;
  /** 給使用者自己貼到 AI 的文字，無法比較時沒有 */
  ai_text: string | null;
  /** 按下產生報告時會送出的完整內容，無法比較時沒有 */
  ai_request: { text: string; basis: string } | null;
  /** 新的在前面 */
  reports: Report[];
}

/** 數字與時間由本機填入，不是 AI 寫的 */
export interface Evidence {
  label: string;
  group: string;
  unit: string;
  reference: number;
  user: number;
  difference: number;
  reference_time_s: number;
  user_time_s: number;
}

export interface Report {
  id: number;
  created_at: number;
  model: string;
  /** null 代表總結含有核對不上的數字 */
  summary: string | null;
  findings: { title: string; observation: string; possible_reason: string; practice: string; evidence: Evidence[] }[];
  dropped: number;
  /** 範圍、動作名稱或量測結果在那之後變過 */
  stale: boolean;
}

export interface AiState {
  enabled: boolean;
  model: string;
  key: { source: "saved" | "env" | "unreadable"; hint: string | null } | null;
}

export interface AiCheck {
  status: string;
  message: string;
  latency_ms: number | null;
  models: { id: string; name: string }[] | null;
}

export interface Skeleton {
  width: number;
  height: number;
  time_s: number[];
  points: Record<string, { x: (number | null)[]; y: (number | null)[]; status: number[] }>;
}

/** 直接連後端。Next.js 的轉送會把整段影片放進記憶體，而且預設只收 10 MB。 */
export const apiUrl = (path: string) => `http://${location.hostname}:8300/api${path}`;

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(apiUrl(path), init);
  } catch {
    throw new Error("連不上分析服務，請確認 Docker 仍在執行");
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body?.detail;
    throw new Error(typeof detail === "string" ? detail : `分析服務回應異常（${response.status}）`);
  }
  return body as T;
}

export const send = <T,>(method: "POST" | "PUT" | "PATCH" | "DELETE", path: string, body?: unknown) =>
  api<T>(path, { method, ...(body !== undefined && { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }) });
