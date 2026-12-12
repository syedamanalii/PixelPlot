from PIL import Image

from layout import clean_drawing, clean_photo, layout_iou, missing_regions, sketch_boxes, ssim

BOX = {"x0": 0.0, "y0": 0.0, "x1": 0.5, "y1": 0.5, "kind": "block"}
OTHER = {"x0": 0.5, "y0": 0.5, "x1": 1.0, "y1": 1.0, "kind": "block"}


def test_finds_the_drawn_boxes(sketch):
    boxes = sketch_boxes(sketch)
    assert len(boxes) >= 3
    assert all(0 <= b["x0"] < b["x1"] <= 1 for b in boxes)


def test_layout_iou():
    assert layout_iou([BOX], [BOX]) == 1.0
    assert layout_iou([BOX], [OTHER]) == 0.0
    assert layout_iou([], []) == 1.0


def test_missing_regions_are_described_in_words():
    missing = missing_regions([BOX, OTHER], [BOX])
    assert len(missing) == 1 and "bottom-right" in missing[0]


def test_ssim_of_same_image_is_one(sketch):
    assert ssim(sketch, sketch) == 1.0


def test_cleanups_give_black_and_white_images(sketch):
    for cleaned in (clean_photo(sketch), clean_drawing(sketch.convert("RGBA"))):
        assert cleaned.mode == "RGB"
        assert set(cleaned.convert("L").getdata()) <= {0, 255}
    assert max(clean_drawing(Image.new("RGBA", (300, 200))).size) == 1024
