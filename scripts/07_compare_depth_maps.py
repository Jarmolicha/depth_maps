import argparse
import sys
from pathlib import Path

import cv2
import matplotlib.pyplot as plt
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from src.io_utils import build_gt_index, extract_timestamp, get_left_images, load_config, read_depth_map

DEFAULT_MODELS = ["metric3d", "depth_pro", "depth_anything", "unidepth"]

MODEL_LABELS = {
    "metric3d": "Metric3D",
    "depth_pro": "Depth Pro",
    "depth_anything": "Depth Anything",
    "unidepth": "UniDepth",
}


def find_depth_file(depth_dir: Path, stem: str, ts: str | None) -> Path | None:
    direct = depth_dir / f"{stem}.tiff"
    if direct.exists():
        return direct
    direct_tif = depth_dir / f"{stem}.tif"
    if direct_tif.exists():
        return direct_tif

    for p in sorted(depth_dir.glob("*.tif*")):
        if p.stem == stem or (ts is not None and extract_timestamp(p) == ts):
            return p
    return None


def prepare_valid_depth(
    depth: np.ndarray,
    min_d: float,
    max_d: float,
    target_shape: tuple[int, int] | None = None,
    roi_rows: list[int] | None = None,
    roi_cols: list[int] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    arr = depth.astype(np.float32).copy()
    if target_shape is not None and arr.shape != target_shape:
        arr = cv2.resize(arr, (target_shape[1], target_shape[0]), interpolation=cv2.INTER_LINEAR)

    valid = np.isfinite(arr) & (arr >= min_d) & (arr <= max_d)

    if roi_rows and roi_cols and len(roi_rows) == 2 and len(roi_cols) == 2:
        r0, r1 = roi_rows
        c0, c1 = roi_cols
        roi_mask = np.zeros_like(valid, dtype=bool)
        roi_mask[r0:r1, c0:c1] = True
        valid = valid & roi_mask

    return arr, valid


def compute_shared_range(
    depth_entries: list[tuple[str, np.ndarray, np.ndarray]],
    min_d: float,
    max_d: float,
    fixed_vmin: float | None,
    fixed_vmax: float | None,
    p_low: float = 2.0,
    p_high: float = 98.0,
) -> tuple[float, float]:
    if fixed_vmin is not None and fixed_vmax is not None:
        return float(fixed_vmin), float(fixed_vmax)

    samples = []
    for _, arr, valid in depth_entries:
        vals = arr[valid]
        if vals.size > 0:
            if vals.size > 200_000:
                rng = np.random.default_rng(42)
                vals = rng.choice(vals, size=200_000, replace=False)
            samples.append(vals)

    if not samples:
        return min_d, max_d

    all_vals = np.concatenate(samples)
    vmin = float(fixed_vmin) if fixed_vmin is not None else float(np.percentile(all_vals, p_low))
    vmax = float(fixed_vmax) if fixed_vmax is not None else float(np.percentile(all_vals, p_high))

    vmin = max(min_d, vmin)
    vmax = min(max_d, max(vmax, vmin + 1e-3))
    return vmin, vmax


def make_comparison_figure(
    title: str,
    rgb_img: np.ndarray | None,
    model_maps: list[tuple[str, np.ndarray, np.ndarray]],
    gt_map: tuple[np.ndarray, np.ndarray] | None,
    vmin: float,
    vmax: float,
    cmap_name: str,
    crop_to_roi: tuple[int, int, int, int] | None,
    out_path: Path,
) -> None:
    panels: list[tuple[str, np.ndarray, str, float, float]] = []

    if rgb_img is not None:
        img_show = rgb_img
        if crop_to_roi is not None:
            r0, r1, c0, c1 = crop_to_roi
            img_show = img_show[r0:r1, c0:c1]
        panels.append(("Wejście (RGB)", img_show, "", 0.0, 1.0))

    for label, arr, valid in model_maps:
        masked = np.ma.masked_where(~valid, arr)
        if crop_to_roi is not None:
            r0, r1, c0, c1 = crop_to_roi
            masked = masked[r0:r1, c0:c1]
        panels.append((label, masked, cmap_name, vmin, vmax))

    if gt_map is not None:
        gt_arr, gt_valid = gt_map
        gt_masked = np.ma.masked_where(~gt_valid, gt_arr)
        if crop_to_roi is not None:
            r0, r1, c0, c1 = crop_to_roi
            gt_masked = gt_masked[r0:r1, c0:c1]
        panels.append(("Ground Truth", gt_masked, cmap_name, vmin, vmax))

    n_panels = len(panels)
    cols = min(3, n_panels)
    rows = int(np.ceil(n_panels / cols))

    cmap = plt.get_cmap(cmap_name).copy()
    cmap.set_bad(color="#1e1e1e")

    fig, axes = plt.subplots(rows, cols, figsize=(5.2 * cols, 4.2 * rows), squeeze=False)
    fig.suptitle(title, fontsize=13, fontweight="bold")

    depth_im = None
    for idx in range(rows * cols):
        ax = axes[idx // cols][idx % cols]
        if idx >= n_panels:
            ax.axis("off")
            continue

        label, data, panel_cmap, p_min, p_max = panels[idx]
        if panel_cmap:
            im = ax.imshow(data, cmap=cmap, vmin=p_min, vmax=p_max)
            depth_im = im
        else:
            ax.imshow(data)

        ax.set_title(label, fontsize=11)
        ax.set_xticks([])
        ax.set_yticks([])

    if depth_im is not None:
        cbar_ax = fig.add_axes([0.92, 0.14, 0.018, 0.72])
        cbar = fig.colorbar(depth_im, cax=cbar_ax)
        cbar.set_label("Głębia [m]", fontsize=10)
        fig.subplots_adjust(left=0.03, right=0.90, top=0.88, bottom=0.05, wspace=0.12, hspace=0.22)
    else:
        fig.tight_layout(rect=[0, 0, 1, 0.94])

    out_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(out_path, dpi=180)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Porównanie map głębi w kolorach dla 4 modeli MDE.")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    parser.add_argument("--seq", default=None, help="Wybrana sekwencja (domyślnie pierwsza z config.yaml)")
    parser.add_argument("--limit", type=int, default=5, help="Liczba klatek do porównania (domyślnie 5)")
    parser.add_argument("--frame-step", type=int, default=1, help="Co która klatka")
    parser.add_argument("--cmap", default="turbo", help="Colormap matplotlib (np. turbo, magma, viridis, plasma)")
    parser.add_argument("--vmin", type=float, default=None, help="Dolna granica wspólnej skali [m]")
    parser.add_argument("--vmax", type=float, default=None, help="Górna granica wspólnej skali [m]")
    parser.add_argument("--no-rgb", action="store_true", help="Nie dołączaj zdjęcia wejściowego RGB")
    parser.add_argument("--with-gt", action="store_true", help="Dołącz również mapę GT (jeśli istnieje)")
    parser.add_argument("--crop-roi", action="store_true", help="Przytnij wykres do roi_rows i roi_cols z config.yaml")
    args = parser.parse_args()

    cfg = load_config(args.config)
    min_d = float(cfg["evaluation"]["min_depth_m"])
    max_d = float(cfg["evaluation"]["max_depth_m"])
    roi_rows = cfg.get("inference", {}).get("roi_rows")
    roi_cols = cfg.get("inference", {}).get("roi_cols")
    crop_box = None
    if args.crop_roi and roi_rows and roi_cols and len(roi_rows) == 2 and len(roi_cols) == 2:
        crop_box = (int(roi_rows[0]), int(roi_rows[1]), int(roi_cols[0]), int(roi_cols[1]))

    seq = args.seq or cfg["sequences"][0]
    fp = cfg["file_patterns"]
    img_dir = Path(cfg["paths"]["images_root"]) / seq
    depth_root = Path(cfg["paths"]["outputs_depth_dir"])
    gt_dir = Path(cfg["paths"]["gt_depth_root"]) / seq
    out_dir = Path(cfg["paths"]["results_dir"]) / "figures" / "depth_comparison" / seq

    ref_images = get_left_images(img_dir, prefix=fp["left_prefix"], ext=fp["image_ext"])
    if not ref_images:
        raise FileNotFoundError(f"Brak obrazów wejściowych w {img_dir}")

    ref_images = ref_images[:: args.frame_step][: args.limit]
    gt_index = build_gt_index(gt_dir) if (args.with_gt and gt_dir.exists()) else {}

    saved = 0
    for img_path in ref_images:
        stem = img_path.stem
        ts = extract_timestamp(img_path)

        rgb = None
        ref_shape = None
        if not args.no_rgb:
            bgr = cv2.imread(str(img_path), cv2.IMREAD_COLOR)
            if bgr is not None:
                rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                ref_shape = rgb.shape[:2]

        model_entries: list[tuple[str, np.ndarray, np.ndarray]] = []
        for model_key in args.models:
            m_dir = depth_root / model_key / seq
            if not m_dir.exists():
                print(f"[{stem}] Pominięto {model_key} — brak katalogu {m_dir}")
                continue
            d_path = find_depth_file(m_dir, stem, ts)
            if d_path is None:
                print(f"[{stem}] Pominięto {model_key} — brak mapy głębi")
                continue

            raw_depth = read_depth_map(d_path)
            if ref_shape is None:
                ref_shape = raw_depth.shape[:2]
            arr, valid = prepare_valid_depth(
                raw_depth,
                min_d=min_d,
                max_d=max_d,
                target_shape=ref_shape,
                roi_rows=roi_rows,
                roi_cols=roi_cols,
            )
            label = MODEL_LABELS.get(model_key.lower(), model_key)
            model_entries.append((label, arr, valid))

        if not model_entries:
            print(f"[{stem}] Brak dostępnych map dla żadnego z modeli — pomijam klatkę.")
            continue

        gt_entry = None
        if args.with_gt and ts is not None and ts in gt_index:
            gt_raw = read_depth_map(gt_index[ts])
            gt_arr, gt_valid = prepare_valid_depth(
                gt_raw,
                min_d=min_d,
                max_d=max_d,
                target_shape=ref_shape,
                roi_rows=roi_rows,
                roi_cols=roi_cols,
            )
            gt_entry = (gt_arr, gt_valid)

        pool = list(model_entries)
        if gt_entry is not None:
            pool.append(("Ground Truth", gt_entry[0], gt_entry[1]))

        vmin, vmax = compute_shared_range(
            pool,
            min_d=min_d,
            max_d=max_d,
            fixed_vmin=args.vmin,
            fixed_vmax=args.vmax,
        )

        out_file = out_dir / f"{stem}_4models.png"
        make_comparison_figure(
            title=f"Porównanie map głębi | {seq} | {stem} (skala: {vmin:.2f}–{vmax:.2f} m)",
            rgb_img=rgb,
            model_maps=model_entries,
            gt_map=gt_entry,
            vmin=vmin,
            vmax=vmax,
            cmap_name=args.cmap,
            crop_to_roi=crop_box,
            out_path=out_file,
        )
        saved += 1
        print(f"Zapisano: {out_file}")

    print(f"\nGotowe. Wygenerowano {saved} plansz porównawczych w: {out_dir}")


if __name__ == "__main__":
    main()