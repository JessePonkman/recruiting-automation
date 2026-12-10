import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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

describe("editing a candidate", () => {
  const saved = { ...candidate, full_name: "Ada King", email: "ada.king@example.com" };

  async function openEditForm() {
    await screen.findByRole("heading", { name: "Ada Lovelace" });
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
  }

  it("prefills the form from the candidate, with null fields as empty", async () => {
    stubRoutes({
      "GET /api/candidates/1": () => ({ body: { ...candidate, email: null, linkedin_url: null } }),
    });
    renderAppAt("/candidates/1");

    await openEditForm();

    expect(screen.getByLabelText("Name")).toHaveValue("Ada Lovelace");
    expect(screen.getByLabelText("Email")).toHaveValue("");
    expect(screen.getByLabelText("Phone")).toHaveValue("+44 20 7946 0000");
    expect(screen.getByLabelText("LinkedIn")).toHaveValue("");
  });

  it("saves the edited values and then shows the server's normalized candidate", async () => {
    const puts: unknown[] = [];
    stubRoutes({
      "GET /api/candidates/1": () => ({ body: candidate }),
      "PUT /api/candidates/1": (call) => {
        puts.push(call.body);
        return { body: saved };
      },
    });
    renderAppAt("/candidates/1");
    await openEditForm();

    await userEvent.clear(screen.getByLabelText("Name"));
    await userEvent.type(screen.getByLabelText("Name"), "Ada King");
    await userEvent.clear(screen.getByLabelText("Email"));
    await userEvent.type(screen.getByLabelText("Email"), "  ADA.King@Example.com ");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("heading", { name: "Ada King" })).toBeInTheDocument();
    expect(puts).toEqual([
      {
        full_name: "Ada King",
        email: "  ADA.King@Example.com ",
        phone: "+44 20 7946 0000",
        linkedin_url: "https://linkedin.com/in/ada",
      },
    ]);
    const details = screen.getByRole("region", { name: "Contact" });
    expect(within(details).getByText("ada.king@example.com")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });

  it("cancel closes the form without a PUT and keeps the original details", async () => {
    const fetchMock = stubRoutes({ "GET /api/candidates/1": () => ({ body: candidate }) });
    renderAppAt("/candidates/1");
    await openEditForm();

    await userEvent.type(screen.getByLabelText("Name"), " changed");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(screen.getByRole("heading", { name: "Ada Lovelace" })).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Contact" })).getByText("ada@example.com")).toBeInTheDocument();
    expect(screen.queryByLabelText("Name")).not.toBeInTheDocument();
    expect(fetchMock.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(false);
  });

  it("on a 409 keeps the form open with the typed values and links to the other candidate", async () => {
    stubRoutes({
      "GET /api/candidates/1": () => ({ body: candidate }),
      "GET /api/candidates/1/cv": () => ({ body: { ok: true } }),
      "PUT /api/candidates/1": () => ({
        status: 409,
        body: { detail: { message: "Candidate already exists", candidate_id: 2 } },
      }),
    });
    renderAppAt("/candidates/1");
    await openEditForm();

    await userEvent.clear(screen.getByLabelText("Email"));
    await userEvent.type(screen.getByLabelText("Email"), "taken@example.com");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Another candidate already has this email or LinkedIn");
    expect(within(alert).getByRole("link")).toHaveAttribute("href", "/candidates/2");
    expect(screen.getByLabelText("Email")).toHaveValue("taken@example.com");
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("following the 409 link to the other candidate leaves edit mode and shows that candidate", async () => {
    const other = { ...candidate, id: 2, full_name: "Grace Hopper", email: "grace@example.com" };
    stubRoutes({
      "GET /api/candidates/1": () => ({ body: candidate }),
      "GET /api/candidates/2": () => ({ body: other }),
      "GET /api/candidates/1/cv": () => ({ body: { ok: true } }),
      "GET /api/candidates/2/cv": () => ({ body: { ok: true } }),
      "PUT /api/candidates/1": () => ({
        status: 409,
        body: { detail: { message: "Candidate already exists", candidate_id: 2 } },
      }),
    });
    renderAppAt("/candidates/1");
    await openEditForm();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await userEvent.click(within(await screen.findByRole("alert")).getByRole("link"));

    expect(await screen.findByRole("heading", { name: "Grace Hopper" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Name")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Contact" })).getByText("grace@example.com")).toBeInTheDocument();
  });

  it("on a server error shows a generic alert and keeps the form open", async () => {
    stubRoutes({
      "GET /api/candidates/1": () => ({ body: candidate }),
      "GET /api/candidates/1/cv": () => ({ body: { ok: true } }),
      "PUT /api/candidates/1": () => ({ status: 500, body: { detail: "boom" } }),
    });
    renderAppAt("/candidates/1");
    await openEditForm();

    await userEvent.type(screen.getByLabelText("Name"), "!");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Could not save the candidate. Try again.");
    expect(screen.getByLabelText("Name")).toHaveValue("Ada Lovelace!");
  });

  it("disables Save while the request is in flight", async () => {
    let release: (() => void) | undefined;
    const gate = new Promise<void>((resolve) => (release = resolve));
    const fetchMock = vi.fn(async (input: string, init: RequestInit = {}) => {
      const isPut = init.method === "PUT";
      if (isPut) await gate;
      const body = isPut ? saved : candidate;
      void input;
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    });
    vi.stubGlobal("fetch", fetchMock);
    renderAppAt("/candidates/1");
    await openEditForm();

    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(screen.getByRole("button", { name: "Save" })).toBeDisabled());
    release?.();
    expect(await screen.findByRole("heading", { name: "Ada King" })).toBeInTheDocument();
  });
});

describe("delete candidate", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows a 'Delete candidate' button in the read-only view", async () => {
    stubRoutes({
      "GET /api/candidates/1": () => ({ body: candidate }),
      "GET /api/candidates/1/cv": () => ({ body: { ok: true } }),
    });
    renderAppAt("/candidates/1");

    expect(await screen.findByRole("button", { name: "Delete candidate" })).toBeInTheDocument();
  });

  it("does not show Delete candidate button while edit form is open", async () => {
    stubRoutes({
      "GET /api/candidates/1": () => ({ body: candidate }),
      "GET /api/candidates/1/cv": () => ({ body: { ok: true } }),
    });
    renderAppAt("/candidates/1");
    // Button must be present in view mode first (this assertion drives the RED failure)
    expect(await screen.findByRole("button", { name: "Delete candidate" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Edit" }));

    // Button must disappear once the edit form opens
    expect(screen.queryByRole("button", { name: "Delete candidate" })).not.toBeInTheDocument();
  });

  it("clicking Delete and confirming calls DELETE /api/candidates/{id} and navigates to /candidates", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const deleted: number[] = [];
    stubRoutes({
      "GET /api/candidates/1": () => ({ body: candidate }),
      "GET /api/candidates/1/cv": () => ({ body: { ok: true } }),
      "DELETE /api/candidates/1": () => {
        deleted.push(1);
        return { body: candidate };
      },
      "GET /api/candidates": () => ({ body: { items: [], total: 0, limit: 20, offset: 0 } }),
    });
    renderAppAt("/candidates/1");

    await userEvent.click(await screen.findByRole("button", { name: "Delete candidate" }));

    expect(deleted).toEqual([1]);
    // Navigated away from the detail page
    expect(screen.queryByRole("heading", { name: "Ada Lovelace" })).not.toBeInTheDocument();
  });

  it("window.confirm receives the exact agreed copy", async () => {
    const spyConfirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    stubRoutes({
      "GET /api/candidates/1": () => ({ body: candidate }),
      "GET /api/candidates/1/cv": () => ({ body: { ok: true } }),
    });
    renderAppAt("/candidates/1");

    await userEvent.click(await screen.findByRole("button", { name: "Delete candidate" }));

    expect(spyConfirm).toHaveBeenCalledWith(
      "Delete this candidate and all of their applications?",
    );
  });

  it("cancelling confirm does not call DELETE and stays on the candidate page", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(false);
    const deleted: number[] = [];
    stubRoutes({
      "GET /api/candidates/1": () => ({ body: candidate }),
      "GET /api/candidates/1/cv": () => ({ body: { ok: true } }),
      "DELETE /api/candidates/1": () => {
        deleted.push(1);
        return { body: candidate };
      },
    });
    renderAppAt("/candidates/1");

    await userEvent.click(await screen.findByRole("button", { name: "Delete candidate" }));

    expect(deleted).toEqual([]);
    expect(screen.getByRole("heading", { name: "Ada Lovelace" })).toBeInTheDocument();
  });

  it("on DELETE failure shows the server detail string in role=alert and stays on the page", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    stubRoutes({
      "GET /api/candidates/1": () => ({ body: candidate }),
      "GET /api/candidates/1/cv": () => ({ body: { ok: true } }),
      "DELETE /api/candidates/1": () => ({
        status: 409,
        body: { detail: "Cannot delete while scoring is running" },
      }),
    });
    renderAppAt("/candidates/1");

    await userEvent.click(await screen.findByRole("button", { name: "Delete candidate" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Cannot delete while scoring is running",
    );
    expect(screen.getByRole("heading", { name: "Ada Lovelace" })).toBeInTheDocument();
  });

  it("on DELETE failure without string detail shows the fallback text in role=alert", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    stubRoutes({
      "GET /api/candidates/1": () => ({ body: candidate }),
      "GET /api/candidates/1/cv": () => ({ body: { ok: true } }),
      "DELETE /api/candidates/1": () => ({
        status: 500,
        body: { detail: { error: "unknown" } },
      }),
    });
    renderAppAt("/candidates/1");

    await userEvent.click(await screen.findByRole("button", { name: "Delete candidate" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Could not delete the candidate",
    );
  });
});
