import { useCallback, useEffect, useRef, useState } from "react";
import { listApplications, type Application } from "../api/applications";
import { getCandidate } from "../api/candidates";

const POLL_INTERVAL_MS = 3000;

// Loads the position's applications and re-fetches them every few seconds while any is pending or running.
export function useApplications(positionId: number, onError: (message: string) => void) {
  const [applications, setApplications] = useState<Application[] | null>(null);

  const reload = useCallback(
    () => listApplications(positionId).then(setApplications, () => onError("Could not load applications")),
    [positionId, onError],
  );

  useEffect(() => {
    reload();
  }, [reload]);

  const scoring = applications?.some((a) => a.scoring_status === "pending" || a.scoring_status === "running") ?? false;
  useEffect(() => {
    if (!scoring) return;
    const timer = setInterval(reload, POLL_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [scoring, reload]);

  return { applications, setApplications };
}

// Candidate names by id, fetched once per candidate that appears on the board.
export function useCandidateNames(applications: Application[] | null) {
  const [names, setNames] = useState<Record<number, string>>({});
  const requested = useRef(new Set<number>());

  useEffect(() => {
    for (const id of new Set(applications?.map((a) => a.candidate_id) ?? [])) {
      if (requested.current.has(id)) continue;
      requested.current.add(id);
      getCandidate(id).then(
        (candidate) => setNames((current) => ({ ...current, [id]: candidate.full_name })),
        () => setNames((current) => ({ ...current, [id]: "Unknown candidate" })),
      );
    }
  }, [applications]);

  return names;
}
