"""Talks to Gemini: writes the page, reviews it, and fixes it."""
import base64
import io
import json
import re
import time

from openai import OpenAI

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
DEFAULT_MODEL = "gemini-3.5-flash-lite"

STYLES = {
    "Modern": "a polished modern website: one coherent colour palette, generous spacing, rounded cards with soft "
              "shadows, a light background and clear primary buttons with hover states",
    "Minimal": "clean and minimal: mostly white and near-black, one accent colour, lots of white space, thin borders",
    "Playful": "friendly and playful: bright colours on pastel backgrounds, big rounded corners, pill buttons, "
               "colourful gradient blocks for images",
    "Wireframe": "a clean grey digital wireframe with straight borders and neutral colours",
}

RULES = """Wireframe conventions: a box with an X is an image, wavy lines are text, small labelled boxes are buttons \
or inputs, a band at the top is the navigation bar and a band at the bottom is the footer.

Rules:
- Return ONE complete HTML document that starts with <!DOCTYPE html>.
- Load Tailwind with <script src="https://cdn.tailwindcss.com"></script> and style with Tailwind classes.
- Copy the sketch LAYOUT exactly: same sections, order, positions, sizes and columns. Add nothing, drop nothing.
- Never imitate the hand-drawn look. Use system fonts, real realistic text (no lorem ipsum) and semantic tags.
- Images use <img src="placeholder.png">. Icons are small inline <svg>. No other external files.
- Visual style: {style}.
- Answer with the HTML inside one ```html code block and nothing else."""

GENERATE = "Here is a hand-drawn wireframe of a web page.{topic} Build the complete page."

DRAWING_NOTE = (" It was drawn with a mouse, so lines are shaky: read it like a quick wireframe and build the clean "
                "layout it means.")

CRITIC = """You compare a hand-drawn wireframe SKETCH (first image) with a SCREENSHOT of the page built from it \
(second image). Judge LAYOUT only: which parts exist, their order, position, size and columns. Ignore colours, \
fonts and wording.

Score 1-10: 1-2 unrelated, 3-4 major parts missing, 5-6 several parts misplaced, 7-8 only small problems, \
9-10 faithful.

Return ONLY a JSON object with these keys:
{"layout_score": int, "missing_components": [str], "alignment_errors": [str], "fix_instructions": [str]}
fix_instructions are concrete edits, using Tailwind classes where possible."""

CRITIC_USER = """Automatic check (sketch regions vs page elements): layout IoU {iou:.2f}.
Sketch regions with nothing on the page: {missing}.
Use this as evidence, but trust what you see."""

REFINE = """Here is the sketch (first image), a screenshot of the current page (second image), a review of the page \
and its HTML. Fix every problem in the review so the page matches the sketch. Keep everything that already matches \
and keep the visual style. Return the FULL corrected HTML.{topic}

Review:
{critique}

Current HTML:
```html
{html}
```"""

EDIT = """Make this ONE change to the page: {instruction}{topic}
Change only what the request is about and copy every other line exactly. The change must be visible.{insist}
Return the FULL updated HTML.

Current HTML:
```html
{html}
```"""


def image_url(img, max_side=768):
    """Shrink a PIL image and turn it into a data URL the API accepts."""
    img = img.convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def extract_html(text):
    match = re.search(r"```(?:html)?\s*(.*?)```", text, re.S)
    html = (match.group(1) if match else text).strip()
    start = html.lower().find("<!doctype")
    return html[start:] if start > 0 else html


def extract_json(text):
    match = re.search(r"\{.*\}", text, re.S)
    try:
        return json.loads(match.group(0)) if match else {}
    except json.JSONDecodeError:
        return {}


def about(topic):
    return f" The page is about: {topic}." if topic else ""


class Gemini:
    def __init__(self, api_key, model=DEFAULT_MODEL, style="Modern"):
        self.client = OpenAI(api_key=api_key, base_url=GEMINI_URL, timeout=90, max_retries=2)
        self.model = model
        self.system = RULES.format(style=STYLES.get(style, STYLES["Modern"]))

    def ask(self, system, text, images, as_json=False):
        """Send one prompt with images. Returns (answer, tokens used)."""
        content = [{"type": "text", "text": text}]
        content += [{"type": "image_url", "image_url": {"url": image_url(i)}} for i in images]
        extra = {"response_format": {"type": "json_object"}} if as_json else {}
        reply = self.client.chat.completions.create(
            model=self.model, temperature=0.4, reasoning_effort="minimal",
            messages=[{"role": "system", "content": system}, {"role": "user", "content": content}], **extra)
        tokens = reply.usage.total_tokens if reply.usage else 0
        return reply.choices[0].message.content or "", tokens

    def generate(self, sketch, topic="", drawn=False):
        text = GENERATE.format(topic=about(topic)) + (DRAWING_NOTE if drawn else "")
        answer, tokens = self.ask(self.system, text, [sketch])
        return extract_html(answer), tokens

    def critique(self, sketch, screenshot, iou, missing):
        text = CRITIC_USER.format(iou=iou, missing="; ".join(missing) or "none")
        answer, tokens = self.ask(CRITIC, text, [sketch, screenshot], as_json=True)
        data = extract_json(answer)
        review = {key: [str(x) for x in data.get(key) or []]
                  for key in ("missing_components", "alignment_errors", "fix_instructions")}
        try:
            review["layout_score"] = max(1, min(10, int(data.get("layout_score", 5))))
        except (TypeError, ValueError):
            review["layout_score"] = 5
        return review, tokens

    def refine(self, sketch, screenshot, html, review, topic=""):
        text = REFINE.format(topic=about(topic), critique=json.dumps(review, indent=2), html=html)
        answer, tokens = self.ask(self.system, text, [sketch, screenshot])
        return extract_html(answer), tokens

    def edit(self, html, instruction, topic="", insist=False):
        insist_text = "\nYour last answer was UNCHANGED. Make the change now." if insist else ""
        text = EDIT.format(instruction=instruction, topic=about(topic), insist=insist_text, html=html)
        answer, tokens = self.ask(self.system, text, [])
        return extract_html(answer), tokens


def timed(func, *args, **kwargs):
    """Run func and also return how many seconds it took."""
    start = time.perf_counter()
    result = func(*args, **kwargs)
    return result, round(time.perf_counter() - start, 2)
