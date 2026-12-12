"""Image helpers: clean up sketches, find boxes in a sketch, and score how close a page is to it."""
import cv2
import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity

# A box is a dict with x0, y0, x1, y1 (fractions 0..1 of the drawing or page) and a kind.


def to_gray(img, max_side=1200):
    img = img.convert("L")
    img.thumbnail((max_side, max_side))
    return np.array(img)


def ink_mask(gray):
    """White where there is pen ink, black elsewhere (works on uneven paper too)."""
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    return cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 10)


def black_and_white(gray, threshold):
    return Image.fromarray(np.where(gray < threshold, 0, 255).astype(np.uint8)).convert("RGB")


def clean_photo(photo):
    """Phone photo of paper -> clean black-on-white sketch (removes shadows, boosts contrast)."""
    gray = to_gray(photo, 1600)
    background = cv2.medianBlur(cv2.dilate(gray, np.ones((7, 7), np.uint8)), 21)
    flat = 255 - cv2.absdiff(gray, background)
    flat = cv2.normalize(flat, None, 0, 255, cv2.NORM_MINMAX)
    return black_and_white(flat, 200)


def clean_drawing(drawing, side=1024):
    """Mouse drawing (transparent PNG) -> cropped, padded, thicker black lines on white."""
    rgba = drawing.convert("RGBA")
    gray = np.array(Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba).convert("L"))
    ys, xs = np.nonzero(gray < 200)
    if len(xs):
        gray = gray[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    pad = max(12, gray.shape[0] // 16, gray.shape[1] // 16)
    gray = cv2.copyMakeBorder(gray, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=255)
    scale = side / max(gray.shape)
    gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    gray = cv2.erode(gray, np.ones((3, 3), np.uint8))
    return black_and_white(gray, 160)


def sketch_boxes(sketch):
    """Find the drawn rectangles in a sketch, as boxes relative to the inked area."""
    ink = ink_mask(to_gray(sketch))
    points = cv2.findNonZero(ink)
    if points is None:
        return []
    ix, iy, iw, ih = cv2.boundingRect(points)
    size = max(3, int(0.012 * max(ink.shape)))
    closed = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((size, size), np.uint8))
    contours, _ = cv2.findContours(closed, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    boxes = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if w < 6 or h < 6 or not 0.0015 < (w * h) / (iw * ih) < 0.9:
            continue
        boxes.append({"x0": (x - ix) / iw, "y0": (y - iy) / ih, "x1": (x + w - ix) / iw,
                      "y1": (y + h - iy) / ih, "kind": "text" if h < 0.05 * ih and w > 2.5 * h else "block"})
    return innermost(boxes)


def page_boxes(dom):
    """Turn the renderer's pixel boxes into 0..1 boxes relative to the page content."""
    if not dom:
        return []
    left, top = min(b["x"] for b in dom), min(b["y"] for b in dom)
    width = max(max(b["x"] + b["w"] for b in dom) - left, 1)
    height = max(max(b["y"] + b["h"] for b in dom) - top, 1)
    return innermost([{"x0": (b["x"] - left) / width, "y0": (b["y"] - top) / height,
                       "x1": (b["x"] + b["w"] - left) / width, "y1": (b["y"] + b["h"] - top) / height,
                       "kind": b["kind"]} for b in dom])


def area(b):
    return max(0, b["x1"] - b["x0"]) * max(0, b["y1"] - b["y0"])


def inside(inner, outer):
    w = min(inner["x1"], outer["x1"]) - max(inner["x0"], outer["x0"])
    h = min(inner["y1"], outer["y1"]) - max(inner["y0"], outer["y0"])
    return area(inner) > 0 and max(w, 0) * max(h, 0) / area(inner) >= 0.9


def innermost(boxes):
    """Drop boxes that only wrap smaller boxes (containers would inflate the score)."""
    return [b for b in boxes
            if not any(o is not b and area(o) < 0.9 * area(b) and inside(o, b) for o in boxes)]


def mask(boxes, grid):
    m = np.zeros((grid, grid), bool)
    for b in boxes:
        m[int(b["y0"] * grid):int(np.ceil(b["y1"] * grid)), int(b["x0"] * grid):int(np.ceil(b["x1"] * grid))] = True
    return m


def layout_iou(a, b, grid=48):
    """How much two box layouts overlap: 1 = same arrangement, 0 = nothing in common."""
    if not a or not b:
        return float(not a and not b)
    ma, mb = mask(a, grid), mask(b, grid)
    return round(float((ma & mb).sum() / (ma | mb).sum()), 4)


def describe(b):
    """Plain-words position of a box, e.g. 'top-left (x 0.05-0.30, y 0.02-0.10)'."""
    cx, cy = (b["x0"] + b["x1"]) / 2, (b["y0"] + b["y1"]) / 2
    row = "top" if cy < 0.33 else "middle" if cy < 0.66 else "bottom"
    col = "left" if cx < 0.33 else "centre" if cx < 0.66 else "right"
    return f"{b['kind']} at {row}-{col} (x {b['x0']:.2f}-{b['x1']:.2f}, y {b['y0']:.2f}-{b['y1']:.2f})"


def missing_regions(sketch, page, grid=48, limit=8):
    """Sketch boxes that are less than 40% covered by anything on the page, biggest first."""
    covered = mask(page, grid)
    missing = []
    for b in sorted(sketch, key=area, reverse=True):
        cells = mask([b], grid)
        if cells.any() and (cells & covered).sum() / cells.sum() < 0.4:
            missing.append(describe(b))
    return missing[:limit]


def ssim(img_a, img_b, width=640):
    """Pixel similarity of two screenshots (1 = identical), after scaling both to the same size."""
    a, b = to_gray(img_a, 4000), to_gray(img_b, 4000)
    height = min(int(width * 3), max(int(width * x.shape[0] / x.shape[1]) for x in (a, b)))
    a, b = (cv2.resize(x, (width, height), interpolation=cv2.INTER_AREA) for x in (a, b))
    return round(float(structural_similarity(a, b, data_range=255)), 4)
