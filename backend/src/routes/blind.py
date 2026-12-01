from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from src.cache import write_allowed
from src.enums import Role
from src.errors import Problem
from src.principal import current_user, require
from src.schemas.blind import BlindSealInput, BlindSealItem, BlindSealResult, BlindValidationInput
from src.schemas.runs import RunDetail, RunItem
from src.services import blind


router = APIRouter(tags=["Blind validation"])


@router.post("/blind-seals", response_model=BlindSealResult, status_code=201)
def seal(data: BlindSealInput, user=Depends(require(Role.REVIEWER))):
    if not write_allowed(f"seal:{user['id']}", 20):
        raise Problem(429, "seal_limited", "Seal quota reached.")
    return blind.seal(data, user["id"])


@router.get("/blind-seals", response_model=list[BlindSealItem])
def list_seals(
    dataset_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return blind.list_seals(dataset_id, limit, offset)


@router.post("/blind-validations", response_model=RunItem, status_code=202)
def submit_validation(data: BlindValidationInput, response: Response, user=Depends(require(Role.ANALYST))):
    if not write_allowed(f"submit:{user['id']}", 20):
        raise Problem(429, "run_limited", "Run quota reached.")
    return blind.submit_validation(data, user["id"], response)


@router.get("/blind-validations/{dataset_id}", response_model=RunDetail)
def validation_detail(dataset_id: UUID, _user=Depends(current_user)):
    return blind.validation_detail(dataset_id)
