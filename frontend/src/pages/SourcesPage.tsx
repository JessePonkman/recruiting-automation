import { useState } from "react";
import { Link } from "react-router";
import { ApiError } from "../api/client";
import { runSource } from "../api/sources";

type RunState = "idle" | "running" | "done" | "error";

function RunCard({ source, title }: { source: "mail" | "hiring-room"; title: string }) {
  const [state, setState] = useState<RunState>("idle");
  const [errorDetail, setErrorDetail] = useState("");

  const handleRun = async () => {
    setState("running");
    setErrorDetail("");
    try {
      await runSource(source);
      setState("done");
    } catch (err) {
      setState("error");
      if (err instanceof ApiError) {
        setErrorDetail(typeof err.detail === "string" ? err.detail : String(err.detail));
      } else {
        setErrorDetail("Run failed");
      }
    }
  };

  return (
    <div className="source-card" data-source={source}>
      <h2>{title}</h2>
      {state === "done" && (
        <>
          <span>Done</span>
          <Link to="/candidates">View candidates</Link>
        </>
      )}
      {state === "error" && <p role="alert">{errorDetail}</p>}
      <button type="button" onClick={handleRun} disabled={state === "running"}>
        Run now
      </button>
    </div>
  );
}

export function SourcesPage() {
  return (
    <>
      <h1>Sources</h1>
      <div className="sources">
      <div data-source="manual">
        <h2>Manual</h2>
        <p>Upload CVs manually from the Candidates page.</p>
        <Link to="/candidates">Go to Candidates</Link>
      </div>
      <RunCard source="mail" title="Mail" />
      <RunCard source="hiring-room" title="Hiring Room" />
      <div data-source="linkedin">
        <h2>LinkedIn</h2>
        <p>
          There is no LinkedIn integration. Easy Apply mail with a CV attached
          is picked up by the Mail source.
        </p>
      </div>
      </div>
    </>
  );
}
