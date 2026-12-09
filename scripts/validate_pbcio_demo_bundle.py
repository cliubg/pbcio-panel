"""Validate one installed PBCIO sample bundle without network access."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.data_providers.pbcio_demo.schema import (  # noqa: E402
    DemoSampleError,
    validate_sample_bundle,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args()
    try:
        result = validate_sample_bundle(args.bundle)
    except (DemoSampleError, OSError, ValueError) as exc:
        parser.exit(1, f"样本 bundle 校验未通过：{exc}\n")
    summary = result.health()
    summary["file_count"] = sum(1 for path in result.root.rglob("*") if path.is_file())
    summary["row_count"] = sum(item["rows"] for item in summary["datasets"])
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
