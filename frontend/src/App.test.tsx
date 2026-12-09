import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it } from "vitest";
import { App } from "./App";
import { getToken, setToken } from "./auth/session";
import { stubApi } from "./test/fakeApi";

beforeEach(() => {
  // The pages behind the nav load lists; keep these tests off the network.
  stubApi(() => ({ body: { items: [], total: 0, limit: 100, offset: 0 } }));
});

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

describe("layout and navigation", () => {
  it("shows a main nav with Positions and Candidates links to a logged-in user", () => {
    setToken("tok-1");
    renderAt("/positions");

    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getByRole("link", { name: "Positions" })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Candidates" })).toBeInTheDocument();
  });

  it("moves between Positions and Candidates using the nav", async () => {
    setToken("tok-1");
    renderAt("/positions");
    const nav = screen.getByRole("navigation", { name: "Main" });

    await userEvent.click(within(nav).getByRole("link", { name: "Candidates" }));
    expect(screen.getByRole("heading", { name: "Candidates" })).toBeInTheDocument();

    await userEvent.click(within(nav).getByRole("link", { name: "Positions" }));
    expect(screen.getByRole("heading", { name: "Positions" })).toBeInTheDocument();
  });

  it("shows a Recruiting home link outside the main nav that goes to Positions", async () => {
    setToken("tok-1");
    renderAt("/candidates");
    expect(screen.getByRole("heading", { name: "Candidates" })).toBeInTheDocument();

    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getAllByRole("link")).toHaveLength(3);
    expect(within(nav).queryByRole("link", { name: "Recruiting" })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("link", { name: "Recruiting" }));
    expect(screen.getByRole("heading", { name: "Positions" })).toBeInTheDocument();
  });

  it("Log out clears the session and returns to the login page", async () => {
    setToken("tok-1");
    renderAt("/positions");

    await userEvent.click(screen.getByRole("button", { name: "Log out" }));

    expect(screen.getByRole("button", { name: "Log in" })).toBeInTheDocument();
    expect(getToken()).toBeNull();
  });

  it.each(["/", "/no-such-page"])("sends %s to Positions for a logged-in user", (path) => {
    setToken("tok-1");
    renderAt(path);

    expect(screen.getByRole("heading", { name: "Positions" })).toBeInTheDocument();
  });
});
