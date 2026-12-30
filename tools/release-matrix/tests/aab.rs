// Original synthetic protobuf and ZIP fixtures. These are not deployable apps.
use serde_json::Value as Json;
use sha2::{Digest, Sha256};
use std::{fs, io::Write, path::Path, process::Command};
use tempfile::TempDir;
use zip::{CompressionMethod, ZipWriter, write::SimpleFileOptions};

const ANDROID: &str = "http://schemas.android.com/apk/res/android";
const PREFIX: &str = "base/manifest/";
const MANIFEST: &str = "base/manifest/AndroidManifest.xml";
const CODE: u32 = 0x0101021b;
const NAME: u32 = 0x0101021c;
const MAJOR: u32 = 0x01010576;

fn vint(mut n: u64) -> Vec<u8> {
    let mut v = Vec::new();
    while n >= 128 {
        v.push((n & 127) as u8 | 128);
        n >>= 7;
    }
    v.push(n as u8);
    v
}
fn var(tag: u32, n: u64) -> Vec<u8> {
    [vint(u64::from(tag) << 3), vint(n)].concat()
}
fn bytes(tag: u32, data: &[u8]) -> Vec<u8> {
    [
        vint((u64::from(tag) << 3) | 2),
        vint(data.len() as u64),
        data.to_vec(),
    ]
    .concat()
}
fn string(tag: u32, s: &str) -> Vec<u8> {
    bytes(tag, s.as_bytes())
}
fn item_str(s: &str) -> Vec<u8> {
    bytes(2, &string(1, s))
}
fn item_decimal(n: u64) -> Vec<u8> {
    bytes(7, &var(6, n))
}
fn attr(
    ns: &str,
    name: &str,
    raw: Option<&str>,
    id: Option<u32>,
    item: Option<Vec<u8>>,
) -> Vec<u8> {
    let mut v = Vec::new();
    if !ns.is_empty() {
        v.extend(string(1, ns));
    }
    v.extend(string(2, name));
    if let Some(raw) = raw {
        v.extend(string(3, raw));
    }
    if let Some(id) = id {
        v.extend(var(5, id.into()));
    }
    if let Some(item) = item {
        v.extend(bytes(6, &item));
    }
    v
}
fn attrs(app: &str, ver: &str, build: u64) -> Vec<Vec<u8>> {
    vec![
        attr("", "package", Some(app), None, None),
        attr(
            ANDROID,
            "versionName",
            Some(ver),
            Some(NAME),
            Some(item_str(ver)),
        ),
        attr(
            ANDROID,
            "versionCode",
            Some(&build.to_string()),
            Some(CODE),
            Some(item_decimal(build)),
        ),
    ]
}
fn element(ns: &str, name: &str, attr: &[Vec<u8>], children: &[Vec<u8>]) -> Vec<u8> {
    let mut v = Vec::new();
    if !ns.is_empty() {
        v.extend(string(2, ns));
    }
    v.extend(string(3, name));
    for a in attr {
        v.extend(bytes(4, a));
    }
    for child in children {
        v.extend(bytes(5, child));
    }
    bytes(1, &v)
}
fn manifest(attr: &[Vec<u8>]) -> Vec<u8> {
    element(
        "",
        "manifest",
        attr,
        &[element(
            "",
            "application",
            &[attr_ignored()],
            &[element("", "activity", &[], &[])],
        )],
    )
}
fn attr_ignored() -> Vec<u8> {
    // Resource reference with a name and fixed framework attribute ID;
    // structural parse only, not resource resolution.
    attr(
        ANDROID,
        "label",
        Some("@string/app_name"),
        Some(0x01010001),
        Some(bytes(1, &string(3, "com.example.forest:string/app_name"))),
    )
}
struct Case {
    d: TempDir,
}
impl Case {
    fn new() -> Self {
        let d = tempfile::tempdir().unwrap();
        fs::create_dir(d.path().join("dist")).unwrap();
        let c = Self { d };
        c.plan("com.example.forest", "1.4.0", "130");
        c
    }
    fn plan(&self, app: &str, version: &str, code: &str) {
        fs::write(
            self.d.path().join("plan.toml"),
            format!(
                "schema_version=1\n[[slot]]\nid='forest-android'\nplatform='android'\nartifact='forest.aab'\napp_id='{app}'\nversion='{version}'\nbuild='{code}'\ndestination='{app}'\n"
            ),
        )
        .unwrap();
    }
    fn path(&self) -> std::path::PathBuf {
        self.d.path().join("dist").join("forest.aab")
    }
    fn zip(&self, entries: &[(&str, &[u8])]) {
        write_zip(&self.path(), entries);
    }
    fn package(&self, b: &[u8]) {
        self.zip(&[("BundleConfig.pb", b"\x0a\x00"), (MANIFEST, b)]);
    }
    fn run(&self) -> (i32, Json, Vec<u8>) {
        let out = Command::new(env!("CARGO_BIN_EXE_release-matrix"))
            .args(["verify", "--plan"])
            .arg(self.d.path().join("plan.toml"))
            .arg("--dist")
            .arg(self.d.path().join("dist"))
            .args(["--format", "json"])
            .output()
            .unwrap();
        let j = serde_json::from_slice(&out.stdout).unwrap();
        (out.status.code().unwrap(), j, out.stdout)
    }
    fn incomplete(&self) {
        let (code, j, _) = self.run();
        assert_eq!(code, 2, "{j}");
        assert!(j["slots"][0]["observed"].is_null(), "{j}");
        assert!(j["slots"][0]["artifact_sha256"].is_null(), "{j}");
    }
}
fn write_zip(path: &Path, entries: &[(&str, &[u8])]) {
    let mut writer = ZipWriter::new(fs::File::create(path).unwrap());
    for (name, data) in entries {
        writer
            .start_file(
                *name,
                SimpleFileOptions::default().compression_method(CompressionMethod::Deflated),
            )
            .unwrap();
        writer.write_all(data).unwrap();
    }
    writer.finish().unwrap();
}
fn valid_attrs() -> Vec<Vec<u8>> {
    attrs("com.example.forest", "1.4.0", 130)
}
#[test]
fn synthetic_compiled_manifest_matches_actual_identity_and_hash() {
    let c = Case::new();
    c.package(&manifest(&valid_attrs()));
    let (code, j, stdout) = c.run();
    assert_eq!(code, 0, "{j}");
    assert_eq!(j["slots"][0]["observed"]["app_id"], "com.example.forest");
    assert_eq!(j["slots"][0]["observed"]["version"], "1.4.0");
    assert_eq!(j["slots"][0]["observed"]["build"], "130");
    assert_eq!(
        j["slots"][0]["artifact_sha256"],
        format!("{:x}", Sha256::digest(fs::read(c.path()).unwrap()))
    );
    assert_eq!(stdout, c.run().2);
}
fn pin_digest(c: &Case, digest: &str) {
    let path = c.d.path().join("plan.toml");
    let mut plan = fs::read_to_string(&path).unwrap();
    plan.push_str(&format!("expected_sha256={digest}\n"));
    fs::write(path, plan).unwrap();
}
#[test]
fn independently_pinned_aab_digest_matches_and_detects_same_identity_different_bytes() {
    let c = Case::new();
    let original_manifest = manifest(&valid_attrs());
    c.package(&original_manifest);
    // Record the intended original candidate before replacing it with a distinct archive.
    let expected = format!("{:x}", Sha256::digest(fs::read(c.path()).unwrap()));
    pin_digest(&c, &format!("'{expected}'"));
    let (code, report, _) = c.run();
    assert_eq!(code, 0, "{report}");
    assert_eq!(report["slots"][0]["expected_sha256"], expected);
    assert_eq!(report["slots"][0]["artifact_sha256"], expected);
    c.zip(&[
        ("BundleConfig.pb", b"\x0a\x00"),
        (MANIFEST, &original_manifest),
        ("assets/changed.txt", b"different content"),
    ]);
    let (code, report, _) = c.run();
    assert_eq!(code, 1, "{report}");
    let slot = &report["slots"][0];
    assert_eq!(slot["expected"], slot["observed"]);
    assert_eq!(slot["expected_sha256"], expected);
    assert_ne!(slot["artifact_sha256"], expected);
    assert_eq!(slot["status"], "mismatch");
    assert_eq!(report["findings"].as_array().unwrap().len(), 1);
    assert_eq!(report["findings"][0]["code"], "ARTIFACT_SHA256_MISMATCH");
}
#[test]
fn malformed_expected_digest_fails_closed_without_echo() {
    for invalid in [
        format!("'{}'", "A".repeat(64)),
        format!("'{}'", "a".repeat(63)),
        format!("'{}'", "a".repeat(65)),
        format!("'{}'", "g".repeat(64)),
        "123".into(),
        "''".into(),
        "['abc']".into(),
    ] {
        let c = Case::new();
        c.package(&manifest(&valid_attrs()));
        pin_digest(&c, &invalid);
        let (code, report, stdout) = c.run();
        assert_eq!(code, 2, "{report}");
        assert_eq!(report["findings"][0]["code"], "PLAN_INVALID");
        assert!(report["slots"].as_array().unwrap().is_empty());
        assert!(!String::from_utf8_lossy(&stdout).contains(&invalid));
    }
}
#[test]
fn pin_does_not_make_unsupported_aab_a_verified_hash_or_mismatch() {
    let c = Case::new();
    c.package(b"<manifest package='com.example.forest' />");
    let expected = "0".repeat(64);
    pin_digest(&c, &format!("'{expected}'"));
    let (code, report, _) = c.run();
    assert_eq!(code, 2, "{report}");
    assert_eq!(report["slots"][0]["expected_sha256"], expected);
    assert!(report["slots"][0]["artifact_sha256"].is_null());
    assert!(report["slots"][0]["observed"].is_null());
    assert!(
        !report["findings"]
            .as_array()
            .unwrap()
            .iter()
            .any(|f| f["code"] == "ARTIFACT_SHA256_MISMATCH")
    );
}
#[test]
fn changed_actual_values_mismatch_not_incomplete() {
    let c = Case::new();
    c.package(&manifest(&attrs("com.example.other", "1.3.0", 129)));
    let (code, j, _) = c.run();
    assert_eq!(code, 1, "{j}");
    let findings = j["findings"].as_array().unwrap();
    for name in ["APP_ID_MISMATCH", "VERSION_MISMATCH", "BUILD_MISMATCH"] {
        assert!(findings.iter().any(|f| f["code"] == name), "{j}");
    }
    assert_eq!(j["slots"][0]["observed"]["build"], "129");
}
#[test]
fn compiled_only_metadata_and_literal_versions() {
    let c = Case::new();
    let mut a = valid_attrs();
    a[0] = attr(
        "",
        "package",
        None,
        None,
        Some(item_str("com.example.forest")),
    );
    a[1] = attr(
        ANDROID,
        "versionName",
        None,
        Some(NAME),
        Some(item_str("1.4.0")),
    );
    a[2] = attr(
        ANDROID,
        "versionCode",
        None,
        Some(CODE),
        Some(item_decimal(130)),
    );
    c.package(&manifest(&a));
    let (code, j, _) = c.run();
    assert_eq!(code, 0, "{j}");
    a[1] = attr(ANDROID, "versionName", Some("1.4.0"), Some(NAME), None);
    c.package(&manifest(&a));
    let (code, j, _) = c.run();
    assert_eq!(code, 0, "{j}");
}
#[test]
fn missing_marker_or_wrong_path_are_incomplete() {
    let c = Case::new();
    let m = manifest(&valid_attrs());
    for (marker, mp) in [
        ("bundleconfig.pb", MANIFEST),
        ("BundleConfig.pb/", MANIFEST),
        ("BundleConfig.pb", "Base/manifest/AndroidManifest.xml"),
        ("BundleConfig.pb", "base/Manifest/AndroidManifest.xml"),
        ("BundleConfig.pb", "feature/manifest/AndroidManifest.xml"),
        ("BundleConfig.pb", "AndroidManifest.xml"),
    ] {
        c.zip(&[(marker, b""), (mp, &m)]);
        c.incomplete();
    }
    c.zip(&[(MANIFEST, &m)]);
    c.incomplete();
}
#[test]
fn bundle_zip_case_alias_and_feature_decoy_do_not_substitute() {
    let c = Case::new();
    let m = manifest(&valid_attrs());
    let decoy = manifest(&attrs("com.example.decoy", "1.0.0", 99));
    c.zip(&[
        ("BundleConfig.pb", b""),
        (MANIFEST, &m),
        ("feature/manifest/AndroidManifest.xml", &decoy),
    ]);
    let (code, j, _) = c.run();
    assert_eq!(code, 0, "{j}");
    c.zip(&[
        ("BundleConfig.pb", b""),
        (MANIFEST, &m),
        ("base/MANIFEST/AndroidManifest.xml", &decoy),
    ]);
    c.incomplete();
}
#[test]
fn raw_compiled_conflicts_are_incomplete() {
    let c = Case::new();
    for (idx, conflicting) in [
        (
            0,
            attr(
                "",
                "package",
                Some("com.example.forest"),
                None,
                Some(item_str("com.example.other")),
            ),
        ),
        (
            1,
            attr(
                ANDROID,
                "versionName",
                Some("1.4.0"),
                Some(NAME),
                Some(item_str("1.3.0")),
            ),
        ),
        (
            2,
            attr(
                ANDROID,
                "versionCode",
                Some("130"),
                Some(CODE),
                Some(item_decimal(129)),
            ),
        ),
    ] {
        let mut a = valid_attrs();
        a[idx] = conflicting;
        c.package(&manifest(&a));
        c.incomplete();
    }
}
#[test]
fn malformed_or_unverified_framework_attribute_id_never_matches() {
    let c = Case::new();
    for (idx, bad) in [
        (1, attr(ANDROID, "versionName", Some("1.4.0"), None, None)),
        (
            1,
            attr(ANDROID, "versionName", Some("1.4.0"), Some(0), None),
        ),
        (1, attr("", "versionName", Some("1.4.0"), Some(NAME), None)),
        (
            2,
            attr(
                "wrong",
                "versionCode",
                Some("130"),
                Some(CODE),
                Some(item_decimal(130)),
            ),
        ),
        (
            2,
            attr(
                ANDROID,
                "versionCode",
                Some("130"),
                Some(NAME),
                Some(item_decimal(130)),
            ),
        ),
        (
            0,
            attr("", "package", Some("com.example.forest"), Some(1), None),
        ),
        (
            0,
            attr(ANDROID, "package", Some("com.example.forest"), None, None),
        ),
    ] {
        let mut a = valid_attrs();
        a[idx] = bad;
        c.package(&manifest(&a));
        c.incomplete();
    }
    let mut a = valid_attrs();
    a.push(attr(
        ANDROID,
        "notVersionCode",
        Some("130"),
        Some(CODE),
        Some(item_decimal(130)),
    ));
    c.package(&manifest(&a));
    c.incomplete();
}
#[test]
fn unsupported_number_representations_never_match() {
    let c = Case::new();
    for untrusted in [
        attr(
            ANDROID,
            "versionCode",
            Some("0130"),
            Some(CODE),
            Some(item_decimal(130)),
        ),
        attr(ANDROID, "versionCode", Some("130"), Some(CODE), None),
        attr(
            ANDROID,
            "versionCode",
            Some("130"),
            Some(CODE),
            Some(bytes(7, &var(7, 130))),
        ),
        attr(
            ANDROID,
            "versionCode",
            Some("130"),
            Some(CODE),
            Some(item_str("130")),
        ),
        attr(
            ANDROID,
            "versionCode",
            None,
            Some(CODE),
            Some(item_decimal(0)),
        ),
        attr(
            ANDROID,
            "versionCode",
            None,
            Some(CODE),
            Some(item_decimal(2_100_000_001)),
        ),
        attr(
            ANDROID,
            "versionCode",
            None,
            Some(CODE),
            Some(item_decimal(u64::MAX)),
        ),
    ] {
        let mut a = valid_attrs();
        a[2] = untrusted;
        c.package(&manifest(&a));
        c.incomplete();
    }
}
#[test]
fn exact_play_max_code_is_a_supported_identity() {
    let c = Case::new();
    c.plan("com.example.forest", "1.4.0", "2100000000");
    c.package(&manifest(&attrs(
        "com.example.forest",
        "1.4.0",
        2_100_000_000,
    )));
    let (code, j, _) = c.run();
    assert_eq!(code, 0, "{j}");
}
#[test]
fn references_and_placeholders_for_identity_are_unsupported() {
    let c = Case::new();
    for untrusted in [
        attr(ANDROID, "versionName", Some("@string/v"), Some(NAME), None),
        attr(
            ANDROID,
            "versionName",
            Some("1.4.0"),
            Some(NAME),
            Some(bytes(1, &string(3, "string/version"))),
        ),
        attr(
            ANDROID,
            "versionName",
            Some("1.4.0"),
            Some(NAME),
            Some(bytes(3, &string(1, "1.4.0"))),
        ),
        attr(
            ANDROID,
            "versionName",
            Some("${versionName}"),
            Some(NAME),
            None,
        ),
    ] {
        let mut a = valid_attrs();
        a[1] = untrusted;
        c.package(&manifest(&a));
        c.incomplete();
    }
}
#[test]
fn split_and_long_version_code_fail_closed() {
    let c = Case::new();
    for extra in [
        attr("", "split", Some("feature"), None, None),
        attr("", "configForSplit", Some("base"), None, None),
        attr(
            ANDROID,
            "isFeatureSplit",
            Some("true"),
            None,
            Some(bytes(7, &var(8, 1))),
        ),
        attr(
            ANDROID,
            "versionCodeMajor",
            Some("1"),
            Some(MAJOR),
            Some(item_decimal(1)),
        ),
        attr(
            ANDROID,
            "versionCodeMajor",
            Some("0"),
            Some(MAJOR),
            Some(item_decimal(1)),
        ),
    ] {
        let mut a = valid_attrs();
        a.push(extra);
        c.package(&manifest(&a));
        c.incomplete();
    }
}
#[test]
fn major_zero_is_supported_only_when_explicit_agreement() {
    let c = Case::new();
    let mut a = valid_attrs();
    a.push(attr(
        ANDROID,
        "versionCodeMajor",
        Some("0"),
        Some(MAJOR),
        Some(item_decimal(0)),
    ));
    c.package(&manifest(&a));
    let (code, j, _) = c.run();
    assert_eq!(code, 0, "{j}");
}
#[test]
fn root_duplicate_identity_and_nested_identity_never_match() {
    let c = Case::new();
    let mut a = valid_attrs();
    a.push(a[0].clone());
    c.package(&manifest(&a));
    c.incomplete();
    c.package(&element(
        "",
        "manifest",
        &[],
        &[element("", "application", &valid_attrs(), &[])],
    ));
    c.incomplete();
}
#[test]
fn malformed_root_child_and_oneof_are_rejected() {
    let c = Case::new();
    let a = valid_attrs();
    let good = manifest(&a);
    for malformed in [
        element("wrong", "manifest", &a, &[]),
        element("", "application", &a, &[]),
        [good.clone(), good.clone()].concat(),
        [good.clone(), string(2, "text")].concat(),
        [good.clone(), vec![0]].concat(),
        [good.clone(), var(11, 1)].concat(),
        element("", "manifest", &a, &[vec![0]]),
        element("", "manifest", &a, &[Vec::new()]),
        element("", "manifest", &a, &[bytes(1, &[0])]),
    ] {
        c.package(&malformed);
        c.incomplete();
    }
    let mut b = a.clone();
    b[0].extend(string(2, "package"));
    c.package(&manifest(&b));
    c.incomplete();
    let mut b = a;
    b[2] = attr(
        ANDROID,
        "versionCode",
        Some("130"),
        Some(CODE),
        Some([item_decimal(130), item_str("130")].concat()),
    );
    c.package(&manifest(&b));
    c.incomplete();
}
#[test]
fn malformed_varints_sizes_duplicate_source_and_invalid_utf8_are_incomplete() {
    let c = Case::new();
    let good = manifest(&valid_attrs());
    let mut overlong_tag = good.clone();
    overlong_tag.splice(..1, [0x8a, 0x00]);
    for malformed in [
        overlong_tag,
        vec![0x0a, 0x80],
        vec![
            0x0a, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0x02,
        ],
        vec![0x0b, 0x0c],
        [good.clone(), bytes(3, &[1])].concat(),
        [good.clone(), bytes(3, &[]), bytes(3, &[])].concat(),
        element(
            "",
            "manifest",
            &[
                bytes(2, &[0xff]),
                valid_attrs()[1].clone(),
                valid_attrs()[2].clone(),
            ],
            &[],
        ),
    ] {
        c.package(&malformed);
        c.incomplete();
    }
}
#[test]
fn deep_children_and_field_count_fail_closed() {
    let c = Case::new();
    let mut child = element("", "leaf", &[], &[]);
    for _ in 0..40 {
        child = element("", "application", &[], &[child]);
    }
    c.package(&element("", "manifest", &valid_attrs(), &[child]));
    c.incomplete();
    let children = vec![string(2, "x"); 20_001];
    c.package(&element("", "manifest", &valid_attrs(), &children));
    c.incomplete();
}
#[test]
fn ordinary_manifest_source_and_namespace_fields_are_supported() {
    let c = Case::new();
    let mut m = Vec::new();
    m.extend(bytes(
        1,
        &[
            string(1, "android"),
            string(2, ANDROID),
            bytes(3, &var(1, 1)),
        ]
        .concat(),
    ));
    m.extend(string(3, "manifest"));
    for mut a in valid_attrs() {
        a.extend(bytes(4, &var(1, 1)));
        m.extend(bytes(4, &a));
    }
    let b = [bytes(1, &m), bytes(3, &var(2, 5))].concat();
    c.package(&b);
    let (code, j, _) = c.run();
    assert_eq!(code, 0, "{j}");
}
#[test]
fn plain_xml_axml_and_wrong_name_are_not_interpreted() {
    let c = Case::new();
    for raw in [
        b"<manifest package='com.example.forest'/>".as_slice(),
        &[3, 0, 8, 0, 0, 0, 0, 0],
        b"not a protobuf",
    ] {
        c.package(raw);
        c.incomplete();
    }
    // A sibling .xml path is not the base manifest.
    let name = format!("{PREFIX}NotAndroidManifest.xml");
    c.zip(&[("BundleConfig.pb", b""), (&name, &manifest(&valid_attrs()))]);
    c.incomplete();
}

// Self-contained classic ZIP fixture writer to exercise streaming descriptors.
// All bytes are synthetic; the independent QA uses a separate builder.
#[derive(Clone, Copy)]
enum Descriptor {
    Signed,
    Unsigned,
    BadCrc,
    BadSize,
    Missing,
    LocalConflict,
    Gap,
}
fn push16(v: &mut Vec<u8>, n: u16) {
    v.extend(n.to_le_bytes());
}
fn push32(v: &mut Vec<u8>, n: u32) {
    v.extend(n.to_le_bytes());
}
fn streamed_zip(m: &[u8], descriptor: Descriptor) -> Vec<u8> {
    let mut v = Vec::new();
    let mut central = Vec::new();
    for (idx, (name, data)) in [("BundleConfig.pb", b"\x0a\x00".as_slice()), (MANIFEST, m)]
        .into_iter()
        .enumerate()
    {
        let offset = v.len() as u32;
        let size = data.len() as u32;
        let crc = crc32fast::hash(data);
        let testing = idx == 1;
        push32(&mut v, 0x04034b50);
        for value in [20, 0x0808, 0, 0, 0] {
            push16(&mut v, value);
        }
        push32(
            &mut v,
            if testing && matches!(descriptor, Descriptor::LocalConflict) {
                crc ^ 1
            } else {
                0
            },
        );
        push32(&mut v, 0);
        push32(&mut v, 0);
        push16(&mut v, name.len() as u16);
        push16(&mut v, 0);
        v.extend(name.as_bytes());
        v.extend(data);
        if !(testing && matches!(descriptor, Descriptor::Missing)) {
            if !(testing && matches!(descriptor, Descriptor::Unsigned)) {
                push32(&mut v, 0x08074b50);
            }
            push32(
                &mut v,
                if testing && matches!(descriptor, Descriptor::BadCrc) {
                    crc ^ 1
                } else {
                    crc
                },
            );
            push32(
                &mut v,
                if testing && matches!(descriptor, Descriptor::BadSize) {
                    size + 1
                } else {
                    size
                },
            );
            push32(&mut v, size);
        }
        if testing && matches!(descriptor, Descriptor::Gap) {
            v.extend(b"hidden unindexed bytes");
        }
        push32(&mut central, 0x02014b50);
        for n in [20, 20, 0x0808, 0, 0, 0] {
            push16(&mut central, n);
        }
        for x in [crc, size, size] {
            push32(&mut central, x);
        }
        for n in [name.len() as u16, 0, 0, 0, 0] {
            push16(&mut central, n);
        }
        push32(&mut central, 0);
        push32(&mut central, offset);
        central.extend(name.as_bytes());
    }
    let central_offset = v.len() as u32;
    let central_len = central.len() as u32;
    v.extend(central);
    push32(&mut v, 0x06054b50);
    for n in [0, 0, 2, 2] {
        push16(&mut v, n);
    }
    push32(&mut v, central_len);
    push32(&mut v, central_offset);
    push16(&mut v, 0);
    v
}
#[test]
fn signed_and_unsigned_streamed_aab_descriptors_are_verified() {
    let c = Case::new();
    for kind in [Descriptor::Signed, Descriptor::Unsigned] {
        fs::write(c.path(), streamed_zip(&manifest(&valid_attrs()), kind)).unwrap();
        let (code, j, _) = c.run();
        assert_eq!(code, 0, "{j}");
    }
}
#[test]
fn malformed_missing_conflicting_or_gapped_descriptors_fail_closed() {
    let c = Case::new();
    for kind in [
        Descriptor::BadCrc,
        Descriptor::BadSize,
        Descriptor::Missing,
        Descriptor::LocalConflict,
        Descriptor::Gap,
    ] {
        fs::write(c.path(), streamed_zip(&manifest(&valid_attrs()), kind)).unwrap();
        c.incomplete();
    }
}
#[test]
fn official_generated_bundletool_fixture_matches_and_hashes_exact_bytes() {
    let c = Case::new();
    c.plan("com.example.releasematrix", "1.4.0", "130");
    let fixture = include_bytes!("../examples/official-aab-fixtures/base/original.aab");
    fs::write(c.path(), fixture).unwrap();
    let (code, j, _) = c.run();
    assert_eq!(code, 0, "{j}");
    assert_eq!(
        j["slots"][0]["observed"]["app_id"],
        "com.example.releasematrix"
    );
    assert_eq!(j["slots"][0]["observed"]["version"], "1.4.0");
    assert_eq!(j["slots"][0]["observed"]["build"], "130");
    assert_eq!(
        j["slots"][0]["artifact_sha256"],
        "06d32846a06d5ec3f3d46a052540af7f147daffe32c1ede2f65f8886c77f5797"
    );
}
#[test]
fn split_framework_resource_id_alias_cannot_be_ignored() {
    let c = Case::new();
    let mut a = valid_attrs();
    a.push(attr(
        ANDROID,
        "notFeatureSplit",
        Some("true"),
        Some(0x0101055b),
        Some(bytes(7, &var(8, 1))),
    ));
    c.package(&manifest(&a));
    c.incomplete();
}

#[test]
fn official_generated_valid_bundles_with_unsupported_major_or_resource_version_fail_closed() {
    let c = Case::new();
    c.plan("com.example.releasematrix", "1.4.0", "130");
    for fixture in [
        include_bytes!("../examples/official-aab-fixtures/major/original.aab").as_slice(),
        include_bytes!("../examples/official-aab-fixtures/version-reference/original.aab")
            .as_slice(),
    ] {
        fs::write(c.path(), fixture).unwrap();
        c.incomplete();
    }
}
fn get16(b: &[u8], o: usize) -> u16 {
    u16::from_le_bytes(b[o..o + 2].try_into().unwrap())
}
fn get32(b: &[u8], o: usize) -> u32 {
    u32::from_le_bytes(b[o..o + 4].try_into().unwrap())
}
fn set32(b: &mut [u8], o: usize, v: u32) {
    b[o..o + 4].copy_from_slice(&v.to_le_bytes());
}
fn central_offsets(b: &[u8]) -> Vec<usize> {
    let eocd = b.len() - 22;
    assert_eq!(&b[eocd..eocd + 4], b"PK\x05\x06");
    let mut pos = get32(b, eocd + 16) as usize;
    let mut v = Vec::new();
    for _ in 0..get16(b, eocd + 10) {
        assert_eq!(&b[pos..pos + 4], b"PK\x01\x02");
        v.push(pos);
        pos += 46
            + usize::from(get16(b, pos + 28))
            + usize::from(get16(b, pos + 30))
            + usize::from(get16(b, pos + 32));
    }
    assert_eq!(pos, eocd);
    v
}
fn central_member(b: &[u8], name: &str) -> usize {
    central_offsets(b)
        .into_iter()
        .find(|p| &b[*p + 46..*p + 46 + usize::from(get16(b, *p + 28))] == name.as_bytes())
        .unwrap()
}
fn with_deflate_junk(mut b: Vec<u8>, name: &str) -> Vec<u8> {
    const EXTRA: &[u8] = b"JUNK!";
    let old_c = central_offsets(&b);
    let selected = central_member(&b, name);
    let off = get32(&b, selected + 42) as usize;
    let csize = get32(&b, selected + 20);
    let end = off
        + 30
        + usize::from(get16(&b, off + 26))
        + usize::from(get16(&b, off + 28))
        + csize as usize;
    assert_eq!(&b[end..end + 4], b"PK\x07\x08");
    let old_start = get32(&b, b.len() - 22 + 16);
    b.splice(end..end, EXTRA.iter().copied());
    let n = EXTRA.len();
    set32(&mut b, end + n + 8, csize + n as u32);
    for old in old_c {
        let cp = old + n;
        let local = get32(&b, cp + 42);
        if local as usize > off {
            set32(&mut b, cp + 42, local + n as u32);
        }
        if old == selected {
            set32(&mut b, cp + 20, csize + n as u32);
        }
    }
    let new_eocd = b.len() - 22;
    set32(&mut b, new_eocd + 16, old_start + n as u32);
    b
}
#[test]
fn dos_directory_flag_on_regular_aab_member_is_invalid() {
    let c = Case::new();
    c.plan("com.example.releasematrix", "1.4.0", "130");
    for name in ["BundleConfig.pb", MANIFEST] {
        let mut b = include_bytes!("../examples/official-aab-fixtures/base/original.aab").to_vec();
        let p = central_member(&b, name);
        let attrs = get32(&b, p + 38);
        set32(&mut b, p + 38, attrs | 0x10);
        fs::write(c.path(), b).unwrap();
        c.incomplete();
    }
}
#[test]
fn trailing_junk_inside_declared_deflate_stream_is_invalid() {
    let c = Case::new();
    c.plan("com.example.releasematrix", "1.4.0", "130");
    for name in ["BundleConfig.pb", MANIFEST] {
        let b = include_bytes!("../examples/official-aab-fixtures/base/original.aab").to_vec();
        fs::write(c.path(), with_deflate_junk(b, name)).unwrap();
        c.incomplete();
    }
}
#[test]
fn package_length_255_and_version_length_128_are_distinct_bounds() {
    let c = Case::new();
    let package = format!("com.{}", "a".repeat(251));
    let version = "v".repeat(128);
    c.plan(&package, &version, "130");
    c.package(&manifest(&attrs(&package, &version, 130)));
    let (code, j, _) = c.run();
    assert_eq!(code, 0, "{j}");
    assert_eq!(j["slots"][0]["observed"]["app_id"], package);
    c.package(&manifest(&attrs(&package, &"v".repeat(129), 130)));
    c.incomplete();
}
#[test]
fn version_name_rejects_display_controls_without_rejecting_korean() {
    let c = Case::new();
    let version = "1.4.0-한글";
    c.plan("com.example.forest", version, "130");
    c.package(&manifest(&attrs("com.example.forest", version, 130)));
    let (code, j, _) = c.run();
    assert_eq!(code, 0, "{j}");
    c.package(&manifest(&attrs(
        "com.example.forest",
        "1.4.0-\u{202e}",
        130,
    )));
    // This would otherwise produce a mismatch with a visually deceptive
    // observed string. The supported subset makes it incomplete instead.
    c.incomplete();
}
#[test]
fn aab_plan_with_deceptive_version_name_is_rejected_without_echo() {
    let c = Case::new();
    let version = "1.4.0-\u{202e}";
    c.plan("com.example.forest", version, "130");
    c.package(&manifest(&attrs("com.example.forest", version, 130)));
    let (code, j, output) = c.run();
    assert_eq!(code, 2, "{j}");
    assert!(j["slots"].as_array().unwrap().is_empty(), "{j}");
    assert!(!String::from_utf8_lossy(&output).contains('\u{202e}'));
}
