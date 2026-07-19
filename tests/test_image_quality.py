import cv2
import numpy as np

from pm2100.main import assess_image_quality


CONFIG = {"minimum_blur_score": 40.0, "maximum_overexposed_fraction": 0.55}


def test_overexposed_image_is_rejected() -> None:
    image = np.full((300, 300, 3), 255, dtype=np.uint8)
    valid, metrics, warnings = assess_image_quality(image, CONFIG)
    assert not valid
    assert metrics["overexposed_fraction"] == 1.0
    assert any("overexposed" in warning for warning in warnings)


def test_sharp_well_exposed_image_is_accepted() -> None:
    image = np.zeros((300, 300, 3), dtype=np.uint8)
    cv2.putText(image, "888", (20, 190), cv2.FONT_HERSHEY_SIMPLEX, 3, (0, 0, 220), 8)
    valid, _, warnings = assess_image_quality(image, CONFIG)
    assert valid
    assert warnings == []
