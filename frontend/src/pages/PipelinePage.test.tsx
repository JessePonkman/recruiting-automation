import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { type ApiCall, type ApiReply, renderAppAt, stubApi } from "../test/fakeApi";

const position = {
  id: 3,
  title: "Backend Engineer",
  jd_text: "Python",
  values_profile: "",
  status: "open",
  scoring_config: { weights: { hard: 0.5, soft: 0.2, cultural: 0.3 }, hard_floor: 50, threshold: 65 },
};

const people = {
  1: { id: 1, full_name: "Ada Lovelace", email: null, phone: "", linkedin_url: null, cv_sha256: "a", cv_uploaded_at: "2026-01-01T00:00:00Z" },
  2: { id: 2, full_name: "Grace Hopper", email: null, phone: "", linkedin_url: null, cv_sha256: "b", cv_uploaded_at: "2026-01-01T00:00:00Z" },
};

function application(overrides: Record<string, unknown>) {
  return {
    id: 1,
    candidate_id: 1,
    position_id: 3,
    source: "linkedin",
    referrer: null,
    stage: "new",
    scoring_status: "done",
    ...overrides,
  };
}

type Routes = Record<string, (call: ApiCall) => ApiReply>;

// Routes are keyed "METHOD /path". Anything unstubbed is a 404 so a missing route fails loudly.
function stubRoutes(routes: Routes) {
  stubApi((call) => {
    const handler = routes[`${call.method} ${call.path}`];
    return handler ? handler(call) : { status: 404, body: { detail: `not stubbed: ${call.method} ${call.path}` } };
  });
}

function baseRoutes(applications: unknown[]): Routes {
  return {
    "GET /api/positions/3": () => ({ body: position }),
    "GET /api/applications": () => ({ body: applications }),
    "GET /api/candidates/1": () => ({ body: people[1] }),
    "GET /api/candidates/2": () => ({ body: people[2] }),
  };
}

function column(name: string) {
  return screen.getByRole("region", { name });
}

afterEach(() => {
  vi.useRealTimers();
});

describe("pipeline board", () => {
  it("shows one column per stage, with each application as a card in its stage", async () => {
    stubRoutes({
      ...baseRoutes([
        application({ id: 1, stage: "new" }),
        application({ id: 2, candidate_id: 2, stage: "below_threshold", source: "referral", referrer: "Jane", scoring_status: "failed" }),
      ]),
    });
    renderAppAt("/positions/3/pipeline");

    expect(await within(await screen.findByRole("region", { name: "New" })).findByText("Ada Lovelace")).toBeInTheDocument();
    expect(within(column("New")).getByText("linkedin")).toBeInTheDocument();
    expect(within(column("New")).getByText("done")).toBeInTheDocument();
    expect(within(column("Below threshold")).getByText("Grace Hopper")).toBeInTheDocument();
    expect(within(column("Below threshold")).getByText("failed")).toBeInTheDocument();
    expect(screen.getAllByRole("region")).toHaveLength(9);
    expect(screen.getByRole("region", { name: "Needs review" })).toBeInTheDocument();
  });

  it("moves a card to the new column when the API accepts the move", async () => {
    stubRoutes({
      ...baseRoutes([application({ id: 1, stage: "scored" })]),
      "POST /api/applications/1/stage": () => ({ body: application({ id: 1, stage: "shortlisted" }) }),
    });
    renderAppAt("/positions/3/pipeline");

    await userEvent.selectOptions(await screen.findByLabelText("Move Ada Lovelace"), "Shortlisted");

    expect(await within(column("Shortlisted")).findByText("Ada Lovelace")).toBeInTheDocument();
    expect(column("Scored")).not.toHaveTextContent("Ada Lovelace");
  });

  it("links each card's candidate name to the application detail", async () => {
    stubRoutes({ ...baseRoutes([application({ id: 7, stage: "new" })]) });
    renderAppAt("/positions/3/pipeline");

    expect(await within(await screen.findByRole("region", { name: "New" })).findByRole("link", { name: "Ada Lovelace" })).toHaveAttribute(
      "href",
      "/applications/7",
    );
  });

  it("reverts an illegal move to its column and shows the API's explanation", async () => {
    const moves: unknown[] = [];
    stubRoutes({
      ...baseRoutes([application({ id: 1, stage: "new" })]),
      "POST /api/applications/1/stage": (call) => {
        moves.push(call.body);
        return { status: 422, body: { detail: "Cannot move from new to hired" } };
      },
    });
    renderAppAt("/positions/3/pipeline");

    await userEvent.selectOptions(await screen.findByLabelText("Move Ada Lovelace"), "Hired");

    // Step 3: the alert uses column labels (STAGE_LABELS), not the raw API token string.
    expect(await screen.findByRole("alert")).toHaveTextContent("Cannot move from New to Hired");
    expect(within(column("New")).getByText("Ada Lovelace")).toBeInTheDocument();
    expect(column("Hired")).not.toHaveTextContent("Ada Lovelace");
    expect(moves).toEqual([{ to_stage: "hired" }]);
  });

  it("asks for a reason before overriding a below_threshold application, and sends it", async () => {
    const moves: unknown[] = [];
    stubRoutes({
      ...baseRoutes([application({ id: 2, candidate_id: 2, stage: "below_threshold" })]),
      "POST /api/applications/2/stage": (call) => {
        moves.push(call.body);
        return { body: application({ id: 2, candidate_id: 2, stage: "shortlisted" }) };
      },
    });
    renderAppAt("/positions/3/pipeline");

    await userEvent.selectOptions(await screen.findByLabelText("Move Grace Hopper"), "Shortlisted");

    const confirm = screen.getByRole("button", { name: "Confirm move" });
    expect(confirm).toBeDisabled();
    expect(moves).toEqual([]);

    await userEvent.type(screen.getByLabelText("Reason"), "Strong referral from the CTO");
    await userEvent.click(confirm);

    expect(moves).toEqual([{ to_stage: "shortlisted", reason: "Strong referral from the CTO" }]);
    expect(await within(column("Shortlisted")).findByText("Grace Hopper")).toBeInTheDocument();
  });

  it("cancelling the reason prompt leaves the card in place and sends nothing", async () => {
    const moves: unknown[] = [];
    stubRoutes({
      ...baseRoutes([application({ id: 2, candidate_id: 2, stage: "below_threshold" })]),
      "POST /api/applications/2/stage": (call) => {
        moves.push(call.body);
        return { body: {} };
      },
    });
    renderAppAt("/positions/3/pipeline");

    await userEvent.selectOptions(await screen.findByLabelText("Move Grace Hopper"), "Rejected");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(within(column("Below threshold")).getByText("Grace Hopper")).toBeInTheDocument();
    expect(screen.queryByLabelText("Reason")).not.toBeInTheDocument();
    expect(moves).toEqual([]);
  });
});

describe("scoring status polling", () => {
  it("re-fetches applications while one is pending, and stops once none are", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let listings = 0;
    stubRoutes({
      ...baseRoutes([]),
      "GET /api/applications": () => {
        listings += 1;
        return { body: [application({ id: 1, scoring_status: listings < 2 ? "pending" : "done" })] };
      },
    });
    renderAppAt("/positions/3/pipeline");

    expect(await screen.findByText("pending")).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(3000));

    expect(await screen.findByText("done")).toBeInTheDocument();
    const settled = listings;
    await act(() => vi.advanceTimersByTimeAsync(9000));
    expect(listings).toBe(settled);
  });
});

// ---------------------------------------------------------------------------
// Step 11: needs_review column and reason prompt
// ---------------------------------------------------------------------------

describe("needs_review stage", () => {
  it("shows a 'Needs review' column and renders a needs_review application in it", async () => {
    stubRoutes({
      ...baseRoutes([
        application({ id: 3, candidate_id: 1, stage: "needs_review" }),
      ]),
    });
    renderAppAt("/positions/3/pipeline");

    // RED failure: 'Needs review' column does not exist (needs_review not in STAGES / STAGE_LABELS).
    const needsReviewCol = await screen.findByRole("region", { name: "Needs review" });
    expect(await within(needsReviewCol).findByText("Ada Lovelace")).toBeInTheDocument();
  });

  it("shows human stage labels in the blocked-move alert for a needs_review card", async () => {
    // Step 3: the API returns the raw token string; the page must show the column label string.
    stubRoutes({
      ...baseRoutes([application({ id: 3, candidate_id: 1, stage: "needs_review" })]),
      "POST /api/applications/3/stage": () => ({
        status: 422,
        body: { detail: "Cannot move from needs_review to interview" },
      }),
    });
    renderAppAt("/positions/3/pipeline");

    // needs_review moves require a reason (Board.tsx chooses pending path).
    await userEvent.selectOptions(
      await screen.findByLabelText("Move Ada Lovelace"),
      "Interview",
    );
    await userEvent.type(screen.getByLabelText("Reason"), "phone screen passed");
    await userEvent.click(screen.getByRole("button", { name: "Confirm move" }));

    const alert = await screen.findByRole("alert");
    // Human labels must appear, raw token must not.
    expect(alert).toHaveTextContent("Cannot move from Needs review to Interview");
    expect(alert).not.toHaveTextContent("needs_review");
    // Card reverts to its original column.
    expect(within(column("Needs review")).getByText("Ada Lovelace")).toBeInTheDocument();
    expect(column("Interview")).not.toHaveTextContent("Ada Lovelace");
  });

  it("asks for a reason before moving a needs_review card to new, and sends it", async () => {
    const moves: unknown[] = [];
    stubRoutes({
      ...baseRoutes([application({ id: 3, candidate_id: 1, stage: "needs_review" })]),
      "POST /api/applications/3/stage": (call) => {
        moves.push(call.body);
        return { body: application({ id: 3, candidate_id: 1, stage: "new" }) };
      },
    });
    renderAppAt("/positions/3/pipeline");

    // RED failure: 'Needs review' column does not exist → findByLabelText fails.
    await userEvent.selectOptions(
      await screen.findByLabelText("Move Ada Lovelace"),
      "New",
    );

    // The reason form must appear (same as below_threshold).
    const confirm = screen.getByRole("button", { name: "Confirm move" });
    expect(confirm).toBeDisabled();
    expect(moves).toEqual([]);

    await userEvent.type(screen.getByLabelText("Reason"), "confirmed in interview");
    await userEvent.click(confirm);

    expect(moves).toEqual([{ to_stage: "new", reason: "confirmed in interview" }]);
    expect(await within(column("New")).findByText("Ada Lovelace")).toBeInTheDocument();
  });
});

describe("add candidate dialog", () => {
  it("adds a candidate from a referral, with the referrer, and shows the new card", async () => {
    const created: unknown[] = [];
    stubRoutes({
      ...baseRoutes([]),
      "GET /api/candidates": () => ({ body: { items: [people[1]], total: 1, limit: 100, offset: 0 } }),
      "POST /api/applications": (call) => {
        created.push(call.body);
        return { status: 201, body: application({ id: 5, candidate_id: 1, source: "referral", referrer: "Jane" }) };
      },
    });
    renderAppAt("/positions/3/pipeline");

    await userEvent.click(await screen.findByRole("button", { name: "Add candidate" }));
    const dialog = screen.getByRole("dialog", { name: "Add candidate" });
    await userEvent.selectOptions(await within(dialog).findByLabelText("Candidate"), "Ada Lovelace");
    expect(within(dialog).queryByLabelText("Referrer")).not.toBeInTheDocument();
    await userEvent.selectOptions(within(dialog).getByLabelText("Source"), "Referral");
    await userEvent.type(within(dialog).getByLabelText("Referrer"), "Jane");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add" }));

    expect(created).toEqual([{ candidate_id: 1, position_id: 3, source: "referral", referrer: "Jane" }]);
    expect(await within(column("New")).findByText("Ada Lovelace")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("shows the API's error in the dialog and keeps it open", async () => {
    stubRoutes({
      ...baseRoutes([]),
      "GET /api/candidates": () => ({ body: { items: [people[1]], total: 1, limit: 100, offset: 0 } }),
      "POST /api/applications": () => ({
        status: 409,
        body: { detail: "Application already exists for this candidate and position" },
      }),
    });
    renderAppAt("/positions/3/pipeline");

    await userEvent.click(await screen.findByRole("button", { name: "Add candidate" }));
    const dialog = screen.getByRole("dialog", { name: "Add candidate" });
    await userEvent.selectOptions(await within(dialog).findByLabelText("Candidate"), "Ada Lovelace");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "Application already exists for this candidate and position",
    );
    expect(screen.getByRole("dialog", { name: "Add candidate" })).toBeInTheDocument();
  });
});

describe("remove candidate", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows a 'Remove {name}' button on each board card", async () => {
    stubRoutes({
      ...baseRoutes([
        application({ id: 1, stage: "new" }),
        application({ id: 2, candidate_id: 2, stage: "scored" }),
      ]),
    });
    renderAppAt("/positions/3/pipeline");

    // Both cards expose a remove button labelled with the candidate's name
    expect(await screen.findByRole("button", { name: "Remove Ada Lovelace" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove Grace Hopper" })).toBeInTheDocument();
  });

  it("clicking Remove and confirming removes the card from the board", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    stubRoutes({
      ...baseRoutes([application({ id: 1, stage: "new" })]),
      "DELETE /api/applications/1": () => ({
        body: application({ id: 1, candidate_id: 1, position_id: 3, source: "linkedin", referrer: null, stage: "new", scoring_status: "done" }),
      }),
    });
    renderAppAt("/positions/3/pipeline");

    await userEvent.click(await screen.findByRole("button", { name: "Remove Ada Lovelace" }));

    // Card is gone from the board
    expect(screen.queryByText("Ada Lovelace")).not.toBeInTheDocument();
  });

  it("cancelling the confirm dialog does not call DELETE and leaves the card on the board", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(false);
    const deleted: string[] = [];
    stubRoutes({
      ...baseRoutes([application({ id: 1, stage: "new" })]),
      "DELETE /api/applications/1": () => {
        deleted.push("1");
        return { body: application({ id: 1 }) };
      },
    });
    renderAppAt("/positions/3/pipeline");

    await userEvent.click(await screen.findByRole("button", { name: "Remove Ada Lovelace" }));

    // DELETE was never called
    expect(deleted).toEqual([]);
    // Card still on the board
    expect(within(column("New")).getByText("Ada Lovelace")).toBeInTheDocument();
  });

  it("when the API returns 409 the card stays and the error detail is shown in a page alert", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    stubRoutes({
      ...baseRoutes([application({ id: 1, stage: "new" })]),
      "DELETE /api/applications/1": () => ({
        status: 409,
        body: { detail: "Cannot remove while scoring is running" },
      }),
    });
    renderAppAt("/positions/3/pipeline");

    await userEvent.click(await screen.findByRole("button", { name: "Remove Ada Lovelace" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Cannot remove while scoring is running");
    // Card still present
    expect(within(column("New")).getByText("Ada Lovelace")).toBeInTheDocument();
  });

  it("after removing a card, adding the same candidate creates a new pending card in the New column", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    stubRoutes({
      ...baseRoutes([application({ id: 1, stage: "new" })]),
      "DELETE /api/applications/1": () => ({
        body: application({ id: 1, candidate_id: 1, position_id: 3, source: "linkedin", referrer: null, stage: "new", scoring_status: "done" }),
      }),
      "GET /api/candidates": () => ({
        body: { items: [people[1]], total: 1, limit: 100, offset: 0 },
      }),
      "POST /api/applications": () => ({
        status: 201,
        body: application({ id: 99, candidate_id: 1, stage: "new", scoring_status: "pending" }),
      }),
    });
    renderAppAt("/positions/3/pipeline");

    // Remove the existing card
    await userEvent.click(await screen.findByRole("button", { name: "Remove Ada Lovelace" }));
    expect(screen.queryByText("Ada Lovelace")).not.toBeInTheDocument();

    // Re-add via Add candidate dialog
    await userEvent.click(screen.getByRole("button", { name: "Add candidate" }));
    const dialog = screen.getByRole("dialog", { name: "Add candidate" });
    await userEvent.selectOptions(await within(dialog).findByLabelText("Candidate"), "Ada Lovelace");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add" }));

    // New card appears in New column as pending
    expect(await within(column("New")).findByText("Ada Lovelace")).toBeInTheDocument();
    expect(within(column("New")).getByText("pending")).toBeInTheDocument();
    // Dialog closed
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
