"""Blind-sample sealing and blind validation of the factor model."""
from fastapi import Response

from src.cache import wake_worker
from src.database import pool
from src.enums import RunState
from src.errors import Problem
from src.models import audit, datasets, runs, seals


def seal(data, actor_id):
    """Seal mattress numbers as blind samples, valid across renamed batches."""
    ids = sorted(set(data.mattress_ids))
    with pool.connection() as conn:
        dataset = datasets.retrieve(conn, data.dataset_id)
        if dataset is None:
            raise Problem(404, "dataset_missing", "Observation batch was not found.")
        known = {row["id"] for row in dataset["rows"]}
        unknown = [mattress_id for mattress_id in ids if mattress_id not in known]
        if unknown:
            raise Problem(422, "unknown_mattress_ids", f"Mattresses not in this batch: {', '.join(unknown)}.")
        seals.lock_dataset(conn, data.dataset_id)
        seals.lock_mattresses(conn, ids)
        already = seals.existing(conn, ids)
        todo = [mattress_id for mattress_id in ids if mattress_id not in already]
        blocked = seals.blocked_ids(conn, todo)
        if blocked:
            raise Problem(
                409, "blind_seal_blocked",
                f"Readings already claimed or a report already queryable for: {', '.join(blocked)}.",
            )
        seals.insert(conn, todo, actor_id, data.dataset_id)
        if todo:
            audit.record(conn, actor_id, "blind.sealed", data.dataset_id, {"mattress_ids": todo})
    return {"sealed": todo, "already_sealed": sorted(already)}


def list_seals(dataset_id, limit, offset):
    with pool.connection() as conn:
        if dataset_id is None:
            return seals.latest(conn, limit, offset)
        dataset = datasets.retrieve(conn, dataset_id)
        if dataset is None:
            raise Problem(404, "dataset_missing", "Observation batch was not found.")
        present = seals.for_mattresses(conn, [row["id"] for row in dataset["rows"]])
    return present[offset:offset + limit]


def submit_validation(data, actor_id, response: Response):
    """Enqueue the single blind-validation scheme for a batch.

    A failed scoring may be retried; once concluded, retries return the
    stored conclusion unchanged.
    """
    with pool.connection() as conn:
        dataset = datasets.retrieve(conn, data.dataset_id)
        if dataset is None:
            raise Problem(404, "dataset_missing", "Observation batch was not found.")
        sealed = seals.all_ids(conn)
        if not any(row["id"] in sealed for row in dataset["rows"]):
            raise Problem(422, "no_blind_samples", "This batch contains no sealed blind samples.")
        run, created = runs.enqueue_blind(conn, data, actor_id)
        if created:
            audit.record(conn, actor_id, "blind.queued", run["id"], {"dataset_id": str(data.dataset_id)})
        else:
            if run["parameters"] != data.parameters.model_dump():
                raise Problem(
                    409, "blind_scheme_locked",
                    "Each batch validates a single scheme; the stored parameters stand.",
                )
            if run["state"] == RunState.FAILED:
                retried = runs.retry_blind(conn, run["id"])
                if retried is not None:
                    run = retried
                    created = True
                    audit.record(conn, actor_id, "blind.requeued", run["id"], {"dataset_id": str(data.dataset_id)})
            if not created:
                response.status_code = 200
    if created:
        wake_worker()
    return run


def validation_detail(dataset_id):
    with pool.connection() as conn:
        run = runs.get_blind(conn, dataset_id)
        if run is None:
            raise Problem(404, "blind_validation_missing", "No blind validation exists for this batch.")
        return runs.retrieve(conn, run["id"])
