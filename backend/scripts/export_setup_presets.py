# SPDX-License-Identifier: AGPL-3.0-or-later
"""From backend/, run python -m scripts.export_setup_presets to refresh setup defaults."""

import argparse
import json
from pathlib import Path

from app.api.v1.organization_features import PRESETS

SNAPSHOT = Path(__file__).resolve().parents[2] / "frontend/src/lib/setup-presets.json"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    expected = json.dumps({"version": 1, "presets": PRESETS}, indent=2, sort_keys=True) + "\n"
    if args.check:
        if not SNAPSHOT.exists() or SNAPSHOT.read_text() != expected:
            raise SystemExit("Setup defaults differ. From backend/ run python -m scripts.export_setup_presets")
    else:
        SNAPSHOT.write_text(expected)


if __name__ == "__main__":
    main()
