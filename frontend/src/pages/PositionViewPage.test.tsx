/**
 * Step 10: Read-only position view at /positions/:id.
 */
import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { renderAppAt, stubApi } from "../test/fakeApi";

const position = {
  id: 7,
  title: "Staff Engineer",
  jd_text: "Design scalable systems.",
  values_profile: "Ownership and craft",
  status: "open",
  scoring_config: {
    weights: { hard: 0.5, soft: 0.2, cultural: 0.3 },
    hard_floor: 55,
    threshold: 70,
  },
};

function stubPosition() {
  return stubApi((call) => {
    if (call.path === `/api/positions/${position.id}`) return { body: position };
    // The positions list may be fetched on redirect fallback
    if (call.path === "/api/positions") return { body: [position] };
    return { status: 404, body: { detail: `not stubbed: ${call.method} ${call.path}` } };
  });
}

describe("read-only position view (/positions/:id)", () => {
  it("shows the title as a heading", async () => {
    stubPosition();
    renderAppAt("/positions/7");

    expect(await screen.findByRole("heading", { name: "Staff Engineer" })).toBeInTheDocument();
  });

  it("shows the status as plain text", async () => {
    stubPosition();
    renderAppAt("/positions/7");

    await screen.findByRole("heading", { name: "Staff Engineer" });
    expect(screen.getByText("open")).toBeInTheDocument();
  });

  it("shows the job description as plain text (no textarea)", async () => {
    stubPosition();
    renderAppAt("/positions/7");

    await screen.findByRole("heading", { name: "Staff Engineer" });
    expect(screen.getByText("Design scalable systems.")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("shows the values profile as plain text", async () => {
    stubPosition();
    renderAppAt("/positions/7");

    await screen.findByRole("heading", { name: "Staff Engineer" });
    expect(screen.getByText("Ownership and craft")).toBeInTheDocument();
  });

  it("shows the hard floor and threshold", async () => {
    stubPosition();
    renderAppAt("/positions/7");

    await screen.findByRole("heading", { name: "Staff Engineer" });
    expect(screen.getByText(/55/)).toBeInTheDocument();
    expect(screen.getByText(/70/)).toBeInTheDocument();
  });

  it("shows the scoring weights", async () => {
    stubPosition();
    renderAppAt("/positions/7");

    await screen.findByRole("heading", { name: "Staff Engineer" });
    // 0.5, 0.2, 0.3 must appear somewhere on the page
    expect(screen.getByText(/0\.5/)).toBeInTheDocument();
    expect(screen.getByText(/0\.2/)).toBeInTheDocument();
    expect(screen.getByText(/0\.3/)).toBeInTheDocument();
  });

  it("has no Save button", async () => {
    stubPosition();
    renderAppAt("/positions/7");

    await screen.findByRole("heading", { name: "Staff Engineer" });
    expect(screen.queryByRole("button", { name: /save/i })).not.toBeInTheDocument();
  });

  it("shows an alert for an unknown position id", async () => {
    stubApi(() => ({ status: 404, body: { detail: "Position not found" } }));
    renderAppAt("/positions/9999");

    expect(await screen.findByRole("alert")).toHaveTextContent("Position not found");
  });

  it("/positions/new still renders the New position form (not the view)", async () => {
    stubApi(() => ({ body: [] }));
    renderAppAt("/positions/new");

    expect(await screen.findByRole("heading", { name: "New position" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /banner/i })).not.toBeInTheDocument();
  });

  it("/positions/:id/edit still renders the edit form (not the view)", async () => {
    stubApi((call) => {
      if (call.path === "/api/positions/7") return { body: position };
      return { status: 404, body: { detail: "not stubbed" } };
    });
    renderAppAt("/positions/7/edit");

    expect(await screen.findByRole("heading", { name: "Edit position" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /banner/i })).not.toBeInTheDocument();
  });
});
