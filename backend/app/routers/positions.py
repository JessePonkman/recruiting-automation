import math
from typing import Annotated

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import protected
from app.db import get_db
from app.models import Position

router = protected

NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Weights(BaseModel):
    hard: float = Field(ge=0, allow_inf_nan=False)
    soft: float = Field(ge=0, allow_inf_nan=False)
    cultural: float = Field(ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def normalize(self):
        total = self.hard + self.soft + self.cultural
        if not math.isfinite(total) or total <= 0:
            raise ValueError("weights must sum to more than 0")
        self.hard /= total
        self.soft /= total
        self.cultural /= total
        return self


class ScoringConfig(BaseModel):
    weights: Weights = Field(
        default_factory=lambda: Weights(hard=0.5, soft=0.2, cultural=0.3)
    )
    hard_floor: float = Field(50, ge=0, le=100, allow_inf_nan=False)
    threshold: float = Field(65, ge=0, le=100, allow_inf_nan=False)


class PositionIn(BaseModel):
    title: NonEmpty
    jd_text: NonEmpty
    values_profile: str = ""
    scoring_config: ScoringConfig = Field(default_factory=ScoringConfig)


def _get_or_404(db: Session, position_id: int) -> Position:
    position = db.get(Position, position_id)
    if position is None:
        raise HTTPException(status_code=404, detail="Position not found")
    return position


def _store(position: Position, body: PositionIn) -> None:
    position.title = body.title
    position.jd_text = body.jd_text
    position.values_profile = body.values_profile
    position.scoring_config = body.scoring_config.model_dump()


def _view(position: Position) -> dict:
    return {
        "id": position.id,
        "title": position.title,
        "jd_text": position.jd_text,
        "values_profile": position.values_profile,
        "status": position.status,
        "scoring_config": position.scoring_config,
    }


@router.post("/positions", status_code=201)
def create_position(body: PositionIn, db: Annotated[Session, Depends(get_db)]):
    position = Position(status="open")
    _store(position, body)
    db.add(position)
    db.commit()
    return _view(position)


@router.get("/positions")
def list_positions(db: Annotated[Session, Depends(get_db)]):
    positions = db.scalars(select(Position).order_by(Position.id)).all()
    return [_view(p) for p in positions]


@router.get("/positions/{position_id}")
def get_position(position_id: int, db: Annotated[Session, Depends(get_db)]):
    return _view(_get_or_404(db, position_id))


@router.put("/positions/{position_id}")
def replace_position(
    position_id: int, body: PositionIn, db: Annotated[Session, Depends(get_db)]
):
    position = _get_or_404(db, position_id)
    _store(position, body)
    db.commit()
    return _view(position)


@router.post("/positions/{position_id}/close")
def close_position(position_id: int, db: Annotated[Session, Depends(get_db)]):
    position = _get_or_404(db, position_id)
    position.status = "closed"
    db.commit()
    return _view(position)
