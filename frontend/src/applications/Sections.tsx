import { useState, type ReactNode } from "react";
import {
  generateHighlights,
  type ApplicationDetail,
  type Highlights,
  type ScorePlane,
  type StageEvent,
  type Stage,
  type TriageResult,
} from "../api/applications";
import { ApiError } from "../api/client";
import type { ScoringConfig } from "../api/positions";
import { STAGE_LABELS } from "../pipeline/Board";
import { ScoreRing } from "./ScoreRing";

function Section({
  name,
  children,
  className,
  quiet,
}: {
  name: string;
  children: ReactNode;
  className?: string;
  quiet?: boolean;
}) {
  return (
    <section aria-label={name} className={className}>
      <h2 className={quiet ? "sr-only" : undefined}>{name}</h2>
      {children}
    </section>
  );
}

export function hasScoreRings(application: ApplicationDetail) {
  return application.score_hard != null && application.scoring_status !== "failed";
}

export function ScoreRings({ application }: { application: ApplicationDetail }) {
  const planes: [string, number | null, "hard" | "soft" | "cultural"][] = [
    ["Hard", application.score_hard, "hard"],
    ["Soft", application.score_soft, "soft"],
    ["Cultural", application.score_cultural, "cultural"],
  ];
  return (
    <div className="rings">
      {planes.map(([label, score, tone]) => (
        <ScoreRing key={label} label={label} value={score} tone={tone} />
      ))}
    </div>
  );
}

export function ScoresSection({ application }: { application: ApplicationDetail }) {
  if (application.scoring_status === "failed") {
    return (
      <Section name="Scores">
        <p>Scoring failed{application.scoring_error ? `: ${application.scoring_error}` : ""}</p>
      </Section>
    );
  }
  if (application.score_hard === null) {
    return (
      <Section name="Scores">
        <p>Not scored yet</p>
      </Section>
    );
  }
  const rationale = application.score_rationale;
  const planes: [string, ScorePlane | undefined][] = [
    ["Hard", rationale?.hard],
    ["Soft", rationale?.soft],
    ["Cultural", rationale?.cultural],
  ];
  return (
    <Section name="Scores" className="notes" quiet>
      {planes.map(([label, plane]) => (
        <div key={label}>
          {plane?.note && <p>{plane.note}</p>}
          {plane?.evidence.length ? (
            <>
              <h4>{label} evidence</h4>
              <ul>
                {plane.evidence.map((quote) => (
                  <li key={quote}>{quote}</li>
                ))}
              </ul>
            </>
          ) : null}
          {plane?.gaps.length ? (
            <>
              <h4 className="gap">{label} gaps</h4>
              <ul className="gaps">
                {plane.gaps.map((gap) => (
                  <li key={gap}>{gap}</li>
                ))}
              </ul>
            </>
          ) : null}
        </div>
      ))}
    </Section>
  );
}

// Same rule as backend threshold.evaluate: weighted >= threshold and hard >= hard_floor.
export function PassFailSection({
  application,
  config,
  quiet,
}: {
  application: ApplicationDetail;
  config: ScoringConfig;
  quiet?: boolean;
}) {
  if (application.passed === null) {
    return (
      <Section name="Pass or fail">
        <p>Not scored yet</p>
      </Section>
    );
  }
  const reasons: string[] = [];
  const weighted = application.weighted_score;
  if (weighted != null) {
    reasons.push(
      weighted >= config.threshold
        ? `Weighted score ${weighted} meets threshold ${config.threshold}`
        : `Weighted score ${weighted} is below threshold ${config.threshold}`,
    );
  }
  const hard = application.score_hard;
  if (hard != null) {
    reasons.push(
      hard >= config.hard_floor
        ? `Hard score ${hard} meets hard floor ${config.hard_floor}`
        : `Hard score ${hard} is below hard floor ${config.hard_floor}`,
    );
  }
  return (
    <Section name="Pass or fail" className={application.passed ? "verdict-pass" : "verdict-fail"} quiet={quiet}>
      <h3>{application.passed ? "Passed" : "Below threshold"}</h3>
      <ul>
        {reasons.map((reason) => (
          <li key={reason}>{reason}</li>
        ))}
      </ul>
    </Section>
  );
}

interface HighlightsProps {
  applicationId: number;
  stage: Stage;
  stored: Highlights | null | undefined;
}

export function HighlightsSection({ applicationId, stage, stored }: HighlightsProps) {
  const [generated, setGenerated] = useState<Highlights | null>(null);
  const [error, setError] = useState<string | null>(null);
  const value = generated ?? stored;

  async function generate() {
    setError(null);
    try {
      setGenerated(await generateHighlights(applicationId));
    } catch (err) {
      setError(err instanceof ApiError && typeof err.detail === "string" ? err.detail : "Highlights could not be generated");
    }
  }

  return (
    <Section name="Highlights">
      {error && <p role="alert">{error}</p>}
      {value === null && <p>No highlights yet</p>}
      {value && (
        <HighlightsView highlights={value} onCopyError={() => setError("Could not copy to the clipboard")} />
      )}
      {stage === "below_threshold" && (
        <p>
          <button type="button" onClick={generate}>
            Generate highlights
          </button>
        </p>
      )}
    </Section>
  );
}

function HighlightsView({ highlights, onCopyError }: { highlights: Highlights; onCopyError: () => void }) {
  return (
    <>
      <h3>Summary</h3>
      <p>{highlights.summary}</p>
      <h3>Strengths</h3>
      <ul>
        {highlights.strengths.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
      <h3>Weaknesses</h3>
      <ul>
        {highlights.weaknesses.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
      <h3>Interview questions</h3>
      <ol>
        {highlights.questions.map((question, index) => (
          <li key={question}>
            <span>{question}</span>{" "}
            <button
              type="button"
              aria-label={`Copy question ${index + 1}`}
              onClick={() => navigator.clipboard.writeText(question).catch(onCopyError)}
            >
              Copy
            </button>
          </li>
        ))}
      </ol>
    </>
  );
}

const VERDICT_LABELS: Record<string, string> = {
  met: "Met",
  not_met: "Not met",
  unknown: "Can't tell",
};

const OUTCOME_LABELS: Record<string, string> = {
  passed: "Passed",
  rejected: "Rejected",
  needs_review: "Needs review",
};

export function TriageSection({ triage, stage }: { triage: TriageResult | null | undefined; stage?: Stage }) {
  if (triage == null) {
    return (
      <Section name="Triage">
        <p>Not triaged yet</p>
      </Section>
    );
  }
  const showOutcome = !(triage.outcome === "needs_review" && stage !== "needs_review");
  const outcomeLabel = OUTCOME_LABELS[triage.outcome] ?? triage.outcome;
  if (triage.filters.length === 0) {
    return (
      <Section name="Triage">
        <p>No must-haves found in the job description</p>
        {showOutcome && <p>Outcome: {outcomeLabel}</p>}
      </Section>
    );
  }
  return (
    <Section name="Triage">
      {showOutcome && <p>Outcome: {outcomeLabel}</p>}
      <ul>
        {triage.filters.map((filter, i) => (
          <li key={i}>
            <strong>{filter.requirement}</strong>: <span>{VERDICT_LABELS[filter.verdict] ?? filter.verdict}</span>
            {filter.evidence.length > 0 && (
              <ul>
                {filter.evidence.map((e, j) => (
                  <li key={j}>{e}</li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>
    </Section>
  );
}

export function StageHistorySection({ events }: { events: StageEvent[] }) {
  if (!events.length) {
    return (
      <Section name="Stage history">
        <p>No stage changes yet</p>
      </Section>
    );
  }
  return (
    <Section name="Stage history">
      <ol>
        {events.map((event) => (
          <li key={event.id}>
            <time dateTime={event.at}>{new Date(event.at).toLocaleString()}</time>{" "}
            <span>
              {event.from_stage ? `${STAGE_LABELS[event.from_stage]} to ` : ""}
              {STAGE_LABELS[event.to_stage]}
            </span>{" "}
            <span>by {event.by_user ?? "system"}</span>
            {event.reason && (
              <>
                {" "}
                <span>{event.reason}</span>
              </>
            )}
          </li>
        ))}
      </ol>
    </Section>
  );
}
