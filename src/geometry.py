"""Parametry kamery i przeliczenie mapy głębi na chmurę punktów (układ kamery)."""
import re
from pathlib import Path
from typing import Optional

import numpy as np
import yaml

# Możliwe nazwy kluczy w plikach YAML kamery (OpenCV, ORB-SLAM3, zwykłe klucze)
KEY_ALIASES = {
    "fx": ["fx", "f_x", "focal_x", "focal_length_x"],
    "fy": ["fy", "f_y", "focal_y", "focal_length_y"],
    "cx": ["cx", "c_x", "principal_x", "ppx"],
    "cy": ["cy", "c_y", "principal_y", "ppy"],
    "f": ["f", "focal_length", "camera_constant", "focal"],
    "width": ["width", "image_width", "cols"],
    "height": ["height", "image_height", "rows"],
}
MATRIX_KEYS = ["k", "camera_matrix", "cameramatrix", "intrinsics", "k1", "p1", "projection_matrix", "p"]


def _read_yaml_text(path: Path) -> dict:
    """Wczytuje YAML, również w formacie OpenCV (%YAML:1.0 i tagi !!opencv-matrix)."""
    text = Path(path).read_text(encoding="utf-8", errors="ignore")
    text = re.sub(r"^%YAML.*$", "", text, flags=re.MULTILINE)
    text = re.sub(r"!!opencv-matrix", "", text)
    data = yaml.safe_load(text)
    return data if isinstance(data, dict) else {}


def _flatten(d: dict, prefix: str = "") -> dict:
    """Spłaszcza zagnieżdżony słownik do kluczy typu 'camera.fx' (małe litery)."""
    out = {}
    for key, value in d.items():
        name = f"{prefix}{str(key).lower()}"
        if isinstance(value, dict) and "data" not in value:
            out.update(_flatten(value, name + "."))
        else:
            out[name] = value
    return out


def _matches(key: str, alias: str) -> bool:
    # np. "fx", "camera1.fx", "left.fx"
    return key == alias or key.endswith("." + alias)


def _find(flat: dict, aliases: list) -> Optional[float]:
    for alias in aliases:
        for key, value in flat.items():
            if _matches(key, alias):
                if isinstance(value, (list, tuple)) and value:
                    value = value[0]
                try:
                    return float(value)
                except (TypeError, ValueError):
                    continue
    return None


def _find_matrix(flat: dict) -> Optional[np.ndarray]:
    """Szuka macierzy kamery 3x3 (K) lub projekcji 3x4 (P)."""
    for alias in MATRIX_KEYS:
        for key, value in flat.items():
            if _matches(key, alias):
                data = value.get("data") if isinstance(value, dict) else value
                try:
                    arr = np.asarray(data, dtype=np.float64).ravel()
                except (TypeError, ValueError):
                    continue
                if arr.size == 9:
                    return arr.reshape(3, 3)
                if arr.size == 12:
                    return arr.reshape(3, 4)[:, :3]
    return None


def load_camera_params(path: Path) -> dict:
    """Zwraca słownik z fx, fy, cx, cy (cx/cy mogą być None -> środek obrazu)."""
    flat = _flatten(_read_yaml_text(path))

    params = {name: _find(flat, aliases) for name, aliases in KEY_ALIASES.items()}

    K = _find_matrix(flat)
    if K is not None:
        params["fx"] = params["fx"] or float(K[0, 0])
        params["fy"] = params["fy"] or float(K[1, 1])
        params["cx"] = params["cx"] or float(K[0, 2])
        params["cy"] = params["cy"] or float(K[1, 2])

    params["fx"] = params["fx"] or params["f"]
    params["fy"] = params["fy"] or params["fx"]
    if params["fx"] is None:
        raise ValueError(
            f"Nie znaleziono ogniskowej w {path}. Klucze w pliku: {sorted(flat)}. "
            "Podaj ją ręcznie flagą --fx (i ewentualnie --fy --cx --cy)."
        )
    return {k: params[k] for k in ("fx", "fy", "cx", "cy", "width", "height")}


def depth_to_points(
    depth: np.ndarray,
    fx: float,
    fy: float,
    cx: Optional[float] = None,
    cy: Optional[float] = None,
    min_depth: float = 0.0,
    max_depth: float = np.inf,
    step: int = 1,
) -> tuple[np.ndarray, tuple[np.ndarray, np.ndarray]]:
    """Mapa głębi -> punkty XYZ w układzie kamery (X w prawo, Y w dół, Z do przodu).

    Wzory ze slajdu 10:  X = x * d / f,  Y = y * d / f,  Z = d,
    gdzie x, y to współrzędne obrazowe względem środka zdjęcia.
    Bez cx/cy przyjmujemy środek obrazu: x = c - W/2 + 0.5, y = r - H/2 + 0.5.

    Zwraca (punkty Nx3, (wiersze, kolumny) pikseli) - indeksy służą do pobrania kolorów.
    """
    h, w = depth.shape
    if cx is None:
        cx = w / 2.0 - 0.5
    if cy is None:
        cy = h / 2.0 - 0.5

    rows, cols = np.mgrid[0:h:step, 0:w:step]
    d = depth[rows, cols]
    mask = np.isfinite(d) & (d > min_depth) & (d < max_depth)

    rows, cols, d = rows[mask], cols[mask], d[mask].astype(np.float64)
    x = cols - cx
    y = rows - cy
    points = np.column_stack([x * d / fx, y * d / fy, d]).astype(np.float32)
    return points, (rows, cols)


def save_ply(path: Path, points: np.ndarray, colors: Optional[np.ndarray] = None) -> None:
    """Zapis chmury do binarnego PLY (do otwarcia np. w CloudCompare)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    n = len(points)

    header = ["ply", "format binary_little_endian 1.0", f"element vertex {n}",
              "property float x", "property float y", "property float z"]
    fields = [("x", "<f4"), ("y", "<f4"), ("z", "<f4")]
    if colors is not None:
        header += ["property uchar red", "property uchar green", "property uchar blue"]
        fields += [("red", "u1"), ("green", "u1"), ("blue", "u1")]
    header.append("end_header")

    vertices = np.empty(n, dtype=fields)
    vertices["x"], vertices["y"], vertices["z"] = points[:, 0], points[:, 1], points[:, 2]
    if colors is not None:
        vertices["red"], vertices["green"], vertices["blue"] = colors[:, 0], colors[:, 1], colors[:, 2]

    with open(path, "wb") as f:
        f.write(("\n".join(header) + "\n").encode("ascii"))
        f.write(vertices.tobytes())
