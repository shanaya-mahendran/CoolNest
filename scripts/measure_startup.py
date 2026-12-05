"""Measure cold start-up, first page render and peak memory (psutil).

    python scripts/measure_startup.py

Starts the real app headless on a free port, opens it in Chromium and times how long
the dashboard takes to show its content, then reports the peak resident memory of the
server process tree while a page is built. Nothing is installed and only loopback is
used.

``psutil`` and ``playwright`` are development tools (requirements-dev.txt); the app
does not import either.
"""

from __future__ import annotations

import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET_S = 3.0


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def health(port: int) -> bool:
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/_stcore/health", timeout=2
        ) as response:
            return response.status == 200
    except Exception:
        return False


def tree_rss_mb(process) -> float:
    total = 0
    try:
        total += process.memory_info().rss
        for child in process.children(recursive=True):
            try:
                total += child.memory_info().rss
            except Exception:
                pass
    except Exception:
        pass
    return total / 1e6


def main() -> int:
    import psutil
    from playwright.sync_api import sync_playwright

    port = free_port()
    started = time.perf_counter()
    child = subprocess.Popen(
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
    process = psutil.Process(child.pid)
    peak = 0.0
    try:
        for _ in range(240):
            if health(port):
                break
            time.sleep(0.1)
        ready = time.perf_counter() - started

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            load_started = time.perf_counter()
            page.goto(f"http://127.0.0.1:{port}/", wait_until="load")
            page.wait_for_selector('[data-testid="stSidebarNav"]', timeout=90_000)
            page.wait_for_function(
                "() => /TONNES RECEIVED/i.test(document.body.innerText)",
                timeout=90_000,
            )
            first_paint = time.perf_counter() - load_started
            for _ in range(40):
                peak = max(peak, tree_rss_mb(process))
                page.wait_for_timeout(250)
            page.wait_for_timeout(500)
            peak = max(peak, tree_rss_mb(process))
            browser.close()
    finally:
        child.terminate()
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            child.kill()

    print(f"server health in      {ready:5.2f} s")
    print(f"first dashboard paint {first_paint:5.2f} s   (target under {TARGET_S:.0f} s)")
    print(f"peak resident memory  {peak:5.0f} MB   (process tree, psutil)")
    verdict = "PASS" if first_paint < TARGET_S else "FAIL"
    print(f"{verdict}: first load under {TARGET_S:.0f} s")
    return 0 if first_paint < TARGET_S else 1


if __name__ == "__main__":
    raise SystemExit(main())
