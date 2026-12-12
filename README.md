# PixelPlot

**Draw a rough web page on paper, get real HTML back.**

PixelPlot turns a hand-drawn wireframe into an HTML + Tailwind CSS page using the Gemini API. What makes it different from just asking an AI once is the **self-correcting loop**: the app opens the generated page in a real browser, compares it with your sketch, and asks Gemini to fix what's wrong. It keeps a fix only if it actually makes the page better.

![PixelPlot demo](docs/demo.gif)

## Why I built it

Turning a sketch into a working page is slow, repetitive work. Vision models can do it in one shot, but they often miss sections or put things in the wrong place, and they never check their own work. I wanted to see whether a simple *render → measure → fix* loop could catch those mistakes automatically.

## Features

- **Three ways to give a sketch:** upload a photo (with optional shadow cleanup), draw with the mouse, or pick an example
- **Self-correcting loop:** up to 3 fix-up rounds, with rollback when a fix makes things worse
- **Pick your version:** if an earlier version looks better, make it the primary one
- **Edit in plain English:** type "make the button blue" and get a new version
- **Download:** separate `index.html`, `style.css` and `script.js` files, or open the page in a new tab
- **Offline replays:** recorded real runs that play with no key and no internet, useful for demos

## How it works

![Architecture](docs/architecture.png)

1. **Sketch:** the image is cleaned up with OpenCV if needed.
2. **Generate:** Gemini writes the first version of the page (version 0).
3. **Render:** Playwright opens the page in headless Chromium (1280×800 viewport), takes a screenshot and records where every element sits.
4. **Review:**
   - OpenCV finds the boxes in the sketch, and the app measures how well the page's elements overlap them (**Layout IoU**).
   - Gemini compares the sketch with the screenshot and returns a JSON review: a score out of 10, missing parts and fixes to make.
5. **Fix or roll back:** Gemini applies the fixes. The new version is kept only if neither the score nor the IoU got worse. The loop stops at a score of 9/10 or more, or after 3 rounds.

## Tech stack

| Tool | Why I used it |
|---|---|
| Python | Main language |
| Gemini API | Reads the sketch and writes and fixes HTML (free tier) |
| Playwright | Renders the page in a real browser to check the result |
| OpenCV, scikit-image | Sketch cleanup, box detection, IoU and SSIM |
| Tailwind CSS | Styling for the generated pages, bundled so they work offline |
| Streamlit | Quick web interface |
| Pytest | 20 tests, using a fake Gemini so they need no key |

## Code overview

| File | What it does |
|---|---|
| `app.py` | Streamlit web app |
| `pipeline.py` | The generate → render → review → fix loop, edits, version choice and replays |
| `gemini.py` | Prompts and Gemini calls (generate, review, fix, edit) |
| `layout.py` | OpenCV image work: cleanup, sketch boxes, IoU, SSIM |
| `renderer.py` | Playwright screenshot and element positions |
| `benchmark.py` | Measures the loop on the Sketch2Code dataset |

## Screenshots

| Start | Draw | Result |
|---|---|---|
| ![Start](docs/screenshot_1_start.png) | ![Draw](docs/screenshot_2_draw.png) | ![Result](docs/screenshot_3_result.png) |

## Run it yourself

You need Python 3.11+ and a free Gemini key from [aistudio.google.com/apikey](https://aistudio.google.com/apikey).

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
streamlit run app.py
```

Open http://localhost:8501 and paste your key under the **Make it!** button. The key stays only while the page is open and is never saved.

No key? Pick **Offline replay** to watch a recorded run.

## Tests and benchmark

```bash
python -m pytest                            # 20 tests, no key needed
python benchmark.py --n 10 --rounds 3       # needs GEMINI_API_KEY in .env
```

## What I learned

- AI output gets much more useful when you **measure** it instead of trusting it.
- Rollback matters: without it, "fixes" sometimes made pages worse.
- Simple geometry (box overlap) is a cheap but useful check alongside an AI reviewer.

## Limitations and future work

- Layout IoU only measures where boxes are, not colours or text.
- The reviewer is the same model as the generator, so it can miss its own blind spots.
- Ideas: multi-page sites, a stronger reviewer model, and support for mobile layouts.

