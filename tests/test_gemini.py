from gemini import STYLES, Gemini, extract_html, extract_json


def test_extract_html_from_code_block():
    text = "Sure!\n```html\n<!DOCTYPE html><html><body>Hi</body></html>\n```\nEnjoy."
    assert extract_html(text) == "<!DOCTYPE html><html><body>Hi</body></html>"


def test_extract_json_ignores_extra_text():
    assert extract_json('Here: {"layout_score": 7} done') == {"layout_score": 7}
    assert extract_json("not json") == {}


def test_critique_cleans_up_the_answer(monkeypatch, sketch):
    gemini = Gemini("test-key", style="Playful")
    monkeypatch.setattr(gemini, "ask", lambda *a, **k: ('{"layout_score": 42, "fix_instructions": ["x"]}', 5))
    review, tokens = gemini.critique(sketch, sketch, 0.5, [])
    assert review["layout_score"] == 10 and review["missing_components"] == [] and tokens == 5
    assert STYLES["Playful"] in gemini.system


def test_uses_the_gemini_endpoint():
    gemini = Gemini("test-key")
    assert "generativelanguage.googleapis.com" in str(gemini.client.base_url)
