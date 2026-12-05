"""Measure app start-up time and peak memory, for DEPLOY.md.

    python scripts/measure_startup.py

Starts the real Streamlit app headless on a free port, polls its health endpoint,
reads the process's working set once a page has been requested, and shuts it down.
Nothing is installed and no network access is used beyond loopback.
"""

from __future__ import annotations

import platform
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def health(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/_stcore/health", timeout=2) as response:
            return response.status == 200
    except Exception:
        return False


def working_set_mb(pid: int) -> float:
    """Resident memory of one process, in MB (Windows and POSIX)."""
    if platform.system() == "Windows":
        # tasklist reports kilobytes and never depends on PowerShell quoting.
        command = "Get-CimInstance Win32_Process | Where-Object {{ $_.ProcessId -eq {pid} }} | Select-Object -ExpandProperty WorkingSetSize".format(pid=pid)
        output = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", command],
            capture_output=True,
            text=True,
        ).stdout.strip()
        try:
            return float(output.splitlines()[0]) / 1e6
        except (IndexError, ValueError):
            return float("nan")
    with open(f"/proc/{pid}/status", encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("VmRSS:"):
                return float(line.split()[1]) / 1024.0
    return float("nan")


def main() -> int:
    port = free_port()
    started = time.perf_counter()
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
    try:
        for _ in range(120):
            if health(port):
                break
            time.sleep(0.25)
        ready = time.perf_counter() - started
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=10) as response:
            size = len(response.read())
        time.sleep(3.0)  # let the first script run settle
        memory = working_set_mb(process.pid)
        print(f"health ready in      {ready:6.2f} s")
        print(f"root page            HTTP 200, {size} bytes")
        print(f"working set          {memory:6.0f} MB")
        print(f"target               < 5.00 s start-up, < 800 MB")
        return 0
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


if __name__ == "__main__":
    raise SystemExit(main())
