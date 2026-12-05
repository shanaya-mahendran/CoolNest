"""Capture every page at 1440 px and 820 px for submission/screenshots/.

    python scripts/measure_startup.py      # not needed; this script starts its own server
    python scripts/shots.py

Starts the app headless on a free port, visits every page with Chromium, waits for the
Streamlit body and its charts to settle, and writes one PNG per page per width. This is
a development tool only; Playwright is not a runtime dependency of the app.
"""

from __future__ import annotations

import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "submission" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)

PAGES = (
    ("dashboard", "/"),
    ("assumptions", "/Assumptions_and_Sources"),
    ("simulation_lab", "/Simulation_Lab"),
    ("storage_map", "/Storage_Map"),
    ("energy", "/Energy_Intelligence"),
    ("inventory", "/Inventory"),
    ("shelf_life", "/Shelf_Life"),
    ("live_room", "/Live_Room"),
    ("test_results", "/Test_Results"),
    ("reports", "/Reports"),
    ("settings", "/Settings"),
    ("fault_demo", "/Fault_Demo"),
)

WIDTHS = (1440, 820)


def settle(page) -> None:
    """Wait until no spinner has been visible for 2.5 s.

    Streamlit swaps placeholder nodes while a script reruns, so a single check can
    catch the gap between two runs and shoot a half-drawn page.
    """
    for _ in range(120):
        if page.query_selector('[data-testid="stSpinner"]') is None:
            page.wait_for_timeout(2_500)
            if page.query_selector('[data-testid="stSpinner"]') is None:
                return
        else:
            page.wait_for_timeout(1_000)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def main() -> int:
    import argparse

    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="*", help="page slugs to shoot (default: all)")
    args = parser.parse_args()
    pages = [item for item in PAGES if not args.only or item[0] in args.only]

    port = free_port()
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(ROOT / "app.py"),
            "--server.headless",
            "true",
            "--server.port",
            str(port),
            "--browser.gatherUsageStats",
            "false",
        ],
        cwd=str(ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(120):
            try:
                urllib.request.urlopen(f"{base}/_stcore/health", timeout=2)
                break
            except Exception:
                time.sleep(0.25)
        shots = 0
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for width in WIDTHS:
                page = browser.new_page(viewport={"width": width, "height": 1000})
                for name, path in pages:
                    page.goto(f"{base}{path}", wait_until="load", timeout=120_000)
                    # The websocket has to connect and the script has to run before
                    # anything is painted: wait for the nav, then for real text.
                    page.wait_for_selector('[data-testid="stSidebarNav"]', timeout=90_000)
                    page.wait_for_function(
                        "() => document.body.innerText.trim().length > 400", timeout=90_000
                    )
                    page.wait_for_selector('[data-testid="stAppViewContainer"]', timeout=90_000)
                    # A 14-day run takes up to ~15 s and its spinner appears only
                    # after the first paint, so wait for it to show, then to clear.
                    try:
                        page.wait_for_selector('[data-testid="stSpinner"]', timeout=8_000)
                    except Exception:
                        pass
                    settle(page)
                    # Plotly paints its SVG after the container exists; without this a
                    # chart page can be shot as an empty box.
                    try:
                        page.wait_for_selector(".js-plotly-plot .main-svg", timeout=15_000)
                    except Exception:
                        pass
                    page.wait_for_function(
                        "() => (document.querySelector('[data-testid=\"stMain\"]')"
                        "?.innerText || '').trim().length > 120",
                        timeout=60_000,
                    )
                    page.wait_for_timeout(3_000)
                    target = OUT / f"{name}_{width}.png"
                    page.screenshot(path=str(target), full_page=True)
                    print(f"{target.relative_to(ROOT)}")
                    shots += 1
                page.close()
            browser.close()
        print(f"{shots} screenshots written")
        return 0
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


if __name__ == "__main__":
    raise SystemExit(main())
