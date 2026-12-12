"""PixelPlot web app. Run with: streamlit run app.py"""
import base64
import io
import json
import re
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components
from PIL import Image

from gemini import DEFAULT_MODEL, STYLES, Gemini
from layout import clean_drawing, clean_photo
from pipeline import PROJECT_DIR, edit, list_replays, load_trace, run, save_replay, set_primary, site_zip

st.set_page_config(page_title="PixelPlot", page_icon="✏️", layout="wide")
st.markdown(f"<style>{(PROJECT_DIR / 'style.css').read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)
sketch_canvas = components.declare_component("sketch_canvas", path=str(PROJECT_DIR / "components" / "sketch_canvas"))
EXAMPLES = {p.stem: p for p in sorted((PROJECT_DIR / "examples" / "sketches").glob("*.png"))}


def title(num, text):
    st.markdown(f'<div class="s2u-step"><div class="num">{num}</div><div class="title">{text}</div></div>',
                unsafe_allow_html=True)


def page_for_preview(html):
    """Make the page work inside the app with no internet: inline Tailwind and the placeholder image."""
    tailwind = (PROJECT_DIR / "assets" / "tailwind.js").read_text(encoding="utf-8")
    image = base64.b64encode((PROJECT_DIR / "assets" / "placeholder.png").read_bytes()).decode()
    html = re.sub(r'<script[^>]*cdn\.tailwindcss\.com[^>]*></script>', lambda _: f"<script>{tailwind}</script>", html)
    return html.replace("placeholder.png", f"data:image/png;base64,{image}")


def open_in_new_tab_button(html):
    """A button that opens the page in a new browser tab (the page is handed over as a blob, no server needed)."""
    page = json.dumps(html).replace("</", "<\\/")  # so the page's own </script> tags don't end this script
    components.html(f"""<script>const page = {page};</script>
        <button onclick="window.open(window.URL.createObjectURL(new Blob([page], {{type: 'text/html'}})), '_blank')"
        style="width:100%;padding:.6rem;font:700 15px Nunito,sans-serif;color:#fff;background:#E8590C;
        border:2px solid #2B2A28;border-radius:12px;cursor:pointer">Open in a new tab</button>""", height=50)


def key_panel():
    """The Gemini key lives only in this browser tab's session. It is never written to disk."""
    st.markdown("### Your Gemini key")
    key = st.session_state.get("api_key", "")
    if key:
        st.caption("Key added. It is kept only while this page is open.")
        if st.button("Remove key", width="stretch"):
            st.session_state.api_key = ""
            st.rerun()
        return key
    with st.form("key_form", border=False):
        typed = st.text_input("Paste your key", type="password", placeholder="AIza…")
        if st.form_submit_button("Use this key", type="primary", width="stretch") and typed.strip():
            st.session_state.api_key = typed.strip()
            st.rerun()
    st.caption("Get a free key at [aistudio.google.com/apikey](https://aistudio.google.com/apikey).")
    return ""


def scroll_to_result():
    """Smoothly scroll the app down to the result card (runs once, right after a page is made)."""
    components.html("""<script>setTimeout(() => window.parent.document.querySelector(".st-key-result")
        ?.scrollIntoView({behavior: "smooth", block: "start"}), 400);</script>""", height=0)


def choose_sketch():
    """Returns (image, name, drawn_with_mouse), or (None, ...) if nothing is ready yet."""
    source = st.radio("Sketch", ["Upload", "Draw", "Example", "Offline replay"], horizontal=True,
                      label_visibility="collapsed")
    if source == "Upload":
        file = st.file_uploader("Upload a sketch", type=["png", "jpg", "jpeg", "webp"])
        if not file:
            return None, "", False
        image = Image.open(file).convert("RGB")
        if st.toggle("Clean up the photo", value=False, help="For phone photos of paper: removes shadows."):
            image = clean_photo(image)
        st.image(image, width="stretch")
        return image, Path(file.name).stem, False
    if source == "Draw":
        drawn = sketch_canvas(key="sketch_canvas", default=None)
        if isinstance(drawn, str) and drawn.startswith("data:image"):
            image = clean_drawing(Image.open(io.BytesIO(base64.b64decode(drawn.split(",", 1)[1]))))
            with st.expander("What the AI will see"):
                st.image(image, width="stretch")
            return image, "drawing", True
        return None, "", False
    if source == "Example":
        name = st.selectbox("Example", list(EXAMPLES), label_visibility="collapsed")
        image = Image.open(EXAMPLES[name]).convert("RGB")
        st.image(image, width="stretch")
        return image, name, False
    replays = {p.name: p for p in list_replays()}
    if not replays:
        st.info("No saved replays yet.")
    else:
        pick = st.selectbox("Saved run", list(replays), label_visibility="collapsed")
        st.caption("Shows a saved run again. No key or internet needed.")
        if st.button("Play replay", type="primary", width="stretch"):
            st.session_state.trace = load_trace(replays[pick])
            st.session_state.is_replay = True
    return None, "", False


def show_round(folder, step, best):
    with st.container(border=True):
        label = "First version" if step["iteration"] == 0 else f"Round {step['iteration']}"
        badge = " ⭐ final" if step["iteration"] == best else ("" if step["accepted"] else " ↩️ rolled back")
        left, right = st.columns([1, 2])
        left.image(str(folder / step["screenshot"]), width="stretch")
        if "edit" in step:
            st.markdown(f"**Edit, version {step['iteration']}{badge}**: \"{step['edit']}\" ({step['note']})")
            right.code((folder / step["diff"]).read_text(encoding="utf-8")[:20000], language="diff", height=240)
            return
        st.markdown(f"**{label}{badge}**: score {step['score']}/10, layout IoU {step['iou']:.2f}, "
                    f"{step['seconds']:.0f} s, {step['tokens']} tokens")
        review = step["review"]
        for heading, key in [("Missing", "missing_components"), ("Misaligned", "alignment_errors"),
                             ("Fixes asked for", "fix_instructions")]:
            if review.get(key):
                right.markdown(f"*{heading}:*\n" + "\n".join(f"- {item}" for item in review[key][:4]))
        if step["note"]:
            right.caption(step["note"])


def is_replay():
    return st.session_state.get("is_replay", False)


def gemini():
    """A Gemini client with the key, model and style chosen on the page."""
    state = st.session_state
    return Gemini(state.api_key, state.get("model", DEFAULT_MODEL), state.style)


def show_error(error):
    st.error(f"{type(error).__name__}: {error}")


def edit_box(trace):
    if is_replay():
        st.caption("Replays can't be edited. Make a new page to try edits.")
        return
    with st.form("edit_form", clear_on_submit=True, border=False):
        instruction = st.text_input("What should change?", placeholder="e.g. make the button blue, add a footer")
        clicked = st.form_submit_button("Change it", type="primary", disabled=not st.session_state.get("api_key"))
    if clicked and instruction.strip():
        with st.spinner(f"Changing: {instruction}…"):
            try:
                st.session_state.trace = edit(trace, gemini(), instruction.strip())
                st.rerun()
            except Exception as error:  # show any API or browser problem in plain words
                show_error(error)
    if "edit" in trace["steps"][-1]:
        st.success(f"Done: version {trace['steps'][-1]['iteration']}, {trace['steps'][-1]['note']}.")


def show_result(trace):
    folder = Path(trace["folder"])
    steps = {s["iteration"]: s for s in trace["steps"]}
    best, first = steps[trace["best"]], steps[0]

    title("3", "Your page")
    if is_replay():
        st.caption(f"Replay of a saved run ({trace['model']}).")
    a, b, c, d = st.columns(4)
    a.metric("Reviewer score", f"{best['score']}/10", delta=best["score"] - first["score"] or None)
    b.metric("Layout IoU", f"{best['iou']:.2f}", delta=round(best["iou"] - first["iou"], 2) or None)
    c.metric("Time", f"{trace['total_seconds']:.0f} s")
    d.metric("Tokens", f"{trace['total_tokens']:,}")
    st.caption(f"Stopped because: {trace['stop_reason']}.")
    current = trace.get("final", trace["best"])
    pick = st.radio("Primary version", list(steps), index=list(steps).index(current), horizontal=True,
                    format_func=lambda i: f"Version {i}" + (" (AI's pick)" if i == trace["best"] else ""),
                    key=f"primary_{folder.name}_{len(steps)}", help="The version you preview, download and edit.")
    if pick != current and not is_replay():
        set_primary(trace, pick)
    final = steps[pick]
    html = (folder / final["html"]).read_text(encoding="utf-8")
    open_in_new_tab_button(page_for_preview(html))
    st.download_button("Download the page (HTML, CSS and JS files)", site_zip(html), file_name=f"{trace['name']}.zip",
                       mime="application/zip", type="primary", on_click="ignore", width="stretch")

    side, rounds = st.tabs(["Side by side", "Each round"])
    with side:
        left, right = st.columns(2)
        left.markdown("**Sketch**")
        left.image(str(folder / "sketch.png"), width="stretch")
        right.markdown(f"**Primary page (version {final['iteration']})**")
        right.image(str(folder / final["screenshot"]), width="stretch")
        edit_box(trace)
        if not is_replay() and st.button("Save this run as an offline replay"):
            st.success(f"Saved to demo_replays/{save_replay(trace).name}")
    with rounds:
        for step in trace["steps"]:
            show_round(folder, step, final["iteration"])

st.markdown('<div class="s2u-brand"><div class="logo">PixelPlot</div>'
            '<div class="tag">Turn a rough sketch into a real web page.</div></div>', unsafe_allow_html=True)

left, right = st.columns([3, 2])
with left.container(border=True, key="sketch_card"):
    title("1", "Your sketch")
    sketch, name, drawn = choose_sketch()
with right.container(border=True, key="make_card"):
    title("2", "Make it")
    topic_col, style_col = st.columns([1.3, 1])
    topic = topic_col.text_input("What's it for?", placeholder="e.g. a bakery, a gym sign-up",
                                 help="Gives the page a fitting name, real text and colours. The layout still "
                                      "comes from your sketch.")
    style_col.selectbox("Style", list(STYLES), key="style", help="Modern: polished. Minimal: clean, lots "
                        "of space. Playful: bright and fun. Wireframe: plain grey.")
    rounds = st.slider("Fix-up rounds", 0, 3, 1, help="How many times the AI reviews and fixes its own page.")
    api_key = st.session_state.get("api_key", "")
    if not api_key:
        st.warning("Add your Gemini key below to make new pages. Replays work without it.")
    if st.button("Make it!", type="primary", disabled=not (api_key and sketch), width="stretch"):
        with st.status("Working…", expanded=True) as status:
            try:
                trace = run(sketch, gemini(), topic, rounds, drawn, name, log=st.write)
                st.session_state.trace, st.session_state.is_replay, st.session_state.scroll = trace, False, True
                status.update(label="Done!", state="complete", expanded=False)
            except Exception as error:  # show any API or browser problem in plain words
                status.update(label="Something went wrong", state="error")
                show_error(error)
    key_panel()
    with st.expander("Gemini model"):
        st.text_input("Model name", DEFAULT_MODEL, key="model")

if "trace" in st.session_state:
    with st.container(border=True, key="result"):
        show_result(st.session_state.trace)
    if st.session_state.pop("scroll", False):
        scroll_to_result()
