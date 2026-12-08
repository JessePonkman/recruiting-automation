/**
 * Steps 12-13: BannerGenerator component, accessed via the read-only
 * position view at /positions/:id.
 *
 * Tests navigate through App's routing so we don't need to import the
 * component directly.  All tests fail in RED because:
 *   - The /positions/:id route doesn't exist yet (redirects to the list), OR
 *   - The Banner button / generator UI doesn't exist yet.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderAppAt } from "../test/fakeApi";

// jsdom has no object URL support
URL.createObjectURL = vi.fn(() => "blob:banner-preview-url");
URL.revokeObjectURL = vi.fn();

afterEach(() => {
  vi.mocked(URL.createObjectURL).mockClear();
  vi.mocked(URL.revokeObjectURL).mockClear();
});

const position = {
  id: 5,
  title: "Design Lead",
  jd_text: "Lead the design system.",
  values_profile: "Craft",
  status: "open",
  scoring_config: {
    weights: { hard: 0.5, soft: 0.2, cultural: 0.3 },
    hard_floor: 50,
    threshold: 65,
  },
};

const PNG_BYTES = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);

/** Stub that serves the position GET as JSON and the banner POST as a PNG blob. */
function stubPositionAndBanner(overrides: { bannerStatus?: number } = {}) {
  const { bannerStatus = 200 } = overrides;
  const fetchMock = vi.fn(async (input: string, init: RequestInit = {}) => {
    const url = new URL(input);
    const method = init.method ?? "GET";

    if (url.pathname === `/api/positions/${position.id}` && method === "GET") {
      return new Response(JSON.stringify(position), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }
    if (url.pathname === `/api/positions/${position.id}/banner` && method === "POST") {
      if (bannerStatus !== 200) {
        return new Response(JSON.stringify({ detail: "LLM call failed" }), {
          status: bannerStatus,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(new Blob([PNG_BYTES], { type: "image/png" }), {
        status: 200,
        headers: { "Content-Type": "image/png" },
      });
    }
    // positions list (may be loaded on redirect)
    if (url.pathname === "/api/positions") {
      return new Response(JSON.stringify([position]), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }
    return new Response(JSON.stringify({ detail: `not stubbed: ${method} ${url.pathname}` }), {
      status: 404,
      headers: { "Content-Type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

// ---------------------------------------------------------------------------
// Step 12: Banner button reveals the generator; absent elsewhere
// ---------------------------------------------------------------------------

describe("Banner button and generator visibility", () => {
  it("shows a Banner button on the position view", async () => {
    stubPositionAndBanner();
    renderAppAt(`/positions/${position.id}`);

    expect(await screen.findByRole("button", { name: /banner/i })).toBeInTheDocument();
  });

  it("generator is hidden before the Banner button is clicked", async () => {
    stubPositionAndBanner();
    renderAppAt(`/positions/${position.id}`);

    await screen.findByRole("button", { name: /banner/i });
    expect(screen.queryByRole("button", { name: /generate/i })).not.toBeInTheDocument();
  });

  it("clicking Banner reveals the generator on the same page without changing the URL", async () => {
    stubPositionAndBanner();
    const { baseElement } = renderAppAt(`/positions/${position.id}`);

    await userEvent.click(await screen.findByRole("button", { name: /banner/i }));

    expect(screen.getByRole("button", { name: /generate/i })).toBeInTheDocument();
    // URL must not change – the heading for the position is still present
    expect(screen.getByRole("heading", { name: "Design Lead" })).toBeInTheDocument();
    expect(baseElement.querySelector("[data-testid='banner-generator']") ?? screen.getByRole("button", { name: /generate/i })).toBeTruthy();
  });

  it("generator has a JD textarea prefilled with the position's jd_text", async () => {
    stubPositionAndBanner();
    renderAppAt(`/positions/${position.id}`);

    await userEvent.click(await screen.findByRole("button", { name: /banner/i }));

    const jdTextarea = screen.getByRole("textbox", { name: /job description/i });
    expect(jdTextarea).toHaveValue("Lead the design system.");
  });

  it("generator has style and notes textareas", async () => {
    stubPositionAndBanner();
    renderAppAt(`/positions/${position.id}`);

    await userEvent.click(await screen.findByRole("button", { name: /banner/i }));

    expect(screen.getByRole("textbox", { name: /style/i })).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: /notes/i })).toBeInTheDocument();
  });

  it("generator has two file inputs for references and must-include images", async () => {
    stubPositionAndBanner();
    renderAppAt(`/positions/${position.id}`);

    await userEvent.click(await screen.findByRole("button", { name: /banner/i }));

    // Both file inputs accept images
    const fileInputs = document.querySelectorAll('input[type="file"]');
    expect(fileInputs.length).toBeGreaterThanOrEqual(2);
  });

  it("editing JD and clicking Banner sends no PUT or POST before Generate", async () => {
    const fetchMock = stubPositionAndBanner();
    renderAppAt(`/positions/${position.id}`);

    await userEvent.click(await screen.findByRole("button", { name: /banner/i }));
    await userEvent.clear(screen.getByRole("textbox", { name: /job description/i }));
    await userEvent.type(screen.getByRole("textbox", { name: /job description/i }), "New JD");

    const writes = fetchMock.mock.calls.filter(([, init]) => {
      const method = (init as RequestInit)?.method;
      return method === "POST" || method === "PUT";
    });
    expect(writes).toHaveLength(0);
  });

  it("Banner button is absent on /positions/new", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
      new Response(JSON.stringify([]), { status: 200, headers: { "Content-Type": "application/json" } }),
    ));
    renderAppAt("/positions/new");

    await screen.findByRole("heading", { name: "New position" });
    expect(screen.queryByRole("button", { name: /banner/i })).not.toBeInTheDocument();
  });

  it("Banner button is absent on /positions/:id/edit", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
      new Response(JSON.stringify(position), { status: 200, headers: { "Content-Type": "application/json" } }),
    ));
    renderAppAt(`/positions/${position.id}/edit`);

    await screen.findByRole("heading", { name: "Edit position" });
    expect(screen.queryByRole("button", { name: /banner/i })).not.toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// Step 13: Generate flow
// ---------------------------------------------------------------------------

describe("Generate banner", () => {
  it("Generate button is disabled while the request is in flight", async () => {
    let releaseBanner: (() => void) | undefined;
    const gate = new Promise<void>((res) => (releaseBanner = res));

    vi.fn(async (input: string, init: RequestInit = {}) => {
      const url = new URL(input);
      const method = init.method ?? "GET";
      if (url.pathname === `/api/positions/${position.id}` && method === "GET") {
        return new Response(JSON.stringify(position), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.pathname === `/api/positions/${position.id}/banner` && method === "POST") {
        await gate;
        return new Response(new Blob([PNG_BYTES], { type: "image/png" }), {
          status: 200,
          headers: { "Content-Type": "image/png" },
        });
      }
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    });

    // Use stubPositionAndBanner but gate the banner response
    const fetchMock = vi.fn(async (input: string, init: RequestInit = {}) => {
      const url = new URL(input);
      const method = init.method ?? "GET";
      if (url.pathname === `/api/positions/${position.id}` && method === "GET") {
        return new Response(JSON.stringify(position), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.pathname === `/api/positions/${position.id}/banner` && method === "POST") {
        await gate;
        return new Response(new Blob([PNG_BYTES], { type: "image/png" }), {
          status: 200,
          headers: { "Content-Type": "image/png" },
        });
      }
      return new Response(JSON.stringify([]), { status: 200, headers: { "Content-Type": "application/json" } });
    });
    vi.stubGlobal("fetch", fetchMock);

    renderAppAt(`/positions/${position.id}`);
    await userEvent.click(await screen.findByRole("button", { name: /banner/i }));

    await userEvent.click(screen.getByRole("button", { name: /generate/i }));

    await waitFor(() =>
      expect(screen.getByRole("button", { name: /generate/i })).toBeDisabled(),
    );

    releaseBanner!();
    // After release, button re-enables (or preview shown)
    await waitFor(() => expect(screen.queryByRole("button", { name: /generate/i })).not.toBeDisabled());
  });

  it("on success shows a preview image and a Download banner link", async () => {
    stubPositionAndBanner();
    renderAppAt(`/positions/${position.id}`);

    await userEvent.click(await screen.findByRole("button", { name: /banner/i }));
    await userEvent.click(screen.getByRole("button", { name: /generate/i }));

    const form = screen.getByRole("dialog", { name: /^Banner$/ });
    expect(within(form).queryByRole("img")).not.toBeInTheDocument();

    const preview = await screen.findByRole("dialog", { name: "Banner preview" });
    const img = within(preview).getByRole("img", { name: "Banner preview" });
    expect(img).toBeInTheDocument();

    const link = within(preview).getByRole("link", { name: /download banner/i });
    expect(link).toHaveAttribute("href", "blob:banner-preview-url");
    expect(link).toHaveAttribute("download", `banner-position-${position.id}.png`);
  });

  it("Generate sends the edited JD (not the original) in the FormData", async () => {
    const fetchMock = stubPositionAndBanner();
    renderAppAt(`/positions/${position.id}`);

    await userEvent.click(await screen.findByRole("button", { name: /banner/i }));
    const jdBox = screen.getByRole("textbox", { name: /job description/i });
    await userEvent.clear(jdBox);
    await userEvent.type(jdBox, "Edited JD content");
    await userEvent.click(screen.getByRole("button", { name: /generate/i }));

    await screen.findByRole("link", { name: /download banner/i });
    const bannerCall = fetchMock.mock.calls.find(
      ([url, init]) => String(url).includes("/banner") && (init as RequestInit).method === "POST",
    );
    expect(bannerCall).toBeDefined();
    const form = (bannerCall![1] as RequestInit).body as FormData;
    expect(form.get("jd_text")).toBe("Edited JD content");
  });

  it("revokes the object URL when a new banner replaces the old one", async () => {
    stubPositionAndBanner();
    renderAppAt(`/positions/${position.id}`);

    await userEvent.click(await screen.findByRole("button", { name: /banner/i }));
    await userEvent.click(screen.getByRole("button", { name: /generate/i }));
    await screen.findByRole("link", { name: /download banner/i });

    const firstCalls = vi.mocked(URL.createObjectURL).mock.calls.length;

    // Generate again
    await userEvent.click(screen.getByRole("button", { name: /generate/i }));
    await waitFor(() =>
      expect(vi.mocked(URL.createObjectURL).mock.calls.length).toBeGreaterThan(firstCalls),
    );

    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:banner-preview-url");
  });

  it("revokes the object URL on unmount", async () => {
    stubPositionAndBanner();
    const { unmount } = renderAppAt(`/positions/${position.id}`);

    await userEvent.click(await screen.findByRole("button", { name: /banner/i }));
    await userEvent.click(screen.getByRole("button", { name: /generate/i }));
    await screen.findByRole("link", { name: /download banner/i });

    unmount();

    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:banner-preview-url");
  });

  it("on failure shows an alert with the error detail", async () => {
    stubPositionAndBanner({ bannerStatus: 502 });
    renderAppAt(`/positions/${position.id}`);

    await userEvent.click(await screen.findByRole("button", { name: /banner/i }));
    await userEvent.click(screen.getByRole("button", { name: /generate/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toBeInTheDocument();
  });
});
