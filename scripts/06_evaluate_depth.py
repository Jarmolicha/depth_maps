import argparse
import sys
from pathlib import Path

import cv2
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from src.io_utils import build_gt_index, extract_timestamp, load_config, read_depth_map


def evaluate_method(cfg: dict, method: str) -> tuple[dict, np.ndarray, np.ndarray] | None:
    min_d = float(cfg["evaluation"]["min_depth_m"])
    max_d = float(cfg["evaluation"]["max_depth_m"])
    edges = np.linspace(0.0, max_d, 7001)  # rozdzielczość 1 mm
    hist = np.zeros(len(edges) - 1, dtype=np.int64)

    sum_abs = 0.0
    sum_sq = 0.0
    sum_rel = 0.0
    sum_d1 = 0
    total_px = 0
    matched_files = 0
    warned_resize = False

    for seq in cfg["sequences"]:
        pred_dir = Path(cfg["paths"]["outputs_depth_dir"]) / method / seq
        gt_dir = Path(cfg["paths"]["gt_depth_root"]) / seq
        if not pred_dir.exists():
            continue

        gt_index = build_gt_index(gt_dir)
        pred_files = sorted(pred_dir.glob("*.tif*"))

        for pred_path in pred_files:
            ts = extract_timestamp(pred_path)
            gt_path = gt_index.get(ts)
            if gt_path is None:
                continue

            pred = read_depth_map(pred_path)
            gt = read_depth_map(gt_path)

            if pred.shape != gt.shape:
                if not warned_resize:
                    print(f"[{method}] Dopasowanie rozmiaru pred {pred.shape} -> GT {gt.shape}")
                    warned_resize = True
                pred = cv2.resize(pred, (gt.shape[1], gt.shape[0]), interpolation=cv2.INTER_LINEAR)

            mask = np.isfinite(gt) & np.isfinite(pred) & (gt >= min_d) & (gt <= max_d) & (pred > 0)
            if not np.any(mask):
                continue

            p = pred[mask].astype(np.float64)
            g = gt[mask].astype(np.float64)
            abs_err = np.abs(p - g)

            sum_abs += float(np.sum(abs_err))
            sum_sq += float(np.sum((p - g) ** 2))
            sum_rel += float(np.sum(abs_err / g))
            sum_d1 += int(np.sum(np.maximum(p / g, g / p) < 1.25))
            total_px += int(abs_err.size)

            counts, _ = np.histogram(abs_err, bins=edges)
            hist += counts
            matched_files += 1

    if total_px == 0:
        print(f"[{method}] Brak sparowanych plików z GT (sprawdź ścieżki i nazwy w data/gt_depth_maps).")
        return None

    cdf = np.cumsum(hist) / total_px
    median_idx = int(np.searchsorted(cdf, 0.5))
    median_err = float(edges[min(median_idx + 1, len(edges) - 1)])

    metrics = {
        "method": method,
        "frames": matched_files,
        "valid_pixels": total_px,
        "MAE_m": round(sum_abs / total_px, 4),
        "RMSE_m": round(float(np.sqrt(sum_sq / total_px)), 4),
        "Median_err_m": round(median_err, 4),
        "AbsRel": round(sum_rel / total_px, 4),
        "Delta_1.25": round(sum_d1 / total_px, 4),
    }
    ecdf_y = np.concatenate([[0.0], cdf])
    return metrics, edges, ecdf_y


def main() -> None:
    parser = argparse.ArgumentParser(description="Ewaluacja map głębi i wykres ECDF.")
    parser.add_argument("--config", default="config.yaml")
    args = parser.parse_args()

    cfg = load_config(args.config)
    results_dir = Path(cfg["paths"]["results_dir"])
    figures_dir = results_dir / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)

    rows = []
    plt.figure(figsize=(8, 6))

    for method in cfg["evaluation"]["methods"]:
        res = evaluate_method(cfg, method)
        if res is None:
            continue
        metrics, x_err, y_cdf = res
        rows.append(metrics)
        plt.plot(x_err, y_cdf, linewidth=2, label=method)

    if not rows:
        print("Nie udało się zewaluować żadnej metody.")
        return

    df = pd.DataFrame(rows)
    csv_path = results_dir / "metrics_summary.csv"
    df.to_csv(csv_path, index=False)
    print("\n=== PODSUMOWANIE METRYK ===")
    print(df.to_string(index=False))
    print(f"\nZapisano tabelę: {csv_path}")

    max_x = float(cfg["evaluation"]["ecdf_max_error_m"])
    plt.xlim(0.0, max_x)
    plt.ylim(0.0, 1.0)
    plt.xlabel("error [m]")
    plt.ylabel("Cumulative probability")
    plt.grid(True, linestyle="--", alpha=0.5)
    plt.legend(loc="lower right")
    plt.tight_layout()

    fig_path = figures_dir / "ecdf_depth_error.png"
    plt.savefig(fig_path, dpi=200)
    print(f"Zapisano wykres ECDF: {fig_path}")


if __name__ == "__main__":
    main()