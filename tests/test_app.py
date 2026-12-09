"""End-to-end UI test using Streamlit's AppTest (no browser, no API calls)."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def _run_example(button_label: str) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    at.toggle[0].set_value(False).run()          # offline mode: deterministic, no API cost
    next(b for b in at.button if b.label == button_label).click().run()
    at.button(key="FormSubmitter:product_form-Analyse sustainability").click().run()
    return at


def test_app_loads_without_errors():
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    assert not at.exception
    assert "GreenSpec AI" in [t.value for t in at.title]


def test_example_flow_produces_results():
    at = _run_example("Steel chair")
    assert not at.exception
    assert not at.error
    headers = [s.value for s in at.subheader]
    assert any("Steel chair" in h for h in headers)
    md = " ".join(m.value for m in at.markdown)
    assert "Greener alternatives" in md and "Regulatory check" in md


def test_validation_errors_shown_for_empty_form():
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    at.button(key="FormSubmitter:product_form-Analyse sustainability").click().run()
    errors = [e.value for e in at.error]
    assert "Enter a product name." in errors
    assert "Choose a manufacturing process." in errors
