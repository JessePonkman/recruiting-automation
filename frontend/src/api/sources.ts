import { request } from "./client";

export interface RunResult {
  source: string;
  status: string;
}

export const runSource = (source: "mail" | "hiring-room") =>
  request<RunResult>(`/api/sources/${source}/run`, { method: "POST" });
