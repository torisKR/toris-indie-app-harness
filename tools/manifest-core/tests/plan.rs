use std::{
    fs,
    path::{Path, PathBuf},
    process::{Command, Output},
    sync::atomic::{AtomicU64, Ordering},
};

static NEXT: AtomicU64 = AtomicU64::new(0);
struct Fixture {
    root: PathBuf,
}
impl Fixture {
    fn new() -> Self {
        let base = Path::new(env!("CARGO_MANIFEST_DIR")).join("target/test-fixtures");
        fs::create_dir_all(&base).unwrap();
        loop {
            let candidate = base.join(format!(
                "{}-{}",
                std::process::id(),
                NEXT.fetch_add(1, Ordering::Relaxed)
            ));
            match fs::create_dir(&candidate) {
                Ok(()) => return Self { root: candidate },
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(e) => panic!("{e}"),
            }
        }
    }
    fn dir(&self, relative: &str) {
        fs::create_dir_all(self.root.join(relative)).unwrap();
    }
    fn plan(&self, input: &str) -> Output {
        fs::write(self.root.join("manifest.json"), input).unwrap();
        Command::new(env!("CARGO_BIN_EXE_indie-harness"))
            .arg("plan")
            .arg("--manifest")
            .arg("manifest.json")
            .arg("--root")
            .arg(&self.root)
            .output()
            .unwrap()
    }
    fn invalid(&self, input: &str, expected: &str) {
        let out = self.plan(input);
        assert_eq!(out.status.code(), Some(2), "{out:?}");
        assert!(
            out.stdout.is_empty(),
            "invalid plans must not emit successful JSON"
        );
        let err = String::from_utf8(out.stderr).unwrap();
        assert!(err.contains(expected), "expected {expected}, got {err}");
    }
}
impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.root);
    }
}

#[test]
fn plan_is_sorted_deterministic_and_does_not_touch_app() {
    let f = Fixture::new();
    f.dir("apps/zeta");
    f.dir("apps/alpha");
    fs::write(f.root.join("apps/alpha/sentinel"), "unchanged").unwrap();
    let a = r#"{"schema_version":1,"apps":[{"id":"zeta","root":"apps/zeta","stack":"godot","platforms":["windows","android"]},{"id":"alpha","root":"apps/alpha","stack":"expo","platforms":["ios","android"]}]}"#;
    let b = r#"{"apps":[{"platforms":["android","ios"],"stack":"expo","root":"apps/alpha","id":"alpha"},{"id":"zeta","root":"apps/zeta","stack":"godot","platforms":["android","windows"]}],"schema_version":1}"#;
    let first = f.plan(a);
    assert_eq!(first.status.code(), Some(0), "{first:?}");
    let second = f.plan(b);
    assert_eq!(second.status.code(), Some(0), "{second:?}");
    assert_eq!(first.stdout, second.stdout);
    let out = String::from_utf8(first.stdout).unwrap();
    assert_eq!(
        out.trim(),
        r#"{"schema_version":1,"mode":"plan","scope":"manifest-and-paths-only","executed":false,"apps":[{"id":"alpha","root":"apps/alpha","stack":"expo","platforms":["android","ios"]},{"id":"zeta","root":"apps/zeta","stack":"godot","platforms":["android","windows"]}]}"#
    );
    assert_eq!(
        fs::read_to_string(f.root.join("apps/alpha/sentinel")).unwrap(),
        "unchanged"
    );
    assert_eq!(fs::read_dir(f.root.join("apps/alpha")).unwrap().count(), 1);
}

#[test]
fn reject_wrong_schema_unknown_or_duplicate_fields() {
    let f = Fixture::new();
    f.dir("apps/a");
    f.invalid(r#"{"schema_version":2,"apps":[{"id":"a","root":"apps/a","stack":"expo","platforms":["android"]}]}"#, "schema_version");
    f.invalid(
        r#"{"schema_version":1,"apps":[],"run":"touch anything"}"#,
        "unknown field",
    );
    f.invalid(
        r#"{"schema_version":1,"schema_version":1,"apps":[]}"#,
        "duplicate field",
    );
    f.invalid(r#"{"schema_version":1,"apps":[{"id":"a","root":"apps/a","stack":"expo","platforms":["android"],"command":["rm"]}]}"#, "unknown field");
}

#[test]
fn reject_empty_invalid_apps_platforms_and_stacks() {
    let f = Fixture::new();
    f.dir("apps/a");
    f.invalid(
        r#"{"schema_version":1,"apps":[]}"#,
        "apps must not be empty",
    );
    f.invalid(r#"{"schema_version":1,"apps":[{"id":"A","root":"apps/a","stack":"expo","platforms":["android"]}]}"#, "invalid app id");
    f.invalid(r#"{"schema_version":1,"apps":[{"id":"a","root":"apps/a","stack":"unknown","platforms":["android"]}]}"#, "unknown variant");
    f.invalid(r#"{"schema_version":1,"apps":[{"id":"a","root":"apps/a","stack":"flutter","platforms":[]}]}"#, "platforms must not be empty");
    f.invalid(r#"{"schema_version":1,"apps":[{"id":"a","root":"apps/a","stack":"flutter","platforms":["android","android"]}]}"#, "duplicate platform");
    f.invalid(r#"{"schema_version":1,"apps":[{"id":"a","root":"apps/a","stack":"expo","platforms":["linux"]}]}"#, "unsupported platform");
    f.invalid(r#"{"schema_version":1,"apps":[{"id":"a","root":"apps/a","stack":"react-native","platforms":["toaster"]}]}"#, "unknown variant");
}

#[test]
fn reject_duplicate_and_nested_app_roots() {
    let f = Fixture::new();
    f.dir("apps/a/nested");
    f.dir("apps/b");
    let app = |id: &str, root: &str| {
        format!(r#"{{"id":"{id}","root":"{root}","stack":"expo","platforms":["ios"]}}"#)
    };
    let manifest = |a: String, b: String| format!(r#"{{"schema_version":1,"apps":[{a},{b}]}}"#);
    f.invalid(
        &manifest(app("a", "apps/a"), app("a", "apps/b")),
        "duplicate app id",
    );
    f.invalid(
        &manifest(app("a", "apps/a"), app("b", "apps/a")),
        "overlapping app root",
    );
    f.invalid(
        &manifest(app("a", "apps/a"), app("b", "apps/a/nested")),
        "overlapping app root",
    );
}

#[test]
fn reject_noncanonical_roots_and_missing_or_nondirectory_roots() {
    let f = Fixture::new();
    f.dir("apps/a");
    fs::write(f.root.join("apps/file"), "x").unwrap();
    for path in [
        "../outside",
        "/tmp/a",
        "apps//a",
        "apps/./a",
        "apps/a/",
        ".",
        "apps/../apps/a",
        "C:/apps/a",
        "apps/a.",
        "apps/COM1",
    ] {
        let input = format!(
            r#"{{"schema_version":1,"apps":[{{"id":"a","root":"{path}","stack":"flutter","platforms":["android"]}}]}}"#
        );
        f.invalid(&input, "invalid app root");
    }
    let inp = |path: &str| {
        format!(
            r#"{{"schema_version":1,"apps":[{{"id":"a","root":"{path}","stack":"flutter","platforms":["android"]}}]}}"#
        )
    };
    f.invalid(&inp("apps/missing"), "app root");
    f.invalid(&inp("apps/file"), "app root");
    f.invalid(&inp("Apps/a"), "app root");
}

#[cfg(unix)]
#[test]
fn reject_symlink_roots_and_symlinked_manifest() {
    use std::os::unix::fs::symlink;
    let f = Fixture::new();
    f.dir("apps/real");
    f.dir("outside");
    symlink(f.root.join("outside"), f.root.join("apps/escape")).unwrap();
    f.invalid(r#"{"schema_version":1,"apps":[{"id":"a","root":"apps/escape","stack":"godot","platforms":["linux"]}]}"#, "symlink");
    symlink(f.root.join("apps"), f.root.join("alias")).unwrap();
    f.invalid(r#"{"schema_version":1,"apps":[{"id":"a","root":"alias/real","stack":"godot","platforms":["linux"]}]}"#, "symlink");
    symlink(
        f.root.join("manifest.json"),
        f.root.join("manifest-link.json"),
    )
    .unwrap();
    let out = Command::new(env!("CARGO_BIN_EXE_indie-harness"))
        .args(["plan", "--manifest", "manifest-link.json", "--root"])
        .arg(&f.root)
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(2));
    assert!(String::from_utf8(out.stderr).unwrap().contains("symlink"));
}

#[test]
fn reject_other_commands_and_unknown_arguments() {
    for args in [
        vec!["run"],
        vec!["plan"],
        vec!["plan", "--manifest", "a.json", "--root", ".", "--execute"],
    ] {
        let out = Command::new(env!("CARGO_BIN_EXE_indie-harness"))
            .args(args)
            .output()
            .unwrap();
        assert_eq!(out.status.code(), Some(2));
        assert!(String::from_utf8(out.stderr).unwrap().contains("usage"));
    }
}

#[test]
fn manifest_must_be_a_regular_file_inside_root() {
    let f = Fixture::new();
    let outside = Fixture::new();
    fs::write(
        outside.root.join("manifest.json"),
        r#"{"schema_version":1,"apps":[]}"#,
    )
    .unwrap();
    let out = Command::new(env!("CARGO_BIN_EXE_indie-harness"))
        .arg("plan")
        .arg("--manifest")
        .arg(outside.root.join("manifest.json"))
        .arg("--root")
        .arg(&f.root)
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(2));
    assert!(String::from_utf8(out.stderr).unwrap().contains("outside"));
    f.dir("directory");
    let out = Command::new(env!("CARGO_BIN_EXE_indie-harness"))
        .args(["plan", "--manifest", "directory", "--root"])
        .arg(&f.root)
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(2));
    assert!(String::from_utf8(out.stderr)
        .unwrap()
        .contains("regular file"));
}

#[test]
fn reject_oversized_manifest_and_trailing_data() {
    let f = Fixture::new();
    f.invalid(&" ".repeat(1024 * 1024 + 1), "manifest too large");
    f.invalid(r#"{"schema_version":1,"apps":[]}{}"#, "trailing characters");
}

#[test]
fn paths_with_common_prefix_are_not_overlapping() {
    let f = Fixture::new();
    f.dir("apps/game");
    f.dir("apps/gameboy");
    let o = f.plan(r#"{"schema_version":1,"apps":[{"id":"one","root":"apps/game","stack":"react-native","platforms":["ios"]},{"id":"two","root":"apps/gameboy","stack":"flutter","platforms":["linux"]}]}"#);
    assert_eq!(o.status.code(), Some(0), "{o:?}");
}

#[cfg(unix)]
#[test]
fn reject_symlink_root_argument() {
    use std::os::unix::fs::symlink;
    let f = Fixture::new();
    let real = Fixture::new();
    fs::write(
        real.root.join("manifest.json"),
        r#"{"schema_version":1,"apps":[]}"#,
    )
    .unwrap();
    symlink(&real.root, f.root.join("linked")).unwrap();
    let out = Command::new(env!("CARGO_BIN_EXE_indie-harness"))
        .args(["plan", "--manifest", "manifest.json", "--root"])
        .arg(f.root.join("linked"))
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(2));
    assert!(String::from_utf8(out.stderr).unwrap().contains("symlink"));
}

#[test]
fn outside_nonexistent_manifest_rejected_before_metadata_probe() {
    let f = Fixture::new();
    let sibling = Fixture::new();
    let out = Command::new(env!("CARGO_BIN_EXE_indie-harness"))
        .arg("plan")
        .arg("--manifest")
        .arg(sibling.root.join("nonexistent.json"))
        .arg("--root")
        .arg(&f.root)
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(2));
    assert!(String::from_utf8(out.stderr)
        .unwrap()
        .contains("outside root"));
}

#[test]
fn invalid_json_diagnostic_is_bounded() {
    let f = Fixture::new();
    let long_key = "x".repeat(20_000);
    let input = format!(r#"{{"schema_version":1,"apps":[],"{long_key}":true}}"#);
    let out = f.plan(&input);
    assert_eq!(out.status.code(), Some(2));
    assert!(
        out.stderr.len() <= 600,
        "invalid data must not flood the terminal"
    );
    assert!(String::from_utf8(out.stderr)
        .unwrap()
        .contains("unknown field"));
}

#[test]
fn directory_scan_budget_is_fail_closed_even_when_target_exists() {
    let f = Fixture::new();
    f.dir("apps/a");
    for i in 0..4096 {
        fs::File::create(f.root.join("apps").join(format!("entry-{i:04}"))).unwrap();
    }
    f.invalid(r#"{"schema_version":1,"apps":[{"id":"a","root":"apps/a","stack":"godot","platforms":["linux"]}]}"#, "directory scan limit");
}

#[test]
fn unknown_parse_fields_and_variants_are_not_echoed() {
    let f = Fixture::new();
    let secret = "private-field-dont-echo";
    let data = format!(r#"{{"schema_version":1,"apps":[],"{secret}":true}}"#);
    let out = f.plan(&data);
    assert_eq!(out.status.code(), Some(2));
    let stderr = String::from_utf8(out.stderr).unwrap();
    assert!(stderr.contains("unknown field"));
    assert!(!stderr.contains(secret));
    f.dir("apps/a");
    let data = format!(
        r#"{{"schema_version":1,"apps":[{{"id":"a","root":"apps/a","stack":"{secret}","platforms":["ios"]}}]}}"#
    );
    let out = f.plan(&data);
    assert_eq!(out.status.code(), Some(2));
    let stderr = String::from_utf8(out.stderr).unwrap();
    assert!(stderr.contains("unknown variant"));
    assert!(!stderr.contains(secret));
}

fn invoke_manifest(root: &Path, manifest: &Path) -> Output {
    Command::new(env!("CARGO_BIN_EXE_indie-harness"))
        .arg("plan")
        .arg("--manifest")
        .arg(manifest)
        .arg("--root")
        .arg(root)
        .output()
        .unwrap()
}

fn reject_manifest_both_spellings(f: &Fixture, relative: &str, expected: &str) {
    for name in [PathBuf::from(relative), f.root.join(relative)] {
        let out = invoke_manifest(&f.root, &name);
        assert_eq!(out.status.code(), Some(2), "manifest {name:?}: {out:?}");
        assert!(out.stdout.is_empty());
        let error = String::from_utf8(out.stderr).unwrap();
        assert!(error.contains(expected), "manifest {name:?}: {error}");
    }
}

const GOOD_MANIFEST: &str = r#"{"schema_version":1,"apps":[{"id":"a","root":"apps/a","stack":"expo","platforms":["ios"]}]}"#;

#[test]
fn deep_manifest_rejected_equally_with_relative_and_absolute_spelling() {
    let f = Fixture::new();
    f.dir("apps/a");
    let parent = vec!["d"; 129].join("/");
    f.dir(&parent);
    let relative = format!("{parent}/manifest.json");
    fs::write(f.root.join(&relative), GOOD_MANIFEST).unwrap();
    reject_manifest_both_spellings(&f, &relative, "path too deep");
}

#[test]
fn nonportable_manifest_rejected_equally_with_relative_and_absolute_spelling() {
    let f = Fixture::new();
    f.dir("apps/a");
    let relative = "manifest with spaces.json";
    fs::write(f.root.join(relative), GOOD_MANIFEST).unwrap();
    reject_manifest_both_spellings(&f, relative, "portable normalized relative path");
}

#[test]
fn manifest_directory_budget_applies_equally_with_relative_and_absolute_spelling() {
    let f = Fixture::new();
    f.dir("apps/a");
    f.dir("manifests");
    for i in 0..4096 {
        fs::File::create(f.root.join("manifests").join(format!("entry-{i:04}"))).unwrap();
    }
    let relative = "manifests/manifest.json";
    fs::write(f.root.join(relative), GOOD_MANIFEST).unwrap();
    reject_manifest_both_spellings(&f, relative, "directory scan limit");
}

#[test]
fn canonical_absolute_manifest_produces_the_same_plan_as_relative() {
    let f = Fixture::new();
    f.dir("apps/a");
    f.dir("manifests");
    let relative = "manifests/manifest.json";
    let absolute = f.root.join(relative);
    fs::write(&absolute, GOOD_MANIFEST).unwrap();
    let by_relative = invoke_manifest(&f.root, Path::new(relative));
    let by_absolute = invoke_manifest(&f.root, &absolute);
    assert_eq!(by_relative.status.code(), Some(0), "{by_relative:?}");
    assert_eq!(by_absolute.status.code(), Some(0), "{by_absolute:?}");
    assert_eq!(by_relative.stdout, by_absolute.stdout);
}

#[cfg(unix)]
#[test]
fn absolute_manifest_aliases_do_not_bypass_path_checks() {
    let f = Fixture::new();
    f.dir("apps/a");
    f.dir("manifests");
    fs::write(f.root.join("manifests/manifest.json"), GOOD_MANIFEST).unwrap();
    for alias in [
        "manifests//manifest.json",
        "manifests/./manifest.json",
        "manifests/../manifests/manifest.json",
    ] {
        let out = invoke_manifest(&f.root, &f.root.join(alias));
        assert_eq!(out.status.code(), Some(2), "{alias}: {out:?}");
    }
}
