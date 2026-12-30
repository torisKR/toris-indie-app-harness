#!/usr/bin/env python3
"""Create original, intentionally non-installable IPA metadata fixtures."""
import argparse
from pathlib import Path
import plistlib
import zipfile

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("--out", required=True, type=Path, help="a new directory")
p.add_argument("--bad-build", action="store_true")
args = p.parse_args()
args.out.mkdir(parents=True, exist_ok=False)
dist = args.out / "dist"
dist.mkdir()
plan = ["schema_version = 1\n"]
for name, mode, destination in (
    ("forest", plistlib.FMT_XML, "1000000001"),
    ("garden", plistlib.FMT_BINARY, "1000000002"),
):
    actual_build = "1" if args.bad_build and name == "forest" else "27"
    manifest = plistlib.dumps(
        {
            "CFBundleIdentifier": f"com.example.{name}",
            "CFBundleShortVersionString": "1.4.0",
            "CFBundleVersion": actual_build,
        },
        fmt=mode,
    )
    with zipfile.ZipFile(dist / f"{name}.ipa", "w", compression=zipfile.ZIP_DEFLATED) as ipa:
        ipa.writestr(f"Payload/{name}.app/Info.plist", manifest)
    plan.append(
        f'''[[slot]]
id = "{name}-ios"
platform = "ios"
artifact = "{name}.ipa"
app_id = "com.example.{name}"
version = "1.4.0"
build = "27"
destination = "{destination}"
'''
    )
(args.out / "release-plan.toml").write_text("\n".join(plan), encoding="utf-8")
