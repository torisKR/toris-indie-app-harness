use serde_json::{json, Value};
use std::{
    fs::{self, OpenOptions},
    io::Write,
    path::PathBuf,
    process::{Command, Output},
    sync::atomic::{AtomicU64, Ordering},
};

static NEXT: AtomicU64 = AtomicU64::new(0);
struct Fixture(PathBuf);

impl Fixture {
    fn new(data: &[u8]) -> Self {
        loop {
            let p = std::env::temp_dir().join(format!(
                "reward-guard-test-{}-{}.json",
                std::process::id(),
                NEXT.fetch_add(1, Ordering::Relaxed)
            ));
            match OpenOptions::new().write(true).create_new(true).open(&p) {
                Ok(mut file) => {
                    file.write_all(data).unwrap();
                    return Self(p);
                }
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(e) => panic!("fixture creation failed: {e}"),
            }
        }
    }
}
impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.0);
    }
}

fn cmd() -> Command {
    Command::new(env!("CARGO_BIN_EXE_reward-guard"))
}
fn invoke(data: &[u8], json_mode: bool) -> Output {
    let f = Fixture::new(data);
    let before = fs::metadata(&f.0).unwrap().modified().unwrap();
    let mut c = cmd();
    c.arg("check").arg(&f.0);
    if json_mode {
        c.arg("--json");
    }
    let out = c.output().unwrap();
    assert_eq!(fs::read(&f.0).unwrap(), data, "input changed");
    assert_eq!(fs::metadata(&f.0).unwrap().modified().unwrap(), before);
    out
}
fn event(e: &str, a: &str, k: &str, amount: Option<u32>) -> Value {
    json!({"event_id": e, "attempt_id":a, "kind":k, "amount":amount})
}
fn e(id: &str, kind: &str, amount: Option<u32>) -> Value {
    event(id, "attempt", kind, amount)
}
fn trace(events: Vec<Value>) -> Value {
    json!({"schema_version": 1, "events":events})
}
fn good() -> Vec<Value> {
    vec![
        e("start", "started", Some(5)),
        e("earned", "earned", Some(5)),
        e("credit", "granted", Some(5)),
        e("close", "dismissed", None),
        e("end", "finalized", None),
    ]
}
fn report(events: Vec<Value>, expected_exit: i32) -> Value {
    let out = invoke(&serde_json::to_vec(&trace(events)).unwrap(), true);
    assert_eq!(
        out.status.code(),
        Some(expected_exit),
        "stdout: {} stderr: {}",
        String::from_utf8_lossy(&out.stdout),
        String::from_utf8_lossy(&out.stderr)
    );
    assert!(out.stderr.is_empty());
    serde_json::from_slice(&out.stdout).unwrap()
}
fn invalid_raw(data: &[u8]) {
    let out = invoke(data, true);
    assert_eq!(out.status.code(), Some(2));
    assert!(out.stdout.is_empty());
    assert!(!out.stderr.is_empty());
    assert!(!String::from_utf8_lossy(&out.stderr).contains("SECRET_TEST_VALUE"));
}
fn invalid(obj: Value) {
    invalid_raw(&serde_json::to_vec(&obj).unwrap())
}
fn check_status(events: Vec<Value>, status: &str, violations: &[&str]) -> Value {
    let out = report(events, if status == "pass" { 0 } else { 1 });
    let attempt = out["attempts"][0].clone();
    assert_eq!(attempt["status"], status);
    assert_eq!(attempt["violations"], json!(violations));
    attempt
}

#[test]
fn full_report_exact() {
    assert_eq!(
        report(good(), 0),
        json!({"schema_version":1,"summary":{"attempts":1,"pass":1,"fail":0,"incomplete":0,"unique_events":5,"replayed_events":0},"attempts":[{"attempt_id":"attempt","expected_units":5,"earned_callbacks":1,"grant_events":1,"dismissed":true,"failed":false,"finalized":true,"status":"pass","violations":[]}],"limits":{"sdk_callbacks":"not_evaluated","receipt_authenticity":"not_evaluated","actual_player_balance":"not_evaluated","production_ad_revenue":"not_evaluated"}})
    );
}

#[test]
fn dismissal_before_earn_is_valid() {
    let mut events = good();
    events.swap(2, 3);
    events.swap(1, 2);
    check_status(events, "pass", &[]);
}

#[test]
fn duplicate_callback_is_not_duplicate_credit() {
    let mut events = good();
    events.insert(2, e("another-earned", "earned", Some(5)));
    events.insert(5, e("another-close", "dismissed", None));
    let attempt = check_status(events, "pass", &[]);
    assert_eq!(attempt["earned_callbacks"], 2);
    assert_eq!(attempt["grant_events"], 1);
}

#[test]
fn exact_replay_after_finalization_ignored() {
    let mut events = good();
    events.extend(good());
    let out = report(events, 0);
    assert_eq!(out["summary"]["unique_events"], 5);
    assert_eq!(out["summary"]["replayed_events"], 5);
    assert_eq!(out["attempts"][0]["earned_callbacks"], 1);
    assert_eq!(out["attempts"][0]["grant_events"], 1);
}

#[test]
fn non_rewarding_dismissal_and_show_failure_pass() {
    for kind in ["dismissed", "failed"] {
        let events = vec![
            e("s", "started", Some(5)),
            e("c", kind, None),
            e("f", "finalized", None),
        ];
        check_status(events, "pass", &[]);
    }
}

#[test]
fn missing_finalize_is_incomplete_not_pass() {
    let mut events = good();
    events.pop();
    let attempt = check_status(events, "incomplete", &[]);
    assert_eq!(attempt["finalized"], false);
}

#[test]
fn finalized_missing_credit_fails() {
    let mut events = good();
    events.remove(2);
    check_status(events, "fail", &["missing_grant"]);
}

#[test]
fn no_terminal_fails_when_finalized() {
    let mut events = good();
    events.remove(3);
    check_status(events, "fail", &["missing_terminal"]);
}

#[test]
fn grant_before_earn_permanent_even_if_later_earned() {
    let mut events = good();
    events.swap(1, 2);
    check_status(events, "fail", &["grant_before_earn"]);
}

#[test]
fn duplicate_grant_with_distinct_id_fails() {
    let mut events = good();
    events.insert(3, e("second-credit", "granted", Some(5)));
    let attempt = check_status(events, "fail", &["multiple_grants"]);
    assert_eq!(attempt["grant_events"], 2);
}

#[test]
fn amount_mismatch_persistent() {
    let mut events = good();
    events[1] = e("earned", "earned", Some(6));
    events[2] = e("credit", "granted", Some(4));
    check_status(events, "fail", &["amount_mismatch"]);
}

#[test]
fn show_failure_conflicts_with_earn_credit_and_dismissal() {
    let mut events = good();
    events.insert(4, e("failed", "failed", None));
    check_status(
        events,
        "fail",
        &[
            "conflicting_terminal",
            "earned_and_failed",
            "grant_on_failure",
        ],
    );
}

#[test]
fn failed_repeated_callbacks_allowed() {
    check_status(
        vec![
            e("s", "started", Some(5)),
            e("a", "failed", None),
            e("b", "failed", None),
            e("z", "finalized", None),
        ],
        "pass",
        &[],
    );
}

#[test]
fn duplicate_started_retains_first_amount() {
    let mut events = good();
    events.insert(1, e("s2", "started", Some(6)));
    let attempt = check_status(events, "fail", &["duplicate_start"]);
    assert_eq!(attempt["expected_units"], 5);
}

#[test]
fn missing_start_collects_state_and_retains_violation() {
    let mut events = good();
    events.swap(0, 1);
    let attempt = check_status(events, "fail", &["amount_mismatch", "missing_start"]);
    assert_eq!(attempt["expected_units"], 5);
    assert_eq!(attempt["earned_callbacks"], 1);
}

#[test]
fn no_start_expected_units_null() {
    let attempt = check_status(
        vec![e("d", "dismissed", None), e("f", "finalized", None)],
        "fail",
        &["missing_start"],
    );
    assert!(attempt["expected_units"].is_null());
}

#[test]
fn after_finalize_is_not_applied() {
    let mut events = good();
    events.push(e("credit2", "granted", Some(7)));
    events.push(e("fail", "failed", None));
    let attempt = check_status(events, "fail", &["after_finalized"]);
    assert_eq!(attempt["grant_events"], 1);
    assert_eq!(attempt["failed"], false);
}

#[test]
fn interleaved_attempts_sorted_and_independent() {
    let events = vec![
        event("b-start", "B", "started", Some(7)),
        event("a-start", "A", "started", Some(5)),
        event("a-close", "A", "dismissed", None),
        event("B-earned", "B", "earned", Some(7)),
        event("a-final", "A", "finalized", None),
        event("B-grant", "B", "granted", Some(7)),
    ];
    let out = report(events, 1);
    assert_eq!(
        out["summary"],
        json!({"attempts":2,"pass":1,"fail":0,"incomplete":1,"unique_events":6,"replayed_events":0})
    );
    assert_eq!(out["attempts"][0]["attempt_id"], "A");
    assert_eq!(out["attempts"][1]["attempt_id"], "B");
    assert_eq!(out["attempts"][1]["earned_callbacks"], 1);
}

#[test]
fn global_id_conflict_rejects_whole_trace() {
    let mut events = good();
    events.push(event("start", "other", "started", Some(5)));
    invalid(trace(events));
}

#[test]
fn conflicting_same_id_amount_rejects() {
    let mut events = good();
    events.push(e("start", "started", Some(6)));
    invalid(trace(events));
}

#[test]
fn semantic_replay_key_order_and_ascii_escape() {
    let data = br#"{"events":[{"event_id":"s","attempt_id":"a","kind":"started","amount":5},{"amount":5,"kind":"started","attempt_id":"a","event_id":"\u0073"}],"schema_version":1}"#;
    let o = invoke(data, true);
    assert_eq!(o.status.code(), Some(1));
    let v: Value = serde_json::from_slice(&o.stdout).unwrap();
    assert_eq!(v["summary"]["unique_events"], 1);
    assert_eq!(v["summary"]["replayed_events"], 1);
}

#[test]
fn unknown_missing_duplicate_fields_root() {
    for source in [
        br#"{"schema_version":1,"events":[],"SECRET_TEST_VALUE":1}"#.as_slice(),
        br#"{"schema_version":1,"schema_version":1,"events":[]}"#,
        br#"{"events":[]}"#,
        br#"{"schema_version":1}"#,
        br#"[1,[]]"#,
        br#"null"#,
        br#"{"schema_version":2,"events":[]}"#,
    ] {
        invalid_raw(source);
    }
}

#[test]
fn strict_events_and_required_amount() {
    for source in [
        br#"{"schema_version":1,"events":[["s","a","started",5]]}"#.as_slice(),
        br#"{"schema_version":1,"events":[{"event_id":"s","attempt_id":"a","kind":{"started":null},"amount":5}]}"#,
        br#"{"schema_version":1,"events":[{"event_id":"s","attempt_id":"a","kind":"started","amount":5,"amount":5}]}"#,
        br#"{"schema_version":1,"events":[{"event_id":"s","attempt_id":"a","kind":"dismissed"}]}"#,
        br#"{"schema_version":1,"events":[{"event_id":"s","attempt_id":"a","kind":"SECRET_TEST_VALUE","amount":5}]}"#,
        br#"{"schema_version":1,"events":[{"event_id":"s","attempt_id":"a","kind":"started","amount":5,"SECRET_TEST_VALUE":1}]}"#,
    ] {
        invalid_raw(source);
    }
}

#[test]
fn amount_type_and_limits_strict() {
    for amount in [
        json!(0),
        json!(-1),
        json!(1000000001u64),
        json!(1.0),
        json!("5"),
        json!(true),
        Value::Null,
    ] {
        invalid(trace(vec![
            json!({"event_id":"s","attempt_id":"a","kind":"started","amount":amount}),
        ]));
    }
    for kind in ["dismissed", "failed", "finalized"] {
        invalid(trace(vec![e("s", kind, Some(5))]));
    }
    check_status(
        vec![e("s", "started", Some(1_000_000_000))],
        "incomplete",
        &[],
    );
}

#[test]
fn identifier_limits_and_ascii() {
    for id in ["", "bad space", "한글", "x/y", "SECRET_TEST_VALUE\n"] {
        invalid(trace(vec![event(id, "attempt", "started", Some(5))]));
        invalid(trace(vec![event("s", id, "started", Some(5))]));
    }
    invalid(trace(vec![event(&"x".repeat(65), "a", "started", Some(5))]));
    report(vec![event(&"x".repeat(64), "a-_1A", "started", Some(5))], 1);
}

#[test]
fn empty_event_list_and_trailing_data_invalid() {
    invalid(trace(vec![]));
    let mut data = serde_json::to_vec(&trace(good())).unwrap();
    data.extend_from_slice(b" null");
    invalid_raw(&data);
    invalid_raw(&[0xff, b'{', b'}']);
}

#[test]
fn raw_event_count_limit_includes_replays() {
    let one = e("s", "started", Some(5));
    let out = report(vec![one.clone(); 10_000], 1);
    assert_eq!(out["summary"]["unique_events"], 1);
    assert_eq!(out["summary"]["replayed_events"], 9_999);
    invalid(trace(vec![one; 10_001]));
}

#[test]
fn exact_one_mebibyte_passes_and_over_limit_rejects() {
    let mut data = serde_json::to_vec(&trace(good())).unwrap();
    data.resize(1024 * 1024, b' ');
    assert_eq!(invoke(&data, true).status.code(), Some(0));
    data.push(b' ');
    invalid_raw(&data);
}

#[test]
fn deterministic_output_and_readable_human() {
    let data = serde_json::to_vec(&trace(good())).unwrap();
    let a = invoke(&data, true);
    let b = invoke(&data, true);
    assert_eq!(a.status.code(), Some(0));
    assert_eq!(a.stdout, b.stdout);
    let human = invoke(&data, false);
    assert_eq!(human.status.code(), Some(0));
    assert!(human.stderr.is_empty());
    let text = String::from_utf8(human.stdout).unwrap();
    assert!(text.contains("fixture"));
    assert!(text.contains("attempt"));
    assert!(text.contains("pass"));
}

#[test]
fn invalid_cli_shapes_have_no_stdout() {
    let f = Fixture::new(b"{}");
    for args in [
        vec![],
        vec!["--help"],
        vec!["missing"],
        vec!["check"],
        vec!["check", "--json"],
        vec!["check", f.0.to_str().unwrap(), "--bad"],
        vec!["check", f.0.to_str().unwrap(), "--json", "--json"],
    ] {
        let o = cmd().args(args).output().unwrap();
        assert_eq!(o.status.code(), Some(2));
        assert!(o.stdout.is_empty());
        assert!(!o.stderr.is_empty());
    }
}

#[test]
fn directory_and_missing_path_rejected() {
    let f = Fixture::new(b"{}");
    let path = f.0.with_extension("missing");
    for p in [std::env::temp_dir(), path] {
        let o = cmd().arg("check").arg(p).arg("--json").output().unwrap();
        assert_eq!(o.status.code(), Some(2));
        assert!(o.stdout.is_empty());
        assert!(!o.stderr.is_empty());
    }
}

#[cfg(unix)]
#[test]
fn direct_symlink_rejected_even_for_valid_file() {
    let f = Fixture::new(&serde_json::to_vec(&trace(good())).unwrap());
    let symlink = f.0.with_extension("ln");
    std::os::unix::fs::symlink(&f.0, &symlink).unwrap();
    let o = cmd()
        .arg("check")
        .arg(&symlink)
        .arg("--json")
        .output()
        .unwrap();
    fs::remove_file(symlink).unwrap();
    assert_eq!(o.status.code(), Some(2));
    assert!(o.stdout.is_empty());
    assert!(!o.stderr.is_empty());
}
