import { useState, type FormEvent } from "react";
import { Link } from "react-router";
import { uploadCvs, type UploadResult } from "../api/candidates";
import { ApiError } from "../api/client";

function Result({ result }: { result: UploadResult }) {
  if (result.status === "created") {
    return (
      <span>
        Created. <Link to={`/candidates/${result.candidate_id}`}>View candidate</Link>
      </span>
    );
  }
  if (result.status === "duplicate") {
    return (
      <span>
        Duplicate. <Link to={`/candidates/${result.candidate_id}`}>View existing candidate</Link>
      </span>
    );
  }
  return <span>{result.reason}</span>;
}

export function UploadForm({ onUploaded }: { onUploaded: () => void }) {
  const [files, setFiles] = useState<File[]>([]);
  const [results, setResults] = useState<UploadResult[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setResults(null);
    try {
      setResults(await uploadCvs(files));
      onUploaded();
    } catch (err) {
      setError(err instanceof ApiError && typeof err.detail === "string" ? err.detail : "Upload failed. Try again.");
    } finally {
      setBusy(false);
    }
  }

  const count = (status: UploadResult["status"]) => results?.filter((r) => r.status === status).length ?? 0;
  const errors = count("error");

  return (
    <section>
      <h2>Upload CVs</h2>
      <form onSubmit={handleSubmit}>
        <label>
          CV files
          <input type="file" multiple onChange={(event) => setFiles(Array.from(event.target.files ?? []))} />
        </label>
        <button type="submit" disabled={files.length === 0 || busy}>
          Upload
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
      {results && (
        <>
          <p>
            {`${count("created")} created, ${count("duplicate")} duplicate, ${errors} ${errors === 1 ? "error" : "errors"}`}
          </p>
          <ul>
            {results.map((result, index) => (
              <li key={`${result.filename}-${index}`}>
                <strong>{result.filename}</strong> <Result result={result} />
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
