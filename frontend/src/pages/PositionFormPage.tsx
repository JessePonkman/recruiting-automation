import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { ApiError } from "../api/client";
import {
  createPosition,
  getPosition,
  updatePosition,
  type Position,
  type PositionInput,
} from "../api/positions";
import { PositionForm } from "../positions/PositionForm";

export function PositionFormPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const positionId = id === undefined ? null : Number(id);
  const [position, setPosition] = useState<Position | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    if (positionId === null) return;
    getPosition(positionId)
      .then(setPosition)
      .catch((error: unknown) =>
        setLoadError(error instanceof ApiError && error.status === 404 ? "Position not found" : "Could not load position"),
      );
  }, [positionId]);

  async function save(body: PositionInput) {
    if (positionId === null) await createPosition(body);
    else await updatePosition(positionId, body);
    navigate("/positions");
  }

  if (positionId !== null && loadError) return <p role="alert">{loadError}</p>;
  if (positionId !== null && !position) return <p>Loading</p>;
  return (
    <>
      <h1>{positionId === null ? "New position" : "Edit position"}</h1>
      <PositionForm key={position?.id ?? "new"} initial={position ?? undefined} onSubmit={save} />
    </>
  );
}
