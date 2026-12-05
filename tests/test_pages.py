"""Smoke test: every page loads with no error (UI concept section 6.6)."""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
PAGES = (
    "app.py",
    "pages/1_Assumptions_and_Sources.py",
    "pages/2_Simulation_Lab.py",
    "pages/3_Storage_Map.py",
    "pages/4_Energy_Intelligence.py",
    "pages/5_Inventory.py",
    "pages/6_Shelf_Life.py",
    "pages/7_Live_Room.py",
    "pages/8_Test_Results.py",
    "pages/11_Fault_Demo.py",
    "pages/9_Reports.py",
    "pages/10_Settings.py",
)


@pytest.mark.parametrize("page", PAGES)
def test_page_loads_without_exception(page):
    app = AppTest.from_file(str(ROOT / page), default_timeout=180)
    app.run()
    assert not app.exception, f"{page}: {app.exception}"
    assert not app.error, f"{page}: first error is {app.error[0].value if app.error else None}"
