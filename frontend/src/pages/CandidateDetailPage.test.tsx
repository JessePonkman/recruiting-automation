import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { type ApiCall, type ApiReply, renderAppAt, stubApi } from "../test/fakeApi";

const candidate = {
  id: 1,
  full_name: "Ada Lovelace",
  email: "ada@example.com",
  phone: "+44 20 7946 0000",
  linkedin_url: "https://linkedin.com/in/ada",
  cv_sha256: "abc",
  cv_uploaded_at: "2026-01-01T00:00:00Z",
};

type Routes = Record<string, (call: ApiCall) => ApiReply>;

// Routes are keyed "METHOD /path". Anything unstubbed is a 404 so a missing route fails loudly.
function stubRoutes(routes: Routes) {
  return stubApi((call) => {
    const handler = routes[`${call.method} ${call.path}`];
    return handler ? handler(call) : { status: 404, body: { detail: `not stubbed: ${call.method} ${call.path}` } };
  });
}

// jsdom has no object URLs; the CV viewer turns the fetched CV into one.
URL.createObjectURL = vi.fn(() => "blob:cv-1");
URL.revokeObjectURL = vi.fn();

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("candidate detail", () => {
  it("shows the candidate's contact details and when the CV was uploaded", async () => {
    stubRoutes({ "GET /api/candidates/1": () => ({ body: candidate }) });
    renderAppAt("/candidates/1");

    expect(await screen.findByRole("heading", { name: "Ada Lovelace" })).toBeInTheDocument();
    const details = screen.getByRole("region", { name: "Contact" });
    expect(within(details).getByText("ada@example.com")).toBeInTheDocument();
    expect(within(details).getByText("+44 20 7946 0000")).toBeInTheDocument();
    expect(within(details).getByRole("link", { name: "https://linkedin.com/in/ada" })).toHaveAttribute(
      "href",
      "https://linkedin.com/in/ada",
    );
    expect(within(details).getByText(/CV uploaded/)).toBeInTheDocument();
  });

  it("does not turn a non-http LinkedIn value into a clickable link", async () => {
    stubRoutes({ "GET /api/candidates/1": () => ({ body: { ...candidate, linkedin_url: "javascript:alert(1)" } }) });
    renderAppAt("/candidates/1");

    expect(await screen.findByText("javascript:alert(1)")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "javascript:alert(1)" })).not.toBeInTheDocument();
  });

  it("opens the CV with the auth header, not as a bare link", async () => {
    const fetchMock = stubRoutes({
      "GET /api/candidates/1": () => ({ body: candidate }),
      "GET /api/candidates/1/cv": () => ({ body: { ok: true } }),
    });
    renderAppAt("/candidates/1");

    const link = await screen.findByRole("link", { name: "Open CV" });
    await waitFor(() => expect(link).toHaveAttribute("href", "blob:cv-1"));
    const cvCall = fetchMock.mock.calls.find(([url]) => String(url).endsWith("/api/candidates/1/cv"));
    expect(cvCall?.[1]?.headers).toMatchObject({ Authorization: "Bearer tok-1" });
  });

  it("shows a load error when the candidate cannot be fetched", async () => {
    stubRoutes({ "GET /api/candidates/9": () => ({ status: 404, body: { detail: "Candidate not found" } }) });
    renderAppAt("/candidates/9");

    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load candidate");
  });
});
