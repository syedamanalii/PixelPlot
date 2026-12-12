"""Opens a page in a headless browser, takes a screenshot and lists where every element is."""
import json
import subprocess
import sys
from pathlib import Path

TAILWIND = Path(__file__).resolve().parent / "assets" / "tailwind.js"

# Runs inside the page: returns the box of every visible element, plus its kind.
FIND_BOXES = """() => {
  const kindOf = (el) => {
    const tag = el.tagName;
    if (["IMG", "SVG", "PICTURE", "VIDEO", "CANVAS"].includes(tag)) return "image";
    if (tag === "BUTTON" || (tag === "INPUT" && ["button", "submit"].includes(el.type))) return "button";
    if (["INPUT", "TEXTAREA", "SELECT"].includes(tag)) return "input";
    if ([...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) return "text";
    const s = getComputedStyle(el);
    const filled = s.backgroundColor !== "rgba(0, 0, 0, 0)" || s.backgroundImage !== "none";
    return filled || parseFloat(s.borderTopWidth) > 0 || s.boxShadow !== "none" ? "block" : null;
  };
  const boxes = [];
  for (const el of document.body.querySelectorAll("*")) {
    if (el.closest("svg") && el.tagName !== "svg") continue;
    const s = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    if (s.display === "none" || s.visibility === "hidden" || r.width < 4 || r.height < 4) continue;
    const kind = kindOf(el);
    if (kind) boxes.push({kind, x: r.left + scrollX, y: r.top + scrollY, w: r.width, h: r.height});
  }
  return boxes;
}"""


def _render_here(html_path, png_path):
    """Screenshot html_path with Playwright; Tailwind comes from the local file, nothing else from the web."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.route("**/*", _route)
        page.goto(Path(html_path).resolve().as_uri(), wait_until="load", timeout=30000)
        page.wait_for_timeout(500)
        page.screenshot(path=str(png_path), full_page=True)
        boxes = page.evaluate(FIND_BOXES)
        browser.close()
    return boxes


def _route(route):
    url = route.request.url
    if "cdn.tailwindcss.com" in url:
        route.fulfill(path=str(TAILWIND), content_type="application/javascript")
    elif url.startswith("file:"):
        route.continue_()
    else:
        route.abort()


def render(html_path, png_path):
    """Render in a separate Python process (Streamlit on Windows can't start a browser in its own thread)."""
    result = subprocess.run([sys.executable, __file__, str(html_path), str(png_path)],
                            capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        raise RuntimeError("Rendering failed: " + result.stderr.strip()[-500:])
    return json.loads(result.stdout)


if __name__ == "__main__":
    print(json.dumps(_render_here(sys.argv[1], sys.argv[2])))
