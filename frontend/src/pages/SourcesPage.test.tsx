/**
 * Tests for SourcesPage (plan steps 5-7).
 *
 * These tests FAIL until SourcesPage.tsx is created, the /sources route is added
 * to App.tsx, and the Sources nav link is added to Layout.tsx.
 */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { renderAppAt, stubApi } from "../test/fakeApi";

// ---------------------------------------------------------------------------
// Step 5 – page renders with four cards; nav has a Sources link
// ---------------------------------------------------------------------------

describe("SourcesPage layout", () => {
  it("renders four source cards: Manual, Mail, Hiring Room and LinkedIn", async () => {
    stubApi(() => ({ status: 200, body: null }));
    renderAppAt("/sources");

    expect(await screen.findByText("Manual")).toBeInTheDocument();
    expect(screen.getByText("Mail")).toBeInTheDocument();
    expect(screen.getByText("Hiring Room")).toBeInTheDocument();
    expect(screen.getByText("LinkedIn")).toBeInTheDocument();
  });

  it("layout nav contains a Sources link next to Candidates", async () => {
    stubApi(() => ({ status: 200, body: null }));
    renderAppAt("/sources");

    // Page must have loaded (the route exists)
    await screen.findByText("Manual");

    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getByRole("link", { name: "Sources" })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Candidates" })).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// Step 6 – Run now button: POST, 200 → Done + link, error → alert with detail
// ---------------------------------------------------------------------------

describe("Mail card – Run now", () => {
  it("POSTs to /api/sources/mail/run and shows Done with a /candidates link on 200", async () => {
    const user = userEvent.setup();
    const fetchMock = stubApi(({ path, method }) => {
      if (method === "POST" && path === "/api/sources/mail/run") {
        return { body: { source: "mail", status: "ok" } };
      }
      return { status: 404 };
    });

    renderAppAt("/sources");

    // Find the Mail card and click its Run now button
    const mailCard = (await screen.findByText("Mail")).closest("[data-source]") as HTMLElement
      ?? (await screen.findByText("Mail")).closest("section") as HTMLElement
      ?? (await screen.findByText("Mail")).closest("article") as HTMLElement
      ?? (await screen.findByText("Mail")).closest("div[class]") as HTMLElement;

    const runButton = within(mailCard!).getByRole("button", { name: "Run now" });
    await user.click(runButton);

    expect(await screen.findByText("Done")).toBeInTheDocument();

    // A link back to /candidates must appear in the success state inside the Mail card
    expect(within(mailCard!).getByRole("link", { name: /candidates/i })).toHaveAttribute(
      "href",
      "/candidates",
    );
    expect(within(mailCard!).getByText("Done")).toBeInTheDocument();

    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/api/sources/mail/run"),
      expect.objectContaining({ method: "POST" }),
    );
  });

  it("shows the API detail in role=alert when the request fails (503)", async () => {
    const user = userEvent.setup();
    stubApi(({ path, method }) => {
      if (method === "POST" && path === "/api/sources/mail/run") {
        return {
          status: 503,
          body: { detail: "Mail is not configured on the server" },
        };
      }
      return { status: 404 };
    });

    renderAppAt("/sources");

    const mailCard = (await screen.findByText("Mail")).closest("[data-source]") as HTMLElement
      ?? (await screen.findByText("Mail")).closest("section") as HTMLElement
      ?? (await screen.findByText("Mail")).closest("article") as HTMLElement
      ?? (await screen.findByText("Mail")).closest("div[class]") as HTMLElement;

    const runButton = within(mailCard!).getByRole("button", { name: "Run now" });
    await user.click(runButton);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Mail is not configured on the server");
  });
});

describe("Hiring Room card – Run now", () => {
  it("POSTs to /api/sources/hiring-room/run and shows Done on 200", async () => {
    const user = userEvent.setup();
    const fetchMock = stubApi(({ path, method }) => {
      if (method === "POST" && path === "/api/sources/hiring-room/run") {
        return { body: { source: "hiring-room", status: "ok" } };
      }
      return { status: 404 };
    });

    renderAppAt("/sources");

    const hrCard =
      (await screen.findByText("Hiring Room")).closest("[data-source]") as HTMLElement
      ?? (await screen.findByText("Hiring Room")).closest("section") as HTMLElement
      ?? (await screen.findByText("Hiring Room")).closest("article") as HTMLElement
      ?? (await screen.findByText("Hiring Room")).closest("div[class]") as HTMLElement;

    const runButton = within(hrCard!).getByRole("button", { name: "Run now" });
    await user.click(runButton);

    expect(await screen.findByText("Done")).toBeInTheDocument();

    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/api/sources/hiring-room/run"),
      expect.objectContaining({ method: "POST" }),
    );
  });
});

// ---------------------------------------------------------------------------
// Step 7 – Manual card links to /candidates; LinkedIn card has no button
// ---------------------------------------------------------------------------

describe("Manual and LinkedIn cards", () => {
  it("Manual card contains a link to /candidates", async () => {
    stubApi(() => ({ status: 200, body: null }));
    renderAppAt("/sources");

    const manualCard =
      (await screen.findByText("Manual")).closest("[data-source]") as HTMLElement
      ?? (await screen.findByText("Manual")).closest("section") as HTMLElement
      ?? (await screen.findByText("Manual")).closest("article") as HTMLElement
      ?? (await screen.findByText("Manual")).closest("div[class]") as HTMLElement;

    const link = within(manualCard!).getByRole("link");
    expect(link).toHaveAttribute("href", "/candidates");
  });

  it("LinkedIn card has no Run now button", async () => {
    stubApi(() => ({ status: 200, body: null }));
    renderAppAt("/sources");

    const linkedInCard =
      (await screen.findByText("LinkedIn")).closest("[data-source]") as HTMLElement
      ?? (await screen.findByText("LinkedIn")).closest("section") as HTMLElement
      ?? (await screen.findByText("LinkedIn")).closest("article") as HTMLElement
      ?? (await screen.findByText("LinkedIn")).closest("div[class]") as HTMLElement;

    expect(
      within(linkedInCard!).queryByRole("button", { name: "Run now" }),
    ).toBeNull();
  });

  it("LinkedIn card mentions the Mail source picks up Easy Apply CV mails", async () => {
    stubApi(() => ({ status: 200, body: null }));
    renderAppAt("/sources");

    // The card's informational text must reference the Mail source path
    await screen.findByText("LinkedIn");
    const linkedInCard = screen
      .getByRole("heading", { name: "LinkedIn" })
      .closest("[data-source]") as HTMLElement;
    expect(linkedInCard).toHaveTextContent(/no linkedin integration/i);
    expect(linkedInCard).toHaveTextContent(/easy apply.*mail source/i);
  });

  it("LinkedIn card makes no API call on mount", async () => {
    const fetchMock = stubApi(() => ({ status: 200, body: null }));
    renderAppAt("/sources");

    await screen.findByText("LinkedIn");

    // No fetch to any linkedin endpoint was made
    const linkedInCalls = (fetchMock.mock.calls as [string, ...unknown[]][]).filter(([url]) =>
      (url as string).includes("linkedin"),
    );
    expect(linkedInCalls).toHaveLength(0);
  });
});
