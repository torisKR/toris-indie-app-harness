use plist::{Dictionary, Value};
use serde_json::Value as Json;
use sha2::{Digest, Sha256};
use std::{fs, io::Write, path::Path, process::Command};
use tempfile::TempDir;
use zip::{CompressionMethod, ZipWriter, write::SimpleFileOptions};

struct Case {
    dir: TempDir,
}
impl Case {
    fn new() -> Self {
        let dir = tempfile::tempdir().unwrap();
        fs::create_dir(dir.path().join("dist")).unwrap();
        Self { dir }
    }
    fn plan(&self, value: &str) {
        fs::write(self.dir.path().join("release.toml"), value).unwrap();
    }
    fn baseline(&self) {
        self.plan(&format!(
            "schema_version = 1\n{}",
            slot(
                "forest-ios",
                "ios",
                "forest.ipa",
                "com.example.forest",
                "1.4.0",
                "27",
                "1234567890"
            )
        ));
    }
    fn artifact(&self, name: &str) -> std::path::PathBuf {
        self.dir.path().join("dist").join(name)
    }
    fn run(&self) -> (i32, Json, Vec<u8>) {
        let out = Command::new(env!("CARGO_BIN_EXE_release-matrix"))
            .args(["verify", "--plan"])
            .arg(self.dir.path().join("release.toml"))
            .arg("--dist")
            .arg(self.dir.path().join("dist"))
            .args(["--format", "json"])
            .output()
            .unwrap();
        let json = serde_json::from_slice(&out.stdout).unwrap_or_else(|_| {
            panic!("stdout not JSON: {}", String::from_utf8_lossy(&out.stdout))
        });
        (out.status.code().expect("exit code"), json, out.stdout)
    }
}
fn slot(
    id: &str,
    platform: &str,
    path: &str,
    app: &str,
    version: &str,
    build: &str,
    destination: &str,
) -> String {
    format!(
        "[[slot]]\nid = \"{id}\"\nplatform = \"{platform}\"\nartifact = \"{path}\"\napp_id = \"{app}\"\nversion = \"{version}\"\nbuild = \"{build}\"\ndestination = \"{destination}\"\n"
    )
}
fn metadata(app: &str, v: &str, b: &str, binary: bool) -> Vec<u8> {
    let mut d = Dictionary::new();
    d.insert("CFBundleIdentifier".into(), Value::String(app.into()));
    d.insert("CFBundleShortVersionString".into(), Value::String(v.into()));
    d.insert("CFBundleVersion".into(), Value::String(b.into()));
    d.insert(
        "OptionalOtherKey".into(),
        Value::Array(vec![Value::String("ignored".into())]),
    );
    let value = Value::Dictionary(d);
    let mut bytes = Vec::new();
    if binary {
        value.to_writer_binary(&mut bytes).unwrap();
    } else {
        value.to_writer_xml(&mut bytes).unwrap();
    }
    bytes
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
fn ipa(c: &Case, file: &str, app: &str, version: &str, build: &str, binary: bool) {
    let data = metadata(app, version, build, binary);
    write_zip(
        &c.artifact(file),
        &[("Payload/Forest.app/Info.plist", &data)],
    );
}
fn finding(j: &Json, code: &str) -> bool {
    j["findings"]
        .as_array()
        .unwrap()
        .iter()
        .any(|x| x["code"] == code)
}

#[test]
fn xml_ipa_matches_actual_values_and_hash() {
    let c = Case::new();
    c.baseline();
    ipa(&c, "forest.ipa", "com.example.forest", "1.4.0", "27", false);
    let bytes = fs::read(c.artifact("forest.ipa")).unwrap();
    let (code, j, stdout) = c.run();
    assert_eq!(code, 0, "{j}");
    assert_eq!(j["slots"][0]["observed"]["app_id"], "com.example.forest");
    assert_eq!(j["slots"][0]["observed"]["version"], "1.4.0");
    assert_eq!(j["slots"][0]["observed"]["build"], "27");
    assert_eq!(
        j["slots"][0]["artifact_sha256"],
        format!("{:x}", Sha256::digest(bytes))
    );
    assert!(!String::from_utf8_lossy(&stdout).contains(c.dir.path().to_str().unwrap()));
    assert_eq!(stdout, c.run().2);
}
#[test]
fn independently_pinned_ipa_digest_and_legacy_shape() {
    let c = Case::new();
    c.baseline();
    ipa(&c, "forest.ipa", "com.example.forest", "1.4.0", "27", false);
    let original = fs::read(c.artifact("forest.ipa")).unwrap();
    let expected = format!("{:x}", Sha256::digest(original));
    let (code, legacy, _) = c.run();
    assert_eq!(code, 0);
    assert!(legacy["slots"][0].get("expected_sha256").is_none());
    let path = c.dir.path().join("release.toml");
    let mut p = fs::read_to_string(&path).unwrap();
    p.push_str(&format!("expected_sha256='{expected}'\n"));
    c.plan(&p);
    let (code, report, _) = c.run();
    assert_eq!(code, 0, "{report}");
    assert_eq!(report["slots"][0]["expected_sha256"], expected);
    ipa(&c, "forest.ipa", "com.example.forest", "1.4.0", "27", true);
    let (code, report, _) = c.run();
    assert_eq!(code, 1, "{report}");
    assert_eq!(
        report["slots"][0]["expected"],
        report["slots"][0]["observed"]
    );
    assert!(finding(&report, "ARTIFACT_SHA256_MISMATCH"));
}
#[test]
fn binary_ipa_matches_actual_values() {
    let c = Case::new();
    c.baseline();
    ipa(&c, "forest.ipa", "com.example.forest", "1.4.0", "27", true);
    let (code, j, _) = c.run();
    assert_eq!(code, 0, "{j}");
    assert_eq!(j["slots"][0]["observed"]["build"], "27");
}
#[test]
fn package_identity_version_and_build_mismatches_are_observed() {
    let c = Case::new();
    c.baseline();
    ipa(
        &c,
        "forest.ipa",
        "com.example.forest.dev",
        "1.3.0",
        "1",
        false,
    );
    let (code, j, _) = c.run();
    assert_eq!(code, 1, "{j}");
    for key in ["APP_ID_MISMATCH", "VERSION_MISMATCH", "BUILD_MISMATCH"] {
        assert!(finding(&j, key), "{j}");
    }
    assert_eq!(j["slots"][0]["observed"]["build"], "1");
}
#[test]
fn missing_and_extra_artifacts_are_mismatches() {
    let c = Case::new();
    c.baseline();
    ipa(
        &c,
        "unplanned.ipa",
        "com.example.demo",
        "1.4.0",
        "27",
        false,
    );
    let (code, j, _) = c.run();
    assert_eq!(code, 1, "{j}");
    assert!(
        finding(&j, "MISSING_ARTIFACT") && finding(&j, "UNPLANNED_ARTIFACT"),
        "{j}"
    );
}
#[test]
fn duplicate_plan_paths_are_invalid() {
    let c = Case::new();
    c.plan(&format!(
        "schema_version = 1\n{}{}",
        slot(
            "one",
            "ios",
            "Forest.ipa",
            "com.example.one",
            "1.0.0",
            "1",
            "1"
        ),
        slot(
            "two",
            "ios",
            "forest.ipa",
            "com.example.two",
            "1.0.0",
            "1",
            "2"
        )
    ));
    let (code, j, _) = c.run();
    assert_eq!(code, 2, "{j}");
    assert!(finding(&j, "PLAN_INVALID"), "{j}");
}
#[test]
fn unsupported_aab_is_incomplete_not_pass() {
    let c = Case::new();
    c.plan(&format!(
        "schema_version = 1\n{}",
        slot(
            "forest-android",
            "android",
            "forest.aab",
            "com.example.forest",
            "1.4.0",
            "130",
            "com.example.forest"
        )
    ));
    write_zip(
        &c.artifact("forest.aab"),
        &[(
            "base/manifest/AndroidManifest.xml",
            b"synthetic, not a real protobuf",
        )],
    );
    let (code, j, _) = c.run();
    assert_eq!(code, 2, "{j}");
    assert!(finding(&j, "METADATA_UNSUPPORTED"), "{j}");
    assert!(j["slots"][0]["observed"].is_null());
}
#[test]
fn multiple_top_level_apps_are_incomplete() {
    let c = Case::new();
    c.baseline();
    let data = metadata("com.example.forest", "1.4.0", "27", false);
    write_zip(
        &c.artifact("forest.ipa"),
        &[
            ("Payload/A.app/Info.plist", &data),
            ("Payload/B.app/Info.plist", &data),
        ],
    );
    let (code, j, _) = c.run();
    assert_eq!(code, 2, "{j}");
    assert!(finding(&j, "METADATA_INVALID"), "{j}");
}
#[test]
fn traversal_member_is_rejected() {
    let c = Case::new();
    c.baseline();
    let data = metadata("com.example.forest", "1.4.0", "27", false);
    write_zip(
        &c.artifact("forest.ipa"),
        &[("Payload/A.app/Info.plist", &data), ("../escape", b"no")],
    );
    let (code, j, _) = c.run();
    assert_eq!(code, 2, "{j}");
    assert!(finding(&j, "ARCHIVE_INVALID"), "{j}");
}
#[test]
fn duplicate_required_plist_key_is_rejected() {
    let c = Case::new();
    c.baseline();
    let data = br#"<?xml version="1.0"?><plist version="1.0"><dict>
    <key>CFBundleIdentifier</key><string>com.example.wrong</string>
    <key>CFBundleIdentifier</key><string>com.example.forest</string>
    <key>CFBundleShortVersionString</key><string>1.4.0</string>
    <key>CFBundleVersion</key><string>27</string>
    </dict></plist>"#;
    write_zip(
        &c.artifact("forest.ipa"),
        &[("Payload/A.app/Info.plist", data)],
    );
    let (code, j, _) = c.run();
    assert_eq!(code, 2, "{j}");
    assert!(finding(&j, "METADATA_INVALID"), "{j}");
}
#[test]
fn non_string_required_plist_value_is_rejected() {
    let c = Case::new();
    c.baseline();
    let data = br#"<plist version="1.0"><dict>
    <key>CFBundleIdentifier</key><string>com.example.forest</string>
    <key>CFBundleShortVersionString</key><string>1.4.0</string>
    <key>CFBundleVersion</key><integer>27</integer>
    </dict></plist>"#;
    write_zip(
        &c.artifact("forest.ipa"),
        &[("Payload/A.app/Info.plist", data)],
    );
    let (code, j, _) = c.run();
    assert_eq!(code, 2, "{j}");
    assert!(finding(&j, "METADATA_INVALID"), "{j}");
}
#[test]
fn oversized_metadata_rejected_before_decode() {
    let c = Case::new();
    c.baseline();
    let data = vec![b'x'; 2 * 1024 * 1024 + 1];
    write_zip(
        &c.artifact("forest.ipa"),
        &[("Payload/A.app/Info.plist", &data)],
    );
    let (code, j, _) = c.run();
    assert_eq!(code, 2, "{j}");
    assert!(finding(&j, "LIMIT_EXCEEDED"), "{j}");
}
#[test]
fn malformed_archive_is_incomplete() {
    let c = Case::new();
    c.baseline();
    fs::write(c.artifact("forest.ipa"), b"plain text, not zip").unwrap();
    let (code, j, _) = c.run();
    assert_eq!(code, 2, "{j}");
    assert!(finding(&j, "ARCHIVE_INVALID"), "{j}");
}
#[test]
fn malformed_plan_does_not_leak_contents() {
    let c = Case::new();
    c.plan("schema_version = 1\nsecret = \"do-not-report-this-sample\"");
    let (code, j, b) = c.run();
    assert_eq!(code, 2, "{j}");
    assert!(finding(&j, "PLAN_INVALID"));
    assert!(!String::from_utf8_lossy(&b).contains("do-not-report-this-sample"));
}
#[test]
#[cfg(unix)]
fn symlink_artifact_is_rejected() {
    let c = Case::new();
    c.baseline();
    let real = c.dir.path().join("other.ipa");
    let data = metadata("com.example.forest", "1.4.0", "27", false);
    write_zip(&real, &[("Payload/A.app/Info.plist", &data)]);
    std::os::unix::fs::symlink(real, c.artifact("forest.ipa")).unwrap();
    let (code, j, _) = c.run();
    assert_eq!(code, 2, "{j}");
    assert!(finding(&j, "PATH_UNSAFE"), "{j}");
}

#[test]
fn extension_plist_is_not_the_main_app() {
    let c = Case::new();
    c.baseline();
    let main = metadata("com.example.forest", "1.4.0", "27", false);
    let extension = metadata("com.example.forest.extension", "4.0.0", "99", false);
    write_zip(
        &c.artifact("forest.ipa"),
        &[
            (
                "Payload/Forest.app/PlugIns/Share.appex/Info.plist",
                &extension,
            ),
            ("Payload/Forest.app/Info.plist", &main),
        ],
    );
    assert_eq!(c.run().0, 0);
}

#[test]
fn duplicate_zip_names_are_rejected_before_zip_library_indexing() {
    let c = Case::new();
    c.baseline();
    let data = metadata("com.example.forest", "1.4.0", "27", false);
    let file = c.artifact("forest.ipa");
    write_zip(
        &file,
        &[
            ("Payload/A.app/Info.plist", &data),
            ("Payload/B.app/Info.plist", &data),
        ],
    );
    let mut bytes = fs::read(&file).unwrap();
    let old = b"Payload/B.app/Info.plist";
    let new = b"Payload/A.app/Info.plist";
    let positions: Vec<_> = bytes
        .windows(old.len())
        .enumerate()
        .filter_map(|(i, b)| (b == old).then_some(i))
        .collect();
    assert_eq!(positions.len(), 2);
    for i in positions {
        bytes[i..i + new.len()].copy_from_slice(new);
    }
    fs::write(&file, bytes).unwrap();
    let (code, j, _) = c.run();
    assert_eq!(code, 2, "{j}");
    assert!(finding(&j, "ARCHIVE_INVALID"), "{j}");
}

#[test]
fn local_central_member_name_disagreement_is_rejected() {
    let c = Case::new();
    c.baseline();
    ipa(&c, "forest.ipa", "com.example.forest", "1.4.0", "27", false);
    let path = c.artifact("forest.ipa");
    let mut bytes = fs::read(&path).unwrap();
    let old = b"Payload/Forest.app/Info.plist";
    let i = bytes.windows(old.len()).position(|b| b == old).unwrap();
    bytes[i + 8] = b'X';
    fs::write(path, bytes).unwrap();
    let (code, j, _) = c.run();
    assert_eq!(code, 2, "{j}");
    assert!(finding(&j, "ARCHIVE_INVALID"), "{j}");
}

#[test]
fn two_slot_swapped_artifacts_fail_identity_check() {
    let c = Case::new();
    c.plan(&format!(
        "schema_version = 1\n{}{}",
        slot(
            "forest",
            "ios",
            "forest.ipa",
            "com.example.forest",
            "1.4.0",
            "27",
            "1"
        ),
        slot(
            "garden",
            "ios",
            "garden.ipa",
            "com.example.garden",
            "1.4.0",
            "27",
            "2"
        )
    ));
    ipa(&c, "forest.ipa", "com.example.garden", "1.4.0", "27", false);
    ipa(&c, "garden.ipa", "com.example.forest", "1.4.0", "27", false);
    let (code, j, _) = c.run();
    assert_eq!(code, 1, "{j}");
    assert_eq!(
        j["findings"]
            .as_array()
            .unwrap()
            .iter()
            .filter(|x| x["code"] == "APP_ID_MISMATCH")
            .count(),
        2
    );
}

#[test]
fn large_but_valid_app_identifier_is_consistent_with_plan() {
    let c = Case::new();
    let app = format!("com.example.{}", "a".repeat(130));
    c.plan(&format!(
        "schema_version = 1\n{}",
        slot("forest", "ios", "forest.ipa", &app, "1.4.0", "27", "1")
    ));
    ipa(&c, "forest.ipa", &app, "1.4.0", "27", false);
    let (code, j, _) = c.run();
    assert_eq!(code, 0, "{j}");
}

#[test]
#[cfg(unix)]
fn symlink_plan_is_refused_before_read() {
    let c = Case::new();
    c.baseline();
    ipa(&c, "forest.ipa", "com.example.forest", "1.4.0", "27", false);
    let real = c.dir.path().join("real.toml");
    fs::rename(c.dir.path().join("release.toml"), &real).unwrap();
    std::os::unix::fs::symlink(real, c.dir.path().join("release.toml")).unwrap();
    let (code, j, _) = c.run();
    assert_eq!(code, 2, "{j}");
    assert!(finding(&j, "PLAN_INVALID"), "{j}");
}

#[test]
fn binary_plist_nesting_limit_is_enforced() {
    let c = Case::new();
    c.baseline();
    let mut d = Dictionary::new();
    d.insert(
        "CFBundleIdentifier".into(),
        Value::String("com.example.forest".into()),
    );
    d.insert(
        "CFBundleShortVersionString".into(),
        Value::String("1.4.0".into()),
    );
    d.insert("CFBundleVersion".into(), Value::String("27".into()));
    let mut nested = Value::Boolean(false);
    for _ in 0..40 {
        nested = Value::Array(vec![nested]);
    }
    d.insert("Other".into(), nested);
    let mut bytes = Vec::new();
    Value::Dictionary(d).to_writer_binary(&mut bytes).unwrap();
    write_zip(
        &c.artifact("forest.ipa"),
        &[("Payload/Forest.app/Info.plist", &bytes)],
    );
    let (code, j, _) = c.run();
    assert_eq!(code, 2, "{j}");
    assert!(finding(&j, "LIMIT_EXCEEDED"), "{j}");
}

fn valid_main() -> Vec<u8> {
    metadata("com.example.forest", "1.4.0", "27", false)
}
fn expect_incomplete(c: &Case, finding_code: &str) {
    let (code, j, _) = c.run();
    assert_eq!(code, 2, "{j}");
    assert!(finding(&j, finding_code), "{j}");
    assert!(j["slots"][0]["observed"].is_null(), "{j}");
}
#[test]
fn ascii_case_alias_of_main_plist_leaf_is_incomplete() {
    let c = Case::new();
    c.baseline();
    let main = valid_main();
    write_zip(
        &c.artifact("forest.ipa"),
        &[
            ("Payload/Forest.app/Info.plist", &main),
            ("Payload/Forest.app/info.plist", &main),
        ],
    );
    expect_incomplete(&c, "ARCHIVE_INVALID");
}
#[test]
fn ascii_case_alias_of_full_main_path_is_incomplete() {
    let c = Case::new();
    c.baseline();
    let main = valid_main();
    write_zip(
        &c.artifact("forest.ipa"),
        &[
            ("Payload/Forest.app/Info.plist", &main),
            ("payload/forest.app/Info.plist", &main),
        ],
    );
    expect_incomplete(&c, "ARCHIVE_INVALID");
}
#[test]
fn ascii_case_alias_of_implicit_directory_is_incomplete() {
    let c = Case::new();
    c.baseline();
    let main = valid_main();
    write_zip(
        &c.artifact("forest.ipa"),
        &[
            ("Payload/Forest.app/Info.plist", &main),
            ("payload/forest.app/OtherData", b"not a duplicate leaf"),
        ],
    );
    expect_incomplete(&c, "ARCHIVE_INVALID");
}
#[test]
fn extra_root_app_without_info_plist_is_still_ambiguous() {
    let c = Case::new();
    c.baseline();
    let main = valid_main();
    write_zip(
        &c.artifact("forest.ipa"),
        &[
            ("Payload/Forest.app/Info.plist", &main),
            ("Payload/Garden.app/OtherData", b"second root namespace"),
        ],
    );
    expect_incomplete(&c, "METADATA_INVALID");
}
#[test]
fn regular_file_cannot_be_ancestor_of_plist() {
    let c = Case::new();
    c.baseline();
    let main = valid_main();
    write_zip(
        &c.artifact("forest.ipa"),
        &[
            ("Payload/Forest.app", &[1, 2, 3]),
            ("Payload/Forest.app/Info.plist", &main),
        ],
    );
    expect_incomplete(&c, "ARCHIVE_INVALID");
}
#[test]
fn regular_file_cannot_be_ancestor_outside_main_plist_namespace() {
    let c = Case::new();
    c.baseline();
    let main = valid_main();
    write_zip(
        &c.artifact("forest.ipa"),
        &[
            ("Payload/Forest.app/Info.plist", &main),
            ("Assets/RegularFile", b"x"),
            ("Assets/RegularFile/Child", b"y"),
        ],
    );
    expect_incomplete(&c, "ARCHIVE_INVALID");
}
#[test]
fn ordinary_explicit_directory_ancestors_are_not_collisions() {
    let c = Case::new();
    c.baseline();
    let main = valid_main();
    let mut writer = ZipWriter::new(fs::File::create(c.artifact("forest.ipa")).unwrap());
    writer
        .add_directory("Payload/", SimpleFileOptions::default())
        .unwrap();
    writer
        .add_directory("Payload/Forest.app/", SimpleFileOptions::default())
        .unwrap();
    writer
        .start_file(
            "Payload/Forest.app/Info.plist",
            SimpleFileOptions::default().compression_method(CompressionMethod::Deflated),
        )
        .unwrap();
    writer.write_all(&main).unwrap();
    writer.finish().unwrap();
    assert_eq!(c.run().0, 0);
}
fn set_selected_flags(path: &Path, flag: u16) {
    let mut bytes = fs::read(path).unwrap();
    let local = bytes.windows(4).position(|b| b == b"PK\x03\x04").unwrap();
    let central = bytes.windows(4).rposition(|b| b == b"PK\x01\x02").unwrap();
    for offset in [local + 6, central + 8] {
        let old = u16::from_le_bytes(bytes[offset..offset + 2].try_into().unwrap());
        bytes[offset..offset + 2].copy_from_slice(&(old | flag).to_le_bytes());
    }
    fs::write(path, bytes).unwrap();
}
#[test]
fn patched_data_flag_is_unsupported() {
    let c = Case::new();
    c.baseline();
    ipa(&c, "forest.ipa", "com.example.forest", "1.4.0", "27", false);
    set_selected_flags(&c.artifact("forest.ipa"), 0x0020);
    expect_incomplete(&c, "ARCHIVE_INVALID");
}
#[test]
fn masked_header_flag_is_unsupported() {
    let c = Case::new();
    c.baseline();
    ipa(&c, "forest.ipa", "com.example.forest", "1.4.0", "27", false);
    set_selected_flags(&c.artifact("forest.ipa"), 0x2000);
    expect_incomplete(&c, "ARCHIVE_INVALID");
}
#[test]
fn data_descriptor_flag_without_descriptor_is_incomplete() {
    let c = Case::new();
    c.baseline();
    ipa(&c, "forest.ipa", "com.example.forest", "1.4.0", "27", false);
    set_selected_flags(&c.artifact("forest.ipa"), 0x0008);
    expect_incomplete(&c, "METADATA_UNSUPPORTED");
}

#[test]
fn bare_xml_dict_without_plist_envelope_is_incomplete() {
    let c = Case::new();
    c.baseline();
    let data = br#"<?xml version="1.0"?><dict>
      <key>CFBundleIdentifier</key><string>com.example.forest</string>
      <key>CFBundleShortVersionString</key><string>1.4.0</string>
      <key>CFBundleVersion</key><string>27</string>
      </dict>"#;
    write_zip(
        &c.artifact("forest.ipa"),
        &[("Payload/Forest.app/Info.plist", data)],
    );
    expect_incomplete(&c, "METADATA_INVALID");
}
#[test]
fn xml_plist_missing_closing_envelope_is_incomplete() {
    let c = Case::new();
    c.baseline();
    let data = String::from_utf8(valid_main())
        .unwrap()
        .replace("</plist>", "");
    write_zip(
        &c.artifact("forest.ipa"),
        &[("Payload/Forest.app/Info.plist", data.as_bytes())],
    );
    expect_incomplete(&c, "METADATA_INVALID");
}
#[test]
fn xml_plist_with_trailing_second_root_is_incomplete() {
    let c = Case::new();
    c.baseline();
    let mut data = valid_main();
    data.extend_from_slice(b"<plist version=\"1.0\"><dict/></plist>");
    write_zip(
        &c.artifact("forest.ipa"),
        &[("Payload/Forest.app/Info.plist", &data)],
    );
    expect_incomplete(&c, "METADATA_INVALID");
}

#[test]
fn legitimate_streamed_info_plist_descriptor_is_explicitly_unsupported() {
    let c = Case::new();
    c.baseline();
    let path = c.artifact("forest.ipa");
    let main = valid_main();
    let mut writer = ZipWriter::new_stream(fs::File::create(&path).unwrap());
    writer
        .start_file(
            "Payload/Forest.app/Info.plist",
            SimpleFileOptions::default().compression_method(CompressionMethod::Deflated),
        )
        .unwrap();
    writer.write_all(&main).unwrap();
    writer.finish().unwrap();
    // Establish independently that the fixture is a genuinely stream-written ZIP,
    // not merely a patched flag. Its member data can be read to EOF by ZIP.
    let bytes = fs::read(&path).unwrap();
    let local = bytes.windows(4).position(|b| b == b"PK\x03\x04").unwrap();
    assert_ne!(
        u16::from_le_bytes(bytes[local + 6..local + 8].try_into().unwrap()) & 8,
        0
    );
    let mut archive = zip::ZipArchive::new(fs::File::open(&path).unwrap()).unwrap();
    let mut observed = Vec::new();
    std::io::Read::read_to_end(&mut archive.by_index(0).unwrap(), &mut observed).unwrap();
    assert_eq!(observed, main);
    expect_incomplete(&c, "METADATA_UNSUPPORTED");
}
#[test]
fn second_explicit_root_app_directory_is_ambiguous_even_if_empty() {
    let c = Case::new();
    c.baseline();
    let mut writer = ZipWriter::new(fs::File::create(c.artifact("forest.ipa")).unwrap());
    writer
        .add_directory("Payload/Garden.app/", SimpleFileOptions::default())
        .unwrap();
    writer
        .start_file(
            "Payload/Forest.app/Info.plist",
            SimpleFileOptions::default().compression_method(CompressionMethod::Deflated),
        )
        .unwrap();
    writer.write_all(&valid_main()).unwrap();
    writer.finish().unwrap();
    expect_incomplete(&c, "METADATA_INVALID");
}
#[test]
fn permitted_deflate_and_utf8_flags_can_still_match() {
    let c = Case::new();
    c.baseline();
    ipa(&c, "forest.ipa", "com.example.forest", "1.4.0", "27", false);
    set_selected_flags(&c.artifact("forest.ipa"), 0x0806);
    assert_eq!(c.run().0, 0);
}
#[test]
fn deflate_option_flags_on_stored_member_are_rejected() {
    let c = Case::new();
    c.baseline();
    let path = c.artifact("forest.ipa");
    let mut writer = ZipWriter::new(fs::File::create(&path).unwrap());
    writer
        .start_file(
            "Payload/Forest.app/Info.plist",
            SimpleFileOptions::default().compression_method(CompressionMethod::Stored),
        )
        .unwrap();
    writer.write_all(&valid_main()).unwrap();
    writer.finish().unwrap();
    assert_eq!(c.run().0, 0);
    set_selected_flags(&path, 0x0006);
    expect_incomplete(&c, "ARCHIVE_INVALID");
}
