import argparse
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort
from tqdm import tqdm
import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from src.io_utils import get_left_images, load_config, save_depth_map

IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)

METRIC3D_CANONICAL_FOCAL = 1000.0


def load_fx_from_yaml(cam_path: Path) -> float:
    with open(cam_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    for key in ("Camera1.fx", "fx", "Camera2.fx"):
        if key in data and data[key] is not None:
            return float(data[key])
    raise KeyError(f"Nie znaleziono Camera1.fx w {cam_path}")


def preprocess_metric3d(img_rgb: np.ndarray, input_meta) -> tuple[np.ndarray, dict]:
    shape = input_meta.shape
    if len(shape) == 4 and isinstance(shape[2], int) and isinstance(shape[3], int):
        target_h, target_w = shape[2], shape[3]
    else:
        target_h, target_w = 544, 1216

    src_h, src_w = img_rgb.shape[:2]
    scale = min(target_h / src_h, target_w / src_w)
    resized_w = max(1, int(round(src_w * scale)))
    resized_h = max(1, int(round(src_h * scale)))

    resized = cv2.resize(img_rgb, (resized_w, resized_h), interpolation=cv2.INTER_CUBIC)
    padded = cv2.copyMakeBorder(
        resized,
        top=0,
        bottom=target_h - resized_h,
        left=0,
        right=target_w - resized_w,
        borderType=cv2.BORDER_CONSTANT,
        value=(0, 0, 0),
    )

    arr = padded.astype(np.float32) / 255.0
    arr = (arr - IMAGENET_MEAN) / IMAGENET_STD
    tensor = arr.transpose(2, 0, 1)[None, ...]
    if "float16" in input_meta.type:
        tensor = tensor.astype(np.float16)

    meta = {
        "scale": scale,
        "resized_h": resized_h,
        "resized_w": resized_w,
        "target_h": target_h,
        "target_w": target_w,
    }
    return tensor, meta


def preprocess(img_rgb: np.ndarray, model_key: str, input_meta) -> np.ndarray:
    name = model_key.lower()
    shape = input_meta.shape

    if "depth_pro" in name:
        target_h, target_w = 1536, 1536
        resized = cv2.resize(img_rgb, (target_w, target_h), interpolation=cv2.INTER_LINEAR)
        arr = (resized.astype(np.float32) / 255.0 - 0.5) / 0.5
    else:
        if "depth_anything" in name:
            target_h, target_w = 518, 518
        elif len(shape) == 4 and isinstance(shape[2], int) and isinstance(shape[3], int):
            target_h, target_w = shape[2], shape[3]
        else:
            target_h, target_w = img_rgb.shape[:2]

        resized = cv2.resize(img_rgb, (target_w, target_h), interpolation=cv2.INTER_CUBIC)
        arr = resized.astype(np.float32) / 255.0
        arr = (arr - IMAGENET_MEAN) / IMAGENET_STD

    tensor = arr.transpose(2, 0, 1)[None, ...]
    if "float16" in input_meta.type:
        return tensor.astype(np.float16)
    return tensor.astype(np.float32)


def extract_depth_2d(raw_out: np.ndarray, model_key: str) -> np.ndarray:
    arr = np.squeeze(raw_out).astype(np.float32)
    if "unidepth" in model_key.lower():
        if arr.ndim == 3 and arr.shape[0] == 3:
            return arr[2]
        if arr.ndim == 3 and arr.shape[-1] == 3:
            return arr[:, :, 2]
    while arr.ndim > 2:
        arr = arr[0]
    return arr


def main() -> None:
    parser = argparse.ArgumentParser(description="Inferencja modeli MDE (ONNX).")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--model", default="unidepth")
    parser.add_argument("--seq", default=None, help="Opcjonalnie: nazwa jednej sekwencji")
    parser.add_argument("--limit", type=int, default=None, help="Maks. liczba zdjęć na sekwencję")
    parser.add_argument("--frame-step", type=int, default=1,
                        help="Licz co N-tą klatkę każdej sekwencji (np. 5 = klatki 0,5,10,...); stosowane przed --skip-existing i --limit")
    parser.add_argument("--skip-existing", action="store_true",
                        help="Pomiń klatki, dla których mapa głębi już istnieje (wznawianie przerwanej pracy)")
    parser.add_argument("--max-seconds", type=float, default=None,
                        help="Zakończ po tylu sekundach (po dokończeniu bieżącej klatki)")
    args = parser.parse_args()
    started = time.time()

    cfg = load_config(args.config)
    model_path = Path(cfg["paths"]["models_dir"]) / cfg["models"][args.model]
    if not model_path.exists():
        raise FileNotFoundError(f"Nie znaleziono modelu: {model_path}")

    if cfg["inference"].get("use_gpu"):
        if hasattr(ort, "preload_dlls"):
            ort.preload_dlls()
        providers = ["CUDAExecutionProvider", "DmlExecutionProvider", "CPUExecutionProvider"]
    else:
        providers = ["CPUExecutionProvider"]

    metric3d_fx = None
    if args.model.lower() == "metric3d":
        cam_path = Path(cfg["paths"]["camera_params"])
        if not cam_path.exists():
            raise FileNotFoundError(f"Brak pliku kamery: {cam_path}")
        metric3d_fx = load_fx_from_yaml(cam_path)

    session = ort.InferenceSession(str(model_path), providers=providers)
    input_meta = session.get_inputs()[0]
    outputs = session.get_outputs()
    depth_out_idx = next((idx for idx, o in enumerate(outputs) if "depth" in o.name.lower()), 0)

    roi_rows = cfg["inference"].get("roi_rows")
    roi_cols = cfg["inference"].get("roi_cols")
    sequences = [args.seq] if args.seq else cfg["sequences"]
    fp = cfg["file_patterns"]

    print(f"Model: {model_path.name} | Provider: {session.get_providers()[0]} | ROI: rows={roi_rows}, cols={roi_cols}")
    print("Wejścia ONNX:", [(i.name, i.shape, i.type) for i in session.get_inputs()])
    print("Wyjścia ONNX:", [(o.name, o.shape, o.type) for o in outputs])

    for seq in sequences:
        img_dir = Path(cfg["paths"]["images_root"]) / seq
        out_dir = Path(cfg["paths"]["outputs_depth_dir"]) / args.model / seq
        images = get_left_images(img_dir, prefix=fp["left_prefix"], ext=fp["image_ext"])
        if args.frame_step and args.frame_step > 1:
            images = images[:: args.frame_step]
        if args.skip_existing:
            images = [p for p in images if not (out_dir / f"{p.stem}.tiff").exists()]
        if args.limit:
            images = images[: args.limit]

        print(f"\nSekwencja {seq}: {len(images)} zdjęć")
        for idx, img_path in enumerate(tqdm(images, desc=f"{args.model}/{seq}")):
            if args.max_seconds and time.time() - started > args.max_seconds:
                print(f"Limit czasu {args.max_seconds:.0f} s - kończę (uruchom ponownie z --skip-existing)")
                return
            img_bgr = cv2.imread(str(img_path), cv2.IMREAD_COLOR)
            if img_bgr is None:
                print(f"[POMINIĘTO] Nie można wczytać: {img_path}")
                continue

            orig_h, orig_w = img_bgr.shape[:2]
            img_rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)

            if roi_rows and roi_cols:
                r0, r1 = roi_rows
                c0, c1 = roi_cols
                crop_rgb = img_rgb[r0:r1, c0:c1, :]
            else:
                r0, r1, c0, c1 = 0, orig_h, 0, orig_w
                crop_rgb = img_rgb

            if args.model.lower() == "metric3d":
                tensor, m3d_meta = preprocess_metric3d(crop_rgb, input_meta)
                raw_out = session.run(None, {input_meta.name: tensor})[depth_out_idx]
                depth_pred = extract_depth_2d(raw_out, args.model)

                th, tw = m3d_meta["target_h"], m3d_meta["target_w"]
                if depth_pred.shape != (th, tw):
                    depth_pred = cv2.resize(depth_pred, (tw, th), interpolation=cv2.INTER_LINEAR)

                depth_unpadded = depth_pred[: m3d_meta["resized_h"], : m3d_meta["resized_w"]]
                roi_h, roi_w = crop_rgb.shape[:2]
                depth_roi = cv2.resize(depth_unpadded, (roi_w, roi_h), interpolation=cv2.INTER_LINEAR)
                depth_roi = depth_roi * ((metric3d_fx * m3d_meta["scale"]) / METRIC3D_CANONICAL_FOCAL)
            else:
                tensor = preprocess(crop_rgb, args.model, input_meta)
                raw_out = session.run(None, {input_meta.name: tensor})[depth_out_idx]
                depth_roi = extract_depth_2d(raw_out, args.model)

                roi_h, roi_w = crop_rgb.shape[:2]
                if depth_roi.shape != (roi_h, roi_w):
                    depth_roi = cv2.resize(depth_roi, (roi_w, roi_h), interpolation=cv2.INTER_LINEAR)

            depth_full = np.zeros((orig_h, orig_w), dtype=np.float32)
            depth_full[r0:r1, c0:c1] = depth_roi

            out_path = out_dir / f"{img_path.stem}.tiff"
            save_depth_map(out_path, depth_full)

            if idx == 0:
                valid = depth_roi[np.isfinite(depth_roi) & (depth_roi > 0)]
                if valid.size > 0:
                    print(
                        f"  Podgląd 1. mapy ({out_path.name}): kształt={depth_full.shape}, "
                        f"min={valid.min():.2f} m, mediana={np.median(valid):.2f} m, max={valid.max():.2f} m"
                    )


if __name__ == "__main__":
    main()