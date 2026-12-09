import { screen, waitFor, within } from "@testing-library/react";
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

const candidate = {
  id: 1,
  full_name: "Ada Lovelace",
  email: "ada@example.com",
  phone: "",
  linkedin_url: null,
  cv_sha256: "a",
  cv_uploaded_at: "2026-01-01T00:00:00Z",
};

const highlights = {
  strengths: ["Ships Python services", "Owns on-call", "Writes clear design docs"],
  weaknesses: ["Little frontend work", "No managed Kafka experience"],
  summary: "Strong backend candidate with a solid delivery record.",
  questions: [
    "Walk us through your last migration.",
    "How do you handle retries?",
    "Describe a production incident.",
    "What would you change in our stack?",
    "Where do you want to grow?",
  ],
};

const passedDetail = {
  id: 1,
  candidate_id: 1,
  position_id: 3,
  source: "linkedin",
  referrer: null,
  stage: "shortlisted",
  scoring_status: "done",
  scoring_error: null,
  score_hard: 80,
  score_soft: 70,
  score_cultural: null,
  score_rationale: {
    hard: { score: 80, evidence: ["Five years of Python"], gaps: [] },
    soft: { score: 70, evidence: ["Led a team of four"], gaps: ["Little mentoring"] },
    cultural: { score: null, evidence: [], gaps: [], note: "no values profile" },
  },
  weighted_score: 78.4,
  passed: true,
  highlights,
  stage_events: [
    { id: 1, from_stage: null, to_stage: "new", by_user: "recruiter@example.com", reason: null, at: "2026-02-01T10:00:00Z" },
    { id: 2, from_stage: "new", to_stage: "scored", by_user: null, reason: null, at: "2026-02-01T10:05:00Z" },
    { id: 3, from_stage: "scored", to_stage: "shortlisted", by_user: "recruiter2@example.com", reason: "strong CV", at: "2026-02-02T09:00:00Z" },
  ],
};

const failedDetail = {
  id: 2,
  candidate_id: 1,
  position_id: 3,
  source: "manual",
  referrer: null,
  stage: "below_threshold",
  scoring_status: "done",
  scoring_error: null,
  score_hard: 40,
  score_soft: 60,
  score_cultural: null,
  score_rationale: null,
  weighted_score: 52,
  passed: false,
  highlights: null,
  stage_events: [],
};

const baseView = {
  id: 3,
  candidate_id: 1,
  position_id: 3,
  source: "manual",
  referrer: null,
  stage: "scored",
  scoring_status: "done",
};

type Routes = Record<string, (call: ApiCall) => ApiReply>;

// Routes are keyed "METHOD /path". Anything unstubbed is a 404 so a missing route fails loudly.
function stubRoutes(routes: Routes) {
  return stubApi((call) => {
    const handler = routes[`${call.method} ${call.path}`];
    return handler ? handler(call) : { status: 404, body: { detail: `not stubbed: ${call.method} ${call.path}` } };
  });
}

function routesFor(application: Record<string, unknown>, extra: Routes = {}): Routes {
  return {
    [`GET /api/applications/${application.id}`]: () => ({ body: application }),
    "GET /api/candidates/1": () => ({ body: candidate }),
    "GET /api/candidates/1/cv": () => ({ body: { ok: true } }),
    "GET /api/positions/3": () => ({ body: position }),
    ...extra,
  };
}

function section(name: string) {
  return screen.getByRole("region", { name });
}

// jsdom has no object URLs; the CV viewer turns the fetched CV into one.
URL.createObjectURL = vi.fn(() => "blob:cv-1");
URL.revokeObjectURL = vi.fn();

afterEach(() => {
  vi.restoreAllMocks();
});

describe("application detail, passed candidate", () => {
  it("renders pass reasons, scores with evidence, highlights and stage history with who, when and reason", async () => {
    stubRoutes(routesFor(passedDetail));
    renderAppAt("/applications/1");

    const passFail = await screen.findByRole("region", { name: "Pass or fail" });
    expect(within(passFail).getByText("Passed")).toBeInTheDocument();
    expect(within(passFail).getByText("Weighted score 78.4 meets threshold 65")).toBeInTheDocument();
    expect(within(passFail).getByText("Hard score 80 meets hard floor 50")).toBeInTheDocument();

    const scores = section("Scores");
    expect(within(scores).getByText("Five years of Python")).toBeInTheDocument();
    expect(within(scores).getByText("Little mentoring")).toBeInTheDocument();
    expect(within(scores).getByText("no values profile")).toBeInTheDocument();

    const list = section("Highlights");
    expect(within(list).getByText("Ships Python services")).toBeInTheDocument();
    expect(within(list).getByText(highlights.summary)).toBeInTheDocument();

    const history = section("Stage history");
    expect(within(history).getByText("strong CV")).toBeInTheDocument();
    expect(within(history).getByText("recruiter2@example.com", { exact: false })).toBeInTheDocument();
    expect(within(history).getByText("system", { exact: false })).toBeInTheDocument();
  });

  it("copies an interview question to the clipboard", async () => {
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    stubRoutes(routesFor(passedDetail));
    renderAppAt("/applications/1");

    await userEvent.click(await screen.findByRole("button", { name: "Copy question 2" }));

    expect(writeText).toHaveBeenCalledWith("How do you handle retries?");
  });

  it("says so when the browser refuses the copy", async () => {
    const writeText = vi.fn(async () => {
      throw new DOMException("Document is not focused.", "NotAllowedError");
    });
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    stubRoutes(routesFor(passedDetail));
    renderAppAt("/applications/1");

    await userEvent.click(await screen.findByRole("button", { name: "Copy question 2" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Could not copy to the clipboard");
  });

  it("does not offer to generate highlights for a candidate above the threshold", async () => {
    stubRoutes(routesFor(passedDetail));
    renderAppAt("/applications/1");

    await screen.findByRole("region", { name: "Pass or fail" });
    expect(screen.queryByRole("button", { name: "Generate highlights" })).not.toBeInTheDocument();
  });
});

describe("application detail, below threshold candidate", () => {
  it("renders the failing reasons: weighted score below threshold and hard score below floor", async () => {
    stubRoutes(routesFor(failedDetail));
    renderAppAt("/applications/2");

    const passFail = await screen.findByRole("region", { name: "Pass or fail" });
    expect(within(passFail).getByText("Below threshold")).toBeInTheDocument();
    expect(within(passFail).getByText("Weighted score 52 is below threshold 65")).toBeInTheDocument();
    expect(within(passFail).getByText("Hard score 40 is below hard floor 50")).toBeInTheDocument();
    expect(within(passFail).queryByText("Passed")).not.toBeInTheDocument();
  });

  it("generates highlights on request and shows them", async () => {
    const fetchMock = stubRoutes(
      routesFor(failedDetail, {
        "POST /api/applications/2/highlights": () => ({ body: highlights }),
      }),
    );
    renderAppAt("/applications/2");

    await userEvent.click(await screen.findByRole("button", { name: "Generate highlights" }));

    expect(await screen.findByText(highlights.summary)).toBeInTheDocument();
    const posted = fetchMock.mock.calls.some(([url, init]) => String(url).endsWith("/api/applications/2/highlights") && init?.method === "POST");
    expect(posted).toBe(true);
  });

  it("shows the API reason when highlights cannot be generated", async () => {
    stubRoutes(
      routesFor(failedDetail, {
        "POST /api/applications/2/highlights": () => ({ status: 422, body: { detail: "CV has no extractable text" } }),
      }),
    );
    renderAppAt("/applications/2");

    await userEvent.click(await screen.findByRole("button", { name: "Generate highlights" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("CV has no extractable text");
  });
});

describe("application detail, empty states", () => {
  it("shows not-scored-yet while scoring is pending, and no-highlights and no-history when empty", async () => {
    stubRoutes(
      routesFor({
        ...baseView,
        stage: "new",
        scoring_status: "pending",
        scoring_error: null,
        score_hard: null,
        score_soft: null,
        score_cultural: null,
        score_rationale: null,
        weighted_score: null,
        passed: null,
        highlights: null,
        stage_events: [],
      }),
    );
    renderAppAt("/applications/3");

    expect(within(await screen.findByRole("region", { name: "Scores" })).getByText("Not scored yet")).toBeInTheDocument();
    expect(within(section("Pass or fail")).getByText("Not scored yet")).toBeInTheDocument();
    expect(within(section("Highlights")).getByText("No highlights yet")).toBeInTheDocument();
    expect(within(section("Stage history")).getByText("No stage changes yet")).toBeInTheDocument();
  });

  it("shows the scoring error when scoring failed", async () => {
    stubRoutes(
      routesFor({
        ...baseView,
        scoring_status: "failed",
        scoring_error: "CV has no extractable text",
        score_hard: null,
        score_soft: null,
        score_cultural: null,
        score_rationale: null,
        weighted_score: null,
        passed: null,
        highlights: null,
        stage_events: [],
      }),
    );
    renderAppAt("/applications/3");

    expect(await screen.findByText("Scoring failed: CV has no extractable text")).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// Step 12: Triage section
// ---------------------------------------------------------------------------

const triageWithFilters = {
  outcome: "needs_review" as const,
  filters: [
    {
      requirement: "3+ años de Python",
      verdict: "met" as const,
      evidence: ["six years of Python experience"],
    },
    {
      requirement: "Inglés avanzado",
      verdict: "unknown" as const,
      evidence: [],
    },
  ],
  model_version: "gemini-test",
};

const triageEmpty = {
  outcome: "passed" as const,
  filters: [],
  model_version: "gemini-test",
};

describe("application detail, triage section", () => {
  it("renders a Triage section with each requirement's verdict and evidence", async () => {
    stubRoutes(
      routesFor({
        ...passedDetail,
        triage: triageWithFilters,
      }),
    );
    renderAppAt("/applications/1");

    // RED failure: Triage section does not exist in the UI.
    const triageSection = await screen.findByRole("region", { name: "Triage" });
    expect(within(triageSection).getByText("3+ años de Python")).toBeInTheDocument();
    expect(within(triageSection).getByText("Met")).toBeInTheDocument();
    expect(within(triageSection).getByText("six years of Python experience")).toBeInTheDocument();
    expect(within(triageSection).getByText("Inglés avanzado")).toBeInTheDocument();
    // "unknown" verdict label is "Can't tell" per plan step 12.
    expect(within(triageSection).getByText("Can't tell")).toBeInTheDocument();
  });

  it("shows the overall triage outcome", async () => {
    // Step 1: fixture uses stage 'needs_review' so the outcome line is NOT suppressed.
    // The outcome must render as a human label, not the raw token.
    stubRoutes(routesFor({ ...passedDetail, stage: "needs_review", triage: triageWithFilters }));
    renderAppAt("/applications/1");

    const triageSection = await screen.findByRole("region", { name: "Triage" });
    // Human label must appear.
    expect(within(triageSection).getByText("Outcome: Needs review")).toBeInTheDocument();
    // The raw token must NOT appear anywhere in the Triage region.
    expect(within(triageSection).queryByText(/needs_review/)).not.toBeInTheDocument();
  });

  it("shows 'No must-haves found' when triage filters list is empty", async () => {
    stubRoutes(routesFor({ ...passedDetail, triage: triageEmpty }));
    renderAppAt("/applications/1");

    // RED failure: Triage section does not exist.
    const triageSection = await screen.findByRole("region", { name: "Triage" });
    expect(
      within(triageSection).getByText(/no must-haves found/i),
    ).toBeInTheDocument();
    // Step 1: outcome label is human-readable even when filters are empty.
    // triageEmpty has outcome 'passed' — must render 'Outcome: Passed', not 'Outcome: passed'.
    expect(within(triageSection).getByText("Outcome: Passed")).toBeInTheDocument();
  });

  it("hides the outcome line when HR has resolved a needs_review card (stage is now new)", async () => {
    // Step 2: once the stage moves away from needs_review the stale outcome is suppressed.
    stubRoutes(
      routesFor({
        ...passedDetail,
        stage: "new",
        triage: triageWithFilters, // outcome is still 'needs_review' in the stored triage JSON
        stage_events: [
          { id: 1, from_stage: "new", to_stage: "needs_review", by_user: null, reason: null, at: "2026-02-01T10:00:00Z" },
          { id: 2, from_stage: "needs_review", to_stage: "new", by_user: "hr@example.com", reason: "checked by phone", at: "2026-02-02T09:00:00Z" },
        ],
      }),
    );
    renderAppAt("/applications/1");

    const triageSection = await screen.findByRole("region", { name: "Triage" });
    // The stale outcome MUST NOT appear in the Triage region.
    expect(within(triageSection).queryByText(/outcome/i)).not.toBeInTheDocument();
    expect(within(triageSection).queryByText(/needs.?review/i)).not.toBeInTheDocument();
    // Requirements, verdicts and evidence still render.
    expect(within(triageSection).getByText("3+ años de Python")).toBeInTheDocument();
    expect(within(triageSection).getByText("Met")).toBeInTheDocument();
    expect(within(triageSection).getByText("Can't tell")).toBeInTheDocument();
    expect(within(triageSection).getByText("six years of Python experience")).toBeInTheDocument();

    // Stage history still shows the resolution move and reason.
    const history = section("Stage history");
    expect(within(history).getByText(/Needs review to New/)).toBeInTheDocument();
    expect(within(history).getByText("checked by phone")).toBeInTheDocument();
  });

  it("shows 'Not triaged yet' when triage is null", async () => {
    stubRoutes(
      routesFor({
        ...passedDetail,
        triage: null,
      }),
    );
    renderAppAt("/applications/1");

    // RED failure: Triage section does not exist.
    const triageSection = await screen.findByRole("region", { name: "Triage" });
    expect(within(triageSection).getByText(/not triaged yet/i)).toBeInTheDocument();
  });
});

describe("application detail, errors", () => {
  it("shows a load error when the application cannot be fetched", async () => {
    stubRoutes({ "GET /api/applications/9": () => ({ status: 404, body: { detail: "Application not found" } }) });
    renderAppAt("/applications/9");

    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Could not load application"));
  });
});
