import { request } from "./client";

export interface Weights {
  hard: number;
  soft: number;
  cultural: number;
}

export interface ScoringConfig {
  weights: Weights;
  hard_floor: number;
  threshold: number;
}

export interface Position {
  id: number;
  title: string;
  jd_text: string;
  values_profile: string;
  status: string;
  scoring_config: ScoringConfig;
}

export type PositionInput = Omit<Position, "id" | "status">;

export const listPositions = () => request<Position[]>("/api/positions");

export const getPosition = (id: number) => request<Position>(`/api/positions/${id}`);

export const createPosition = (body: PositionInput) =>
  request<Position>("/api/positions", { method: "POST", body });

export const updatePosition = (id: number, body: PositionInput) =>
  request<Position>(`/api/positions/${id}`, { method: "PUT", body });
