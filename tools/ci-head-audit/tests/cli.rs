use serde_json::{json, Value};
use std::{
    fs,
    path::PathBuf,
    process::{Command, Output},
    sync::atomic::{AtomicU64, Ordering},
};

const HEAD: &str = "1234567890123456789012345678901234567890";
const STALE: &str = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
const LIMIT: usize = 4 * 1024 * 1024;
static NEXT: AtomicU64 = AtomicU64::new(0);

struct Fixture(PathBuf);
impl Fixture {
    fn create(bytes: &[u8]) -> Self {
        let path = std::env::temp_dir().join(format!(
            "ci-head-audit-{}-{}.json",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::write(&path, bytes).unwrap();
        Self(path)
    }
}
impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.0);
    }
}

fn cli() -> Command {
    Command::new(env!("CARGO_BIN_EXE_ci-head-audit"))
}

fn run(bytes: &[u8], as_json: bool) -> Output {
    let fixture = Fixture::create(bytes);
    let mut command = cli();
    command.arg("check").arg(&fixture.0);
    if as_json {
        command.arg("--json");
    }
    command.output().unwrap()
}

fn run_json(input: &Value) -> Output {
    run(&serde_json::to_vec(input).unwrap(), true)
}

fn expected(name: &str, app_id: u64) -> Value {
    json!({"name": name, "app_id": app_id})
}

fn observation(
    id: u64,
    name: &str,
    app_id: u64,
    head: &str,
    status: &str,
    conclusion: Value,
) -> Value {
    json!({
      "check_run_id": id, "name": name, "app_id": app_id,
      "head_sha": head, "status": status, "conclusion": conclusion
    })
}

fn success(id: u64, name: &str, app_id: u64) -> Value {
    observation(id, name, app_id, HEAD, "completed", json!("success"))
}

fn sample() -> Value {
    json!({
      "schema_version":1, "head_sha":HEAD, "snapshot_complete":true,
      "required":[expected("linux / cargo test", 7)],
      "observed":[success(1, "linux / cargo test", 7)]
    })
}

fn assert_report(output: Output, code: i32, status: &str, verdicts: &[&str]) -> Value {
    assert_eq!(
        output.status.code(),
        Some(code),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&output.stdout),
        String::from_utf8_lossy(&output.stderr)
    );
    assert!(output.stderr.is_empty());
    let report: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(report["status"], status);
    assert_eq!(report["head_sha"], HEAD);
    assert_eq!(report.as_object().unwrap().len(), 4);
    let checks = report["checks"].as_array().unwrap();
    assert_eq!(checks.len(), verdicts.len());
    for (check, expected) in checks.iter().zip(verdicts) {
        assert_eq!(check["verdict"], *expected);
        assert_eq!(check.as_object().unwrap().len(), 3);
    }
    report
}

fn assert_invalid(output: Output) {
    assert_eq!(
        output.status.code(),
        Some(2),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&output.stdout),
        String::from_utf8_lossy(&output.stderr)
    );
    assert!(
        output.stdout.is_empty(),
        "invalid input must not emit report"
    );
    assert!(!output.stderr.is_empty(), "diagnostic required");
}

#[test]
fn exact_success_json_has_only_reviewed_context() {
    let mut input = sample();
    input["observed"]
        .as_array_mut()
        .unwrap()
        .push(success(2, "private-other-check", 9));
    let report = assert_report(run_json(&input), 0, "pass", &["pass"]);
    assert_eq!(
        report,
        json!({
           "status":"pass", "head_sha":HEAD,
           "checks":[{"name":"linux / cargo test","app_id":7,"verdict":"pass"}],
           "snapshot_complete":true
        })
    );
}

#[test]
fn missing_record_blocks() {
    let mut input = sample();
    input["observed"] = json!([]);
    assert_report(run_json(&input), 1, "blocked", &["missing"]);
}

#[test]
fn stale_head_never_counts_as_success() {
    let mut input = sample();
    input["observed"][0]["head_sha"] = json!(STALE);
    assert_report(run_json(&input), 1, "blocked", &["missing"]);
}

#[test]
fn wrong_app_cannot_substitute_for_expected_app() {
    let mut input = sample();
    input["observed"][0]["app_id"] = json!(8);
    assert_report(run_json(&input), 1, "blocked", &["missing"]);
}

#[test]
fn names_match_case_sensitively() {
    let mut input = sample();
    input["observed"][0]["name"] = json!("Linux / cargo test");
    assert_report(run_json(&input), 1, "blocked", &["missing"]);
}

#[test]
fn matching_wrong_head_and_app_are_ignored_alongside_correct() {
    let mut input = sample();
    let observed = input["observed"].as_array_mut().unwrap();
    observed.push(observation(
        2,
        "linux / cargo test",
        7,
        STALE,
        "completed",
        json!("failure"),
    ));
    observed.push(observation(
        3,
        "linux / cargo test",
        8,
        HEAD,
        "completed",
        json!("failure"),
    ));
    assert_report(run_json(&input), 0, "pass", &["pass"]);
}

#[test]
fn every_required_check_must_pass_in_required_order() {
    let mut input = sample();
    input["required"] = json!([
        expected("windows", 8),
        expected("linux / cargo test", 7),
        expected("macOS", 7)
    ]);
    input["observed"]
        .as_array_mut()
        .unwrap()
        .push(success(2, "macOS", 7));
    let report = assert_report(run_json(&input), 1, "blocked", &["missing", "pass", "pass"]);
    assert_eq!(report["checks"][0]["name"], "windows");
    assert_eq!(report["checks"][0]["app_id"], 8);
    assert_eq!(report["checks"][2]["name"], "macOS");
}

#[test]
fn incomplete_snapshot_blocks_even_with_success() {
    let mut input = sample();
    input["snapshot_complete"] = json!(false);
    let report = assert_report(run_json(&input), 1, "blocked", &["pass"]);
    assert_eq!(report["snapshot_complete"], false);
}

#[test]
fn two_matching_successes_are_ambiguous() {
    let mut input = sample();
    input["observed"]
        .as_array_mut()
        .unwrap()
        .push(success(2, "linux / cargo test", 7));
    assert_report(run_json(&input), 1, "blocked", &["ambiguous"]);
}

#[test]
fn matching_success_and_failure_remain_ambiguous_regardless_of_id() {
    for id in [2, u64::MAX] {
        let mut input = sample();
        input["observed"].as_array_mut().unwrap().push(observation(
            id,
            "linux / cargo test",
            7,
            HEAD,
            "completed",
            json!("failure"),
        ));
        assert_report(run_json(&input), 1, "blocked", &["ambiguous"]);
    }
}

#[test]
fn no_non_success_conclusion_can_pass() {
    for conclusion in [
        "failure",
        "neutral",
        "cancelled",
        "skipped",
        "timed_out",
        "action_required",
        "stale",
        "startup_failure",
    ] {
        let mut input = sample();
        input["observed"][0]["conclusion"] = json!(conclusion);
        assert_report(run_json(&input), 1, "blocked", &["not_success"]);
    }
}

#[test]
fn every_incomplete_status_with_null_is_blocked() {
    for status in ["queued", "in_progress", "waiting", "requested", "pending"] {
        let mut input = sample();
        input["observed"][0]["status"] = json!(status);
        input["observed"][0]["conclusion"] = Value::Null;
        assert_report(run_json(&input), 1, "blocked", &["not_success"]);
    }
}

#[test]
fn same_name_different_app_are_distinct_requirements() {
    let mut input = sample();
    input["required"]
        .as_array_mut()
        .unwrap()
        .push(expected("linux / cargo test", 8));
    input["observed"]
        .as_array_mut()
        .unwrap()
        .push(success(2, "linux / cargo test", 8));
    assert_report(run_json(&input), 0, "pass", &["pass", "pass"]);
}

#[test]
fn duplicate_expected_pair_is_invalid() {
    let mut input = sample();
    input["required"]
        .as_array_mut()
        .unwrap()
        .push(expected("linux / cargo test", 7));
    assert_invalid(run_json(&input));
}

#[test]
fn duplicate_run_id_even_on_unrelated_head_is_invalid() {
    let mut input = sample();
    input["observed"].as_array_mut().unwrap().push(observation(
        1,
        "different",
        8,
        STALE,
        "completed",
        json!("success"),
    ));
    assert_invalid(run_json(&input));
}

#[test]
fn unsupported_schema_version_and_number_coercions_rejected() {
    for version in [
        json!(0),
        json!(2),
        json!(1.0),
        json!("1"),
        json!(true),
        Value::Null,
    ] {
        let mut input = sample();
        input["schema_version"] = version;
        assert_invalid(run_json(&input));
    }
}

#[test]
fn invalid_sha_in_either_scope_is_rejected() {
    for sha in [
        "",
        "a",
        "A234567890123456789012345678901234567890",
        "0000000000000000000000000000000000000000",
        "g234567890123456789012345678901234567890",
        "a12345678901234567890123456789012345678900",
    ] {
        for root in [true, false] {
            let mut input = sample();
            if root {
                input["head_sha"] = json!(sha);
            } else {
                input["observed"][0]["head_sha"] = json!(sha);
            }
            assert_invalid(run_json(&input));
        }
    }
}

#[test]
fn unknown_fields_are_not_silently_accepted() {
    for target in ["root", "required", "observed"] {
        let mut input = sample();
        match target {
            "root" => input["extra"] = json!(1),
            "required" => input["required"][0]["extra"] = json!(1),
            _ => input["observed"][0]["extra"] = json!(1),
        }
        assert_invalid(run_json(&input));
    }
}

#[test]
fn all_fields_are_required_including_nullable_conclusion() {
    for (scope, keys) in [
        (
            "root",
            &[
                "schema_version",
                "head_sha",
                "snapshot_complete",
                "required",
                "observed",
            ][..],
        ),
        ("required", &["name", "app_id"][..]),
        (
            "observed",
            &[
                "check_run_id",
                "name",
                "app_id",
                "head_sha",
                "status",
                "conclusion",
            ][..],
        ),
    ] {
        for key in keys {
            let mut input = sample();
            let record = if scope == "root" {
                &mut input
            } else {
                &mut input[scope][0]
            };
            record.as_object_mut().unwrap().remove(*key);
            assert_invalid(run_json(&input));
        }
    }
    // Missing nullable conclusion must fail even when status is incomplete.
    let mut input = sample();
    input["observed"][0]["status"] = json!("queued");
    input["observed"][0]
        .as_object_mut()
        .unwrap()
        .remove("conclusion");
    assert_invalid(run_json(&input));
}

#[test]
fn root_and_nested_records_must_be_objects() {
    assert_invalid(run_json(&json!([1, HEAD, true, [], []])));
    let mut input = sample();
    input["required"][0] = json!(["linux / cargo test", 7]);
    assert_invalid(run_json(&input));
    let mut input = sample();
    input["observed"][0] = json!([1, "linux / cargo test", 7, HEAD, "completed", "success"]);
    assert_invalid(run_json(&input));
}

#[test]
fn arrays_not_objects_for_required_and_observed() {
    for key in ["required", "observed"] {
        let mut input = sample();
        input[key] = json!({});
        assert_invalid(run_json(&input));
    }
}

#[test]
fn duplicate_keys_even_when_same_and_escaped_are_invalid() {
    let input = serde_json::to_string(&sample()).unwrap();
    for (from, to) in [
        (
            r#""schema_version":1"#,
            r#""schema_version":1,"schema_version":1"#,
        ),
        (r#""app_id":7"#, r#""app_id":7,"app\u005fid":7"#),
        (
            r#""check_run_id":1"#,
            r#""check_run_id":1,"check_run_id":1"#,
        ),
        (
            r#""conclusion":"success""#,
            r#""conclusion":"success","conclusion":"success""#,
        ),
    ] {
        assert_invalid(run(input.replacen(from, to, 1).as_bytes(), true));
    }
}

#[test]
fn ids_are_positive_exact_u64_including_upper_boundary() {
    for value in [
        json!(0),
        json!(-1),
        json!(1.0),
        json!("1"),
        json!(true),
        Value::Null,
    ] {
        for (scope, field) in [
            ("required", "app_id"),
            ("observed", "app_id"),
            ("observed", "check_run_id"),
        ] {
            let mut input = sample();
            input[scope][0][field] = value.clone();
            assert_invalid(run_json(&input));
        }
    }
    let input = sample().to_string();
    assert_invalid(run(
        input
            .replacen(r#""app_id":7"#, r#""app_id":18446744073709551616"#, 1)
            .as_bytes(),
        true,
    ));
    let mut input = sample();
    input["required"][0]["app_id"] = json!(u64::MAX);
    input["observed"][0]["app_id"] = json!(u64::MAX);
    input["observed"][0]["check_run_id"] = json!(u64::MAX);
    assert_report(run_json(&input), 0, "pass", &["pass"]);
}

#[test]
fn snapshot_complete_is_boolean_only() {
    for value in [json!(1), json!("true"), Value::Null, json!([]), json!({})] {
        let mut input = sample();
        input["snapshot_complete"] = value;
        assert_invalid(run_json(&input));
    }
}

#[test]
fn invalid_name_controls_whitespace_empty_and_utf8_bound() {
    let invalid = [
        "".to_string(),
        " x".into(),
        "x ".into(),
        "x\ty".into(),
        "x\u{007f}y".into(),
        "x\u{0085}y".into(),
        "\u{2003}x".into(),
        "x\u{00a0}".into(),
        "a".repeat(201),
        "한".repeat(67),
    ];
    for name in invalid {
        for scope in ["required", "observed"] {
            let mut input = sample();
            input[scope][0]["name"] = json!(name);
            assert_invalid(run_json(&input));
        }
    }
    let mut input = sample();
    input["required"][0]["name"] = json!(42);
    assert_invalid(run_json(&input));
}

#[test]
fn valid_unicode_names_and_exact_200_byte_bound() {
    let name = format!("{}ab", "한".repeat(66));
    assert_eq!(name.len(), 200);
    let mut input = sample();
    input["required"][0]["name"] = json!(name);
    input["observed"][0]["name"] = json!(name);
    assert_report(run_json(&input), 0, "pass", &["pass"]);
}

#[test]
fn enum_values_must_be_exact_strings() {
    for status in [
        json!("Completed"),
        json!("success"),
        json!({"completed":null}),
        json!(["completed"]),
        json!(0),
        Value::Null,
    ] {
        let mut input = sample();
        input["observed"][0]["status"] = status;
        assert_invalid(run_json(&input));
    }
    for conclusion in [
        json!("Success"),
        json!("passed"),
        json!({"success":null}),
        json!(["success"]),
        json!(0),
        json!(false),
    ] {
        let mut input = sample();
        input["observed"][0]["conclusion"] = conclusion;
        assert_invalid(run_json(&input));
    }
}

#[test]
fn conclusion_status_consistency_required() {
    let mut input = sample();
    input["observed"][0]["conclusion"] = Value::Null;
    assert_invalid(run_json(&input));
    for status in ["queued", "in_progress", "waiting", "requested", "pending"] {
        let mut input = sample();
        input["observed"][0]["status"] = json!(status);
        assert_invalid(run_json(&input));
    }
}

#[test]
fn invalid_extra_observation_cannot_be_ignored() {
    let mut input = sample();
    input["observed"].as_array_mut().unwrap().push(observation(
        2,
        "unrelated",
        10,
        STALE,
        "completed",
        json!("made_up"),
    ));
    assert_invalid(run_json(&input));
}

#[test]
fn malformed_json_invalid_utf8_and_trailing_content_rejected() {
    for raw in [
        b"".to_vec(),
        b"null".to_vec(),
        b"{".to_vec(),
        vec![0xff, 0xfe],
        b"{}\n{}".to_vec(),
        b"{\"name\":\"\xff\"}".to_vec(),
    ] {
        assert_invalid(run(&raw, true));
    }
    let valid = sample().to_string();
    assert_invalid(run(format!("{valid}true").as_bytes(), true));
    assert_invalid(run(
        valid.replace("linux / cargo test", r#"\uD800"#).as_bytes(),
        true,
    ));
}

#[test]
fn required_and_observed_counts_have_strict_boundaries() {
    let mut input = sample();
    input["required"] = json!([]);
    assert_invalid(run_json(&input));
    let mut input = sample();
    input["required"] = Value::Array((1..=256).map(|n| expected("required", n)).collect());
    input["observed"] = Value::Array((1..=10_000).map(|n| success(n, "required", n)).collect());
    let verdicts = vec!["pass"; 256];
    assert_report(run_json(&input), 0, "pass", &verdicts);
    input["observed"]
        .as_array_mut()
        .unwrap()
        .push(success(10_001, "extra", 99));
    assert_invalid(run_json(&input));
    input["observed"].as_array_mut().unwrap().pop();
    input["required"]
        .as_array_mut()
        .unwrap()
        .push(expected("required", 257));
    assert_invalid(run_json(&input));
}

#[test]
fn four_mebibytes_is_allowed_but_one_more_byte_is_not() {
    let mut bytes = sample().to_string().into_bytes();
    bytes.resize(LIMIT, b' ');
    assert_report(run(&bytes, true), 0, "pass", &["pass"]);
    bytes.push(b' ');
    assert_invalid(run(&bytes, true));
}

#[test]
fn human_output_never_claims_live_merge_authorization() {
    let out = run(&serde_json::to_vec(&sample()).unwrap(), false);
    assert_eq!(out.status.code(), Some(0));
    let text = String::from_utf8(out.stdout).unwrap().to_lowercase();
    assert!(text.contains("local"));
    assert!(text.contains("pass"));
    assert!(text.contains("linux / cargo test"));
}

#[test]
fn usage_errors_invalid_paths_and_directory_rejected() {
    let good = Fixture::create(sample().to_string().as_bytes());
    for args in [
        vec![],
        vec!["verify"],
        vec!["check"],
        vec!["check", "this-file-should-not-exist-1b83fd2f"],
        vec!["check", "."],
    ] {
        assert_invalid(cli().args(args).output().unwrap());
    }
    assert_invalid(
        cli()
            .arg("check")
            .arg(&good.0)
            .args(["--json", "--json"])
            .output()
            .unwrap(),
    );
    assert_invalid(
        cli()
            .arg("check")
            .arg(&good.0)
            .arg("--unknown")
            .output()
            .unwrap(),
    );
}

#[cfg(unix)]
#[test]
fn symbolic_link_is_not_a_direct_regular_input() {
    let good = Fixture::create(sample().to_string().as_bytes());
    let link = Fixture(good.0.with_extension("link"));
    std::os::unix::fs::symlink(&good.0, &link.0).unwrap();
    assert_invalid(
        cli()
            .arg("check")
            .arg(&link.0)
            .arg("--json")
            .output()
            .unwrap(),
    );
}

#[test]
fn invisible_display_overrides_are_rejected_in_both_name_fields() {
    for c in [
        '\u{00ad}',
        '\u{034f}',
        '\u{061c}',
        '\u{180e}',
        '\u{200b}',
        '\u{200c}',
        '\u{200d}',
        '\u{200e}',
        '\u{200f}',
        '\u{2028}',
        '\u{2029}',
        '\u{202a}',
        '\u{202e}',
        '\u{2060}',
        '\u{2066}',
        '\u{2069}',
        '\u{206f}',
        '\u{feff}',
        '\u{fff9}',
        '\u{fffb}',
        '\u{e0001}',
        '\u{e0020}',
        '\u{e007f}',
    ] {
        for scope in ["required", "observed"] {
            let mut input = sample();
            input[scope][0]["name"] = json!(format!("cargo{c}test"));
            assert_invalid(run_json(&input));
        }
    }
}

#[cfg(unix)]
#[test]
fn fifo_path_is_rejected_without_blocking() {
    let fifo = Fixture::create(b"");
    fs::remove_file(&fifo.0).unwrap();
    assert!(Command::new("mkfifo")
        .arg(&fifo.0)
        .status()
        .unwrap()
        .success());
    let mut child = cli()
        .arg("check")
        .arg(&fifo.0)
        .arg("--json")
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::piped())
        .spawn()
        .unwrap();
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(3);
    loop {
        if child.try_wait().unwrap().is_some() {
            assert_invalid(child.wait_with_output().unwrap());
            break;
        }
        if std::time::Instant::now() > deadline {
            let _ = child.kill();
            let _ = child.wait();
            panic!("FIFO blocked the CLI");
        }
        std::thread::sleep(std::time::Duration::from_millis(10));
    }
}
