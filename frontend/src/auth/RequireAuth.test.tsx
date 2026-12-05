import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { request } from "../api/client";
import { getToken, setToken } from "./session";

describe("route guard", () => {
  it("redirects an unauthenticated visitor of a protected route to the login page", () => {
    render(
      <MemoryRouter initialEntries={["/candidates"]}>
        <App />
      </MemoryRouter>,
    );

    expect(screen.getByRole("button", { name: "Log in" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Candidates" })).not.toBeInTheDocument();
  });

  it("shows the protected page to a visitor who has a token", () => {
    setToken("tok-1");

    render(
      <MemoryRouter initialEntries={["/positions"]}>
        <App />
      </MemoryRouter>,
    );

    expect(screen.getByRole("heading", { name: "Positions" })).toBeInTheDocument();
  });
});

describe("401 from the API", () => {
  it("logs the user out and shows the login page", async () => {
    setToken("tok-1");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 401 })));

    render(
      <MemoryRouter initialEntries={["/positions"]}>
        <App />
      </MemoryRouter>,
    );
    expect(screen.getByRole("heading", { name: "Positions" })).toBeInTheDocument();

    await act(async () => {
      await request("/positions").catch(() => undefined);
    });

    expect(screen.getByRole("button", { name: "Log in" })).toBeInTheDocument();
    expect(getToken()).toBeNull();
  });
});
