#!/usr/bin/env python
"""Push-up MediaPipe-33 dataset CLI.

Examples::

    python scripts/pushup_dataset.py init
    python scripts/pushup_dataset.py validate
    python scripts/pushup_dataset.py build
    python scripts/pushup_dataset.py split --seed 42
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ML_ROOT = Path(__file__).resolve().parents[1]
if str(ML_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ML_ROOT / "src"))

from sifra_ml.collection.pushup_dataset import (  # noqa: E402
    CollectionError,
    build_dataset,
    init_dataset,
    write_build_outputs,
    write_splits,
)


def _build(root: Path):
    result = build_dataset(root)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=ML_ROOT / "datasets" / "pushup_mp33",
        help="private dataset root (default: datasets/pushup_mp33)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="create the private dataset layout")
    sub.add_parser("validate", help="validate recordings without writing outputs")
    sub.add_parser("build", help="validate and write processed sequences")
    split = sub.add_parser("split", help="write participant-grouped splits")
    split.add_argument("--seed", type=int, default=42)
    split.add_argument("--train", type=float, default=0.6)
    split.add_argument("--validation", type=float, default=0.2)

    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            root = init_dataset(args.root)
            print(json.dumps({"initialized": str(root)}))
            return 0

        if args.command == "validate":
            result = _build(args.root)
            print(json.dumps({
                "recordings_accepted": result.recordings,
                "participants": result.participants,
                "sequences": int(len(result.sequences)),
                "rejected": len(result.rejected),
                "rejections": result.rejected[:5],
            }, indent=2))
            return 1 if result.rejected else 0

        if args.command == "build":
            result = _build(args.root)
            manifest = write_build_outputs(result, args.root)
            print(json.dumps(manifest, indent=2))
            return 0

        if args.command == "split":
            import pandas as pd

            sequences = pd.read_csv(args.root / "processed" / "sequences.csv")
            test = round(1 - args.train - args.validation, 6)
            report = write_splits(
                sequences,
                args.root,
                ratios=(args.train, args.validation, test),
                seed=args.seed,
            )
            print(json.dumps(report["class_balance"], indent=2))
            return 0
    except (CollectionError, ValueError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
