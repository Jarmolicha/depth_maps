import re
from pathlib import Path
from typing import Dict, List, Optional

import cv2
import numpy as np
import tifffile
import yaml

TIMESTAMP_RE = re.compile(r"\d+_\d+")


def load_config(config_path: str = "config.yaml") -> dict:
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def extract_timestamp(path: Path) -> str:
    match = TIMESTAMP_RE.search(path.stem)
    return match.group(0) if match else path.stem


def get_left_images(seq_dir: Path, prefix: str = "left_", ext: str = ".png") -> List[Path]:
    return sorted(seq_dir.glob(f"{prefix}*{ext}"))


def build_gt_index(gt_seq_dir: Path) -> Dict[str, Path]:
    """Indeksuje mapy GT w folderze sekwencji po znaczniku czasu."""
    index: Dict[str, Path] = {}
    if not gt_seq_dir.exists():
        return index
    valid_exts = {".tif", ".tiff", ".npy", ".png"}
    for path in sorted(gt_seq_dir.rglob("*")):
        if path.is_file() and path.suffix.lower() in valid_exts:
            ts = extract_timestamp(path)
            index[ts] = path
    return index


def read_depth_map(path: Path) -> np.ndarray:
    ext = path.suffix.lower()
    if ext in {".tif", ".tiff"}:
        depth = tifffile.imread(str(path))
    elif ext == ".npy":
        depth = np.load(str(path))
    else:
        depth = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    return np.squeeze(depth).astype(np.float32)


def save_depth_map(path: Path, depth: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tifffile.imwrite(str(path), depth.astype(np.float32))