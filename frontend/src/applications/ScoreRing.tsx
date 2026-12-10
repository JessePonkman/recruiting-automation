const RADIUS = 46;
const CIRCUMFERENCE = 2 * Math.PI * RADIUS;

export function ScoreRing({
  label,
  value,
  tone,
}: {
  label: string;
  value: number | null;
  tone: "hard" | "soft" | "cultural";
}) {
  const shown = value == null ? null : Math.max(0, Math.min(100, value));
  const offset = shown == null ? CIRCUMFERENCE : CIRCUMFERENCE * (1 - shown / 100);

  return (
    <figure
      className={`ring tone-${tone}`}
      style={{ ["--c" as string]: CIRCUMFERENCE, ["--offset" as string]: offset }}
    >
      <svg viewBox="0 0 120 120" role="img" aria-label={shown == null ? `${label} not scored` : `${label} ${shown}`}>
        <circle className="track" cx="60" cy="60" r={RADIUS} />
        {shown != null && (
          <circle className="arc" cx="60" cy="60" r={RADIUS} transform="rotate(-90 60 60)" />
        )}
        <text x="60" y="68" textAnchor="middle">
          {shown ?? "–"}
        </text>
      </svg>
      <figcaption>
        {label}
        {shown == null ? ": not scored" : ""}
      </figcaption>
    </figure>
  );
}
