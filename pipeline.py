"""The agent loop: generate a page, render it, review it, fix it, and keep the best version."""
import difflib
import io
import json
import re
import shutil
import zipfile
import time
from datetime import datetime
from pathlib import Path

from PIL import Image

from gemini import timed
from layout import layout_iou, missing_regions, page_boxes, sketch_boxes
from renderer import render

PROJECT_DIR = Path(__file__).resolve().parent
RUNS_DIR = PROJECT_DIR / "runs"
REPLAYS_DIR = PROJECT_DIR / "demo_replays"
PLACEHOLDER = PROJECT_DIR / "assets" / "placeholder.png"
STOP_SCORE = 9
IOU_TOLERANCE = 0.01


def check(gemini, folder, iteration, html, sketch, target):
    """Save, render and review one version of the page. Returns its step record."""
    html_file, png_file = folder / f"v{iteration}.html", folder / f"v{iteration}.png"
    html_file.write_text(html, encoding="utf-8")
    boxes, render_s = timed(render, html_file, png_file)
    (folder / f"v{iteration}.boxes.json").write_text(json.dumps(boxes), encoding="utf-8")
    page = page_boxes(boxes)
    iou = layout_iou(page, target)
    missing = missing_regions(target, page)
    (review, tokens), review_s = timed(gemini.critique, sketch, Image.open(png_file), iou, missing)
    return {"iteration": iteration, "html": html_file.name, "screenshot": png_file.name,
            "score": review["layout_score"], "iou": iou, "missing_regions": missing, "review": review,
            "accepted": True, "note": "", "seconds": render_s + review_s, "tokens": tokens}


def run(sketch, gemini, topic="", max_iters=1, drawn=False, name="sketch", runs_dir=RUNS_DIR, log=print):
    """Turn a sketch (PIL image) into a page. Returns the trace; every file is saved in trace['folder']."""
    start = time.perf_counter()
    folder = Path(runs_dir) / f"{name}__{datetime.now():%Y%m%d-%H%M%S}"
    folder.mkdir(parents=True)
    sketch = sketch.convert("RGB")
    sketch.save(folder / "sketch.png")
    shutil.copy(PLACEHOLDER, folder / "placeholder.png")
    target = sketch_boxes(sketch)

    log("Writing the first version of the page…")
    (html, tokens), seconds = timed(gemini.generate, sketch, topic, drawn)
    log("Checking it against the sketch…")
    best = check(gemini, folder, 0, html, sketch, target)
    best.update(seconds=round(best["seconds"] + seconds, 2), tokens=best["tokens"] + tokens, note="first version")
    steps = [best]
    stop_reason = "reached the iteration limit"

    for i in range(1, max_iters + 1):
        if best["score"] >= STOP_SCORE and not best["review"]["missing_components"]:
            stop_reason = f"score {best['score']}/10 with nothing missing"
            break
        log(f"Fixing the problems the reviewer found (round {i} of {max_iters})…")
        best_html = (folder / best["html"]).read_text(encoding="utf-8")
        shot = Image.open(folder / best["screenshot"])
        (html, tokens), seconds = timed(gemini.refine, sketch, shot, best_html, best["review"], topic)
        step = check(gemini, folder, i, html, sketch, target)
        step.update(seconds=round(step["seconds"] + seconds, 2), tokens=step["tokens"] + tokens)
        # Keep the fix only if neither the reviewer score nor the layout overlap got worse.
        if step["score"] >= best["score"] and step["iou"] >= best["iou"] - IOU_TOLERANCE:
            step["note"] = "kept: no worse than before"
            best = step
        else:
            step["accepted"] = False
            step["note"] = f"rolled back to version {best['iteration']}: the fix made it worse"
        steps.append(step)

    shutil.copy(folder / best["html"], folder / "final.html")
    trace = {"name": name, "model": gemini.model, "topic": topic, "created": f"{datetime.now():%Y-%m-%d %H:%M}",
             "steps": steps, "best": best["iteration"], "stop_reason": stop_reason,
             "total_seconds": round(time.perf_counter() - start, 1), "total_tokens": sum(s["tokens"] for s in steps)}
    trace["folder"] = str(folder)
    save_trace(trace)
    log("Done.")
    return trace


def edit(trace, gemini, instruction):
    """Apply one change the user typed ("make the button blue") to the final page, as a new version."""
    folder = Path(trace["folder"])
    old = (folder / "final.html").read_text(encoding="utf-8")
    (html, tokens), seconds = timed(gemini.edit, old, instruction, trace["topic"])
    if html.strip() == old.strip():  # ask once more, firmly, before giving up
        (html, more), extra = timed(gemini.edit, old, instruction, trace["topic"], insist=True)
        tokens, seconds = tokens + more, seconds + extra
    if html.strip() == old.strip():
        raise ValueError("The AI sent the page back unchanged. Try saying it more exactly.")
    i = max(s["iteration"] for s in trace["steps"]) + 1
    diff = list(difflib.unified_diff(old.splitlines(), html.splitlines(), "before", "after", lineterm="", n=2))
    (folder / f"edit_v{i}.diff").write_text("\n".join(diff), encoding="utf-8")
    (folder / f"v{i}.html").write_text(html, encoding="utf-8")
    (folder / "final.html").write_text(html, encoding="utf-8")
    render(folder / f"v{i}.html", folder / f"v{i}.png")
    changed = max(sum(line[0] == sign and line[:3] != sign * 3 for line in diff) for sign in "+-")
    trace["steps"].append({"iteration": i, "html": f"v{i}.html", "screenshot": f"v{i}.png", "edit": instruction,
                           "diff": f"edit_v{i}.diff", "accepted": True, "note": f"your edit, {changed} line(s) changed",
                           "seconds": seconds, "tokens": tokens})
    trace["final"] = i
    trace["total_tokens"] += tokens
    save_trace(trace)
    return trace


def site_zip(html):
    """Split a one-file page into index.html, style.css and script.js (plus the placeholder image), zipped."""
    css = "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", html, re.S | re.I)).strip()
    js = "\n".join(re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", html, re.S | re.I)).strip()
    html = re.sub(r"<style[^>]*>.*?</style>", "", html, flags=re.S | re.I)
    html = re.sub(r"<script(?![^>]*\bsrc=)[^>]*>.*?</script>", "", html, flags=re.S | re.I)
    html = re.sub(r"</head>", '  <link rel="stylesheet" href="style.css">\n</head>', html, count=1, flags=re.I)
    html = re.sub(r"</body>", '  <script src="script.js"></script>\n</body>', html, count=1, flags=re.I)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in [("index.html", html), ("style.css", css), ("script.js", js)]:
            zf.writestr(name, text + "\n")
        zf.write(PLACEHOLDER, "placeholder.png")
    return buffer.getvalue()


def set_primary(trace, iteration):
    """Make an earlier version the one that is previewed, downloaded and edited."""
    folder = Path(trace["folder"])
    shutil.copy(folder / f"v{iteration}.html", folder / "final.html")
    trace["final"] = iteration
    save_trace(trace)


def save_trace(trace):
    """Write trace.json without the full folder path, so nothing personal is saved."""
    data = {k: v for k, v in trace.items() if k != "folder"}
    (Path(trace["folder"]) / "trace.json").write_text(json.dumps(data, indent=2), encoding="utf-8")


def load_trace(folder):
    trace = json.loads((Path(folder) / "trace.json").read_text(encoding="utf-8"))
    trace["folder"] = str(folder)
    return trace


def list_replays(replays_dir=REPLAYS_DIR):
    """Saved runs that can be shown again without a key or internet."""
    return sorted(p for p in Path(replays_dir).glob("*") if (p / "trace.json").exists())


def save_replay(trace, replays_dir=REPLAYS_DIR):
    """Copy a run into demo_replays/. File paths inside are just file names, so nothing personal is saved."""
    target = Path(replays_dir) / Path(trace["folder"]).name
    shutil.copytree(trace["folder"], target, dirs_exist_ok=True)
    return target
