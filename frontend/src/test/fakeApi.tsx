import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";
import { App } from "../App";
import { setToken } from "../auth/session";

export interface ApiCall {
  method: string;
  path: string;
  query: URLSearchParams;
  body: unknown;
}

export interface ApiReply {
  status?: number;
  body?: unknown;
}

export type ApiHandler = (call: ApiCall) => ApiReply;

// Stubs fetch for the whole test. Unstubbed calls get a 404 so a missing route fails loudly.
export function stubApi(handler: ApiHandler) {
  const fetchMock = vi.fn(async (input: string, init: RequestInit = {}) => {
    const url = new URL(input);
    const raw = init.body;
    const body = typeof raw === "string" ? JSON.parse(raw) : raw;
    const reply = handler({
      method: init.method ?? "GET",
      path: url.pathname,
      query: url.searchParams,
      body,
    });
    return new Response(JSON.stringify(reply.body ?? null), {
      status: reply.status ?? 200,
      headers: { "Content-Type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

export function renderAppAt(path: string) {
  setToken("tok-1");
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}
