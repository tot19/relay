# SPDX-License-Identifier: Apache-2.0
"""Optional offline extractor. Pass only the two pinned, inspected MIT fixture-generator files."""

import argparse, hashlib, json, sys, tempfile
from pathlib import Path


def schedules(src):
    with tempfile.TemporaryDirectory() as td:
        pkg = Path(td) / "pinned_fixture"
        pkg.mkdir()
        for name, want in {
            "arcs": "4b73a42f20b60c3af2d6c168102134cb27fa701c4369345259ed4d7da0c67501",
            "world": "d5ad8b566b62c87cdb90ef37c09c1f43cd5fb31b6929a9e7eccb80e19d975ed3",
        }.items():
            code = (src / (name + ".py")).read_bytes()
            if hashlib.sha256(code).hexdigest() != want:
                raise ValueError("unreviewed fixture source")
            (pkg / (name + ".py")).write_bytes(code)
        (pkg / "__init__.py").touch()
        sys.path.insert(0, td)
        from pinned_fixture.arcs import generate_arc

        out = []
        for seed in (1231, 1237, 1249):
            for seq in range(4):
                for kind in ("hard", "implicit"):
                    arc = generate_arc(
                        f"diag-{seq}", seed, 6, dep_ratio=0.2, difficulty=kind
                    )
                    (probe,) = [e for e in arc.episodes if e.task.dependent]
                    (update,) = [
                        e
                        for e in arc.episodes
                        if e.task.task_id.endswith("-update-refund")
                    ]
                    triple = [probe.task.plant_episode, update.index, probe.index]
                    assert 0 <= triple[0] < triple[1] < triple[2] < 6
                    out.append(dict(seed=seed, arc=seq, style=kind, positions=triple))
        return out


if __name__ == "__main__":
    assert __debug__ and sys.flags.isolated
    ap = argparse.ArgumentParser()
    ap.add_argument("sources", type=Path)
    args = ap.parse_args()
    print(json.dumps(schedules(args.sources), sort_keys=True, indent=2))
