#!/usr/bin/env python3
"""Publish an MRRC Watch ESP32-S3 build into downloads/watch."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import make_passport_firmware as shared


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--notes", default="")
    parser.add_argument("--out", required=True)
    parser.add_argument("--base-url",
                        default="https://www.vlsc.net/mrrc_modern/downloads/watch")
    parser.add_argument("--allow-dirty", action="store_true")
    args = parser.parse_args(argv)

    build_dir = Path(args.build).expanduser()
    flash_args = build_dir / "flash_args"
    if not flash_args.is_file():
        print(f"error: {flash_args} not found", file=sys.stderr)
        return 2
    if shared.build_is_dirty(build_dir) and not args.allow_dirty:
        print("error: build is stamped -dirty; use --allow-dirty only for a bench test",
              file=sys.stderr)
        return 2
    try:
        options, images = shared.parse_flash_args(flash_args.read_text(encoding="utf-8"))
        blob = shared.merge_images(build_dir, images)
    except shared.BuildError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    entry = shared.entry_for(args.version, blob, args.notes, chip="esp32s3",
                             base_url=args.base_url,
                             flash_size=options.get("flash_size", ""))
    name = f"mrrc-watch-{args.version}-merged.bin"
    entry["_filename"] = name
    entry["url"] = f"{args.base_url}/{name}"
    entry["flashMode"] = "dout"
    entry["flashFreq"] = "80m"
    entry["nvsSize"] = 0x4000

    out = Path(args.out).expanduser()
    image_path = out / name
    out.mkdir(parents=True, exist_ok=True)
    image_path.write_bytes(blob)
    doc = shared.update_catalog(out / "firmware.json", entry)
    doc["product"] = "MRRC-Watch"
    (out / "firmware.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"image   {image_path} ({len(blob)} B)")
    print(f"sha256  {entry['sha256']}")
    print(f"catalog {out / 'firmware.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
