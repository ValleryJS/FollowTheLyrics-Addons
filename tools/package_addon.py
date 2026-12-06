#!/usr/bin/env python3
"""Package one add-on folder into an FTL-compatible ZIP."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile


def package(source: Path, dest: Path):
    manifest_path = source / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError(f"Missing {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    required = ("id", "name", "version", "entry")
    for field in required:
        if not manifest.get(field):
            raise ValueError(f"Missing manifest field: {field}")
    if not (source / manifest["entry"]).is_file():
        raise ValueError(f"Missing entry: {manifest['entry']}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as out:
        for path in sorted(source.rglob("*")):
            if path.is_file() and not path.name.startswith("."):
                if "__pycache__" in path.parts:
                    continue
                out.write(path, path.relative_to(source).as_posix())
    digest = hashlib.sha256(dest.read_bytes()).hexdigest()
    print(f"{dest}: SHA-256 {digest}")
    return digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("addon")
    args = parser.parse_args()
    src = Path("addons") / args.addon
    version = json.loads((src / "manifest.json").read_text(encoding="utf-8"))["version"]
    package(src, Path("dist") / f"{args.addon}-{version}.zip")
