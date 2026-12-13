"""Stereo: parametry kamer, SGBM (OpenCV) i przeliczenie paralaksy na głębię.

Wzór ze slajdu "Przeliczenie paralaksy na głębię":   d = f * baza / paralaksa
(obrazy po ortorektyfikacji, więc paralaksa jest tylko w poziomie).
"""
import warnings
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from src.geometry import KEY_ALIASES, _find, _find_matrix, _flatten, _read_yaml_text

BASELINE_KEYS = ["baseline", "baseline_m", "stereo_baseline", "base", "b"]
TRANSLATION_WORDS = ("transform", "translation", "extrinsic", "right_to_left", "left_to_right")
SKIP_WORDS = ("transform", "rotation", "translation", "distortion", "dist", "extrinsic")


def _sgbm_mode(name: str) -> int:
    """Stałe trybów mają różne nazwy w różnych wersjach OpenCV."""
    names = {
        "sgbm": ("STEREO_SGBM_MODE_SGBM", "StereoSGBM_MODE_SGBM"),
        "hh": ("STEREO_SGBM_MODE_HH", "StereoSGBM_MODE_HH"),
        "sgbm_3way": ("STEREO_SGBM_MODE_SGBM_3WAY", "StereoSGBM_MODE_SGBM_3WAY"),
        "hh4": ("STEREO_SGBM_MODE_HH4", "StereoSGBM_MODE_HH4"),
    }
    if name not in names:
        raise ValueError(f"Nieznany tryb SGBM '{name}'. Dostępne: {sorted(names)}")
    for attr in names[name]:
        if hasattr(cv2, attr):
            return getattr(cv2, attr)
    raise RuntimeError(f"Ta wersja OpenCV nie ma trybu SGBM '{name}'")


def _as_array(value) -> Optional[np.ndarray]:
    """Wartość z YAML (lista, lista list albo słownik z kluczem 'data') -> płaska tablica liczb."""
    data = value.get("data") if isinstance(value, dict) else value
    try:
        arr = np.asarray(data, dtype=np.float64).ravel()
    except (TypeError, ValueError):
        return None
    return arr if arr.size else None


def _side_matrices(flat: dict, side: str) -> dict:
    """Macierze kamery K (3x3) lub projekcji P (3x4) dla lewej/prawej kamery."""
    found = {}
    for key, value in flat.items():
        if side not in key or any(word in key for word in SKIP_WORDS):
            continue
        arr = _as_array(value)
        if arr is None:
            continue
        if arr.size == 9 and "K" not in found:
            found["K"] = arr.reshape(3, 3)
        elif arr.size == 12 and "P" not in found:
            found["P"] = arr.reshape(3, 4)
    return found


def _find_baseline(flat: dict, right: dict, fx: Optional[float]) -> Optional[float]:
    # 1) wprost podana baza
    value = _find(flat, BASELINE_KEYS)
    if value:
        return abs(value)

    # 2) wektor lub macierz przekształcenia między kamerami (długość translacji)
    for key, raw in flat.items():
        if not any(word in key for word in TRANSLATION_WORDS):
            continue
        arr = _as_array(raw)
        if arr is None:
            continue
        if arr.size == 16:
            t = arr.reshape(4, 4)[:3, 3]
        elif arr.size == 12:
            t = arr.reshape(3, 4)[:, 3]
        elif arr.size == 3:
            t = arr
        else:
            continue
        length = float(np.linalg.norm(t))
        if length > 0:
            return length

    # 3) macierz projekcji prawej kamery: P[0,3] = -fx * baza
    P = right.get("P")
    if P is not None and fx and P[0, 3] != 0:
        return abs(float(P[0, 3])) / fx
    return None


def load_stereo_params(path: Path) -> dict:
    """Czyta z YAML: fx, fy, cx, cy (lewa kamera), cx_right (jeśli jest) i bazę stereo w metrach.

    Rozpoznaje kilka typowych układów pliku (klucze fx/fy/cx/cy, macierze camera_matrix_left/right,
    projekcje P, baseline, macierz przekształcenia right_to_left). Gdy nie znajdzie bazy lub ogniskowej,
    zgłasza błąd z listą kluczy - wtedy można podać wartości flagami --fx i --baseline.
    """
    flat = _flatten(_read_yaml_text(path))
    left = _side_matrices(flat, "left")
    right = _side_matrices(flat, "right")

    fx = fy = cx = cy = None
    matrix = left.get("K", left.get("P"))
    if matrix is not None:
        fx, fy, cx, cy = (float(matrix[0, 0]), float(matrix[1, 1]), float(matrix[0, 2]), float(matrix[1, 2]))
    else:
        generic = {name: _find(flat, aliases) for name, aliases in KEY_ALIASES.items()}
        fx = generic["fx"] or generic["f"]
        fy = generic["fy"] or fx
        cx, cy = generic["cx"], generic["cy"]
        if fx is None:
            K = _find_matrix(flat)
            if K is not None:
                fx, fy, cx, cy = float(K[0, 0]), float(K[1, 1]), float(K[0, 2]), float(K[1, 2])

    cx_right = None
    right_matrix = right.get("K", right.get("P"))
    if right_matrix is not None:
        cx_right = float(right_matrix[0, 2])

    baseline = _find_baseline(flat, right, fx)

    if fx is None or baseline is None:
        raise ValueError(
            f"Z pliku {path} nie udało się odczytać {'ogniskowej' if fx is None else 'bazy stereo'}. "
            f"Klucze w pliku: {sorted(flat)}. Podaj brakującą wartość flagami --fx i --baseline."
        )

    if baseline > 5.0:  # prawdopodobnie milimetry
        warnings.warn(f"Baza stereo = {baseline} wygląda na milimetry - przeliczam na metry.")
        baseline /= 1000.0

    return {"fx": fx, "fy": fy, "cx": cx, "cy": cy, "cx_right": cx_right, "baseline": float(baseline)}


def auto_num_disparities(fx: float, baseline: float, min_depth: float, min_disparity: int = 0,
                         max_value: int = 256) -> int:
    """Liczba paralaks (wielokrotność 16) potrzebna, żeby zobaczyć obiekty od min_depth: d_max = f * baza / z_min."""
    d_max = fx * baseline / min_depth
    n = int(np.ceil((d_max - min_disparity) / 16.0)) * 16
    return int(min(max(n, 16), max_value))


def make_sgbm(cfg: dict, num_disparities: int) -> "cv2.StereoSGBM":
    """Tworzy StereoSGBM z parametrów sekcji sgbm w config.yaml (domyślnie jak w przykładzie Koleckiego)."""
    block = int(cfg.get("block_size", 3))
    return cv2.StereoSGBM_create(
        minDisparity=int(cfg.get("min_disparity", 0)),
        numDisparities=int(num_disparities),
        blockSize=block,
        P1=int(cfg.get("p1_factor", 8)) * block * block,
        P2=int(cfg.get("p2_factor", 64)) * block * block,
        disp12MaxDiff=int(cfg.get("disp12_max_diff", 1)),
        preFilterCap=int(cfg.get("pre_filter_cap", 31)),
        uniquenessRatio=int(cfg.get("uniqueness_ratio", 30)),
        speckleWindowSize=int(cfg.get("speckle_window_size", 150)),
        speckleRange=int(cfg.get("speckle_range", 1)),
        mode=_sgbm_mode(str(cfg.get("mode", "sgbm_3way"))),
    )


def compute_disparity(sgbm, left_gray: np.ndarray, right_gray: np.ndarray, min_disparity: int = 0) -> np.ndarray:
    """Mapa paralaks w pikselach (float32). Piksele bez dopasowania = NaN."""
    raw = sgbm.compute(left_gray, right_gray)  # int16, paralaksa * 16
    disp = raw.astype(np.float32) / 16.0
    disp[raw <= (min_disparity - 1) * 16] = np.nan
    return disp


def disparity_to_depth(disp: np.ndarray, fx: float, baseline: float, doffs: float = 0.0,
                       min_depth: float = 0.0, max_depth: float = np.inf) -> np.ndarray:
    """Paralaksa -> głębia w metrach:  Z = fx * baza / (paralaksa - doffs).

    doffs = cx_lewa - cx_prawa (0, gdy punkty główne są takie same). Piksele nieprawidłowe lub
    spoza zakresu [min_depth, max_depth] dostają 0 (tak samo jak w mapach z sieci).
    """
    d = disp.astype(np.float64) - doffs
    with np.errstate(divide="ignore", invalid="ignore"):
        z = fx * baseline / d
    bad = ~np.isfinite(z) | (d <= 0) | (z < min_depth) | (z > max_depth)
    z[bad] = 0.0
    return z.astype(np.float32)


def stereo_depth(left_gray: np.ndarray, right_gray: np.ndarray, sgbm, fx: float, baseline: float,
                 min_disparity: int = 0, doffs: float = 0.0, min_depth: float = 0.0,
                 max_depth: float = np.inf, roi: Optional[tuple] = None) -> np.ndarray:
    """Para stereo -> mapa głębi (metry) o rozmiarze pełnego obrazu.

    roi = (r0, r1, c0, c1): SGBM liczy tylko w tym oknie (bez czarnych marginesów po ortorektyfikacji),
    a wynik jest wklejany w tablicę zer - tak samo jak w scripts/01_run_mde.py.
    """
    h, w = left_gray.shape[:2]
    r0, r1, c0, c1 = roi if roi else (0, h, 0, w)
    disp = compute_disparity(sgbm, left_gray[r0:r1, c0:c1], right_gray[r0:r1, c0:c1], min_disparity)
    depth_roi = disparity_to_depth(disp, fx, baseline, doffs, min_depth, max_depth)
    depth = np.zeros((h, w), dtype=np.float32)
    depth[r0:r1, c0:c1] = depth_roi
    return depth
