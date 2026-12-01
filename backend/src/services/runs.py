from src.cache import wake_worker
from src.database import pool
from src.domain.contract import MIN_ROWS
from src.errors import Problem
from src.models import audit, datasets, runs, seals


def submit(data, actor_id, key):
    with pool.connection() as conn:
        dataset = datasets.retrieve(conn, data.dataset_id)
        if dataset is None:
            raise Problem(404, "dataset_missing", "Observation batch was not found.")
        sealed = seals.all_ids(conn)
        remaining = sum(row["id"] not in sealed for row in dataset["rows"])
        if remaining < MIN_ROWS:
            raise Problem(
                422, "insufficient_unsealed",
                f"Blind-sample exclusion leaves {remaining} observations; at least {MIN_ROWS} are required.",
            )
        run, created = runs.enqueue(conn, data, actor_id, key)
        if run["dataset_id"] != data.dataset_id or run["parameters"] != data.parameters.model_dump():
            raise Problem(409, "request_key_conflict", "Use a different idempotency key for this run.")
        if created:
            audit.record(conn, actor_id, "run.queued", run["id"], {"dataset_id": str(data.dataset_id)})
    if created:
        wake_worker()
    return run


def detail(run_id):
    with pool.connection() as conn:
        run = runs.retrieve(conn, run_id)
    if run is None:
        raise Problem(404, "run_missing", "Run was not found.")
    return run


def list_runs(state, limit, offset):
    with pool.connection() as conn:
        return runs.latest(conn, state.value if state else None, limit, offset)
