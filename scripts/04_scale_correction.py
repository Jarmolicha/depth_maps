"""Liniowa korekcja skali map głębi z sieci MDE na podstawie SGBM.

Wynik: nowe metody <metoda>_corr w outputs/depth_maps/ (np. depth_anything_corr), które
scripts/06_evaluate_depth.py porówna z GT po dopisaniu do evaluation.methods w config.yaml.
Współczynniki liczone są tylko z głębi referencyjnej (SGBM) - bez użycia ground truth.
"""
import argparse
import sys
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
from tqdm import tqdm

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from src.io_utils import extract_timestamp, load_config, read_depth_map, save_depth_map
from src.scale import apply_linear, fit_linear_robust, reference_mask

POOL_PER_FRAME = 5000  # ile losowych pikseli z klatki trafia do wspólnego dopasowania dla sekwencji


def find_pairs(depth_root: Path, method: str, reference: str, seq: str) -> list:
    """Pary (mapa z sieci, mapa referencyjna) o tym samym znaczniku czasu."""
    pred_dir = depth_root / method / seq
    ref_dir = depth_root / reference / seq
    if not pred_dir.exists() or not ref_dir.exists():
        return []
    pairs = []
    for pred_path in sorted(pred_dir.glob("*.tif*")):
        ref_path = next(ref_dir.glob(f"{pred_path.stem}.tif*"), None)
        if ref_path is not None:
            pairs.append((pred_path, ref_path))
    return pairs


def load_pair(pred_path: Path, ref_path: Path, min_d: float, max_d: float):
    pred = read_depth_map(pred_path)
    ref = read_depth_map(ref_path)
    if pred.shape != ref.shape:
        pred = cv2.resize(pred, (ref.shape[1], ref.shape[0]), interpolation=cv2.INTER_LINEAR)
    mask = reference_mask(pred, ref, min_d, max_d)
    return pred, pred[mask], ref[mask]


def save_coefficients(csv_path: Path, rows: list) -> None:
    """Dopisuje wiersze do CSV; wiersze tej samej metody, referencji i sekwencji są zastępowane."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    new = pd.DataFrame(rows)
    if csv_path.exists():
        old = pd.read_csv(csv_path)
        key = ["method", "reference", "sequence"]
        keep = ~old.set_index(key).index.isin(new.set_index(key).index)
        new = pd.concat([old[keep], new], ignore_index=True)
    new.to_csv(csv_path, index=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="Liniowa korekcja skali map MDE na podstawie SGBM.")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--method", nargs="+", default=None, help="Metody do skorygowania (domyślnie z config.yaml)")
    parser.add_argument("--reference", default=None, help="Metoda referencyjna (domyślnie sgbm)")
    parser.add_argument("--scope", choices=["frame", "sequence"], default=None,
                        help="frame = osobne współczynniki dla każdej klatki, sequence = jedne na całą sekwencję")
    parser.add_argument("--seq", default=None, help="Opcjonalnie: jedna sekwencja")
    parser.add_argument("--limit", type=int, default=None, help="Maks. liczba klatek na sekwencję")
    args = parser.parse_args()

    cfg = load_config(args.config)
    sc = cfg.get("scale_correction", {})
    methods = args.method or sc.get("methods", ["unidepth", "depth_pro", "depth_anything"])
    reference = args.reference or sc.get("reference", "sgbm")
    scope = args.scope or sc.get("scope", "frame")
    suffix = sc.get("suffix", "corr")
    min_pixels = int(sc.get("min_pixels", 5000))
    min_spread = float(sc.get("min_depth_spread_m", 1.0))
    inlier_k = float(sc.get("inlier_k", 2.5))
    max_fit = int(sc.get("max_fit_samples", 50000))
    min_d = float(cfg["evaluation"]["min_depth_m"])
    max_d = float(cfg["evaluation"]["max_depth_m"])

    depth_root = Path(cfg["paths"]["outputs_depth_dir"])
    csv_path = Path(cfg["paths"]["results_dir"]) / "scale_correction_coefficients.csv"
    sequences = [args.seq] if args.seq else cfg["sequences"]
    rng = np.random.default_rng(0)
    rows = []

    for method in methods:
        out_name = f"{method}_{suffix}"
        print(f"\n=== {method} -> {out_name} (referencja: {reference}, zakres: {scope}) ===")
        for seq in sequences:
            pairs = find_pairs(depth_root, method, reference, seq)
            if args.limit:
                pairs = pairs[: args.limit]
            if not pairs:
                print(f"[{seq}] Brak par {method} + {reference} - pomijam")
                continue

            # Przebieg 1: współczynniki dla każdej klatki + próbka pikseli do dopasowania na całą sekwencję
            frame_fits, pool_x, pool_y = {}, [], []
            for pred_path, ref_path in tqdm(pairs, desc=f"{method}/{seq} (dopasowanie)"):
                _, x, y = load_pair(pred_path, ref_path, min_d, max_d)
                if x.size >= POOL_PER_FRAME:
                    pick = rng.choice(x.size, POOL_PER_FRAME, replace=False)
                    pool_x.append(x[pick]); pool_y.append(y[pick])
                else:
                    pool_x.append(x); pool_y.append(y)
                # za mały rozrzut głębi w klatce = niestabilne slope/intercept -> użyj współczynników sekwencji
                spread = float(np.percentile(x, 95) - np.percentile(x, 5)) if x.size else 0.0
                if x.size >= min_pixels and spread >= min_spread:
                    if x.size > max_fit:
                        pick = rng.choice(x.size, max_fit, replace=False)
                        x, y = x[pick], y[pick]
                    frame_fits[pred_path.stem] = fit_linear_robust(x, y, inlier_k=inlier_k)

            seq_fit = fit_linear_robust(np.concatenate(pool_x), np.concatenate(pool_y), inlier_k=inlier_k)
            if seq_fit is None:
                print(f"[{seq}] Nie udało się dopasować współczynników - pomijam")
                continue

            # Przebieg 2: korekcja i zapis
            out_dir = depth_root / out_name / seq
            for pred_path, _ in tqdm(pairs, desc=f"{method}/{seq} (korekcja)"):
                fit = frame_fits.get(pred_path.stem) if scope == "frame" else None
                used = "frame"
                if fit is None:
                    fit, used = seq_fit, "sequence"
                corrected = apply_linear(read_depth_map(pred_path), fit["slope"], fit["intercept"])
                save_depth_map(out_dir / f"{pred_path.stem}.tiff", corrected)
                rows.append({
                    "method": method, "reference": reference, "sequence": seq,
                    "frame": extract_timestamp(pred_path), "scope_used": used,
                    "slope": round(fit["slope"], 5), "intercept_m": round(fit["intercept"], 5),
                    "n_inliers": fit["n_inliers"], "rmse_vs_ref_m": round(fit["rmse_m"], 4),
                })

            seq_rows = [r for r in rows if r["method"] == method and r["sequence"] == seq]
            save_coefficients(csv_path, seq_rows)
            fallback = sum(r["scope_used"] == "sequence" for r in seq_rows)
            print(f"[{seq}] {len(seq_rows)} klatek | współczynniki dla sekwencji: slope={seq_fit['slope']:.4f}, "
                  f"intercept={seq_fit['intercept']:.4f} m | klatek na wspólnych współczynnikach: {fallback}")

    if not rows:
        print("\nNic nie skorygowano - sprawdź, czy istnieją mapy z sieci oraz mapy referencyjne (SGBM).")
        return

    summary = pd.DataFrame(rows).groupby("method")[["slope", "intercept_m", "rmse_vs_ref_m"]].median()
    print("\n=== Mediana współczynników (slope, intercept) ===")
    print(summary.to_string())
    print(f"\nZapisano współczynniki: {csv_path}")
    print("Dopisz nowe metody (np. depth_anything_corr) do evaluation.methods w config.yaml i uruchom 06_evaluate_depth.py")


if __name__ == "__main__":
    main()
