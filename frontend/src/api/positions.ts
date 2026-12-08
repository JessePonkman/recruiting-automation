import { request, requestBlob } from "./client";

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

export interface BannerInput {
  jdText: string;
  style: string;
  notes: string;
  references: File[];
  images: File[];
}

export function generateBanner(positionId: number, input: BannerInput): Promise<Blob> {
  const form = new FormData();
  form.append("jd_text", input.jdText);
  form.append("style", input.style);
  form.append("notes", input.notes);
  for (const ref of input.references) form.append("references", ref);
  for (const img of input.images) form.append("images", img);
  return requestBlob(`/api/positions/${positionId}/banner`, { method: "POST", body: form });
}
