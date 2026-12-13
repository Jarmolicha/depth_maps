"""Generowanie chmur punktów (.ply) z map głębi w układzie kamery.

Przykład:
    python scripts/02_point_clouds.py --method unidepth --limit 5
"""
import argparse
import sys
from pathlib import Path

import cv2
from tqdm import tqdm

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from src.geometry import depth_to_points, load_camera_params, save_ply
from src.io_utils import load_config, read_depth_map


def get_intrinsics(cfg: dict, args) -> dict:
    cam = {"fx": None, "fy": None, "cx": None, "cy": None}
    cam_path = Path(cfg["paths"]["camera_params"])
    if args.fx is None:
        if not cam_path.exists():
            raise FileNotFoundError(f"Brak pliku kamery: {cam_path} (albo podaj --fx)")
        cam.update(load_camera_params(cam_path))

    # wartości z linii poleceń mają pierwszeństwo
    for key in ("fx", "fy", "cx", "cy"):
        if getattr(args, key) is not None:
            cam[key] = getattr(args, key)
    cam["fy"] = cam["fy"] or cam["fx"]
    return cam


def main() -> None:
    parser = argparse.ArgumentParser(description="Mapy głębi -> chmury punktów (.ply).")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--method", default="unidepth", help="Folder w outputs/depth_maps")
    parser.add_argument("--seq", default=None, help="Opcjonalnie: jedna sekwencja")
    parser.add_argument("--limit", type=int, default=None, help="Maks. liczba map na sekwencję")
    parser.add_argument("--frame-step", type=int, default=None, help="Co która klatka")
    parser.add_argument("--pixel-step", type=int, default=None, help="Co który piksel (rozrzedzenie)")
    parser.add_argument("--no-color", action="store_true", help="Bez kolorów z lewego zdjęcia")
    parser.add_argument("--fx", type=float, default=None)
    parser.add_argument("--fy", type=float, default=None)
    parser.add_argument("--cx", type=float, default=None)
    parser.add_argument("--cy", type=float, default=None)
    args = parser.parse_args()

    cfg = load_config(args.config)
    pc_cfg = cfg.get("point_clouds", {})
    frame_step = args.frame_step or pc_cfg.get("frame_step", 1)
    pixel_step = args.pixel_step or pc_cfg.get("pixel_step", 1)
    min_d = float(pc_cfg.get("min_depth_m", cfg["evaluation"]["min_depth_m"]))
    max_d = float(pc_cfg.get("max_depth_m", cfg["evaluation"]["max_depth_m"]))

    cam = get_intrinsics(cfg, args)
    print(f"Kamera: fx={cam['fx']}, fy={cam['fy']}, cx={cam['cx']}, cy={cam['cy']} "
          f"(None = środek obrazu)")
    print(f"Metoda: {args.method} | głębia {min_d}-{max_d} m | co {frame_step}. klatka, co {pixel_step}. piksel")

    sequences = [args.seq] if args.seq else cfg["sequences"]
    total = 0
    for seq in sequences:
        depth_dir = Path(cfg["paths"]["outputs_depth_dir"]) / args.method / seq
        img_dir = Path(cfg["paths"]["images_root"]) / seq
        out_dir = Path(cfg["paths"]["outputs_clouds_dir"]) / args.method / seq

        depth_files = sorted(depth_dir.glob("*.tif*"))[::frame_step]
        if args.limit:
            depth_files = depth_files[: args.limit]
        if not depth_files:
            print(f"[{seq}] Brak map głębi w {depth_dir} - pomijam")
            continue

        for depth_path in tqdm(depth_files, desc=f"{args.method}/{seq}"):
            depth = read_depth_map(depth_path)
            points, (rows, cols) = depth_to_points(
                depth, cam["fx"], cam["fy"], cam["cx"], cam["cy"],
                min_depth=min_d, max_depth=max_d, step=pixel_step,
            )

            colors = None
            if not args.no_color:
                img_path = img_dir / f"{depth_path.stem}{cfg['file_patterns']['image_ext']}"
                img = cv2.imread(str(img_path), cv2.IMREAD_COLOR)
                if img is not None and img.shape[:2] == depth.shape:
                    colors = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)[rows, cols]

            save_ply(out_dir / f"{depth_path.stem}.ply", points, colors)
            total += 1

    print(f"\nZapisano {total} chmur w {Path(cfg['paths']['outputs_clouds_dir']) / args.method}")


if __name__ == "__main__":
    main()
