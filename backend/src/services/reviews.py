from src.database import pool
from src.enums import RunKind, RunState, Verdict
from src.errors import Problem
from src.models import audit, datasets, reviews, runs, seals


def read(run_id):
    with pool.connection() as conn:
        review = reviews.retrieve(conn, run_id)
    if review is None:
        raise Problem(404, "review_missing", "The run has no final review.")
    return review


def decide(run_id, actor_id, data):
    with pool.connection() as conn:
        run = runs.retrieve(conn, run_id, lock=True)
        if run is None:
            raise Problem(404, "run_missing", "Run was not found.")
        existing = reviews.retrieve(conn, run_id)
        if existing is not None:
            if existing["verdict"] == data.verdict and existing["note"] == data.note:
                return existing
            raise Problem(409, "review_finalized", "This run already has a final review.")
        if run["state"] != RunState.SUCCEEDED:
            raise Problem(409, "run_not_complete", "Review requires a successful run.")
        if run["kind"] == RunKind.BLIND:
            raise Problem(409, "blind_not_reviewable", "Blind validations conclude directly and skip the handoff review.")
        seals.lock_dataset(conn, run["dataset_id"])
        dataset = datasets.retrieve(conn, run["dataset_id"])
        excluded = set(run["report"].get("blind_excluded", []))
        used = [row["id"] for row in dataset["rows"] if row["id"] not in excluded]
        tainted = seals.existing(conn, used)
        if tainted:
            raise Problem(
                409, "contains_blind_samples",
                "This run used now-sealed blind samples. Resubmit to exclude them; the new result is what gets reviewed.",
            )
        if data.verdict == Verdict.APPROVE and not run["report"]["handoff"]["eligible"]:
            raise Problem(409, "gate_not_met", "The reported value did not meet the handoff rule.")
        review = reviews.create(conn, run_id, actor_id, data)
        audit.record(conn, actor_id, "review.finalized", run_id, {"verdict": data.verdict.value})
        return review
