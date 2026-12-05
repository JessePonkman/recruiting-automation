import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, request, setUnauthorizedHandler } from "./client";
import { getToken, setToken } from "../auth/session";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function stubFetch(response: Response) {
  const fetchMock = vi.fn().mockResolvedValue(response);
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  setUnauthorizedHandler(null);
});

describe("request", () => {
  it("sends a JSON body to the API base URL with the stored bearer token", async () => {
    setToken("tok-1");
    const fetchMock = stubFetch(jsonResponse({ ok: true }));

    await request("/positions", { method: "POST", body: { title: "Engineer" } });

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://localhost:8000/positions");
    expect(init.method).toBe("POST");
    expect(new Headers(init.headers).get("Authorization")).toBe("Bearer tok-1");
    expect(new Headers(init.headers).get("Content-Type")).toBe("application/json");
    expect(JSON.parse(init.body)).toEqual({ title: "Engineer" });
  });

  it("sends no Authorization header when no token is stored", async () => {
    const fetchMock = stubFetch(jsonResponse({}));

    await request("/auth/login", { method: "POST", body: { email: "a@b.co", password: "x" } });

    const [, init] = fetchMock.mock.calls[0];
    expect(new Headers(init.headers).has("Authorization")).toBe(false);
  });

  it("resolves with the parsed JSON body", async () => {
    stubFetch(jsonResponse({ access_token: "abc" }));

    await expect(request("/auth/login", { method: "POST", body: {} })).resolves.toEqual({
      access_token: "abc",
    });
  });

  it("rejects with an ApiError carrying the HTTP status on a non-2xx response", async () => {
    stubFetch(jsonResponse({ detail: "bad" }, 422));

    const error = await request("/positions").catch((e: unknown) => e);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(422);
  });

  it("clears the session and calls the unauthorized handler when an authenticated request gets a 401", async () => {
    setToken("tok-1");
    stubFetch(jsonResponse({ detail: "expired" }, 401));
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);

    await expect(request("/positions")).rejects.toMatchObject({ status: 401 });

    expect(getToken()).toBeNull();
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it("exposes the response detail on the ApiError so forms can show validation errors", async () => {
    const detail = [{ loc: ["body", "title"], msg: "String should have at least 1 character" }];
    stubFetch(jsonResponse({ detail }, 422));

    const error = await request("/api/positions", { method: "POST", body: {} }).catch((e: unknown) => e);

    expect((error as ApiError).detail).toEqual(detail);
  });

  it("sends a FormData body as is, without a JSON Content-Type", async () => {
    const fetchMock = stubFetch(jsonResponse({ results: [] }));
    const form = new FormData();
    form.append("cv", new File(["%PDF-1.4"], "a.pdf", { type: "application/pdf" }));

    await request("/api/candidates/bulk", { method: "POST", body: form });

    const [, init] = fetchMock.mock.calls[0];
    expect(init.body).toBe(form);
    expect(new Headers(init.headers).has("Content-Type")).toBe(false);
  });

  it("does not call the unauthorized handler for a 401 on a request sent without a token", async () => {
    stubFetch(jsonResponse({ detail: "Invalid credentials" }, 401));
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);

    await expect(
      request("/auth/login", { method: "POST", body: { email: "a@b.co", password: "wrong" } }),
    ).rejects.toMatchObject({ status: 401 });

    expect(onUnauthorized).not.toHaveBeenCalled();
  });
});
