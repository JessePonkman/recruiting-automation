import { useEffect, useState } from "react";
import { Link } from "react-router";
import { listCandidates, type CandidatePage } from "../api/candidates";
import { UploadForm } from "../candidates/UploadForm";

export function CandidatesPage() {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState<CandidatePage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let current = true;
    listCandidates(search).then(
      (result) => current && setPage(result),
      () => current && setError("Could not load candidates"),
    );
    return () => {
      current = false;
    };
  }, [search, version]);

  return (
    <>
      <h1>Candidates</h1>
      <UploadForm onUploaded={() => setVersion((v) => v + 1)} />
      <label>
        Search candidates
        <input type="search" value={search} onChange={(event) => setSearch(event.target.value)} />
      </label>
      {error && <p role="alert">{error}</p>}
      {page && <p>Showing {page.items.length} of {page.total}</p>}
      {page && page.items.length > 0 && (
        <table>
          <thead>
            <tr>
              <th className="rail" />
              <th>Name</th>
              <th>Email</th>
              <th>Phone</th>
            </tr>
          </thead>
          <tbody>
            {page.items.map((c) => (
              <tr key={c.id}>
                <td className="rail" aria-hidden="true" />
                <td>
                  <Link to={`/candidates/${c.id}`}>{c.full_name?.trim() || "Unnamed candidate"}</Link>
                </td>
                <td>{c.email ?? ""}</td>
                <td>{c.phone}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
