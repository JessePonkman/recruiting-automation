import { request, requestBlob } from "./client";

export interface Candidate {
  id: number;
  full_name: string;
  email: string | null;
  phone: string;
  linkedin_url: string | null;
  cv_sha256: string;
  cv_uploaded_at: string;
}

export interface CandidatePage {
  items: Candidate[];
  total: number;
  limit: number;
  offset: number;
}

export type UploadResult = { filename: string | null } & (
  | { status: "created"; candidate_id: number }
  | { status: "duplicate"; candidate_id: number }
  | { status: "error"; reason: string }
);

export const listCandidates = (q: string) =>
  request<CandidatePage>(`/api/candidates?${new URLSearchParams({ q, limit: "100" })}`);

export const getCandidate = (id: number) => request<Candidate>(`/api/candidates/${id}`);

export type CandidateInput = Pick<Candidate, "full_name" | "phone"> & {
  email: string;
  linkedin_url: string;
};

export const updateCandidate = (id: number, body: CandidateInput) =>
  request<Candidate>(`/api/candidates/${id}`, { method: "PUT", body });

export const deleteCandidate = (id: number) =>
  request<Candidate>(`/api/candidates/${id}`, { method: "DELETE" });

export const fetchCv =(id: number) => requestBlob(`/api/candidates/${id}/cv`);

export async function uploadCvs(files: File[]): Promise<UploadResult[]> {
  const form = new FormData();
  for (const file of files) form.append("cv", file);
  const { results } = await request<{ results: UploadResult[] }>("/api/candidates/bulk", {
    method: "POST",
    body: form,
  });
  return results;
}
