---
name: release-matrix
description: Validate release plan and packaged mobile app identity, version, build and checksum; maintain separate artifact, native platform, signing, device and store evidence.
---

# Local release evidence matrix

## Input and scope
- Identify app, platform, expected package/bundle identifier, version and build; select exact artifact from the intended commit/profile. Ask before actual deploy, signing, credential export, or store actions.
- Do not trust artifact filename or build configuration alone. Inspect packaged metadata where a supported parser exists, reject ambiguous/unsupported format explicitly, calculate SHA-256 for identified artifact. Verify stable paths and expected size; tool is not a hostile archive sandbox.
- For IPA compare main application Info.plist fields CFBundleIdentifier, CFBundleShortVersionString, CFBundleVersion, not embedded extension metadata. For supported AAB, inspect the exact base/manifest/AndroidManifest.xml AAPT2 protobuf and BundleConfig.pb marker; compare the unqualified package and Android framework-ID versionName/versionCode. Nonzero major version, resource references and unsupported ZIP/protobuf encodings remain incomplete. APK is unsupported. Do not guess from source config.

## Evidence matrix
| Item | Evidence |
|---|---|
| Source | exact commit, workflow/run and actual head |
| Artifact | SHA-256, package ID, packaged version/build, file format support |
| Build | actual platform test/build, logs plus runner OS |
| Signing | actual signature verification, key policy (never disclose key) |
| Device | target OS/device and reproducible test |
| Store | submission, review, release and rollout each separate |

A passing local fixture or packaged identity comparison is not valid signing, native CI, real device compatibility, installed version or distribution proof. Mark all unrun checks explicitly. Never infer publication readiness from a successful archive build, a store email or generic update notice. Sanitize artifacts and logs; do not include actual private metadata in public examples. Review exact current PR head after required CI; no merge based on stale or cancelled checks.

For AAB, preserve the original archive bytes. A validated official bundletool fixture may still fall outside the local supported subset; do not re-zip or edit the manifest to force a pass. Verify the actual artifact SHA-256 before upload and separate official bundle validation, signed provenance, actual build, installation and store evidence.
