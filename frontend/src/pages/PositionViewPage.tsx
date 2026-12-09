import { useEffect, useState } from "react";
import { useParams } from "react-router";
import { getPosition, type Position } from "../api/positions";
import { BannerGenerator } from "../positions/BannerGenerator";

export function PositionViewPage() {
  const { id } = useParams<{ id: string }>();
  const positionId = Number(id);
  const [position, setPosition] = useState<Position | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showBanner, setShowBanner] = useState(false);

  useEffect(() => {
    getPosition(positionId).then(setPosition, () => setError("Position not found"));
  }, [positionId]);

  if (error) return <p role="alert">{error}</p>;
  if (!position) return <p>Loading...</p>;

  return (
    <>
      <h1>{position.title}</h1>
      <p>{position.status}</p>
      <section>
        <h2>Job description</h2>
        <p>{position.jd_text}</p>
      </section>
      <section>
        <h2>Values profile</h2>
        <p>{position.values_profile}</p>
      </section>
      <section>
        <h2>Scoring</h2>
        <p>Hard weight: {position.scoring_config.weights.hard}</p>
        <p>Soft weight: {position.scoring_config.weights.soft}</p>
        <p>Cultural weight: {position.scoring_config.weights.cultural}</p>
        <p>Hard floor: {position.scoring_config.hard_floor}</p>
        <p>Threshold: {position.scoring_config.threshold}</p>
      </section>
      <button type="button" onClick={() => setShowBanner(true)}>
        Banner
      </button>
      {showBanner && (
        <BannerGenerator position={position} onClose={() => setShowBanner(false)} />
      )}
    </>
  );
}
