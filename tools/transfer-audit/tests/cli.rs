use serde_json::{json, Value};
use std::{
    fs::{self, OpenOptions},
    io::Write,
    path::PathBuf,
    process::{Command, Output},
    sync::atomic::{AtomicU64, Ordering},
};

const ALL_CHECKS: [&str; 7] = [
    "target_ownership",
    "test_groups",
    "linked_services",
    "billing",
    "ad_integrations",
    "settlement_records",
    "legacy_orders",
];
static NEXT: AtomicU64 = AtomicU64::new(0);

struct Fixture(PathBuf);

impl Fixture {
    fn new(data: &[u8]) -> Self {
        loop {
            let path = std::env::temp_dir().join(format!(
                "play-transfer-audit-test-{}-{}.json",
                std::process::id(),
                NEXT.fetch_add(1, Ordering::Relaxed)
            ));
            match OpenOptions::new().write(true).create_new(true).open(&path) {
                Ok(mut file) => {
                    file.write_all(data).unwrap();
                    return Self(path);
                }
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(e) => panic!("cannot create fixture: {e}"),
            }
        }
    }
}
impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.0);
    }
}

fn command() -> Command {
    Command::new(env!("CARGO_BIN_EXE_play-transfer-audit"))
}

fn invoke(data: &[u8], json_mode: bool) -> Output {
    let fixture = Fixture::new(data);
    let mut cmd = command();
    cmd.arg("check").arg(&fixture.0);
    if json_mode {
        cmd.arg("--json");
    }
    let before = fs::metadata(&fixture.0).unwrap();
    let out = cmd.output().unwrap();
    assert_eq!(fs::read(&fixture.0).unwrap(), data, "input changed");
    assert_eq!(
        fs::metadata(&fixture.0).unwrap().modified().unwrap(),
        before.modified().unwrap(),
        "input mtime changed"
    );
    out
}

fn event(id: &str, batch: &str, package: &str, kind: &str) -> Value {
    json!({"id": id, "batch_id": batch, "package": package, "kind": kind})
}
fn e(id: &str, kind: &str) -> Value {
    event(id, "batch-1", "com.example.game", kind)
}
fn document(events: Vec<Value>) -> Value {
    json!({"schema_version": 1, "events": events})
}
fn complete() -> Vec<Value> {
    vec![e("r", "requested"), e("a", "accepted"), e("c", "completed")]
}
fn verified() -> Vec<Value> {
    let mut events = complete();
    for (i, check) in ALL_CHECKS.iter().enumerate() {
        events.push(e(&format!("check-{i}"), check));
    }
    events
}

fn checked(events: Vec<Value>, expected_exit: i32) -> Value {
    let data = serde_json::to_vec(&document(events)).unwrap();
    let out = invoke(&data, true);
    assert_eq!(
        out.status.code(),
        Some(expected_exit),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&out.stdout),
        String::from_utf8_lossy(&out.stderr)
    );
    assert!(out.stderr.is_empty(), "valid input emitted errors");
    serde_json::from_slice(&out.stdout).unwrap()
}
fn invalid_raw(data: &[u8], reason: &str) {
    let out = invoke(data, true);
    assert_eq!(out.status.code(), Some(2));
    assert!(out.stdout.is_empty(), "invalid input emitted report");
    let stderr = String::from_utf8_lossy(&out.stderr);
    assert!(
        stderr.contains(reason),
        "expected reason {reason:?}: {stderr}"
    );
}
fn invalid(v: Value, reason: &str) {
    invalid_raw(&serde_json::to_vec(&v).unwrap(), reason);
}

#[test]
fn requested_is_pending_not_accepted_or_completed() {
    let report = checked(vec![e("r", "requested")], 1);
    assert_eq!(
        report,
        json!({
            "schema_version": 1,
            "transfers": [{
                "batch_id":"batch-1",
                "package":"com.example.game",
                "state":"requested",
                "missing_checks": ALL_CHECKS
            }]
        })
    );
}

#[test]
fn accepted_is_pending_not_completed() {
    let report = checked(vec![e("r", "requested"), e("a", "accepted")], 1);
    assert_eq!(report["transfers"][0]["state"], "accepted");
    assert_eq!(report["transfers"][0]["missing_checks"], json!(ALL_CHECKS));
}

#[test]
fn completion_is_not_verification() {
    let report = checked(complete(), 1);
    assert_eq!(report["transfers"][0]["state"], "completed");
    assert_eq!(report["transfers"][0]["missing_checks"], json!(ALL_CHECKS));
}

#[test]
fn six_distinct_checks_leave_the_seventh_pending() {
    let mut events = verified();
    events.retain(|v| v["kind"] != "billing");
    let report = checked(events, 1);
    assert_eq!(report["transfers"][0]["state"], "completed");
    assert_eq!(report["transfers"][0]["missing_checks"], json!(["billing"]));
}

#[test]
fn all_seven_checks_are_verified_and_exit_zero() {
    let report = checked(verified(), 0);
    assert_eq!(report["transfers"][0]["state"], "verified");
    assert_eq!(report["transfers"][0]["missing_checks"], json!([]));
}

#[test]
fn checks_can_arrive_in_any_order_after_completion() {
    let mut events = verified();
    events[3..].reverse();
    let report = checked(events, 0);
    assert_eq!(report["transfers"][0]["state"], "verified");
}

#[test]
fn exact_duplicate_event_ids_are_idempotent_even_after_later_events() {
    let mut events = verified();
    events.extend([
        events[0].clone(),
        events[1].clone(),
        events[2].clone(),
        events[3].clone(),
    ]);
    assert_eq!(checked(events, 0), checked(verified(), 0));
}

#[test]
fn duplicate_evidence_with_new_id_cannot_replace_missing_check() {
    let mut events = complete();
    for i in 0..7 {
        events.push(e(&format!("chk-{i}"), "billing"));
    }
    let report = checked(events, 1);
    assert_eq!(
        report["transfers"][0]["missing_checks"],
        json!([
            "target_ownership",
            "test_groups",
            "linked_services",
            "ad_integrations",
            "settlement_records",
            "legacy_orders"
        ])
    );
}

#[test]
fn conflicting_id_across_kinds_is_rejected() {
    invalid(
        document(vec![e("same", "requested"), e("same", "accepted")]),
        "conflicting event id",
    );
}

#[test]
fn conflicting_id_across_batches_is_rejected_globally() {
    invalid(
        document(vec![
            e("same", "requested"),
            event("same", "batch-2", "com.example.game", "requested"),
        ]),
        "conflicting event id",
    );
}

#[test]
fn conflicting_id_across_packages_is_rejected_globally() {
    invalid(
        document(vec![
            e("same", "requested"),
            event("same", "batch-1", "com.example.other", "requested"),
        ]),
        "conflicting event id",
    );
}

#[test]
fn first_event_must_be_requested() {
    for first in ["accepted", "completed", "test_groups"] {
        invalid(document(vec![e("e1", first)]), "invalid lifecycle sequence");
    }
}

#[test]
fn completion_requires_acceptance() {
    invalid(
        document(vec![e("r", "requested"), e("c", "completed")]),
        "invalid lifecycle sequence",
    );
}

#[test]
fn evidence_before_completion_is_invalid_not_precredited() {
    for prefix in [
        vec![e("r", "requested")],
        vec![e("r", "requested"), e("a", "accepted")],
    ] {
        for check in ALL_CHECKS {
            let mut events = prefix.clone();
            events.push(e("pre", check));
            invalid(document(events), "invalid lifecycle sequence");
        }
    }
}

#[test]
fn distinct_ids_do_not_allow_repeating_or_regressing_lifecycle() {
    for (mut events, repeated) in [
        (vec![e("r", "requested")], "requested"),
        (vec![e("r", "requested"), e("a", "accepted")], "accepted"),
        (complete(), "completed"),
        (verified(), "requested"),
        (verified(), "accepted"),
    ] {
        events.push(e("repeat", repeated));
        invalid(document(events), "invalid lifecycle sequence");
    }
}

#[test]
fn unrelated_batch_completion_does_not_close_original() {
    let events = vec![
        e("r", "requested"),
        e("a", "accepted"),
        event("r2", "batch-2", "com.example.game", "requested"),
        event("a2", "batch-2", "com.example.game", "accepted"),
        event("c2", "batch-2", "com.example.game", "completed"),
    ];
    let report = checked(events, 1);
    assert_eq!(report["transfers"][0]["state"], "accepted");
    assert_eq!(report["transfers"][1]["state"], "completed");
}

#[test]
fn wrong_batch_or_package_with_no_request_is_rejected() {
    let initial = vec![e("r", "requested"), e("a", "accepted")];
    for ev in [
        event("c", "wrong-batch", "com.example.game", "completed"),
        event("c", "batch-1", "com.example.other", "completed"),
    ] {
        let mut events = initial.clone();
        events.push(ev);
        invalid(document(events), "invalid lifecycle sequence");
    }
}

#[test]
fn report_sorted_by_batch_then_package_and_all_not_any_verified() {
    let mut events = verified();
    events.insert(0, event("ry", "batch-1", "com.example.zzz", "requested"));
    events.insert(1, event("ra", "batch-0", "com.example.xyz", "requested"));
    let out = checked(events, 1);
    let transfers = out["transfers"].as_array().unwrap();
    assert_eq!(transfers.len(), 3);
    assert_eq!(transfers[0]["batch_id"], "batch-0");
    assert_eq!(transfers[1]["package"], "com.example.game");
    assert_eq!(transfers[1]["state"], "verified");
    assert_eq!(transfers[2]["package"], "com.example.zzz");
}

#[test]
fn public_update_cannot_serve_as_evidence() {
    let mut events = complete();
    events.push(e("pub", "public_update"));
    invalid(document(events), "invalid JSON schema");
}

#[test]
fn missing_unknown_and_duplicate_fields_are_rejected() {
    let mut missing = e("r", "requested");
    missing.as_object_mut().unwrap().remove("kind");
    let mut extra = e("r", "requested");
    extra["email"] = json!("do-not-leak@example.invalid");
    invalid(document(vec![missing]), "invalid JSON schema");
    invalid(document(vec![extra]), "invalid JSON schema");
    invalid(
        json!({"schema_version":1,"events":[e("r","requested")],"extra":true}),
        "invalid JSON schema",
    );
    invalid_raw(
        br#"{"schema_version":1,"schema_version":1,"events":[]}"#,
        "invalid JSON schema",
    );
    invalid_raw(br#"{"schema_version":1,"events":[{"id":"a","id":"a","batch_id":"ok","package":"com.example.game","kind":"requested"}]}"#,"invalid JSON schema");
}

#[test]
fn unsupported_version_empty_events_and_bad_types_rejected() {
    invalid(
        json!({"schema_version":2,"events":[e("r","requested")]}),
        "unsupported schema version",
    );
    invalid(document(vec![]), "event count");
    invalid(
        json!({"schema_version":"1","events":[e("r","requested")]}),
        "invalid JSON schema",
    );
    invalid(
        json!({"schema_version":1,"events":null}),
        "invalid JSON schema",
    );
}

#[test]
fn malformed_non_utf8_and_trailing_json_are_rejected() {
    for bytes in [
        b"{".as_slice(),
        &[0xff],
        b"{} {}".as_slice(),
        b"{\"schema_version\":1,\"events\":[]}null".as_slice(),
    ] {
        invalid_raw(bytes, "invalid JSON schema");
    }
}

#[test]
fn identifiers_are_bounded_nonempty_and_safe_for_console() {
    let long = "a".repeat(129);
    for bad in [
        "",
        "-bad",
        "a b",
        "a/b",
        "a\\b",
        "a\nline",
        "a\u{1b}red",
        "한글",
        long.as_str(),
    ] {
        invalid(
            document(vec![event(bad, "good", "com.example.game", "requested")]),
            "invalid identifier",
        );
        invalid(
            document(vec![event("good", bad, "com.example.game", "requested")]),
            "invalid identifier",
        );
    }
    let max = "a".repeat(128);
    let good = checked(
        vec![event(&max, "B_2.ok-1", "Com.example_Game", "requested")],
        1,
    );
    assert_eq!(good["transfers"][0]["batch_id"], "B_2.ok-1");
}

#[test]
fn package_requires_ascii_android_application_id_shape() {
    let long = format!("com.{}", "a".repeat(252));
    for bad in [
        "",
        "single",
        ".com.example",
        "com..example",
        "com.example.",
        "com.1game",
        "com._game",
        "com.some-game",
        "1com.game",
        "com.한글",
        "com.game\nextra",
        long.as_str(),
    ] {
        invalid(
            document(vec![event("r", "ok", bad, "requested")]),
            "invalid package",
        );
    }
    let max = format!("com.{}", "a".repeat(251));
    assert_eq!(
        checked(vec![event("r", "ok", &max, "requested")], 1)["transfers"][0]["package"],
        max
    );
}

#[test]
fn invalid_data_and_path_are_not_echoed() {
    let sensitive = "PRIVATE_DO_NOT_LOG";
    let input = format!("{{\"schema_version\":1,\"events\":[{{\"kind\":\"{sensitive}\"}}]}}");
    let out = invoke(input.as_bytes(), true);
    assert_eq!(out.status.code(), Some(2));
    assert!(out.stdout.is_empty());
    assert!(!String::from_utf8_lossy(&out.stderr).contains(sensitive));
    let fixture = Fixture::new(b"");
    let missing = fixture.0.join(sensitive);
    let out = command()
        .arg("check")
        .arg(missing)
        .arg("--json")
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(2));
    assert!(out.stdout.is_empty());
    assert!(!String::from_utf8_lossy(&out.stderr).contains(sensitive));
    assert!(!out.stderr.is_empty());
}

#[test]
fn byte_limit_is_enforced_even_with_trailing_json_whitespace() {
    let mut data = serde_json::to_vec(&document(vec![e("r", "requested")])).unwrap();
    data.resize(1024 * 1024, b' ');
    assert_eq!(invoke(&data, true).status.code(), Some(1));
    data.push(b' ');
    invalid_raw(&data, "input byte limit");
}

#[test]
fn event_limit_counts_duplicate_raw_events() {
    let duplicate = event("r", "b", "c.g", "requested");
    let data = serde_json::to_vec(&document(vec![duplicate.clone(); 10_000])).unwrap();
    assert!(data.len() < 1024 * 1024);
    assert_eq!(invoke(&data, true).status.code(), Some(1));
    invalid(document(vec![duplicate; 10_001]), "event count");
}

#[test]
fn human_output_explains_local_attestation_boundary() {
    let out = invoke(&serde_json::to_vec(&document(verified())).unwrap(), false);
    assert_eq!(out.status.code(), Some(0));
    assert!(out.stderr.is_empty());
    let text = String::from_utf8(out.stdout).unwrap();
    assert!(text.contains("verified"));
    assert!(text.contains("com.example.game"));
    assert!(text.contains("local"));
    assert!(text.contains("not live"));
}

#[test]
fn repeated_checks_have_byte_identical_output() {
    let data = serde_json::to_vec(&document(complete())).unwrap();
    let one = invoke(&data, true);
    let two = invoke(&data, true);
    assert_eq!(one.status.code(), Some(1));
    assert_eq!(one.stdout, two.stdout);
    assert_eq!(one.stderr, two.stderr);
}

#[test]
fn rejects_invalid_arguments_and_directory_input() {
    let fixture = Fixture::new(b"{}");
    for args in [
        vec![],
        vec!["verify"],
        vec!["check"],
        vec!["check", "--json"],
        vec!["check", "-"],
    ] {
        let out = command().args(args).output().unwrap();
        assert_eq!(out.status.code(), Some(2));
        assert!(out.stdout.is_empty());
        assert!(String::from_utf8_lossy(&out.stderr).contains("usage:"));
    }
    for extras in [vec!["--unknown"], vec!["--json", "--json"]] {
        let out = command()
            .arg("check")
            .arg(&fixture.0)
            .args(extras)
            .output()
            .unwrap();
        assert_eq!(out.status.code(), Some(2));
        assert!(String::from_utf8_lossy(&out.stderr).contains("usage:"));
    }
    let out = command()
        .arg("check")
        .arg(fixture.0.parent().unwrap())
        .arg("--json")
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(2));
    assert!(out.stdout.is_empty());
    assert!(String::from_utf8_lossy(&out.stderr).contains("regular file"));
}

#[cfg(unix)]
#[test]
fn direct_symlink_input_is_rejected() {
    let fixture = Fixture::new(b"{}");
    let link = fixture.0.with_extension("link");
    std::os::unix::fs::symlink(&fixture.0, &link).unwrap();
    let out = command()
        .arg("check")
        .arg(&link)
        .arg("--json")
        .output()
        .unwrap();
    fs::remove_file(link).unwrap();
    assert_eq!(out.status.code(), Some(2));
    assert!(out.stdout.is_empty());
    assert!(String::from_utf8_lossy(&out.stderr).contains("regular file"));
}

#[test]
fn manifests_must_be_objects_not_positional_arrays() {
    // A positional array is accepted by Serde struct deserialization unless
    // the format is explicitly restricted to maps. It must never verify.
    invalid(json!([1, verified()]), "invalid JSON schema");
}

#[test]
fn events_must_be_objects_not_positional_arrays() {
    let mut events = verified();
    events[0] = json!(["r", "batch-1", "com.example.game", "requested"]);
    invalid(document(events), "invalid JSON schema");
}

#[test]
fn event_kind_must_be_a_string_not_tagged_object() {
    let mut events = verified();
    events[0]["kind"] = json!({"requested": null});
    invalid(document(events), "invalid JSON schema");

    let mut events = verified();
    events[3]["kind"] = json!({"target_ownership": null});
    invalid(document(events), "invalid JSON schema");
}
