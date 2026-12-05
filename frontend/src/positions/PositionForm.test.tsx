import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { renderAppAt, stubApi } from "../test/fakeApi";

const savedPosition = {
  id: 3,
  title: "Backend Engineer",
  jd_text: "Python and Postgres",
  values_profile: "Ownership",
  status: "open",
  scoring_config: {
    weights: { hard: 0.5, soft: 0.2, cultural: 0.3 },
    hard_floor: 50,
    threshold: 65,
  },
};

const validation = (loc: string[], msg: string) => ({
  status: 422,
  body: { detail: [{ loc, msg, type: "value_error" }] },
});

describe("position config form", () => {
  it("prefills the scoring config with the API defaults", () => {
    stubApi(() => ({}));
    renderAppAt("/positions/new");

    expect(screen.getByLabelText("Hard weight")).toHaveValue(0.5);
    expect(screen.getByLabelText("Soft weight")).toHaveValue(0.2);
    expect(screen.getByLabelText("Cultural weight")).toHaveValue(0.3);
    expect(screen.getByLabelText("Hard floor")).toHaveValue(50);
    expect(screen.getByLabelText("Threshold")).toHaveValue(65);
  });

  it("sends the position and its scoring config, then returns to the list", async () => {
    const fetchMock = stubApi(({ method, path }) =>
      method === "POST" && path === "/api/positions"
        ? { status: 201, body: savedPosition }
        : path === "/api/positions"
          ? { body: [savedPosition] }
          : { status: 404 },
    );
    renderAppAt("/positions/new");

    await userEvent.type(screen.getByLabelText("Title"), "Backend Engineer");
    await userEvent.type(screen.getByLabelText("Job description"), "Python and Postgres");
    await userEvent.type(screen.getByLabelText("Values profile"), "Ownership");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(screen.getByRole("heading", { name: "Positions" })).toBeInTheDocument());
    const post = fetchMock.mock.calls.find(([, init]) => init?.method === "POST");
    expect(JSON.parse(post![1]!.body as string)).toEqual({
      title: "Backend Engineer",
      jd_text: "Python and Postgres",
      values_profile: "Ownership",
      scoring_config: {
        weights: { hard: 0.5, soft: 0.2, cultural: 0.3 },
        hard_floor: 50,
        threshold: 65,
      },
    });
  });

  it("shows an API validation error next to the field it names", async () => {
    stubApi(({ method }) =>
      method === "POST"
        ? validation(["body", "title"], "String should have at least 1 character")
        : { status: 404 },
    );
    renderAppAt("/positions/new");

    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    const title = await screen.findByLabelText("Title");
    expect(title).toHaveAccessibleDescription("String should have at least 1 character");
    expect(title).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("heading", { name: "New position" })).toBeInTheDocument();
  });

  it("shows a nested scoring error next to the matching config input", async () => {
    stubApi(({ method }) =>
      method === "POST"
        ? validation(["body", "scoring_config", "hard_floor"], "Input should be less than or equal to 100")
        : { status: 404 },
    );
    renderAppAt("/positions/new");

    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByLabelText("Hard floor")).toHaveAccessibleDescription(
      "Input should be less than or equal to 100",
    );
  });

  it("shows a weights error that names no single field as a form-level alert", async () => {
    stubApi(({ method }) =>
      method === "POST"
        ? validation(["body", "scoring_config", "weights"], "Value error, weights must sum to more than 0")
        : { status: 404 },
    );
    renderAppAt("/positions/new");

    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("weights must sum to more than 0");
  });

  it("edits an existing position with a full PUT", async () => {
    const fetchMock = stubApi(({ method, path }) => {
      if (path !== "/api/positions/3") return { status: 404 };
      if (method === "PUT") return { body: { ...savedPosition, title: "Staff Engineer" } };
      return { body: savedPosition };
    });
    renderAppAt("/positions/3/edit");

    const title = await screen.findByLabelText("Title");
    expect(title).toHaveValue("Backend Engineer");
    await userEvent.clear(title);
    await userEvent.type(title, "Staff Engineer");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(screen.getByRole("heading", { name: "Positions" })).toBeInTheDocument());
    const [, put] = fetchMock.mock.calls.find(([, init]) => init?.method === "PUT")!;
    expect(JSON.parse(put!.body as string).title).toBe("Staff Engineer");
  });

  it("says so when the position to edit does not exist", async () => {
    stubApi(() => ({ status: 404, body: { detail: "Position not found" } }));
    renderAppAt("/positions/99/edit");

    expect(await screen.findByText("Position not found")).toBeInTheDocument();
  });
});
