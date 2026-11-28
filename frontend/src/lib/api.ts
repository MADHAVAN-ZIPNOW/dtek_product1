// Thin typed client for the local backend. Auth is a cookie; no token is ever visible here.

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export interface User { name: string; email: string | null; tenantId: string | null }
export interface Organization { name: string; url?: string | null }
export interface Project { id: string; name: string; description?: string | null }

export interface Identity { id?: string | null; displayName: string; uniqueName?: string | null; imageUrl?: string | null }









export interface AzStatus { enabled: boolean; policy: string; policyText: string; signedIn: boolean; user?: string | null; managedByLogin?: boolean }


export const DEFAULT_ORG: string = (import.meta.env.VITE_AZURE_ORG as string | undefined) || "dteksoftware";








export interface MeetingSummary { id: string; title: string; organization: string; project: string; created_at: string; ended_at: string | null; lines: number; actions: number; source: string; auto?: boolean; hasVideo?: boolean }
export interface MeetingLine { id: number; t: string; speaker: string; text: string; offset?: number | null; translation?: string; lang?: string; to?: string }
export interface MeetingItem { id: number; type: string; title: string; parent: number | null; url: string }
export interface MeetingAction {
  id: string; line_id: number | ""; at: string; status: "working" | "created" | "failed" | "undone" | "skipped"; summary: string;
  items: MeetingItem[]; error: string; project: string;
}
export interface MeetingFull { id: string; title: string; organization: string; project: string; created_at: string; ended_at: string | null; lines: MeetingLine[]; actions: MeetingAction[]; source: string; stage: string; stage_error: boolean; hasVideo?: boolean; result?: string }
export interface TeamsMeeting {
  id: string; subject: string; start: string; end: string; joinUrl: string; isOrganizer: boolean; organizer: string;
  state: "finished" | "live" | "upcoming"; processedId: string | null;
}
export interface AutoStatus {
  available: boolean; enabled: boolean; project?: string; organization?: string; enabledAt?: string | null; lastCheck?: string | null; lastError?: string; processed?: number;
}
export interface MeetingsStatus { enabled: boolean; speech: boolean; ffmpeg: boolean; teams: boolean; whisper?: boolean }






export interface ExcelLink { available: boolean; url: string }



let unauthorizedHandler: (() => void) | null = null;
/** Called when any API call (other than the initial session check) returns 401, e.g. expired session. */
export const setUnauthorizedHandler = (fn: (() => void) | null) => { unauthorizedHandler = fn; };

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, { credentials: "same-origin", ...init });
  } catch {
    throw new ApiError("Cannot reach the backend. Is it running on port 8000?", 0);
  }
  if (res.status === 204) return undefined as T;
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    if (res.status === 401 && path !== "/auth/me") unauthorizedHandler?.();
    const detail = typeof body?.detail === "string" ? body.detail : `Request failed (HTTP ${res.status})`;
    throw new ApiError(detail, res.status);
  }
  return body as T;
}

const qs = (params: Record<string, string>) => new URLSearchParams(params).toString();

export interface ClaudeWindow { usedPercent: number; resetsAt: number | null; status: string }
export interface ClaudeTotals { requests: number; tokens: number; cost: number; rateLimited: number; errorRate: number }
export interface ClaudeLiveAccount extends ClaudeTotals {
  name: string; pool: boolean; active: boolean; inputTokens: number; outputTokens: number; rateLimited15m: number; lastUsed: number | null
  status: "Healthy" | "Warning" | "Critical"; health: number; limits?: { fiveHour: ClaudeWindow | null; sevenDay: ClaudeWindow | null } | null
}
export interface ClaudeFeatureStat {
  name: string; calls: number; tokens: number; inputTokens: number; outputTokens: number; cost: number; share: number
  tokensPerCall: number; costPerCall: number; failRate: number; avgLatency: number; model: string
}
export interface ClaudeSwitch { ts: number; from: string | null; to: string | null; reason: string }
export interface ClaudeDashboard {
  range: string; totals: ClaudeTotals; previous: ClaudeTotals; active: string | null; since: number
  series: { ts: number; requests: number; cost: number; input: number; output: number }[]
  features: ClaudeFeatureStat[]
  jarvisProvider: string; jarvisProviders: string[]; autoSwitch: boolean; switchPercent: number; switchLog: ClaudeSwitch[]; mailTo: string[]
  featureModels: Record<string, string>; defaultModels: Record<string, string>; models: { id: string; label: string }[]
  accounts: ClaudeLiveAccount[]
  jobs: { total: number; ok: number; failed: number; running: number }
}
export interface ClaudeUsage {
  jarvisProvider: string; jarvisProviders: string[]; autoSwitch: boolean; switchPercent: number; switchLog: ClaudeSwitch[]; mailTo: string[]
  features: string[]; featureModels: Record<string, string>; defaultModels: Record<string, string>; models: { id: string; label: string }[]; active: string | null; isAdmin: boolean; accounts: ClaudeLiveAccount[] }
export const api = {
  me: () => request<User>("/auth/me"),
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  azStatus: () => request<AzStatus>("/api/az/status"),
  azLogin: () => request<{ code: string; url: string }>("/api/az/login", { method: "POST" }),
  azLogout: () => request<void>("/api/az/login", { method: "DELETE" }),
  meetingsStatus: () => request<MeetingsStatus>("/api/meetings/status"),
  autoStatus: () => request<AutoStatus>("/api/meetings/auto"),
  setAuto: (enabled: boolean, organization: string, project: string) =>
    request<AutoStatus>("/api/meetings/auto", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled, organization, project }) }),
  excelLink: () => request<ExcelLink>("/api/meetings/excel"),
  setExcelLink: (url: string) =>
    request<ExcelLink>("/api/meetings/excel", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url }) }),
  teamsCalendar: () => request<TeamsMeeting[]>("/api/meetings/teams/calendar"),
  askMeeting: (id: string, question: string) =>
    request<{ answer: string }>(`/api/meetings/${id}/ask`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question }) }),
  fillExcelAgain: (id: string) => request<{ started: boolean }>(`/api/meetings/${id}/fill-excel`, { method: "POST" }),
  importTeams: (joinUrl: string, subject: string, organization: string, project: string, start = "", end = "") =>
    request<MeetingFull>("/api/meetings/teams/import", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ joinUrl, subject, organization, project, start, end }) }),
  importFile: (file: File, organization: string, project: string) =>
    request<MeetingFull>(`/api/meetings/import?${qs({ filename: file.name, organization, project })}`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file }),
  translateMeeting: (id: string, target: "auto" | "ta" | "en") =>
    request<{ started: boolean }>(`/api/meetings/${id}/translate`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ target }) }),
  meetings: () => request<MeetingSummary[]>("/api/meetings"),
  meeting: (id: string) => request<MeetingFull>(`/api/meetings/${id}`),
  newMeeting: (title: string, organization: string, project: string) =>
    request<MeetingFull>("/api/meetings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title, organization, project }) }),
  deleteMeeting: (id: string) => request<{ deleted: boolean }>(`/api/meetings/${id}`, { method: "DELETE" }),
  endMeeting: (id: string) => request<{ ended: boolean }>(`/api/meetings/${id}/end`, { method: "POST" }),
  setMeetingProject: (id: string, project: string) =>
    request<{ project: string }>(`/api/meetings/${id}/project`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ project }) }),
  addMeetingLine: (id: string, speaker: string, text: string) =>
    request<MeetingLine>(`/api/meetings/${id}/lines`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ speaker, text }) }),
  undoMeetingAction: (id: string, actionId: string) => request<MeetingAction>(`/api/meetings/${id}/actions/${actionId}/undo`, { method: "POST" }),
  claudeDashboard: (range: string, account: string) => request<ClaudeDashboard>(`/api/claude/dashboard?range=${range}&account=${encodeURIComponent(account)}`),
  claudeUsage: () => request<ClaudeUsage>("/api/claude/usage"),
  setActiveClaudeAccount: (account: string | null) =>
    request<void>("/api/claude/active", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ account }) }),
  setFeatureModel: (feature: string, model: string | null) =>
    request<void>("/api/claude/feature-model", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ feature, model }) }),
  setClaudeAuto: (enabled: boolean) =>
    request<void>("/api/claude/auto", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled }) }),
  claudeMe: () => request<{ isAdmin: boolean }>("/api/claude/me"),
  setJarvisProvider: (provider: string) =>
    request<void>("/api/claude/jarvis-provider", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ provider }) }),
  organizations: () => request<Organization[]>("/api/azure/organizations"),
  projects: (organization: string) => request<Project[]>(`/api/azure/projects?${qs({ organization })}`),
};
