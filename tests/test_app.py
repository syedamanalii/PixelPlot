from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def test_offline_replay_is_always_offered_and_plays():
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert "Offline replay" in at.radio[0].options
    at.radio[0].set_value("Offline replay").run()
    next(b for b in at.button if b.label == "Play replay").click().run()
    assert not at.exception
    assert any("Reviewer score" in m.label for m in at.metric)


def test_key_is_kept_in_the_page_only(tmp_path):
    at = AppTest.from_file(APP, default_timeout=60).run()
    next(t for t in at.text_input if t.label == "Paste your key").input("AIza-test-key")
    next(b for b in at.button if b.label == "Use this key").click().run()
    assert at.session_state.api_key == "AIza-test-key"
    project = Path(APP).parent
    assert not any("AIza-test-key" in p.read_text(errors="ignore") for p in project.rglob("*") if p.is_file()
                   and p.suffix in {".json", ".env", ".toml", ".txt"})
