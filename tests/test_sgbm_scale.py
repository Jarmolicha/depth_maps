import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.scale import apply_linear, fit_linear_robust, reference_mask
from src.stereo import (auto_num_disparities, compute_disparity, disparity_to_depth, load_stereo_params,
                        make_sgbm, stereo_depth)


def test_disparity_to_depth_formula_and_invalid():
    disp = np.array([[50.0, 25.0, np.nan, 0.0, 400.0]], dtype=np.float32)
    z = disparity_to_depth(disp, fx=500.0, baseline=0.1, min_depth=0.4, max_depth=7.0)
    # Z = 500 * 0.1 / d
    assert z[0, 0] == pytest.approx(1.0)
    assert z[0, 1] == pytest.approx(2.0)
    assert z[0, 2] == 0.0 and z[0, 3] == 0.0   # NaN i paralaksa 0
    assert z[0, 4] == 0.0                      # 0.125 m < min_depth


def test_disparity_to_depth_with_doffs():
    z = disparity_to_depth(np.array([[30.0]], dtype=np.float32), fx=500.0, baseline=0.1, doffs=10.0)
    assert z[0, 0] == pytest.approx(500 * 0.1 / 20.0)


def test_auto_num_disparities():
    assert auto_num_disparities(fx=600.0, baseline=0.1, min_depth=0.4) == 160   # 150 -> 160
    assert auto_num_disparities(fx=2000.0, baseline=0.5, min_depth=0.4, max_value=256) == 256
    assert auto_num_disparities(fx=10.0, baseline=0.01, min_depth=7.0) == 16


def _textured(h, w, seed=0):
    rng = np.random.default_rng(seed)
    img = rng.normal(128, 60, (h, w)).astype(np.float32)
    img = cv2.GaussianBlur(img, (0, 0), 1.5)
    img = cv2.normalize(img, None, 0, 255, cv2.NORM_MINMAX)
    return img.astype(np.uint8)


def _stereo_pair(depth_col, fx, baseline):
    """Lewe zdjęcie z losową teksturą i prawe powstałe przez przesunięcie o paralaksę f*B/Z."""
    h, w = depth_col.shape
    left = _textured(h, w)
    disp = fx * baseline / depth_col
    xs, ys = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    right = cv2.remap(left, xs + disp.astype(np.float32), ys, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return left, right


def test_stereo_depth_recovers_planar_scene():
    fx, baseline = 500.0, 0.1
    h, w = 240, 480
    # trzy płaskie fragmenty sceny (1,5 m, 2,2 m, 3 m); generator pary jest dokładny dla stałej paralaksy
    depth_true = np.empty((h, w), dtype=np.float32)
    depth_true[:, : w // 3], depth_true[:, w // 3: 2 * w // 3], depth_true[:, 2 * w // 3:] = 1.5, 2.2, 3.0
    left, right = _stereo_pair(depth_true, fx, baseline)

    num_disp = auto_num_disparities(fx, baseline, 1.0)
    cfg = {"block_size": 5, "uniqueness_ratio": 10, "speckle_window_size": 100, "speckle_range": 2, "mode": "sgbm_3way"}
    depth = stereo_depth(left, right, make_sgbm(cfg, num_disp), fx, baseline, min_depth=0.4, max_depth=7.0)

    valid = depth > 0
    assert valid.mean() > 0.3
    rel_err = np.abs(depth[valid] - depth_true[valid]) / depth_true[valid]
    assert np.median(rel_err) < 0.02


def test_stereo_depth_roi_pastes_into_full_frame():
    fx, baseline = 500.0, 0.1
    depth_true = np.full((200, 400), 2.0, dtype=np.float32)
    left, right = _stereo_pair(depth_true, fx, baseline)
    cfg = {"block_size": 5, "uniqueness_ratio": 10, "mode": "sgbm_3way"}
    roi = (20, 180, 60, 380)
    depth = stereo_depth(left, right, make_sgbm(cfg, 48), fx, baseline, roi=roi)
    assert depth.shape == left.shape
    assert not depth[:20].any() and not depth[:, :60].any() and not depth[180:].any() and not depth[:, 380:].any()
    assert (depth[20:180, 60:380] > 0).mean() > 0.3


def test_compute_disparity_marks_invalid_as_nan():
    left = np.full((60, 120), 100, dtype=np.uint8)   # jednolity obraz: brak tekstury, brak dopasowań
    sgbm = make_sgbm({"block_size": 5, "uniqueness_ratio": 30}, 32)
    disp = compute_disparity(sgbm, left, left.copy())
    assert disp.dtype == np.float32 and np.isnan(disp).any()


def test_fit_linear_robust_recovers_scale_with_outliers():
    rng = np.random.default_rng(1)
    gt = rng.uniform(0.5, 6.0, 20000)
    pred = 1.77 * gt + rng.normal(0, 0.02, gt.size)          # sieć zawyża ~1,77x
    ref = gt + rng.normal(0, 0.03, gt.size)
    bad = rng.random(gt.size) < 0.25                          # 25% błędnych dopasowań SGBM
    ref[bad] = rng.uniform(0.4, 7.0, bad.sum())
    fit = fit_linear_robust(pred, ref)
    assert fit["slope"] == pytest.approx(1 / 1.77, abs=0.01)
    assert abs(fit["intercept"]) < 0.05
    assert fit["n_inliers"] > 0.6 * gt.size


def test_fit_linear_robust_too_few_points():
    assert fit_linear_robust(np.arange(1, 5.0), np.arange(1, 5.0)) is None


def test_apply_linear_keeps_zeros_and_clips():
    depth = np.array([[0.0, 2.0, np.nan, 1.0]], dtype=np.float32)
    out = apply_linear(depth, slope=0.5, intercept=-0.6)
    assert out.tolist() == [[0.0, pytest.approx(0.4), 0.0, 0.0]]   # 0.5*1-0.6 < 0 -> 0


def test_reference_mask():
    pred = np.array([1.0, 0.0, 2.0, 3.0])
    ref = np.array([1.0, 1.0, 0.0, 9.0])
    assert reference_mask(pred, ref, 0.4, 7.0).tolist() == [True, False, False, False]


def _write(path, text):
    path.write_text(text, encoding="utf-8")
    return path


def test_load_stereo_params_explicit_keys(tmp_path):
    p = _write(tmp_path / "cam.yaml", "fx: 640.0\nfy: 641.0\ncx: 600.5\ncy: 450.0\nbaseline: 0.12\n")
    cam = load_stereo_params(p)
    assert (cam["fx"], cam["fy"], cam["cx"], cam["baseline"]) == (640.0, 641.0, 600.5, 0.12)
    assert cam["cx_right"] is None


def test_load_stereo_params_matrices_and_transform(tmp_path):
    p = _write(tmp_path / "cam.yaml", """
camera_matrix_left:
  data: [700.0, 0, 610.0, 0, 701.0, 460.0, 0, 0, 1]
camera_matrix_right:
  data: [700.0, 0, 608.0, 0, 701.0, 460.0, 0, 0, 1]
right_to_left_transformation_matrix:
  data: [1, 0, 0, 0.15, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
""")
    cam = load_stereo_params(p)
    assert (cam["fx"], cam["fy"], cam["cx"], cam["cy"], cam["cx_right"]) == (700.0, 701.0, 610.0, 460.0, 608.0)
    assert cam["baseline"] == pytest.approx(0.15)


def test_load_stereo_params_projection_matrix(tmp_path):
    p = _write(tmp_path / "cam.yaml", """
P_left: [500.0, 0, 320.0, 0, 0, 500.0, 240.0, 0, 0, 0, 1, 0]
P_right: [500.0, 0, 320.0, -50.0, 0, 500.0, 240.0, 0, 0, 0, 1, 0]
""")
    cam = load_stereo_params(p)
    assert cam["fx"] == 500.0 and cam["baseline"] == pytest.approx(0.1)


def test_load_stereo_params_missing_baseline_gives_helpful_error(tmp_path):
    p = _write(tmp_path / "cam.yaml", "fx: 500.0\ncy: 10\n")
    with pytest.raises(ValueError, match="--baseline"):
        load_stereo_params(p)
