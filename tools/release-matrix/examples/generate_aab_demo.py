#!/usr/bin/env python3
"""Generate small, original, non-installable release-matrix identity fixtures."""

import argparse
import io
from pathlib import Path
import plistlib
import zipfile

ANDROID = "http://schemas.android.com/apk/res/android"
VERSION_CODE_ID = 0x0101021B
VERSION_NAME_ID = 0x0101021C
PACKAGE = "com.example.forest"
VERSION = "1.4.0"
BUILD = 130
SCENARIOS = ("match", "mismatch", "incomplete", "mixed", "streamed")


def varint(number):
    """Encode a nonnegative protobuf wire integer."""
    if number < 0:
        raise ValueError("only nonnegative integers are supported in these fixtures")
    result = bytearray()
    while number >= 0x80:
        result.append((number & 0x7F) | 0x80)
        number >>= 7
    result.append(number)
    return bytes(result)


def number(field, value):
    return varint(field << 3) + varint(value)


def message(field, value):
    return varint((field << 3) | 2) + varint(len(value)) + value


def text(field, value):
    return message(field, value.encode("utf-8"))


def attribute(name, raw, *, namespace=None, resource_id=None, compiled=None):
    result = b""
    if namespace is not None:
        result += text(1, namespace)
    result += text(2, name) + text(3, raw)
    if resource_id is not None:
        result += number(5, resource_id)
    if compiled is not None:
        result += message(6, compiled)
    return result


def synthetic_manifest(build, *, raw_version_name_only=False):
    # AOSP Resources.proto field relationships, implemented here as an
    # original subset fixture encoder. This is not output from AAPT2.
    namespace = message(1, text(1, "android") + text(2, ANDROID))
    package = attribute("package", PACKAGE)
    version_name = attribute(
        "versionName",
        VERSION,
        namespace=ANDROID,
        resource_id=VERSION_NAME_ID,
        compiled=None if raw_version_name_only else message(2, text(1, VERSION)),
    )
    version_code = attribute(
        "versionCode",
        str(build),
        namespace=ANDROID,
        resource_id=VERSION_CODE_ID,
        compiled=message(7, number(6, build)),
    )
    root = namespace + text(3, "manifest") + b"".join(
        message(4, attr) for attr in (package, version_name, version_code)
    )
    return message(1, root)


class StreamingBuffer(io.BytesIO):
    def seek(self, *args, **kwargs):
        raise io.UnsupportedOperation("non-seekable fixture sink")


def write_zip(path, entries, *, streamed=False):
    # Fixed timestamps and mode for reproducibility within one platform.
    # Use a nonseekable Deflate sink to exercise actual classic descriptors;
    # otherwise Stored/seekable members have populated local CRC and sizes.
    target = StreamingBuffer() if streamed else path
    method = zipfile.ZIP_DEFLATED if streamed else zipfile.ZIP_STORED
    with zipfile.ZipFile(target, "w", compression=method) as archive:
        for name, payload in entries:
            info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = method
            archive.writestr(info, payload)
    if streamed:
        path.write_bytes(target.getvalue())


def android_plan():
    return f"""[[slot]]
id = "forest-android"
platform = "android"
artifact = "forest.aab"
app_id = "{PACKAGE}"
version = "{VERSION}"
build = "{BUILD}"
destination = "{PACKAGE}"
"""


def ios_plan():
    return """[[slot]]
id = "grove-ios"
platform = "ios"
artifact = "grove.ipa"
app_id = "com.example.grove"
version = "1.4.0"
build = "27"
destination = "1000000001"
"""


def generate(out, scenario):
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario: {scenario!r}")
    out = Path(out)
    # Do not silently replace a user's fixture or previous result.
    out.mkdir(parents=True, exist_ok=False)
    dist = out / "dist"
    dist.mkdir()
    build = 129 if scenario == "mismatch" else BUILD
    manifest = synthetic_manifest(build, raw_version_name_only=scenario == "streamed")
    if scenario == "incomplete":
        # The same app ID/version in textual XML must not pass the proto
        # parser or be treated as an actual packaged proto manifest.
        manifest = (
            f'<manifest xmlns:android="{ANDROID}" package="{PACKAGE}" '
            f'android:versionName="{VERSION}" android:versionCode="{BUILD}" />'
        ).encode("utf-8")
    write_zip(
        dist / "forest.aab",
        (
            # Marker only: not a valid complete BundleConfig or installable app.
            ("BundleConfig.pb", b"\x0a\x00"),
            ("base/manifest/AndroidManifest.xml", manifest),
        ),
        streamed=scenario == "streamed",
    )
    plan = "schema_version = 1\n\n" + android_plan()
    if scenario == "mixed":
        write_zip(
            dist / "grove.ipa",
            (
                (
                    "Payload/Grove.app/Info.plist",
                    plistlib.dumps(
                        {
                            "CFBundleIdentifier": "com.example.grove",
                            "CFBundleShortVersionString": "1.4.0",
                            "CFBundleVersion": "27",
                        },
                        fmt=plistlib.FMT_BINARY,
                    ),
                ),
            ),
        )
        plan += "\n" + ios_plan()
    (out / "release-plan.toml").write_bytes(plan.encode("utf-8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="a new directory")
    parser.add_argument("--scenario", choices=SCENARIOS, default="match")
    args = parser.parse_args()
    try:
        generate(args.out, args.scenario)
    except FileExistsError:
        parser.error("the output directory already exists; choose a new directory")
    except OSError as exc:
        parser.error(str(exc))
    print(f"Created {args.scenario} synthetic fixture in {args.out}")


if __name__ == "__main__":
    main()
