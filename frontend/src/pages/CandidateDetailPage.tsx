import { useEffect, useState } from "react";
import { useParams } from "react-router";
import { getCandidate, type Candidate } from "../api/candidates";
import { CandidateForm } from "../candidates/CandidateForm";
import { CvViewer } from "../candidates/CvViewer";

export function CandidateDetailPage() {
  const candidateId = Number(useParams().id);
  const [candidate, setCandidate] = useState<Candidate | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);

  useEffect(() => {
    setEditing(false);
    getCandidate(candidateId).then(setCandidate, () => setError("Could not load candidate"));
  }, [candidateId]);

  if (error) return <p role="alert">{error}</p>;
  if (!candidate) return <p>Loading...</p>;

  return (
    <>
      <h1>{candidate.full_name}</h1>
      <section aria-label="Contact">
        {editing ? (
          <CandidateForm
            candidate={candidate}
            onSaved={(saved) => {
              setCandidate(saved);
              setEditing(false);
            }}
            onCancel={() => setEditing(false)}
          />
        ) : (
          <>
            <button onClick={() => setEditing(true)}>Edit</button>
            <p>{candidate.email ?? "No email"}</p>
            <p>{candidate.phone || "No phone"}</p>
            {candidate.linkedin_url && (
              <p>
                {/^https?:\/\//i.test(candidate.linkedin_url) ? (
                  // Only http(s) links: the value is user-entered, so a javascript: URL must stay plain text.
                  <a href={candidate.linkedin_url} target="_blank" rel="noreferrer">
                    {candidate.linkedin_url}
                  </a>
                ) : (
                  candidate.linkedin_url
                )}
              </p>
            )}
            <p>CV uploaded {new Date(candidate.cv_uploaded_at).toLocaleString()}</p>
          </>
        )}
      </section>
      <section aria-label="CV">
        <h2>CV</h2>
        <CvViewer candidateId={candidate.id} />
      </section>
    </>
  );
}
