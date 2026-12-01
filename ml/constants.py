"""Shared constants for the Vigil VisDrone training pipeline."""

# YOLO class index == position in this list.
VISDRONE_CLASSES = [
    "pedestrian",
    "people",
    "bicycle",
    "car",
    "van",
    "truck",
    "tricycle",
    "awning-tricycle",
    "bus",
    "motor",
]

# Raw VisDrone category -> YOLO class index.
# Raw "0" (ignored regions) and "11" (others) are intentionally absent: they are dropped.
VISDRONE_RAW_TO_YOLO = {
    "1": 0,
    "2": 1,
    "3": 2,
    "4": 3,
    "5": 4,
    "6": 5,
    "7": 6,
    "8": 7,
    "9": 8,
    "10": 9,
}

DEFAULT_IMGSZ = 960
SEED = 42
