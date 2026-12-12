"""Measure SketchForge on the Sketch2Code dataset: does fixing the page in rounds make it closer to the real page?

Usage:  python benchmark.py --n 10 --rounds 3      (needs GEMINI_API_KEY in .env or the environment)
"""
import argparse
import csv
import json
import os
import random
import re
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from PIL import Image
from scipy.stats import wilcoxon

from gemini import DEFAULT_MODEL, Gemini
from layout import layout_iou, page_boxes, ssim
from pipeline import PROJECT_DIR, run
from renderer import render

DATASET_URL = "https://huggingface.co/datasets/SALT-NLP/Sketch2Code/resolve/main/sketch2code_dataset_v1.zip"
DATA_DIR = PROJECT_DIR / "data"
SKETCH_NAME = re.compile(r"^([A-Za-z0-9]+)_[A-Za-z0-9]+\.png$")


def find_samples(root):
    """Pairs of (sketch.png, real page .html). Downloads the dataset the first time."""
    if not any(root.rglob("*.html")):
        root.mkdir(parents=True, exist_ok=True)
        print("Downloading the Sketch2Code dataset (a few hundred MB, only once)…")
        zip_path, _ = urllib.request.urlretrieve(DATASET_URL, root / "dataset.zip")
        zipfile.ZipFile(zip_path).extractall(root)
    samples = []
    for sketch in sorted(root.rglob("*.png")):
        match = SKETCH_NAME.match(sketch.name)
        if match and (sketch.parent / f"{match.group(1)}.html").exists():
            samples.append((sketch, sketch.parent / f"{match.group(1)}.html"))
    return samples


def best_up_to(trace, k):
    """The version the app would show if it had stopped after k fix-up rounds."""
    best = trace["steps"][0]
    for step in trace["steps"][1:k + 1]:
        if step["accepted"]:
            best = step
    return best


def score_sample(trace, real_html, out_dir, rounds):
    folder = Path(trace["folder"])
    real_png = out_dir / "real" / f"{real_html.stem}.png"
    real_png.parent.mkdir(exist_ok=True)
    real_boxes = page_boxes(render(real_html, real_png))
    rows = []
    for k in range(rounds + 1):
        step = best_up_to(trace, k)
        boxes = json.loads((folder / f"v{step['iteration']}.boxes.json").read_text(encoding="utf-8"))
        used = trace["steps"][:k + 1]
        rows.append({"sample": trace["name"], "rounds": k, "version": step["iteration"],
                     "layout_iou": layout_iou(page_boxes(boxes), real_boxes, grid=256),
                     "ssim": ssim(Image.open(folder / step["screenshot"]), Image.open(real_png)),
                     "reviewer_score": step["score"], "sketch_iou": step["iou"],
                     "seconds": round(sum(s["seconds"] for s in used), 1), "tokens": sum(s["tokens"] for s in used)})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--n", type=int, default=10, help="how many sketches to test")
    parser.add_argument("--rounds", type=int, default=3, help="fix-up rounds per sketch")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--out-dir", type=Path, default=PROJECT_DIR / "runs" / "benchmark")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    load_dotenv(PROJECT_DIR / ".env")
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        raise SystemExit("Put GEMINI_API_KEY=... in a .env file (or set it in the terminal) first.")
    samples = find_samples(args.data_dir)
    if not samples:
        raise SystemExit(f"No sketches found in {args.data_dir}")
    samples = random.Random(args.seed).sample(samples, min(args.n, len(samples)))
    args.out_dir.mkdir(parents=True, exist_ok=True)
    gemini = Gemini(key, args.model, "Wireframe")

    rows = []
    for number, (sketch, real_html) in enumerate(samples, 1):
        print(f"[{number}/{len(samples)}] {sketch.name}")
        try:
            trace = run(Image.open(sketch), gemini, max_iters=args.rounds, name=sketch.stem,
                        runs_dir=args.out_dir / "runs", log=lambda message: None)
            rows += score_sample(trace, real_html, args.out_dir, args.rounds)
        except Exception as error:  # one bad sample should not stop the whole benchmark
            print(f"   skipped: {error}")

    if not rows:
        raise SystemExit("No sample finished.")
    table = pd.DataFrame(rows)
    table.to_csv(args.out_dir / "results.csv", index=False, quoting=csv.QUOTE_MINIMAL)
    summary = table.groupby("rounds")[["layout_iou", "ssim", "reviewer_score", "seconds", "tokens"]].mean().round(3)
    summary.to_csv(args.out_dir / "summary.csv")
    print("\nAverage per number of fix-up rounds:\n", summary.to_string())

    first, last = table[table.rounds == 0], table[table.rounds == args.rounds]
    for metric in ("layout_iou", "ssim"):
        diff = last[metric].to_numpy() - first[metric].to_numpy()
        if args.rounds and (diff != 0).any():
            print(f"Wilcoxon test, {metric} after 0 vs {args.rounds} rounds: p = {wilcoxon(diff).pvalue:.4f}")
    print(f"\nSaved results to {args.out_dir}")


if __name__ == "__main__":
    main()
