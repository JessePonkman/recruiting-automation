import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { renderAppAt, stubApi } from "../test/fakeApi";

const positions = [
  {
    id: 3,
    title: "Backend Engineer",
    jd_text: "Python",
    values_profile: "",
    status: "open",
    scoring_config: { weights: { hard: 0.5, soft: 0.2, cultural: 0.3 }, hard_floor: 50, threshold: 65 },
  },
  {
    id: 4,
    title: "Data Analyst",
    jd_text: "SQL",
    values_profile: "",
    status: "closed",
    scoring_config: { weights: { hard: 0.5, soft: 0.2, cultural: 0.3 }, hard_floor: 50, threshold: 65 },
  },
];

describe("positions list", () => {
  it("lists each position with its status and a link to edit it", async () => {
    stubApi(() => ({ body: positions }));
    renderAppAt("/positions");

    const row = (await screen.findByText("Backend Engineer")).closest("tr")!;
    expect(within(row).getByText("open")).toBeInTheDocument();
    expect(within(row).getByRole("link", { name: "Edit" })).toHaveAttribute("href", "/positions/3/edit");
    expect(screen.getByText("Data Analyst")).toBeInTheDocument();
  });

  it("links each position to its pipeline board", async () => {
    stubApi(() => ({ body: positions }));
    renderAppAt("/positions");

    const row = (await screen.findByText("Backend Engineer")).closest("tr")!;
    expect(within(row).getByRole("link", { name: "Pipeline" })).toHaveAttribute("href", "/positions/3/pipeline");
  });

  it("opens the create form from the New position link", async () => {
    stubApi(() => ({ body: [] }));
    renderAppAt("/positions");

    await userEvent.click(await screen.findByRole("link", { name: "New position" }));

    expect(screen.getByRole("heading", { name: "New position" })).toBeInTheDocument();
  });

  // Step 11: title links to the read-only view
  it("each title is a link to the read-only position view", async () => {
    stubApi(() => ({ body: positions }));
    renderAppAt("/positions");

    const row = (await screen.findByText("Backend Engineer")).closest("tr")!;
    expect(within(row).getByRole("link", { name: "Backend Engineer" })).toHaveAttribute(
      "href",
      "/positions/3",
    );
  });

  it("title link, Edit link and Pipeline link all coexist in the same row", async () => {
    stubApi(() => ({ body: positions }));
    renderAppAt("/positions");

    const row = (await screen.findByText("Backend Engineer")).closest("tr")!;
    expect(within(row).getByRole("link", { name: "Backend Engineer" })).toHaveAttribute("href", "/positions/3");
    expect(within(row).getByRole("link", { name: "Edit" })).toHaveAttribute("href", "/positions/3/edit");
    expect(within(row).getByRole("link", { name: "Pipeline" })).toHaveAttribute("href", "/positions/3/pipeline");
  });
});
