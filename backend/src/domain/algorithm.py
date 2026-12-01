"""Separate shared mattress-bench responses from individual channel noise."""
import numpy as np
from sklearn.decomposition import FactorAnalysis
from sklearn.preprocessing import StandardScaler

from src.domain.numeric import matrix, number


CHANNELS = ("center_n", "edge_n", "return_mm", "side_sag_mm", "damping_s", "twist_deg")

# Error lines: a residual beyond this many instrument-noise units needs review.
REVIEW_Z = 2.6
NOISE_FLOOR = 0.08


def calibrate(rows, params):
    """Fit scaler and factor model on the calibration split of the given rows."""
    bench = matrix(rows, CHANNELS)
    holdout = np.arange(len(rows)) % 5 == 1
    if np.any(np.ptp(bench[~holdout], axis=0) < 1e-8):
        raise ValueError("Each spring bench channel needs variation in the calibration subset.")
    scale = StandardScaler().fit(bench[~holdout])
    standardized = scale.transform(bench)
    model = FactorAnalysis(
        n_components=params.components, svd_method="lapack", rotation="varimax", max_iter=1500,
    ).fit(standardized[~holdout])
    if model.n_iter_ >= model.max_iter:
        raise ValueError("Factor analysis did not converge on the bench calibration subset.")
    weights = model.components_
    anchors = np.argmax(np.abs(weights), axis=1)
    sign = np.where(weights[np.arange(len(weights)), anchors] < 0, -1, 1)
    return {
        "holdout": holdout, "scale": scale, "model": model, "sign": sign,
        "loading": weights * sign[:, None], "anchors": anchors,
        "unique_noise": np.sqrt(model.noise_variance_),
    }


def residuals(fit, standardized):
    scores = fit["model"].transform(standardized) * fit["sign"]
    residual = standardized - (scores @ fit["loading"] + fit["model"].mean_)
    # Avoid near-zero noise in a high-support channel dominating physical bench review.
    weighted = np.abs(residual) / np.maximum(fit["unique_noise"], NOISE_FLOOR)
    return scores, residual, weighted


def diagnostics(fit):
    return {
        "fit_rows": int((~fit["holdout"]).sum()), "holdout_rows": int(fit["holdout"].sum()),
        "factors": [{
            "name": f"factor_{j + 1}", "anchor": CHANNELS[fit["anchors"][j]],
            "loading_by_channel": dict(zip(CHANNELS, map(number, row))),
        } for j, row in enumerate(fit["loading"])],
        "instrument_noise_z": dict(zip(CHANNELS, map(number, fit["unique_noise"]))),
        "fit_mean": dict(zip(CHANNELS, map(number, fit["scale"].mean_))),
        "fit_scale": dict(zip(CHANNELS, map(number, fit["scale"].scale_))),
    }


def evaluate(rows, params):
    fit = calibrate(rows, params)
    standardized = fit["scale"].transform(matrix(rows, CHANNELS))
    scores, residual, weighted = residuals(fit, standardized)
    dominant = np.argmax(np.abs(residual), axis=1)
    record = []
    for i in np.flatnonzero(fit["holdout"]):
        channel = dominant[i]
        record.append({
            "id": rows[i]["id"], **{f"factor_{j + 1}": number(value) for j, value in enumerate(scores[i])},
            "worst_channel": CHANNELS[channel], "residual_z": number(residual[i, channel]),
            "noise_adjusted_residual": number(weighted[i].max()),
            "review": bool(weighted[i].max() > REVIEW_Z),
        })
    return {
        "metrics": {
            "holdout_rmse_z": number(np.sqrt(np.mean(residual[fit["holdout"]] ** 2))),
            "mean_shared_variance": number(np.mean(np.sum(fit["loading"] ** 2, axis=0))),
        },
        "diagnostics": diagnostics(fit),
        "records": record,
    }


def blind_evaluate(fit_rows, sealed_rows, params):
    """Fit on unsealed mattresses, then judge the sealed batch by those error lines."""
    fit = calibrate(fit_rows, params)
    standardized_fit = fit["scale"].transform(matrix(fit_rows, CHANNELS))
    _, residual_fit, _ = residuals(fit, standardized_fit)
    standardized_sealed = fit["scale"].transform(matrix(sealed_rows, CHANNELS))
    _, residual, weighted = residuals(fit, standardized_sealed)
    dominant = np.argmax(np.abs(residual), axis=1)
    records = []
    for i, row in enumerate(sealed_rows):
        channel = dominant[i]
        records.append({
            "id": row["id"],
            "worst_channel": CHANNELS[channel], "residual_z": number(residual[i, channel]),
            "noise_adjusted_residual": number(weighted[i].max()),
            "within": bool(weighted[i].max() <= REVIEW_Z),
        })
    beyond = [record["id"] for record in records if not record["within"]]
    return {
        "metrics": {
            "holdout_rmse_z": number(np.sqrt(np.mean(residual_fit[fit["holdout"]] ** 2))),
            "mean_shared_variance": number(np.mean(np.sum(fit["loading"] ** 2, axis=0))),
        },
        "diagnostics": diagnostics(fit),
        "judgment": {
            "error_line_z": REVIEW_Z,
            "judged": len(records),
            "within": len(records) - len(beyond),
            "beyond": len(beyond),
            "beyond_ids": beyond,
            "max_noise_adjusted_residual": number(weighted.max()),
            "verdict": "beyond_error_lines" if beyond else "within_error_lines",
            "records": records,
        },
    }
