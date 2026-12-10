import { useState } from "react";
import { Link } from "react-router";
import { STAGES, type Application, type Stage } from "../api/applications";
import { MoveReasonForm } from "./MoveReasonForm";

export const STAGE_LABELS: Record<Stage, string> = {
  new: "New",
  needs_review: "Needs review",
  scored: "Scored",
  below_threshold: "Below threshold",
  shortlisted: "Shortlisted",
  interview: "Interview",
  offer: "Offer",
  hired: "Hired",
  rejected: "Rejected",
};

interface Props {
  applications: Application[];
  names: Record<number, string>;
  onMove: (application: Application, to: Stage, reason?: string) => void;
  onRemove: (application: Application) => void;
}

// One column per stage. Moving out of below_threshold asks for a reason first (HR override).
export function Board({ applications, names, onMove, onRemove }: Props) {
  const [pending, setPending] = useState<{ application: Application; to: Stage } | null>(null);

  function choose(application: Application, to: Stage) {
    if (application.stage === "below_threshold" || application.stage === "needs_review") {
      setPending({ application, to });
    } else {
      onMove(application, to);
    }
  }

  return (
    <div className="board">
      {STAGES.map((stage) => (
        <section key={stage} className={`column stage-${stage}`} aria-label={STAGE_LABELS[stage]}>
          <h2>{STAGE_LABELS[stage]}</h2>
          {applications
            .filter((a) => a.stage === stage)
            .map((application) => {
              const name = names[application.candidate_id] ?? "Loading...";
              return (
                <article key={application.id} className="strip">
                  <span className="rail" aria-hidden="true" />
                  <div className="strip-body">
                    <strong>
                      <Link to={`/applications/${application.id}`}>{name}</Link>
                    </strong>
                    <p>{application.source}</p>
                    <p className={`mark mark-${application.scoring_status}`}>{application.scoring_status}</p>
                    <select
                      aria-label={`Move ${name}`}
                      value=""
                      onChange={(event) => choose(application, event.target.value as Stage)}
                    >
                      <option value="">Move to...</option>
                      {STAGES.filter((s) => s !== stage).map((s) => (
                        <option key={s} value={s}>
                          {STAGE_LABELS[s]}
                        </option>
                      ))}
                    </select>
                    <button type="button" onClick={() => onRemove(application)}>
                      Remove {name}
                    </button>
                    {pending?.application.id === application.id && (
                      <MoveReasonForm
                        onConfirm={(reason) => {
                          onMove(application, pending.to, reason);
                          setPending(null);
                        }}
                        onCancel={() => setPending(null)}
                      />
                    )}
                  </div>
                </article>
              );
            })}
        </section>
      ))}
    </div>
  );
}
