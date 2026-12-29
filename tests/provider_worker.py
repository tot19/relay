# SPDX-License-Identifier: Apache-2.0
"""Test worker only. Substitute the child that intercepts vendor HTTP sends."""

import sys, asyncio, os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import multi
from shared import inference

if __name__ == "__main__":
    assert __debug__ and sys.argv[1:] == ["worker"]
    assert os.environ.get("AWS_ACCESS_KEY_ID", "").startswith("FAKE")
    inference.ENTRY = Path(__file__).resolve().with_name("provider_double.py")
    asyncio.run(multi.main(multi.parser().parse_args()))
