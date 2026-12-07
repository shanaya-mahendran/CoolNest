"""Check a deployed CoolNest URL: the health endpoint and every page.

    python scripts/smoke_url.py https://your-app.streamlit.app
    python scripts/smoke_url.py http://127.0.0.1:8501 --timeout 30

Standard library only, so it runs anywhere the app runs. A page that returns 200
is *reachable*; Streamlit renders client-side, so this proves the server answers
and the page exists, not that every widget rendered. Look at the app for that.
"""

from __future__ import annotations

import argparse
import sys
import time
import urllib.error
import urllib.request

# pages/<n>_<Name>.py is served at /<Name>
PAGES = (
    "Assumptions_and_Sources",
    "Simulation_Lab",
    "Storage_Map",
    "Energy_Intelligence",
    "Inventory",
    "Shelf_Life",
    "Live_Room",
    "Test_Results",
    "Reports",
    "Settings",
    "Fault_Demo",
)


def fetch(url: str, timeout: float) -> tuple[int, int, float]:
    request = urllib.request.Request(url, headers={"User-Agent": "coolnest-smoke/1.0"})
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
            return response.status, len(body), time.perf_counter() - started
    except urllib.error.HTTPError as exc:
        return exc.code, 0, time.perf_counter() - started
    except urllib.error.URLError as exc:
        print(f"  !! {url} -> {exc.reason}")
        return 0, 0, time.perf_counter() - started


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url", help="for example https://coolnest.streamlit.app")
    parser.add_argument("--timeout", type=float, default=45.0)
    args = parser.parse_args(argv)
    base = args.base_url.rstrip("/")

    checks = [("health", f"{base}/_stcore/health"), ("root", f"{base}/")]
    checks += [(name, f"{base}/{name}") for name in PAGES]

    failures = 0
    for name, url in checks:
        status, size, elapsed = fetch(url, args.timeout)
        ok = status == 200 and size > 0
        print(
            f"{'ok  ' if ok else 'FAIL'} {name:26s} {status} {size:>8d} bytes "
            f"{elapsed:6.2f}s"
        )
        if not ok:
            failures += 1
    print(f"\n{len(checks) - failures}/{len(checks)} checks passed")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
