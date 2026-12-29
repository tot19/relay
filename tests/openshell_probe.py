# SPDX-License-Identifier: Apache-2.0
"""Only offline validation here. All live diagnostics must pass through the application."""

import argparse
import asyncio
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shared.openshell import OpenShell  # noqa: E402

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", required=True, type=Path)
    asyncio.run(OpenShell(parser.parse_args().cli).lint())
    print("Policy lint passed. No live sandbox requested.")
