import { useEffect, useState, type FormEvent } from "react";
import { createApplication, SOURCES, type Application, type Source } from "../api/applications";
import { ApiError } from "../api/client";
import { listCandidates, type Candidate } from "../api/candidates";

const SOURCE_LABELS: Record<Source, string> = {
  linkedin: "LinkedIn",
  job_posting: "Job posting",
  email: "Email",
  manual: "Manual",
  referral: "Referral",
};

interface Props {
  positionId: number;
  onAdded: (application: Application) => void;
  onClose: () => void;
}

export function AddCandidateDialog({ positionId, onAdded, onClose }: Props) {
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [candidateId, setCandidateId] = useState("");
  const [source, setSource] = useState<Source>("linkedin");
  const [referrer, setReferrer] = useState("");
  const [error, setError] = useState<string | null>(null);

  // ponytail: first 100 candidates only (API max), no search. Add search when the list outgrows it.
  useEffect(() => {
    listCandidates("").then(
      (page) => setCandidates(page.items),
      () => setError("Could not load candidates"),
    );
  }, []);

  const referralMissing = source === "referral" && !referrer.trim();

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    try {
      const application = await createApplication({
        candidate_id: Number(candidateId),
        position_id: positionId,
        source,
        ...(source === "referral" ? { referrer: referrer.trim() } : {}),
      });
      onAdded(application);
    } catch (err) {
      setError(err instanceof ApiError && typeof err.detail === "string" ? err.detail : "Could not add the candidate");
    }
  }

  return (
    <section className="dialog" role="dialog" aria-label="Add candidate">
      <h2>Add candidate</h2>
      <form onSubmit={handleSubmit}>
        <label>
          Candidate
          <select value={candidateId} onChange={(event) => setCandidateId(event.target.value)}>
            <option value="">Choose a candidate</option>
            {candidates.map((c) => (
              <option key={c.id} value={c.id}>
                {c.full_name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Source
          <select value={source} onChange={(event) => setSource(event.target.value as Source)}>
            {SOURCES.map((s) => (
              <option key={s} value={s}>
                {SOURCE_LABELS[s]}
              </option>
            ))}
          </select>
        </label>
        {source === "referral" && (
          <label>
            Referrer
            <input value={referrer} onChange={(event) => setReferrer(event.target.value)} />
          </label>
        )}
        {error && <p role="alert">{error}</p>}
        <button type="submit" disabled={!candidateId || referralMissing}>
          Add
        </button>
        <button type="button" onClick={onClose}>
          Cancel
        </button>
      </form>
    </section>
  );
}
