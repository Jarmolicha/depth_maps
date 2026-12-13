"""Mapy głębi metodą SGBM (OpenCV) z pary stereo -> outputs/depth_maps/sgbm/<sekwencja>/left_<timestamp>.tiff."""
import argparse
import sys
from pathlib import Path

import cv2
import numpy as np
from tqdm import tqdm

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from src.io_utils import get_left_images, load_config, save_depth_map
from src.stereo import auto_num_disparities, load_stereo_params, make_sgbm, stereo_depth


def get_stereo_params(cfg: dict, args) -> dict:
    """Parametry kamery: z pliku YAML, a wartości z linii poleceń / config.yaml mają pierwszeństwo."""
    cam = {"fx": None, "baseline": None, "cx": None, "cx_right": None}
    cam_path = Path(cfg["paths"]["camera_params"])
    need_file = args.fx is None or (args.baseline is None and cfg["sgbm"].get("baseline_m") is None)
    if need_file:
        if not cam_path.exists():
            raise FileNotFoundError(f"Brak pliku kamery: {cam_path} (albo podaj --fx i --baseline)")
        cam.update(load_stereo_params(cam_path))

    if args.fx is not None:
        cam["fx"] = args.fx
    baseline = args.baseline if args.baseline is not None else cfg["sgbm"].get("baseline_m")
    if baseline is not None:
        cam["baseline"] = float(baseline)
    return cam


def main() -> None:
    parser = argparse.ArgumentParser(description="Mapy głębi metodą SGBM z pary stereo.")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--seq", default=None, help="Opcjonalnie: nazwa jednej sekwencji")
    parser.add_argument("--limit", type=int, default=None, help="Maks. liczba zdjęć na sekwencję")
    parser.add_argument("--fx", type=float, default=None, help="Ogniskowa [px] (nadpisuje YAML)")
    parser.add_argument("--baseline", type=float, default=None, help="Baza stereo [m] (nadpisuje YAML)")
    parser.add_argument("--num-disparities", type=int, default=None, help="Liczba paralaks (wielokrotność 16)")
    parser.add_argument("--mode", default=None, help="Tryb SGBM: sgbm | sgbm_3way | hh | hh4")
    parser.add_argument("--method-name", default="sgbm", help="Nazwa folderu wynikowego w outputs/depth_maps")
    args = parser.parse_args()

    cfg = load_config(args.config)
    sg_cfg = dict(cfg["sgbm"])
    if args.mode:
        sg_cfg["mode"] = args.mode
    min_d = float(cfg["evaluation"]["min_depth_m"])
    max_d = float(cfg["evaluation"]["max_depth_m"])
    min_disp = int(sg_cfg.get("min_disparity", 0))

    cam = get_stereo_params(cfg, args)
    if cam["fx"] is None or cam["baseline"] is None:
        raise ValueError("Brak ogniskowej lub bazy stereo - podaj je w YAML, w config.yaml (sgbm.baseline_m) albo flagami.")
    doffs = sg_cfg.get("doffs_px")
    if doffs is None:
        doffs = (cam["cx"] - cam["cx_right"]) if (cam.get("cx") is not None and cam.get("cx_right") is not None) else 0.0

    num_cfg = args.num_disparities or sg_cfg.get("num_disparities", "auto")
    if str(num_cfg) == "auto":
        num_disp = auto_num_disparities(cam["fx"], cam["baseline"], min_d, min_disp,
                                        int(sg_cfg.get("max_num_disparities", 256)))
    else:
        num_disp = int(num_cfg)
    if num_disp % 16:
        raise ValueError(f"num_disparities musi być podzielne przez 16 (jest {num_disp})")

    roi_rows = cfg["inference"].get("roi_rows")
    roi_cols = cfg["inference"].get("roi_cols")
    roi = (roi_rows[0], roi_rows[1], roi_cols[0], roi_cols[1]) if roi_rows and roi_cols else None
    if roi and (roi[3] - roi[2]) <= num_disp:
        raise ValueError(f"ROI (szerokość {roi[3] - roi[2]} px) jest węższe niż liczba paralaks {num_disp}")

    sgbm = make_sgbm(sg_cfg, num_disp)
    print(f"SGBM: tryb={sg_cfg.get('mode', 'sgbm_3way')}, blok={sg_cfg.get('block_size', 3)}, "
          f"paralaksy={min_disp}..{min_disp + num_disp}, ROI={roi}")
    print(f"Kamera: fx={cam['fx']:.2f} px, baza={cam['baseline']:.4f} m, doffs={doffs:.2f} px | głębia {min_d}-{max_d} m")

    fp = cfg["file_patterns"]
    sequences = [args.seq] if args.seq else cfg["sequences"]
    for seq in sequences:
        img_dir = Path(cfg["paths"]["images_root"]) / seq
        out_dir = Path(cfg["paths"]["outputs_depth_dir"]) / args.method_name / seq
        images = get_left_images(img_dir, prefix=fp["left_prefix"], ext=fp["image_ext"])
        if args.limit:
            images = images[: args.limit]
        print(f"\nSekwencja {seq}: {len(images)} zdjęć")

        for idx, left_path in enumerate(tqdm(images, desc=f"{args.method_name}/{seq}")):
            right_path = left_path.with_name(fp["right_prefix"] + left_path.name[len(fp["left_prefix"]):])
            left = cv2.imread(str(left_path), cv2.IMREAD_GRAYSCALE)
            right = cv2.imread(str(right_path), cv2.IMREAD_GRAYSCALE)
            if left is None or right is None or left.shape != right.shape:
                print(f"[POMINIĘTO] Brak lub niezgodna para stereo: {left_path.name}")
                continue

            depth = stereo_depth(left, right, sgbm, cam["fx"], cam["baseline"], min_disp, doffs, min_d, max_d, roi)
            save_depth_map(out_dir / f"{left_path.stem}.tiff", depth)

            if idx == 0:
                r0, r1, c0, c1 = roi if roi else (0, depth.shape[0], 0, depth.shape[1])
                valid = depth[r0:r1, c0:c1]
                valid = valid[valid > 0]
                share = valid.size / ((r1 - r0) * (c1 - c0))
                if valid.size:
                    print(f"  Podgląd 1. mapy: poprawnych pikseli w ROI = {share:.1%}, "
                          f"min={valid.min():.2f} m, mediana={np.median(valid):.2f} m, max={valid.max():.2f} m")
                else:
                    print("  Podgląd 1. mapy: brak poprawnych pikseli - sprawdź bazę, ogniskową i num_disparities")


if __name__ == "__main__":
    main()
