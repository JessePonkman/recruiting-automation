import { request } from "./client";

// Mirrors backend/app/models.py STAGES and APPLICATION_SOURCES (T02) and the T08 applications view.
export const STAGES = [
  "new",
  "needs_review",
  "scored",
  "below_threshold",
  "shortlisted",
  "interview",
  "offer",
  "hired",
  "rejected",
] as const;
export type Stage = (typeof STAGES)[number];

export const SOURCES = ["linkedin", "job_posting", "email", "manual", "referral"] as const;
export type Source = (typeof SOURCES)[number];

export interface Application {
  id: number;
  candidate_id: number;
  position_id: number;
  source: Source;
  referrer: string | null;
  stage: Stage;
  scoring_status: "pending" | "running" | "done" | "failed";
}

export interface NewApplication {
  candidate_id: number;
  position_id: number;
  source: Source;
  referrer?: string;
}

export interface ScorePlane {
  score: number | null;
  evidence: string[];
  gaps: string[];
  note?: string;
}

export interface Highlights {
  strengths: string[];
  weaknesses: string[];
  summary: string;
  questions: string[];
}

export interface StageEvent {
  id: number;
  from_stage: Stage | null;
  to_stage: Stage;
  by_user: string | null;
  reason: string | null;
  at: string;
}

export interface TriageFilter {
  requirement: string;
  verdict: "met" | "not_met" | "unknown";
  evidence: string[];
}

export interface TriageResult {
  outcome: string;
  filters: TriageFilter[];
  model_version: string;
}

export interface ApplicationDetail extends Application {
  scoring_error: string | null;
  score_hard: number | null;
  score_soft: number | null;
  score_cultural: number | null;
  score_rationale: { hard: ScorePlane; soft: ScorePlane; cultural: ScorePlane } | null;
  weighted_score: number | null;
  passed: boolean | null;
  highlights: Highlights | null;
  stage_events: StageEvent[];
  triage?: TriageResult | null;
}

export const getApplication = (id: number) => request<ApplicationDetail>(`/api/applications/${id}`);

export const generateHighlights = (id: number) =>
  request<Highlights>(`/api/applications/${id}/highlights`, { method: "POST" });

export const listApplications = (positionId: number) =>
  request<Application[]>(`/api/applications?${new URLSearchParams({ position_id: String(positionId) })}`);

export const createApplication = (body: NewApplication) =>
  request<Application>("/api/applications", { method: "POST", body });

export const moveStage = (id: number, to_stage: Stage, reason?: string) =>
  request<Application>(`/api/applications/${id}/stage`, {
    method: "POST",
    body: reason === undefined ? { to_stage } : { to_stage, reason },
  });

export const removeApplication = (id: number) =>
  request<Application>(`/api/applications/${id}`, { method: "DELETE" });
