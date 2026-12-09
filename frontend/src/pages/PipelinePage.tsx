import { useEffect, useState } from "react";
import { useParams } from "react-router";
import { moveStage, removeApplication, type Application, type Stage } from "../api/applications";
import { ApiError } from "../api/client";
import { getPosition, type Position } from "../api/positions";
import { AddCandidateDialog } from "../pipeline/AddCandidateDialog";
import { Board, STAGE_LABELS } from "../pipeline/Board";
import { useApplications, useCandidateNames } from "../pipeline/useApplications";

export function PipelinePage() {
  const positionId = Number(useParams().id);
  const [position, setPosition] = useState<Position | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const { applications, setApplications } = useApplications(positionId, setError);
  const names = useCandidateNames(applications);

  useEffect(() => {
    getPosition(positionId).then(setPosition, () => setError("Could not load position"));
  }, [positionId]);

  // Optimistic: the card moves at once. If the API rejects the move, it goes back and the API's reason is shown.
  async function move(application: Application, to: Stage, reason?: string) {
    const patch = (changes: Partial<Application>) =>
      setApplications((list) => list?.map((a) => (a.id === application.id ? { ...a, ...changes } : a)) ?? list);
    patch({ stage: to });
    setError(null);
    try {
      patch(await moveStage(application.id, to, reason));
    } catch (err) {
      patch({ stage: application.stage });
      if (err instanceof ApiError && typeof err.detail === "string") {
        if (err.status === 422) {
          setError(`Cannot move from ${STAGE_LABELS[application.stage]} to ${STAGE_LABELS[to]}`);
        } else {
          setError(err.detail);
        }
      } else {
        setError("Could not move the candidate");
      }
    }
  }

  async function remove(application: Application) {
    if (!window.confirm(`Remove this candidate from the position?`)) return;
    setError(null);
    try {
      await removeApplication(application.id);
      setApplications((list) => list?.filter((a) => a.id !== application.id) ?? list);
    } catch (err) {
      setError(err instanceof ApiError && typeof err.detail === "string" ? err.detail : "Could not remove the candidate");
    }
  }

  return (
    <>
      <h1>{position ? `${position.title} pipeline` : "Pipeline"}</h1>
      <p>
        <button type="button" onClick={() => setAdding(true)}>
          Add candidate
        </button>
      </p>
      {error && <p role="alert">{error}</p>}
      {adding && (
        <AddCandidateDialog
          positionId={positionId}
          onAdded={(application) => {
            setApplications((list) => [...(list ?? []), application]);
            setAdding(false);
          }}
          onClose={() => setAdding(false)}
        />
      )}
      {applications && <Board applications={applications} names={names} onMove={move} onRemove={remove} />}
    </>
  );
}
