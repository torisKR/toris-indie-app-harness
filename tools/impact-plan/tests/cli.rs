use serde_json::{json, Value};
use std::{
    fs,
    path::{Path, PathBuf},
    process::{Command, Output},
    sync::atomic::{AtomicU64, Ordering},
};

const BASE: &str = r#"{"schema_version":1,"apps":[{"id":"zeta-game","root":"games/zeta","watch":["shared/assets","lib/core"]},{"id":"alpha-app","root":"apps/alpha","watch":["shared/assets","lib/api"]},{"id":"middle-app","root":"apps/middle","watch":[]}],"global_paths":["package.json",".github","Cargo.lock"]}"#;
static COUNTER: AtomicU64 = AtomicU64::new(0);

struct Fixture(PathBuf);
impl Fixture {
    fn new(cfg: &[u8], changes: &[u8]) -> Self {
        let mut path = std::env::temp_dir();
        loop {
            let n = COUNTER.fetch_add(1, Ordering::Relaxed);
            path.push(format!("impact-plan-tests-{}-{n}", std::process::id()));
            match fs::create_dir(&path) {
                Ok(()) => break,
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {
                    path.pop();
                }
                Err(e) => panic!("fixture directory: {e}"),
            }
        }
        fs::write(path.join("config.json"), cfg).unwrap();
        fs::write(path.join("changes.bin"), changes).unwrap();
        Self(path)
    }
    fn plan(&self, complete: bool, json_mode: bool) -> Output {
        invoke(
            &self.0.join("config.json"),
            &self.0.join("changes.bin"),
            complete,
            json_mode,
        )
    }
}
impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}
fn invoke(config: &Path, changes: &Path, complete: bool, json_mode: bool) -> Output {
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_impact-plan"));
    cmd.arg("plan")
        .arg("--config")
        .arg(config)
        .arg("--changes")
        .arg(changes);
    if complete {
        cmd.arg("--complete");
    }
    if json_mode {
        cmd.arg("--json");
    }
    cmd.output().unwrap()
}

fn expected(complete: bool, n: usize, apps: &[&str], reasons: &[&str]) -> Value {
    json!({
        "schema_version":1,"scope":"declared-path-impact-only","executed":false,
        "complete_asserted":complete,"change_records":n,
        "selected_apps":apps,"fallback_reasons":reasons
    })
}
const ALL: &[&str] = &["alpha-app", "middle-app", "zeta-game"];
fn check(changes: &[u8], complete: bool, n: usize, apps: &[&str], reasons: &[&str]) {
    let f = Fixture::new(BASE.as_bytes(), changes);
    let output = f.plan(complete, true);
    assert_eq!(output.status.code(), Some(0), "{:?}", output);
    assert!(output.stderr.is_empty());
    assert!(output.stdout.ends_with(b"\n"));
    assert_eq!(output.stdout.iter().filter(|&&b| b == b'\n').count(), 1);
    assert_eq!(
        serde_json::from_slice::<Value>(&output.stdout).unwrap(),
        expected(complete, n, apps, reasons)
    );
    assert_eq!(fs::read(f.0.join("config.json")).unwrap(), BASE.as_bytes());
    assert_eq!(fs::read(f.0.join("changes.bin")).unwrap(), changes);
}
fn invalid(cfg: &[u8], changes: &[u8]) {
    let f = Fixture::new(cfg, changes);
    let output = f.plan(true, true);
    assert_eq!(output.status.code(), Some(2), "{:?}", output);
    assert!(output.stdout.is_empty(), "{:?}", output);
    assert!(!output.stderr.is_empty());
}

#[test]
fn empty_complete() {
    check(b"", true, 0, &[], &[]);
}
#[test]
fn empty_missing_assertion() {
    check(b"", false, 0, ALL, &["incomplete_diff"]);
}
#[test]
fn root_only() {
    check(b"M\0apps/alpha/src.ts\0", true, 1, &["alpha-app"], &[]);
}
#[test]
fn exact_root() {
    check(b"T\0apps/middle\0", true, 1, &["middle-app"], &[]);
}
#[test]
fn shared_watch() {
    check(
        b"M\0shared/assets/sprite.png\0",
        true,
        1,
        &["alpha-app", "zeta-game"],
        &[],
    );
}
#[test]
fn independent_watch() {
    check(b"A\0lib/core/a.rs\0", true, 1, &["zeta-game"], &[]);
}
#[test]
fn root_ancestor() {
    check(b"D\0apps\0", true, 1, &["alpha-app", "middle-app"], &[]);
}
#[test]
fn watch_ancestor() {
    check(b"D\0lib\0", true, 1, &["alpha-app", "zeta-game"], &[]);
}
#[test]
fn no_partial_segment_match() {
    check(b"M\0apps/alphabeta/a\0", true, 1, ALL, &["unknown_path"]);
}
#[test]
fn case_fold_path() {
    check(
        b"M\0APPS/ALPHA/\xeb\xa1\x9c\xea\xb7\xb8 name.ts\0",
        true,
        1,
        &["alpha-app"],
        &[],
    );
}
#[test]
fn rename_across_apps() {
    check(
        b"R100\0games/zeta/x\0apps/alpha/x\0",
        true,
        1,
        &["alpha-app", "zeta-game"],
        &[],
    );
}
#[test]
fn copy_uses_source_and_destination() {
    check(
        b"C085\0games/zeta/x\0apps/middle/x\0",
        true,
        1,
        &["middle-app", "zeta-game"],
        &[],
    );
}
#[test]
fn rename_unknown_global() {
    check(
        b"R0\0nondeclared\0package.json\0",
        true,
        1,
        ALL,
        &["global_path", "unknown_path"],
    );
}
#[test]
fn global_ancestor() {
    check(
        b"M\0.GITHUB/workflows/check.yml\0",
        true,
        1,
        ALL,
        &["global_path"],
    );
}
#[test]
fn fallback_reasons_sorted() {
    check(
        b"M\0new/root\0M\0Cargo.lock\0",
        false,
        2,
        ALL,
        &["global_path", "incomplete_diff", "unknown_path"],
    );
}
#[test]
fn duplicate_paths_one_app() {
    check(
        b"M\0apps/alpha/x\0D\0apps/alpha/x\0M100\0apps/alpha/x\0",
        true,
        3,
        &["alpha-app"],
        &[],
    );
}
#[test]
fn incomplete_even_known() {
    check(b"M\0apps/alpha/x\0", false, 1, ALL, &["incomplete_diff"]);
}
#[test]
fn valid_scores() {
    check(
        b"M0\0apps/alpha/x\0M07\0apps/middle/x\0M100\0games/zeta/x\0",
        true,
        3,
        ALL,
        &[],
    );
}
#[test]
fn malformed_scores() {
    for b in [
        b"R\0a\0b\0".as_slice(),
        b"C101\0a\0b\0",
        b"R0001\0a\0b\0",
        b"M-1\0a\0",
        b"A0\0a\0",
        b"T02\0a\0",
        b"M101\0a\0",
        b"R+5\0a\0b\0",
    ] {
        invalid(BASE.as_bytes(), b);
    }
}
#[test]
fn malformed_records() {
    for b in [
        b"M\0a".as_slice(),
        b"M\0".as_slice(),
        b"R50\0a\0",
        b"\0",
        b"M\0a\0\0",
        b"M\0\0",
        b"M\ta\0",
        b"U\0a\0",
        b"X\0a\0",
        b"B\0a\0",
        b"m\0a\0",
        b"M\0\xff\0",
        b"\xff\0a\0",
    ] {
        invalid(BASE.as_bytes(), b);
    }
}
#[test]
fn parse_invalid_after_fallback() {
    invalid(
        BASE.as_bytes(),
        b"M\0unlisted\0M\0package.json\0U\0unsafe\0",
    );
}
#[test]
fn invalid_diff_paths() {
    for path in [
        "./a", "..", "a//b", "a/./b", "a/../b", "a/", "/a", "a\\b", "C:foo", "C:/foo", "a\tb",
        "a\nb", "a\u{7f}b", "a\u{80}b",
    ] {
        invalid(BASE.as_bytes(), format!("M\0{path}\0").as_bytes());
    }
}
#[test]
fn path_bounds() {
    invalid(
        BASE.as_bytes(),
        format!("M\0{}\0", "a".repeat(4097)).as_bytes(),
    );
    invalid(
        BASE.as_bytes(),
        format!("M\0{}\0", vec!["a"; 129].join("/")).as_bytes(),
    );
    check(
        format!("M\0apps/alpha/{}\0", "a".repeat(4085)).as_bytes(),
        true,
        1,
        &["alpha-app"],
        &[],
    );
}
#[test]
fn record_bounds() {
    let good = b"M\0apps/alpha/x\0".repeat(10_000);
    check(&good, true, 10_000, &["alpha-app"], &[]);
    invalid(BASE.as_bytes(), &b"M\0a\0".repeat(10_001));
}
#[test]
fn input_byte_caps() {
    invalid(&vec![b' '; 1024 * 1024 + 1], b"");
    invalid(BASE.as_bytes(), &vec![b'X'; 4 * 1024 * 1024 + 1]);
}
#[test]
fn strict_root_and_app_objects() {
    for cfg in [
        r#"[1,[{"id":"a","root":"app/a","watch":[]}],[]]"#,
        r#"{"schema_version":1,"apps":[["a","app/a",[]]],"global_paths":[]}"#,
        r#"{"schema_version":1,"apps":[{"id":"a","root":"a","watch":[]}],"global_paths":[],"unexpected":0}"#,
        r#"{"schema_version":1,"apps":[{"id":"a","root":"a","watch":[],"unexpected":0}],"global_paths":[]}"#,
        r#"{"schema_version":1,"schema_version":1,"apps":[{"id":"a","root":"a","watch":[]}],"global_paths":[]}"#,
        r#"{"schema_version":1,"apps":[{"id":"a","id":"b","root":"a","watch":[]}],"global_paths":[]}"#,
        r#"{"schema_version":1,"apps":[{"id":"a","root":"a"}],"global_paths":[]}"#,
        r#"{"schema_version":1,"apps":[{"id":"a","root":"a","watch":null}],"global_paths":[]}"#,
        r#"{"schema_version":1,"apps":[{"id":"a","root":"a","watch":[]} ]}"#,
        r#"{"schema_version":1,"apps":[],"global_paths":[]}"#,
        r#"{"schema_version":2,"apps":[{"id":"a","root":"a","watch":[]}],"global_paths":[]}"#,
        r#"{"schema_version":"1","apps":[{"id":"a","root":"a","watch":[]}],"global_paths":[]}"#,
    ] {
        invalid(cfg.as_bytes(), b"");
    }
}
#[test]
fn strict_ids_and_paths() {
    for id in ["A", "a-", "a_b", "1a", "a b", "a\u{00e9}", ""] {
        let c =
            json!({"schema_version":1,"apps":[{"id":id,"root":"ok","watch":[]}],"global_paths":[]});
        invalid(c.to_string().as_bytes(), b"");
    }
    for root in [
        "a//b",
        "a/",
        "a/..",
        "/a",
        ".",
        "C:/a",
        "a\\b",
        "a b",
        "AUX.txt",
        "a/COM1.png",
        "a/Lpt9",
        "a.",
        "a/**",
        "",
    ] {
        let c = json!({"schema_version":1,"apps":[{"id":"a","root":root,"watch":[]}],"global_paths":[]});
        invalid(c.to_string().as_bytes(), b"");
    }
}
#[test]
fn conflicting_roots_and_duplicate_watches() {
    for (a, b) in [
        ("scope", "SCOPE"),
        ("apps/a", "apps/a/nested"),
        ("scope/root", "Scope"),
    ] {
        let cfg = json!({"schema_version":1,"apps":[{"id":"a","root":a,"watch":[]},{"id":"b","root":b,"watch":[]}],"global_paths":[]});
        invalid(cfg.to_string().as_bytes(), b"");
    }
    for cfg in [
        json!({"schema_version":1,"apps":[{"id":"a","root":"one","watch":[]},{"id":"a","root":"two","watch":[]}],"global_paths":[]}),
        json!({"schema_version":1,"apps":[{"id":"a","root":"one","watch":["shared","SHARED"]}],"global_paths":[]}),
        json!({"schema_version":1,"apps":[{"id":"a","root":"one","watch":[]}],"global_paths":["shared","Shared"]}),
    ] {
        invalid(cfg.to_string().as_bytes(), b"");
    }
}
#[test]
fn root_overlap_not_just_adjacent() {
    let cfg = json!({"schema_version":1,"apps":[{"id":"a","root":"a","watch":[]},{"id":"b","root":"a-b","watch":[]},{"id":"c","root":"a/b","watch":[]}],"global_paths":[]});
    invalid(cfg.to_string().as_bytes(), b"");
}
#[test]
fn overlap_watches_across_apps_allowed() {
    let cfg = json!({"schema_version":1,"apps":[{"id":"a","root":"a","watch":["shared","shared/sub"]},{"id":"b","root":"b","watch":["SHARED"]}],"global_paths":[]});
    let f = Fixture::new(cfg.to_string().as_bytes(), b"M\0shared/sub/x\0");
    let o = f.plan(true, true);
    assert_eq!(o.status.code(), Some(0));
    assert_eq!(
        serde_json::from_slice::<Value>(&o.stdout).unwrap(),
        expected(true, 1, &["a", "b"], &[])
    );
}
#[test]
fn config_count_bounds() {
    let apps: Vec<Value> = (0..1001)
        .map(|i| json!({"id":format!("a{i}"),"root":format!("apps/a{i}"),"watch":[]}))
        .collect();
    invalid(
        json!({"schema_version":1,"apps":apps,"global_paths":[]})
            .to_string()
            .as_bytes(),
        b"",
    );
    let many: Vec<String> = (0..129).map(|i| format!("shared/{i}")).collect();
    invalid(
        json!({"schema_version":1,"apps":[{"id":"a","root":"a","watch":many}],"global_paths":[]})
            .to_string()
            .as_bytes(),
        b"",
    );
    invalid(
        json!({"schema_version":1,"apps":[{"id":"a","root":"a","watch":[]}],"global_paths":many})
            .to_string()
            .as_bytes(),
        b"",
    );
    let watch: Vec<String> = (0..128).map(|i| format!("shared/{i}")).collect();
    let apps: Vec<Value> = (0..78)
        .map(|i| json!({"id":format!("a{i}"),"root":format!("apps/a{i}"),"watch":watch}))
        .collect();
    invalid(
        json!({"schema_version":1,"apps":apps,"global_paths":[]})
            .to_string()
            .as_bytes(),
        b"",
    );
}
#[test]
fn no_raw_inputs_in_error() {
    let cfg = b"{\"ULTRA_PRIVATE_PATH\":\"VERY_PRIVATE_VALUE\"}";
    let f = Fixture::new(cfg, b"M\0private-data\0");
    let output = f.plan(true, true);
    assert_eq!(output.status.code(), Some(2));
    let err = String::from_utf8(output.stderr).unwrap();
    assert!(
        !err.contains("ULTRA_PRIVATE_PATH")
            && !err.contains("VERY_PRIVATE_VALUE")
            && !err.contains("private-data")
    );
}
#[test]
fn deterministic_and_human_modes() {
    let f = Fixture::new(BASE.as_bytes(), b"C70\0games/zeta/a\0apps/alpha/a\0");
    let a = f.plan(true, true);
    let b = f.plan(true, true);
    let h = f.plan(true, false);
    assert_eq!(a.status.code(), Some(0));
    assert_eq!(a.stdout, b.stdout);
    assert_eq!(h.status.code(), Some(0));
    let s = String::from_utf8(h.stdout).unwrap();
    assert!(s.contains("alpha-app") && s.contains("zeta-game"));
}
#[test]
fn malformed_cli() {
    let f = Fixture::new(BASE.as_bytes(), b"");
    let c = f.0.join("config.json");
    let d = f.0.join("changes.bin");
    for extra in ["--unknown", "--json", "--complete", "other"] {
        let o = Command::new(env!("CARGO_BIN_EXE_impact-plan"))
            .arg("plan")
            .arg("--config")
            .arg(&c)
            .arg("--changes")
            .arg(&d)
            .args(["--complete", "--json", extra])
            .output()
            .unwrap();
        assert_eq!(o.status.code(), Some(2));
        assert!(o.stdout.is_empty());
    }
    let o = Command::new(env!("CARGO_BIN_EXE_impact-plan"))
        .args(["plan", "--config"])
        .output()
        .unwrap();
    assert_eq!(o.status.code(), Some(2));
}
#[test]
fn direct_directory_rejected() {
    let f = Fixture::new(BASE.as_bytes(), b"");
    let o = invoke(&f.0, &f.0.join("changes.bin"), true, true);
    assert_eq!(o.status.code(), Some(2));
    assert!(o.stdout.is_empty());
}
#[cfg(unix)]
#[test]
fn direct_symlinks_rejected() {
    use std::os::unix::fs::symlink;
    let f = Fixture::new(BASE.as_bytes(), b"");
    let link = f.0.join("linked-config.json");
    symlink(f.0.join("config.json"), &link).unwrap();
    let o = invoke(&link, &f.0.join("changes.bin"), true, true);
    assert_eq!(o.status.code(), Some(2));
    assert!(o.stdout.is_empty());
    let d = f.0.join("linked-changes.bin");
    symlink(f.0.join("changes.bin"), &d).unwrap();
    let o = invoke(&f.0.join("config.json"), &d, true, true);
    assert_eq!(o.status.code(), Some(2));
    assert!(o.stdout.is_empty());
}

#[test]
fn full_overlap_stress_keeps_untouched_app_out() {
    let mut prefix = String::from("shared");
    let mut watches = vec![prefix.clone()];
    for level in 1..9 {
        prefix.push_str(&format!("/level{level}"));
        watches.push(prefix.clone());
    }
    let apps: Vec<_> = (0..1000)
        .map(|index| {
            json!({
                "id":format!("app{index:04}"),
                "root":format!("apps/app{index:04}"),
                "watch":if index==999 {Vec::new()} else {watches.clone()}
            })
        })
        .collect();
    let config = json!({"schema_version":1,"apps":apps,"global_paths":[]}).to_string();
    let mut diff = Vec::new();
    for index in 0..10_000 {
        diff.extend_from_slice(
            format!("R100\0{prefix}/old{index:05}\0{prefix}/new{index:05}\0").as_bytes(),
        );
    }
    let f = Fixture::new(config.as_bytes(), &diff);
    let output = f.plan(true, true);
    assert_eq!(output.status.code(), Some(0));
    let expected_apps: Vec<String> = (0..999).map(|index| format!("app{index:04}")).collect();
    let report: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(report["change_records"], 10_000);
    assert_eq!(report["selected_apps"], json!(expected_apps));
    assert_eq!(report["fallback_reasons"], json!([]));
    assert_eq!(
        fs::read(f.0.join("config.json")).unwrap(),
        config.as_bytes()
    );
    assert_eq!(fs::read(f.0.join("changes.bin")).unwrap(), diff);
}
