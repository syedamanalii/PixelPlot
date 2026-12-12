import json

from layout import page_boxes
import pytest

from pipeline import edit, list_replays, load_trace, run, save_replay
from renderer import render
from tests.conftest import PAGE


def quiet_run(sketch, gemini, folder, **options):
    """Run the loop without printing progress messages."""
    return run(sketch, gemini, runs_dir=folder, log=lambda message: None, **options)


def test_render_uses_local_tailwind(tmp_path):
    (tmp_path / "page.html").write_text(PAGE)
    boxes = render(tmp_path / "page.html", tmp_path / "page.png")
    kinds = {b["kind"] for b in boxes}
    assert {"block", "image", "button"} <= kinds  # the blue navbar only shows if Tailwind loaded
    assert (tmp_path / "page.png").stat().st_size > 1000
    assert all(0 <= b["x0"] <= 1 for b in page_boxes(boxes))


def test_loop_keeps_a_better_fix(tmp_path, sketch, fake):
    gemini = fake(scores=[6, 8])
    trace = quiet_run(sketch, gemini, tmp_path, max_iters=1)
    assert [s["score"] for s in trace["steps"]] == [6, 8] and trace["best"] == 1
    assert "Buy it now" in (tmp_path.glob("*/final.html").__next__()).read_text()


def test_loop_rolls_back_a_worse_fix(tmp_path, sketch, fake):
    trace = quiet_run(sketch, fake(scores=[7, 5]), tmp_path, max_iters=1)
    assert trace["best"] == 0 and not trace["steps"][1]["accepted"]


def test_loop_stops_early_when_good(tmp_path, sketch, fake):
    gemini = fake(scores=[9])
    trace = quiet_run(sketch, gemini, tmp_path, max_iters=3)
    assert len(trace["steps"]) == 1 and "refine" not in gemini.calls


def test_replay_round_trip_has_no_full_paths(tmp_path, sketch, fake):
    trace = quiet_run(sketch, fake(scores=[6, 8]), tmp_path / "runs", max_iters=1)
    folder = save_replay(trace, tmp_path / "replays")
    assert list_replays(tmp_path / "replays") == [folder]
    text = (folder / "trace.json").read_text()
    assert str(tmp_path) not in text and "folder" not in json.loads(text)
    assert load_trace(folder)["best"] == 1


def test_bundled_replays_load():
    replays = list_replays()
    assert len(replays) >= 5
    for folder in replays:
        trace = load_trace(folder)
        for step in trace["steps"]:
            assert (folder / step["html"]).exists() and (folder / step["screenshot"]).exists()


def test_edit_adds_a_new_final_version(tmp_path, sketch, fake):
    gemini = fake(scores=[9])
    trace = edit(quiet_run(sketch, gemini, tmp_path), gemini, "make the button green")
    step = trace["steps"][-1]
    assert trace["final"] == step["iteration"] == 1 and trace["best"] == 0
    assert "bg-green-500" in (tmp_path.glob("*/final.html").__next__()).read_text()
    assert "1 line(s) changed" in step["note"] and load_trace(trace["folder"])["final"] == 1
    with pytest.raises(ValueError):
        edit(trace, gemini, "do nothing")


def test_download_splits_html_css_and_js():
    import io
    import zipfile

    from pipeline import site_zip
    page = ("<html><head><script src=\"https://cdn.tailwindcss.com\"></script><style>h1{color:red}</style></head>"
            "<body><h1>Hi</h1><script>console.log(1)</script></body></html>")
    files = zipfile.ZipFile(io.BytesIO(site_zip(page)))
    assert set(files.namelist()) == {"index.html", "style.css", "script.js", "placeholder.png"}
    index = files.read("index.html").decode()
    assert "<style" not in index and "console.log" not in index and "cdn.tailwindcss.com" in index
    assert 'href="style.css"' in index and 'src="script.js"' in index
    assert files.read("style.css").decode().strip() == "h1{color:red}"
    assert files.read("script.js").decode().strip() == "console.log(1)"


def test_an_earlier_version_can_be_made_primary(tmp_path, sketch, fake):
    from pipeline import set_primary
    trace = quiet_run(sketch, fake(scores=[6, 8]), tmp_path, max_iters=1)
    set_primary(trace, 0)
    assert load_trace(trace["folder"])["final"] == 0 and trace["best"] == 1
    assert "Buy now" in (tmp_path.glob("*/final.html").__next__()).read_text()
