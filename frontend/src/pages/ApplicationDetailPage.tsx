import { useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { getApplication, type ApplicationDetail } from "../api/applications";
import { getCandidate, type Candidate } from "../api/candidates";
import { getPosition, type Position } from "../api/positions";
import { HighlightsSection, PassFailSection, ScoresSection, StageHistorySection, TriageSection } from "../applications/Sections";
import { CvViewer } from "../candidates/CvViewer";
import { STAGE_LABELS } from "../pipeline/Board";

export function ApplicationDetailPage() {
  const applicationId = Number(useParams().id);
  const [application, setApplication] = useState<ApplicationDetail | null>(null);
  const [candidate, setCandidate] = useState<Candidate | null>(null);
  const [position, setPosition] = useState<Position | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getApplication(applicationId)
      .then(async (loaded) => {
        const [loadedCandidate, loadedPosition] = await Promise.all([
          getCandidate(loaded.candidate_id),
          getPosition(loaded.position_id),
        ]);
        setApplication(loaded);
        setCandidate(loadedCandidate);
        setPosition(loadedPosition);
      })
      .catch(() => setError("Could not load application"));
  }, [applicationId]);

  if (error) return <p role="alert">{error}</p>;
  if (!application || !candidate || !position) return <p>Loading...</p>;

  return (
    <>
      <h1>{candidate.full_name}</h1>
      <p>
        <Link to={`/candidates/${candidate.id}`}>Candidate profile</Link> ·{" "}
        <Link to={`/positions/${position.id}/pipeline`}>{position.title}</Link> · {STAGE_LABELS[application.stage]} ·
        source {application.source}
      </p>
      <section aria-label="CV">
        <h2>CV</h2>
        <CvViewer candidateId={candidate.id} />
      </section>
      <TriageSection triage={application.triage} stage={application.stage} />
      <PassFailSection application={application} config={position.scoring_config} />
      <ScoresSection application={application} />
      <HighlightsSection applicationId={application.id} stage={application.stage} stored={application.highlights} />
      <StageHistorySection events={application.stage_events} />
    </>
  );
}
