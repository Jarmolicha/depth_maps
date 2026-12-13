"""Liniowa korekcja skali map głębi z sieci MDE na podstawie głębi referencyjnej (SGBM).

głębia_skorygowana = slope * głębia_z_sieci + intercept       (slajd "Korekcja map głębi...")
Współczynniki liczymy wyłącznie z głębi referencyjnej - ground truth służy tylko do ewaluacji.
"""
from typing import Optional

import numpy as np


def reference_mask(pred: np.ndarray, ref: np.ndarray, min_depth: float, max_depth: float) -> np.ndarray:
    """Piksele, w których mamy zarazem głębię z sieci i poprawną głębię referencyjną."""
    return (
        np.isfinite(pred) & np.isfinite(ref)
        & (pred > 0) & (ref >= min_depth) & (ref <= max_depth)
    )


def fit_linear_robust(pred: np.ndarray, ref: np.ndarray, n_iter: int = 6, inlier_k: float = 2.5,
                      min_sigma: float = 0.01) -> Optional[dict]:
    """Odporne dopasowanie  ref ≈ slope * pred + intercept.

    Start: stosunek median (sama skala), potem na przemian odrzucanie odstających punktów
    (|reszta| > inlier_k * sigma, sigma z MAD) i zwykła regresja liniowa na reszcie punktów.
    Dzięki temu błędne dopasowania SGBM nie psują współczynników.
    Zwraca słownik slope, intercept, n_inliers, rmse_m albo None, gdy nie da się dopasować.
    """
    x = np.asarray(pred, dtype=np.float64).ravel()
    y = np.asarray(ref, dtype=np.float64).ravel()
    ok = np.isfinite(x) & np.isfinite(y) & (x > 0)
    x, y = x[ok], y[ok]
    if x.size < 10:
        return None

    slope = float(np.median(y / x))
    intercept = 0.0
    inliers = np.ones(x.size, dtype=bool)
    for _ in range(n_iter):
        resid = y - (slope * x + intercept)
        centre = np.median(resid)
        sigma = max(1.4826 * np.median(np.abs(resid - centre)), min_sigma)
        inliers = np.abs(resid - centre) < inlier_k * sigma
        if inliers.sum() < 10:
            return None
        xi, yi = x[inliers], y[inliers]
        if np.std(xi) < 1e-6:  # prawie stała głębia - nie da się odróżnić skali od przesunięcia
            return {"slope": float(np.median(yi / xi)), "intercept": 0.0,
                    "n_inliers": int(inliers.sum()), "rmse_m": float(np.std(yi - np.median(yi / xi) * xi))}
        design = np.column_stack([xi, np.ones_like(xi)])
        (slope, intercept), *_ = np.linalg.lstsq(design, yi, rcond=None)

    resid = y[inliers] - (slope * x[inliers] + intercept)
    return {"slope": float(slope), "intercept": float(intercept),
            "n_inliers": int(inliers.sum()), "rmse_m": float(np.sqrt(np.mean(resid ** 2)))}


def apply_linear(depth: np.ndarray, slope: float, intercept: float) -> np.ndarray:
    """Koryguje mapę głębi. Piksele bez głębi (0 / NaN) zostają zerami, wynik nie schodzi poniżej 0."""
    depth = np.asarray(depth, dtype=np.float32)
    valid = np.isfinite(depth) & (depth > 0)
    out = np.zeros_like(depth)
    out[valid] = slope * depth[valid] + intercept
    out[out < 0] = 0.0
    return out
