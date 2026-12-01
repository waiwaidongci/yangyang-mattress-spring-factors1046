import json
import logging

from src.database import pool
from src.domain import algorithm, decision
from src.domain.contract import MIN_ROWS, Parameters
from src.models import audit, datasets, runs, seals


logger = logging.getLogger(__name__)


def build_standard(dataset, rows, excluded, parameters):
    if len(rows) < MIN_ROWS:
        raise ValueError(f"Fewer than {MIN_ROWS} unsealed observations remain after blind-sample exclusion.")
    result = algorithm.evaluate(rows, parameters)
    records = result["records"]
    if not records or any(set(record) != set(records[0]) for record in records):
        raise ValueError("Calculation returned inconsistent output rows.")
    return {
        "dataset_sha256": dataset["checksum"],
        "kind": "standard",
        "observations": len(rows),
        "blind_excluded": excluded,
        "metrics": result["metrics"],
        "diagnostics": result["diagnostics"],
        "handoff": decision.handoff(result),
        "artifact": {"columns": list(records[0]), "records": records},
    }


def build_blind(dataset, rows, sealed_rows, parameters):
    if not sealed_rows:
        raise ValueError("The batch has no sealed blind samples to judge.")
    if len(rows) < MIN_ROWS:
        raise ValueError(f"Blind validation needs at least {MIN_ROWS} unsealed observations to fit.")
    result = algorithm.blind_evaluate(rows, sealed_rows, parameters)
    records = result["judgment"]["records"]
    if not records or any(set(record) != set(records[0]) for record in records):
        raise ValueError("Calculation returned inconsistent output rows.")
    return {
        "dataset_sha256": dataset["checksum"],
        "kind": "blind",
        "observations": len(rows),
        "sealed_observations": len(sealed_rows),
        "metrics": result["metrics"],
        "diagnostics": result["diagnostics"],
        "judgment": result["judgment"],
    }


def process_one():
    with pool.connection() as conn:
        job = runs.claim(conn)
        if job is None:
            return False
        dataset = datasets.retrieve(conn, job["dataset_id"])
        sealed = seals.all_ids(conn)
    report = None
    failure = None
    try:
        parameters = Parameters.model_validate(job["parameters"])
        fit_rows = [row for row in dataset["rows"] if row["id"] not in sealed]
        sealed_rows = [row for row in dataset["rows"] if row["id"] in sealed]
        if job["kind"] == "blind":
            report = build_blind(dataset, fit_rows, sealed_rows, parameters)
        else:
            excluded = [row["id"] for row in sealed_rows]
            report = build_standard(dataset, fit_rows, excluded, parameters)
        json.dumps(report, allow_nan=False)
    except ValueError as error:
        failure = str(error)[:300]
        report = None
    except Exception:
        logger.exception("Run %s failed", job["id"])
        failure = "Calculation failed. Review the runtime log and submit a new run."
        report = None
    with pool.connection() as conn:
        saved = runs.finish(conn, job["id"], job["claim_token"], report, failure)
        if saved:
            audit.record(conn, job["created_by"], "run.failed" if failure else "run.succeeded", job["id"], {"attempt": job["attempts"]})
    return True
