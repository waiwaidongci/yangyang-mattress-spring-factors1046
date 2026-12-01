from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from src.domain.contract import Parameters


MattressId = Annotated[str, Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")]


class BlindSealInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: UUID
    mattress_ids: list[MattressId] = Field(min_length=1, max_length=500)


class BlindSealItem(BaseModel):
    mattress_id: str
    sealed_by: str
    sealed_at: datetime
    source_dataset_id: UUID


class BlindSealResult(BaseModel):
    sealed: list[str]
    already_sealed: list[str]


class BlindValidationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: UUID
    parameters: Parameters = Parameters()
