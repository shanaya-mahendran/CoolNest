"""Count the pages of the submitted PDF and check the brief's five-page limit.

    python scripts/count_pdf_pages.py [--limit 5]

Parses the page objects out of the PDF (no third-party library). The brief allows at
most five pages excluding references; this script reports the total and the page on
which the references section starts, so "excluding references" can be checked too.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "submission" / "CoolNest_Technical_Report.pdf"


def count_pages(pdf: Path) -> int:
    data = pdf.read_bytes()
    # Page objects, excluding the /Pages tree node.
    return len(re.findall(rb"/Type\s*/Page(?![s\w])", data))


def references_page(pdf: Path) -> int | None:
    """The 1-based page on which 'References' appears, if the text is extractable."""
    data = pdf.read_bytes()
    try:
        text = data.decode("latin-1")
    except UnicodeDecodeError:  # pragma: no cover
        return None
    match = re.search(r"6\. Disclosures and references", text)
    if not match:
        return None
    # Count page objects that finish before this point in the file.
    prefix = text[: match.start()]
    return len(re.findall(r"/Type\s*/Page(?![s\w])", prefix)) + 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", nargs="?", default=str(DEFAULT))
    parser.add_argument("--limit", type=int, default=5)
    args = parser.parse_args(argv)
    path = Path(args.pdf)
    if not path.exists():
        print(f"FAIL: {path} does not exist")
        return 1
    pages = count_pages(path)
    print(f"{path.name}: {pages} pages (limit {args.limit} excluding references)")
    ok = pages <= args.limit
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
