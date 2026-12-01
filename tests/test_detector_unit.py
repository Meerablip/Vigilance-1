"""Pure-function tests for app.services.vigil_detector (no model, no network)."""
import numpy as np
import pytest

from app.services import vigil_detector as vd
from app.services.vigil_detector import (
    box_in_polygon,
    calibrate_confidence,
    decode_detections,
    letterbox_image,
    run_nms,
    score_threat,
    threat_level_for_counts,
    unletterbox_boxes,
)


# ----------------------------------------------------------------------------- letterbox

def test_letterbox_landscape_pads_top_and_bottom():
    img = np.full((720, 1280, 3), 200, np.uint8)
    canvas, scale, pad = letterbox_image(img, (320, 320))
    assert canvas.shape == (320, 320, 3) and canvas.dtype == np.uint8
    assert scale == pytest.approx(0.25) and pad == (0, 70)
    assert (canvas[70:250] == 200).all()
    assert (canvas[:70] == 114).all() and (canvas[250:] == 114).all()


def test_letterbox_portrait_pads_left_and_right():
    img = np.full((400, 200, 3), 50, np.uint8)
    canvas, scale, pad = letterbox_image(img, (320, 320))
    assert scale == pytest.approx(0.8) and pad == (80, 0)
    assert (canvas[:, 80:240] == 50).all()
    assert (canvas[:, :80] == 114).all() and (canvas[:, 240:] == 114).all()


def test_letterbox_target_is_h_then_w():
    img = np.full((100, 100, 3), 10, np.uint8)
    canvas, scale, pad = letterbox_image(img, (320, 640))  # H=320, W=640
    assert canvas.shape == (320, 640, 3)
    assert scale == pytest.approx(3.2) and pad == (160, 0)


def test_letterbox_exact_fit_is_identity():
    img = np.random.default_rng(0).integers(0, 255, (320, 320, 3), dtype=np.uint8)
    canvas, scale, pad = letterbox_image(img, (320, 320))
    assert scale == 1.0 and pad == (0, 0) and np.array_equal(canvas, img)


def test_letterbox_roundtrip_recovers_a_drawn_rectangle():
    img = np.zeros((500, 1000, 3), np.uint8)
    img[100:300, 200:600] = 255  # x 200-600, y 100-300
    canvas, scale, pad = letterbox_image(img, (320, 320))
    ys, xs = np.where(canvas[..., 0] > 127)
    lb_box = np.array([[xs.min(), ys.min(), xs.max() + 1, ys.max() + 1]], dtype=np.float32)
    norm = unletterbox_boxes(lb_box, scale, pad, (500, 1000))[0]
    assert norm == pytest.approx([0.2, 0.2, 0.6, 0.6], abs=0.01)


# ----------------------------------------------------------------------------- unscale boxes

def test_unletterbox_maps_to_normalized_original_coords():
    # 1920x1080 -> 320x320: scale 1/6, content 320x180, pad (0, 70)
    scale, pad = 320 / 1920, (0, 70)
    lb = np.array([[80, 115, 240, 205]], dtype=np.float32)  # original px (480,270)-(1440,810)
    out = unletterbox_boxes(lb, scale, pad, (1080, 1920))
    assert out[0] == pytest.approx([0.25, 0.25, 0.75, 0.75], abs=1e-5)


def test_unletterbox_clamps_to_unit_square():
    out = unletterbox_boxes(np.array([[-10, -5, 400, 400]], dtype=np.float32), 0.25, (0, 70), (720, 1280))
    assert out[0].tolist() == [0.0, 0.0, 1.0, 1.0]
    assert out.min() >= 0.0 and out.max() <= 1.0


# ----------------------------------------------------------------------------- NMS

def test_nms_suppresses_overlap_and_keeps_distinct():
    boxes = [[0, 0, 10, 10], [1, 1, 11, 11], [50, 50, 60, 60]]  # IoU(0,1) ~ 0.68
    assert run_nms(boxes, [0.9, 0.8, 0.7]).tolist() == [0, 2]


def test_nms_keeps_highest_score_regardless_of_input_order():
    boxes = [[0, 0, 10, 10], [1, 1, 11, 11], [50, 50, 60, 60]]
    assert run_nms(boxes, [0.5, 0.9, 0.7]).tolist() == [1, 2]


def test_nms_respects_iou_threshold():
    boxes = [[0, 0, 10, 10], [5, 0, 15, 10]]  # IoU = 1/3
    assert run_nms(boxes, [0.9, 0.8], iou_thresh=0.45).tolist() == [0, 1]
    assert run_nms(boxes, [0.9, 0.8], iou_thresh=0.30).tolist() == [0]


def test_nms_is_class_aware_when_class_ids_given():
    boxes = [[0, 0, 10, 10], [1, 1, 11, 11]]
    assert run_nms(boxes, [0.9, 0.8], class_ids=[0, 1]).tolist() == [0, 1]
    assert run_nms(boxes, [0.9, 0.8], class_ids=[2, 2]).tolist() == [0]


def test_nms_empty_input():
    assert run_nms(np.empty((0, 4)), np.empty((0,))).size == 0


# ----------------------------------------------------------------------------- calibration

def test_calibrate_confidence_interpolates_isotonic_curve():
    calib = {"x": [0.0, 0.5, 1.0], "y": [0.0, 0.2, 1.0]}
    assert calibrate_confidence(0.25, calib) == pytest.approx(0.1)
    assert calibrate_confidence(0.75, calib) == pytest.approx(0.6)
    assert calibrate_confidence(0.0, calib) == 0.0 and calibrate_confidence(1.0, calib) == 1.0


def test_calibrate_confidence_clamps_outside_fitted_range():
    calib = {"x": [0.3, 0.9], "y": [0.1, 0.8]}
    assert calibrate_confidence(0.05, calib) == pytest.approx(0.1)
    assert calibrate_confidence(0.95, calib) == pytest.approx(0.8)


def test_calibrate_confidence_identity_without_calibration():
    assert calibrate_confidence(0.37, None) == pytest.approx(0.37)
    assert calibrate_confidence(1.7, None) == 1.0


def test_calibrate_confidence_rejects_malformed_curve():
    with pytest.raises(ValueError):
        calibrate_confidence(0.5, {"x": [0.0, 1.0], "y": [0.0]})


# ----------------------------------------------------------------------------- polygon

SQUARE = [(0.2, 0.2), (0.8, 0.2), (0.8, 0.8), (0.2, 0.8)]


@pytest.mark.parametrize("box,expected", [
    ([0.4, 0.4, 0.6, 0.6], True),    # box inside polygon
    ([0.0, 0.0, 0.1, 0.1], False),   # disjoint
    ([0.1, 0.1, 0.3, 0.3], True),    # partial overlap (one corner inside)
    ([0.0, 0.0, 1.0, 1.0], True),    # polygon fully inside box
    ([0.8, 0.4, 0.9, 0.6], True),    # touching an edge counts
])
def test_box_in_polygon_square(box, expected):
    assert box_in_polygon(box, SQUARE) is expected


def test_box_in_polygon_edge_crossing_without_contained_vertices():
    vertical_bar = [(0.45, 0.0), (0.55, 0.0), (0.55, 1.0), (0.45, 1.0)]
    assert box_in_polygon([0.0, 0.45, 1.0, 0.55], vertical_bar) is True  # a "+" crossing


def test_box_in_polygon_concave_notch_is_outside():
    u_shape = [(0, 0), (1, 0), (1, 1), (0.7, 1), (0.7, 0.3), (0.3, 0.3), (0.3, 1), (0, 1)]
    assert box_in_polygon([0.45, 0.5, 0.55, 0.9], u_shape) is False  # inside the notch
    assert box_in_polygon([0.05, 0.5, 0.2, 0.9], u_shape) is True    # inside an arm


def test_box_in_polygon_needs_a_real_polygon():
    assert box_in_polygon([0, 0, 1, 1], None) is False
    assert box_in_polygon([0, 0, 1, 1], [(0, 0), (1, 1)]) is False


# ----------------------------------------------------------------------------- decode

def _output(anchors, n=None, transposed=False):
    """anchors: list of (cx, cy, w, h, class_id, score) -> raw [1, 14, N] tensor."""
    n = n or len(anchors)
    t = np.zeros((1, 4 + vd.NUM_CLASSES, n), np.float32)
    for i, (cx, cy, w, h, cls, score) in enumerate(anchors):
        t[0, :4, i] = (cx, cy, w, h)
        t[0, 4 + cls, i] = score
    return t.transpose(0, 2, 1) if transposed else t


# original 640x360 -> 320x320: scale 0.5, content 320x180, pad (0, 70)
DECODE_ARGS = dict(conf_threshold=0.25, iou_thresh=0.45, scale=0.5, pad=(0, 70), orig_hw=(360, 640))
ANCHORS = [
    (160, 160, 80, 40, 3, 0.90),   # car
    (162, 160, 80, 40, 3, 0.80),   # duplicate car -> suppressed by NMS
    (160, 160, 80, 40, 0, 0.60),   # different class, same place -> kept (class-aware NMS)
    (100, 100, 20, 20, 5, 0.10),   # below threshold
    (160, 20, 40, 20, 1, 0.90),    # entirely inside the padding -> dropped
]


@pytest.mark.parametrize("transposed", [False, True])
def test_decode_detections_end_to_end(transposed):
    boxes, conf, cls = decode_detections(_output(ANCHORS, transposed=transposed), **DECODE_ARGS)
    assert cls.tolist() == [3, 0]
    assert conf == pytest.approx([0.90, 0.60])
    assert boxes[0] == pytest.approx([240 / 640, 140 / 360, 400 / 640, 220 / 360], abs=1e-5)
    assert boxes.min() >= 0.0 and boxes.max() <= 1.0


def test_decode_detections_nothing_above_threshold():
    boxes, conf, cls = decode_detections(_output([(160, 160, 80, 40, 3, 0.1)]), **DECODE_ARGS)
    assert boxes.shape == (0, 4) and conf.size == 0 and cls.size == 0


def test_decode_detections_rejects_unexpected_shape():
    with pytest.raises(RuntimeError):
        decode_detections(np.zeros((1, 7, 50), np.float32), **DECODE_ARGS)


# ----------------------------------------------------------------------------- threat scoring

def _det(cls="car", conf=0.9, in_zone=True):
    return {"class_name": cls, "confidence": conf, "in_zone": in_zone}


@pytest.mark.parametrize("n_zone,n_other,heavy,level", [
    (0, 0, False, "L1"), (0, 3, False, "L2"),
    (1, 0, False, "L3"), (2, 0, False, "L3"),
    (3, 0, False, "L4"), (5, 0, False, "L4"),
    (6, 0, False, "L5"),
    (1, 0, True, "L4"), (3, 0, True, "L5"), (9, 0, True, "L5"),
])
def test_threat_level_ladder(n_zone, n_other, heavy, level):
    assert threat_level_for_counts(n_zone, n_other, heavy) == level


def test_score_threat_no_detections():
    assert score_threat([], True, True) == ("L1", None)


def test_score_threat_zone_breach_escalates_and_reports_mean_confidence():
    assert score_threat([_det(), _det(), _det()], True, True) == ("L4", 90.0)


def test_score_threat_heavy_vehicle_in_zone_adds_a_level():
    assert score_threat([_det("truck"), _det(), _det()], True, True)[0] == "L5"


def test_score_threat_disarmed_or_no_zone_never_escalates():
    dets = [_det(), _det(), _det()]
    assert score_threat(dets, False, True)[0] == "L2"
    assert score_threat(dets, True, False)[0] == "L2"


def test_score_threat_low_confidence_detections_do_not_escalate():
    level, pct = score_threat([_det(conf=0.3), _det(conf=0.3)], True, True)
    assert level == "L1" and pct == 30.0


def test_score_threat_out_of_zone_activity_is_l2():
    assert score_threat([_det(in_zone=False)], True, True)[0] == "L2"


# ----------------------------------------------------------------------------- misc

def test_class_names_match_training_constants():
    from ml.constants import VISDRONE_CLASSES

    assert vd.CLASS_NAMES == tuple(VISDRONE_CLASSES)
