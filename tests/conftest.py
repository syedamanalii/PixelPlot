import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

PAGE = """<!DOCTYPE html><html><head><script src="https://cdn.tailwindcss.com"></script></head>
<body class="p-8"><nav class="bg-blue-600 h-16 w-full"></nav>
<img src="placeholder.png" class="w-64 h-40 mt-8"><button class="mt-8 px-4 py-2 border">Buy now</button></body></html>"""


@pytest.fixture
def sketch():
    """A simple wireframe: a navbar, an image box with an X, and a button."""
    img = Image.new("RGB", (600, 500), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, 580, 80], outline="black", width=4)
    draw.rectangle([20, 120, 300, 320], outline="black", width=4)
    draw.line([20, 120, 300, 320], fill="black", width=4)
    draw.line([20, 320, 300, 120], fill="black", width=4)
    draw.rectangle([20, 380, 180, 440], outline="black", width=4)
    return img


class FakeGemini:
    """Stands in for Gemini so tests need no key or internet. Scores come from a list."""
    model = "fake-model"

    def __init__(self, scores=(6, 8, 8, 8), missing=("a footer",)):
        self.scores, self.missing, self.calls = list(scores), list(missing), []

    def generate(self, sketch, topic="", drawn=False):
        self.calls.append("generate")
        return PAGE, 100

    def critique(self, sketch, screenshot, iou, missing):
        self.calls.append("critique")
        score = self.scores.pop(0)
        return {"layout_score": score, "missing_components": self.missing if score < 9 else [],
                "alignment_errors": [], "fix_instructions": ["add a footer"]}, 10

    def refine(self, sketch, screenshot, html, review, topic=""):
        self.calls.append("refine")
        return html.replace("Buy now", "Buy it now"), 50

    def edit(self, html, instruction, topic="", insist=False):
        self.calls.append("edit")
        return (html.replace("border", "border bg-green-500") if "green" in instruction else html), 20


@pytest.fixture
def fake():
    return FakeGemini
