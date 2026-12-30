# Independent AAB release-matrix acceptance tests

This test suite is a standard-library-only **black-box** verifier. The fixtures
are authored independently from the release-matrix decoder using the public AOSP
AAPT2 protobuf field numbers, canonical varint encoding and Python zipfile. The
ground-truth package/version/version code are declared separately in the oracle.
The test suite does not interpret CLI output to choose expected outcomes.

The exact scoped test suite includes:

- Literal package/versionName namespaced fields, typed decimal versionCode,
  raw/compiled agreement, exact Android framework resource IDs, optional typed
  major zero, stored/deflated ZIPs, source positions, child XML tree identities,
  case-sensitive package/version mismatch, ordinary Unicode and boundary values (including 255-byte package raw, compiled and both).
- Unsupported raw-only/hex code, compiled references/strings, raw and compiled
  disagreement, flag-conditioned item values, resource-ID aliases, duplicate
  singulars/oneofs, malformed protobuf wire/tag/length, UTF-8, incomplete
  XML tree, missing identity, noncanonical/overflow numeric values, limits
  and unsupported plaintext/AXML.
- ZIP exact base/manifest selection, presence of BundleConfig.pb as a file marker,
  path/ASCII-case collisions, duplicate members, invalid member type, selected
  header/CRC mismatches, marker local header inconsistency, signed/unsigned
  32-bit data descriptors with strict zero local CRC/sizes, malformed/missing
  descriptors, Unicode path extra aliases, contradictory DOS directory bits,
  compressed trailing junk/second Deflate stream, ratio and metadata byte caps.
- XML and binary plist IPA regression controls mixed with AAB, duplicate verified
  artifact content, missing/unplanned artifacts and incomplete outcomes.
- Invisible display controls in actual and declared Android versionName are
  rejected; invalid plan diagnostics do not echo deceptive expected values.
- 300 seeded valid and 300 guaranteed invalid synthetic cases by default.
  Seeded fixtures vary app IDs, versions, code, representation, source and
  attribute order; valid cases deliberately produce matches and specific
  mismatches. Invalid cases are deterministic malformed constructions, not random
  corruptions assumed invalid.
- The test runner checks the exact JSON report/slot schema, exit code, expected
  and observed identity, correct full-file SHA-256 and byte size, relevant
  finding codes, deterministic output for selected repeats, and unchanged
  input files. Invalid cases require exit 2, no observed identity or verified
  artifact hash and an incomplete diagnostic. Some archive limit cases check
  LIMIT_EXCEEDED specifically.

Run after building the locked release:

    python3 qa/acceptance.py /path/to/release/release-matrix --report /tmp/aab-qa.json

The optional separately generated official-tool fixture can be checked by adding
`--official-fixture /path/to/official-original.aab`. The test requires its known
SHA-256 and independently declared identity. This original minimal synthetic
fixture was generated and validated by official AAPT2/bundletool; independent
QA revalidated with bundletool 1.18.3 and dumped manifest fields before using
it in this black-box suite. Fixture SHA-256
06d32846a06d5ec3f3d46a052540af7f147daffe32c1ede2f65f8886c77f5797.
Official bundletool executable release jar published SHA-256
a099cfa1543f55593bc2ed16a70a7c67fe54b1747bb7301f37fdfd6d91028e29.
Two additional genuine-tool-generated negative fixtures are optionally checked
with `--official-major` and `--official-ref`. Both are deliberately outside the
supported subset, even though bundletool validates them. The versionCodeMajor=1
AAB SHA-256 is d8158d26be468c118cee2736cbf6735b6b8d72dd976bc3f6dd3f7fb35e7885dd.
The resource-reference versionName AAB SHA-256 is
fc39bbf6eefba14cb979e1c09a0093c2e4625cd04ed08bc66b7599cbcc5aaab9.
No jar, Android SDK or downloaded code is needed by the Python acceptance suite.

References (field/layout semantics, not vendored/copied code):
- https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/tools/aapt2/Resources.proto
- https://developer.android.com/guide/app-bundle/app-bundle-format
- https://developer.android.com/studio/publish/versioning
- https://github.com/google/bundletool

Scope is only local packaged identity. Neither synthetic-only ZIPs nor the
official-tool-generated minimal fixture prove a production bundle is installable,
signed, accepted by Play, tied to a store account, current in production, or
safe to upload. No macOS/Windows native, hosted CI, actual user artifacts or
store operations are included.
