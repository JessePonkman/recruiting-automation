import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { renderAppAt, stubApi } from "../test/fakeApi";

const candidates = [
  { id: 1, full_name: "Ana Diaz", email: "ana@example.com", phone: "", linkedin_url: null, cv_sha256: "a", cv_uploaded_at: "2026-01-01T00:00:00Z" },
  { id: 2, full_name: "Bob Ruiz", email: "bob@example.com", phone: "+1 555", linkedin_url: null, cv_sha256: "b", cv_uploaded_at: "2026-01-02T00:00:00Z" },
];

function listHandler({ path, query }: { path: string; query: URLSearchParams }) {
  if (path !== "/api/candidates") return { status: 404 };
  const q = query.get("q") ?? "";
  const items = candidates.filter((c) => c.full_name.toLowerCase().includes(q.toLowerCase()));
  return { body: { items, total: items.length, limit: 100, offset: 0 } };
}

describe("candidates list", () => {
  it("lists candidates with name, email and phone and how many are shown", async () => {
    stubApi(listHandler);
    renderAppAt("/candidates");

    expect(await screen.findByText("Ana Diaz")).toBeInTheDocument();
    expect(screen.getByText("ana@example.com")).toBeInTheDocument();
    expect(screen.getByText("+1 555")).toBeInTheDocument();
    expect(screen.getByText("Showing 2 of 2")).toBeInTheDocument();
  });

  it("links each candidate's name to the candidate detail", async () => {
    stubApi(listHandler);
    renderAppAt("/candidates");

    expect(await screen.findByRole("link", { name: "Ana Diaz" })).toHaveAttribute("href", "/candidates/1");
  });

  it("shows 'Unnamed candidate' as a link when full_name is empty", async () => {
    stubApi(({ path }: { path: string }) => {
      if (path !== "/api/candidates") return { status: 404 };
      return {
        body: {
          items: [
            { id: 42, full_name: "", email: "noname@example.com", phone: "", linkedin_url: null, cv_sha256: "z", cv_uploaded_at: "2026-01-01T00:00:00Z" },
          ],
          total: 1,
          limit: 100,
          offset: 0,
        },
      };
    });
    renderAppAt("/candidates");

    expect(await screen.findByRole("link", { name: "Unnamed candidate" })).toHaveAttribute(
      "href",
      "/candidates/42",
    );
  });

  it("shows 'Unnamed candidate' as a link when full_name is whitespace-only", async () => {
    stubApi(({ path }: { path: string }) => {
      if (path !== "/api/candidates") return { status: 404 };
      return {
        body: {
          items: [
            { id: 99, full_name: "   ", email: "ws@example.com", phone: "", linkedin_url: null, cv_sha256: "w", cv_uploaded_at: "2026-01-01T00:00:00Z" },
          ],
          total: 1,
          limit: 100,
          offset: 0,
        },
      };
    });
    renderAppAt("/candidates");

    expect(await screen.findByRole("link", { name: "Unnamed candidate" })).toHaveAttribute(
      "href",
      "/candidates/99",
    );
  });

  it("searches by name and shows only the matching candidates", async () => {
    const fetchMock = stubApi(listHandler);
    renderAppAt("/candidates");
    await screen.findByText("Bob Ruiz");

    await userEvent.type(screen.getByRole("searchbox", { name: "Search candidates" }), "ana");

    expect(await screen.findByText("Showing 1 of 1")).toBeInTheDocument();
    expect(screen.queryByText("Bob Ruiz")).not.toBeInTheDocument();
    const lastUrl = new URL(fetchMock.mock.calls.at(-1)![0]);
    expect(lastUrl.searchParams.get("q")).toBe("ana");
  });
});
