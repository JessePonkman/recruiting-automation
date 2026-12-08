import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { renderAppAt, stubApi } from "../test/fakeApi";

const cvFile = (name: string) => new File(["%PDF-1.4 body"], name, { type: "application/pdf" });

function emptyList(path: string) {
  return path === "/api/candidates" ? { body: { items: [], total: 0, limit: 100, offset: 0 } } : undefined;
}

describe("CV upload", () => {
  it("uploads three files in one request and shows created and duplicate results with a link", async () => {
    const fetchMock = stubApi(({ method, path, body }) => {
      if (method === "POST" && path === "/api/candidates/bulk") {
        expect((body as FormData).getAll("cv")).toHaveLength(3);
        return {
          body: {
            results: [
              { filename: "ana.pdf", status: "created", candidate_id: 11 },
              { filename: "bob.pdf", status: "duplicate", candidate_id: 7 },
              { filename: "cy.docx", status: "created", candidate_id: 12 },
            ],
          },
        };
      }
      return emptyList(path) ?? { status: 404 };
    });
    renderAppAt("/candidates");

    await userEvent.upload(screen.getByLabelText("CV files"), [
      cvFile("ana.pdf"),
      cvFile("bob.pdf"),
      cvFile("cy.docx"),
    ]);
    await userEvent.click(screen.getByRole("button", { name: "Upload" }));

    expect(await screen.findByText("2 created, 1 duplicate, 0 errors")).toBeInTheDocument();
    const dupRow = screen.getByText("bob.pdf").closest("li")!;
    expect(within(dupRow).getByRole("link", { name: "View existing candidate" })).toHaveAttribute(
      "href",
      "/candidates/7",
    );
    const createdRow = screen.getByText("ana.pdf").closest("li")!;
    expect(within(createdRow).getByRole("link", { name: "View candidate" })).toHaveAttribute(
      "href",
      "/candidates/11",
    );
    expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith("/api/candidates/bulk"))).toBe(true);
  });

  it("shows the reason for a file that was rejected", async () => {
    stubApi(({ method, path }) => {
      if (method === "POST" && path === "/api/candidates/bulk") {
        return { body: { results: [{ filename: "notes.txt", status: "error", reason: "CV must be a PDF or DOCX file" }] } };
      }
      return emptyList(path) ?? { status: 404 };
    });
    renderAppAt("/candidates");

    await userEvent.upload(screen.getByLabelText("CV files"), new File(["hi"], "notes.txt", { type: "text/plain" }));
    await userEvent.click(screen.getByRole("button", { name: "Upload" }));

    expect(await screen.findByText("0 created, 0 duplicate, 1 error")).toBeInTheDocument();
    expect(screen.getByText("CV must be a PDF or DOCX file")).toBeInTheDocument();
  });

  it("shows the API message when the whole batch is refused", async () => {
    stubApi(({ method, path }) => {
      if (method === "POST" && path === "/api/candidates/bulk") {
        return { status: 413, body: { detail: "At most 50 files per batch" } };
      }
      return emptyList(path) ?? { status: 404 };
    });
    renderAppAt("/candidates");

    await userEvent.upload(screen.getByLabelText("CV files"), cvFile("ana.pdf"));
    await userEvent.click(screen.getByRole("button", { name: "Upload" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("At most 50 files per batch");
  });
});
