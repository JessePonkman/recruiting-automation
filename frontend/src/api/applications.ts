import { request } from "./client";

// Mirrors backend/app/models.py STAGES and APPLICATION_SOURCES (T02) and the T08 applications view.
export const STAGES = [
  "new",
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

export const listApplications = (positionId: number) =>
  request<Application[]>(`/api/applications?${new URLSearchParams({ position_id: String(positionId) })}`);

export const createApplication = (body: NewApplication) =>
  request<Application>("/api/applications", { method: "POST", body });

export const moveStage = (id: number, to_stage: Stage, reason?: string) =>
  request<Application>(`/api/applications/${id}/stage`, {
    method: "POST",
    body: reason === undefined ? { to_stage } : { to_stage, reason },
  });
