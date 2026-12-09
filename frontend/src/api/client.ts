import { clearToken, getToken } from "../auth/session";
import { API_URL } from "../config";

export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;

  constructor(status: number, detail: unknown) {
    super(`Request failed with status ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

let onUnauthorized: (() => void) | null = null;

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorized = handler;
}

interface RequestOptions {
  method?: string;
  body?: unknown;
}

async function send(path: string, { method = "GET", body }: RequestOptions = {}): Promise<Response> {
  const token = getToken();
  const headers: Record<string, string> = {};
  const isForm = body instanceof FormData;
  if (body !== undefined && !isForm) headers["Content-Type"] = "application/json";
  if (token) headers.Authorization = `Bearer ${token}`;

  const response = await fetch(`${API_URL}${path}`, {
    method,
    headers,
    body: isForm ? body : body === undefined ? undefined : JSON.stringify(body),
  });

  if (!response.ok) {
    if (response.status === 401 && token) {
      clearToken();
      onUnauthorized?.();
    }
    const detail = await response.json().then(
      (json: { detail?: unknown } | null) => json?.detail,
      () => undefined,
    );
    throw new ApiError(response.status, detail);
  }
  return response;
}

export async function request<T>(path: string, options?: RequestOptions): Promise<T> {
  return (await (await send(path, options)).json()) as T;
}

export async function requestBlob(path: string, options?: RequestOptions): Promise<Blob> {
  return (await send(path, options)).blob();
}
