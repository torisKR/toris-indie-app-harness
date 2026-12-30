# AAB identity contract: sources and reproduction
검증일: 2026-12-30 KST. Release Matrix의 Android 기능은 **로컬 후보 파일의 base manifest에 기록된 세 식별자와 아카이브 SHA-256**에 한정합니다. Android 프로젝트 전체 빌드, 키·서명 검증, 실제 설치, Play Console 검토·배포 성공, SDK/권한/보안/동적 모듈 전체 검증은 포함하지 않습니다.

## 1. Source-backed identity semantics
- [Android App Bundle format](https://developer.android.com/guide/app-bundle/app-bundle-format) and [command-line bundle building](https://developer.android.com/build/building-cmdline#bundle_build) describe ZIP module layout. Read exactly `base/manifest/AndroidManifest.xml` in the archive; this file is protobuf XML, not an ordinary UTF-8 source XML or APK binary AXML. `BundleConfig.pb` is the top-level bundle metadata; requiring this regular member is only a marker, not validation of its contents.
- The [AOSP AAPT2 Resources.proto](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/tools/aapt2/Resources.proto) defines the wire layout. The minimal parser uses the root XmlNode element, its name and namespace, attributes, and structurally bounded child nodes. XmlAttribute wire fields include namespace/name, raw string, optional resource ID and compiled Item; the compiled Item is a oneof. Reject duplicate singular fields/choice arms, malformed or noncanonical lengths/varints, ambiguous metadata and unsupported identity types. Do not copy or vendor the AOSP schema.
- AOSP [public-final.xml](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/core/res/res/values/public-final.xml) and [bundletool AndroidManifest](https://github.com/google/bundletool/blob/master/src/main/java/com/android/tools/build/bundletool/model/AndroidManifest.java) establish exact names and framework IDs.

| Root attribute | Exact namespace | Framework ID | Local identity input |
| --- | --- | --- | --- |
| package | empty | zero/absent | literal string |
| versionCode | http://schemas.android.com/apk/res/android | 0x0101021b | compiled decimal positive integer, optional matching raw decimal |
| versionName | same Android URI | 0x0101021c | literal string (raw-only or compiled STR, raw/compiled must match if present) |
| versionCodeMajor | same Android URI | 0x01010576 | reject nonzero major; zero-only supported subset or incomplete |
| split, configForSplit | empty | zero/absent | do not accept a non-base split identity |
| isFeatureSplit | same Android URI | 0x0101055b | a feature split is not a base module |

Bundletool's [manifest model](https://github.com/google/bundletool/blob/master/src/main/java/com/android/tools/build/bundletool/model/AndroidManifest.java) reads version code through the decimal integer getter; names and package use the string getter. Its [attribute accessor](https://github.com/google/bundletool/blob/master/src/main/java/com/android/tools/build/bundletool/model/utils/xmlproto/XmlProtoAttributeOrBuilder.java) uses compiled STR where available, falling back to raw string because AAPT2 sometimes omits compiled string fields. [Attribute builders](https://github.com/google/bundletool/blob/master/src/main/java/com/android/tools/build/bundletool/model/utils/xmlproto/XmlProtoAttributeBuilder.java) emit matching raw/compiled decimal/string pairs. [Android attribute lookup](https://github.com/google/bundletool/blob/master/src/main/java/com/android/tools/build/bundletool/model/utils/xmlproto/XmlProtoElementOrBuilder.java) selects by exact ID; some lookup methods choose the first matching entry. The audit deliberately requires unique matching namespace + name + correct ID, and rejects conflicting alias IDs or raw/compiled values, instead of choosing first/last or silently trusting unsupported encodings. Literal strings only: Android permits resource references for version names, but this subset does not resolve resource tables. An incomplete result is not necessarily a malformed app bundle.

[Android versioning docs](https://developer.android.com/studio/publish/versioning) distinguish visible versionName from integer versionCode and specify Play maximum versionCode 2,100,000,000 (positive; store history still independent). [AOSP PackageInfo](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/core/java/android/content/pm/PackageInfo.java) combines major and minor in its long version code (major upper 32 bits, minor unsigned low 32). The audit does not truncate or infer that larger numeric identity. No fabricated or inferred values from plan, filename, source manifest, sidecar, nested children or another feature's manifest.

ZIP classic data-descriptor handling follows [PKWARE APPNOTE](https://pkware.cachefly.net/webdocs/casestudies/APPNOTE.TXT) sections 4.3.9 and 4.4.7–9: when bit 3 is set, metadata follows compressed data, classic sizes use 32 bits, and the descriptor may include an optional signature. Require zero local CRC/sizes with bit 3 and agreement with central directory and actual bounded decompressed manifest CRC/size, distinguish signed 16-byte vs unsigned 12-byte layouts by exact member boundary; selected AAB manifest and marker must consume the entire compressed stream (4 MiB input cap, 2 MiB output cap), without trailing/concatenated data; reject contradictory DOS directory/volume-label flags; reject missing/conflicting/ambiguous placements, ZIP64, encryption, alias paths and unsupported flags. The Android path's descriptor implementation must not weaken the independent IPA restrictions. This is a strict subset rather than a universal ZIP extractor; ZIP structures outside supported bounds remain incomplete.

## 2. Original minimal fixture with official tools, independently generated
A local synthetic manifest and no executable app code were intentionally used. Actual source-to-protobuf compile and official bundle construction succeeded. This does **not** imply application runtime/installability, signed release, native device verification or Play acceptance.

All download provenance verified before use. No third-party executable, SDK archive, vendor code, or user's app is distributed as part of this repository.

| Tool/file | Verified observation |
| --- | --- |
| Official [bundletool 1.18.3 release](https://github.com/google/bundletool/releases/tag/1.18.3), [release API](https://api.github.com/repos/google/bundletool/releases/tags/1.18.3) | 32,520,401 bytes, API-reported SHA256 verified exactly: `a099cfa1543f55593bc2ed16a70a7c67fe54b1747bb7301f37fdfd6d91028e29` |
| Google Maven [AAPT2 8.13.2-14304508 Linux JAR](https://dl.google.com/dl/android/maven2/com/android/tools/build/aapt2/8.13.2-14304508/aapt2-8.13.2-14304508-linux.jar) | 2,815,427 bytes; [official SHA256](https://dl.google.com/dl/android/maven2/com/android/tools/build/aapt2/8.13.2-14304508/aapt2-8.13.2-14304508-linux.jar.sha256) `839609d6d776d6dd60a02aa577d97193ce3e650cf1deaabf062321e23bbd6bf6`; extracted binary SHA256 `c9f30b34c02fd48165251541125c3b7f21b98624e0f8341436fc65a84095e5d6`, version 2.20-14304508 |
| Android SDK [official repository metadata](https://dl.google.com/android/repository/repository2-1.xml) entry platform-36_r02.zip | official [platform archive](https://dl.google.com/android/repository/platform-36_r02.zip) 65,878,410 bytes; published SHA1 verified exactly `2c1a80dd4d9f7d0e6dd336ec603d9b5c55a6f576`, separately observed SHA256 `37607369a28c5b640b3a7998868d45898ebcb777565a0e85f9acf36f29631d2e`; android.jar SHA256 `d9eb9da824d9e247a352f570f01e1169e725b2954bca9e283a71786c59b59f9a` |
| Environment | Linux, OpenJDK 21.0.13.1, Python 3.12.16 |

The AAPT2 binary embedded in bundletool (2.19-9193536) was verified but failed loading API 36 resources; no output from that failed attempt was used. A newer, digest-verified Google Maven AAPT2 was used successfully instead.

### Reproduction
Keep separately downloaded tools outside this repository. Verify official release digest and file sizes independently. Extract the AAPT2 executable from the checked Maven JAR and android.jar from the checked Android SDK archive; name them `aapt2-current` and `android.jar` for this example. Save the following original manifest as `AndroidManifest.xml` (source SHA-256 `17e678a4dd2970c625b76c7258d53218769f4510d02a66070ad8bfed69abbc1d`):

```xml
<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    package="com.example.releasematrix"
    android:versionCode="130"
    android:versionName="1.4.0">
    <uses-sdk android:minSdkVersion="23" android:targetSdkVersion="36"/>
    <application android:hasCode="false" android:label="Release Matrix QA"/>
</manifest>
```

```sh
./aapt2-current link --proto-format --manifest AndroidManifest.xml -I android.jar -o compiled-proto.zip
python3 - <<'PY'
from zipfile import ZipFile, ZIP_STORED
with ZipFile('compiled-proto.zip') as source, ZipFile('base-module.zip','w',compression=ZIP_STORED) as dest:
    dest.writestr('manifest/AndroidManifest.xml', source.read('AndroidManifest.xml'))
    for item in source.infolist():
        if item.filename != 'AndroidManifest.xml':
            dest.writestr(item.filename,source.read(item.filename))
PY
java -jar bundletool-all-1.18.3.jar build-bundle --modules=base-module.zip --output=official-original.aab
java -jar bundletool-all-1.18.3.jar validate --bundle=official-original.aab
java -jar bundletool-all-1.18.3.jar dump manifest --bundle=official-original.aab
sha256sum official-original.aab
```

The build, bundletool validate and dump commands each exited zero in this environment. Validate reported a single base feature module. Dump confirmed package `com.example.releasematrix`, versionName `1.4.0`, versionCode `130`. A second build-bundle from the same compiled inputs produced byte-identical output. The generated file was 906 bytes; SHA256 `06d32846a06d5ec3f3d46a052540af7f147daffe32c1ede2f65f8886c77f5797`. This hash records the executed fixture; different tool versions or compilation inputs need not yield the same hash.

Independent inspection using the verified bundletool JAR's generated protobuf classes observed package raw-only with ID 0, versionCode raw 130 and compiled decimal 130 with ID 0x0101021b, versionName raw-only with ID 0x0101021c; root also has compiler-generated metadata and child whitespace. The ZIP has three regular members, all deflated and all flags 0x0808:
- `BundleConfig.pb`: 10 bytes uncompressed, 12 compressed.
- `base/manifest/AndroidManifest.xml`: 920 bytes uncompressed, 396 compressed, CRC-32 0x10778ed0.
- `base/resources.pb`: 86 bytes uncompressed, 70 compressed.

For the selected manifest, local header offset 73, data starts 136 and ends 532; local CRC/csize/usize are zero. Exactly one signed 16-byte descriptor follows the data (offset 532, signature 0x08074b50, CRC 0x10778ed0, csize 396, usize 920), ending at next local header offset 548. Python ZIP integrity check returned no failed member. These observations justify testing actual bit-3 descriptors, not silently relaxing archive checks.

The original source XML is a test artifact created from scratch, not an uploaded app. The AAB's marker, metadata identity and exact local artifact hash do not certify its full manifest semantics, dynamic-feature compatibility, signing, Play readiness, or production behavior. For real release candidates separately run trusted official bundletool validation, verify signatures, build/install and run appropriate device tests, and verify current Play state.

## 3. Actual-tool negative boundary fixtures
The original sources and the small original generated bundles are together under `examples/official-aab-fixtures/`. They are independently synthesized examples, not copied samples. They contain no compiled app code and no signing material. Three official-output files are recorded:

| Path relative to fixture directory | Size | SHA-256 | Supported subset expected |
| --- | ---: | --- | --- |
| base/original.aab | 906 B | `06d32846a06d5ec3f3d46a052540af7f147daffe32c1ede2f65f8886c77f5797` | Match with exact plan |
| major/original.aab | 929 B | `d8158d26be468c118cee2736cbf6735b6b8d72dd976bc3f6dd3f7fb35e7885dd` | Incomplete: nonzero versionCodeMajor |
| version-reference/original.aab | 1,062 B | `fc39bbf6eefba14cb979e1c09a0093c2e4625cd04ed08bc66b7599cbcc5aaab9` | Incomplete: versionName resource reference |

All three were compiled from the included original source XML with AAPT2 and packed by bundletool; each passed official bundletool validate and dump locally. Each second bundletool build from the same compiled module inputs produced byte-identical output. These are not claims that the files are playable or uploadable. The two negative fixtures are especially useful: they are genuine official-tool output, not malformed synthetic data. A correct subset implementation conservatively declines to establish an identity without handling those semantics. The major fixture manifests decimal code 130 and major 1; the version-reference fixture has a compiled REF and an original resource containing `1.4.0`. Neither may be mistaken for the supported literal `1.4.0` / code 130 identity. The official dump output preserves the reference expression.

To reproduce the major fixture, use `major/AndroidManifest.xml` as the manifest in the preceding steps. The resource-reference fixture adds one custom value; compile and link the source under `version-reference/` using:

```sh
mkdir -p compiled
./aapt2-current compile version-reference/res/values/strings.xml -o compiled/
./aapt2-current link --proto-format --manifest version-reference/AndroidManifest.xml -I android.jar -R compiled/values_strings.arsc.flat --auto-add-overlay -o compiled-proto.zip
```

Then use the same module ZIP preparation and build-bundle commands as the base fixture. The file names and directories may be adapted for local testing; do not reuse existing output paths accidentally. Compilation paths and toolchain differences can change protobuf source metadata and resulting file hashes, so compare expected semantics and recorded known fixture bytes rather than demanding identical outputs from different environments.
