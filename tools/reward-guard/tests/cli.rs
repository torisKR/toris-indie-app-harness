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
    invoke_options(data, if json_mode { &["--json"] } else { &[] })
}
fn invoke_options(data: &[u8], options: &[&str]) -> Output {
    let f = Fixture::new(data);
    let before = fs::metadata(&f.0).unwrap().modified().unwrap();
    let mut c = cmd();
    c.arg("check").arg(&f.0).args(options);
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
    report_options(events, &["--json"], expected_exit)
}
fn report_options(events: Vec<Value>, options: &[&str], expected_exit: i32) -> Value {
    let out = invoke_options(&serde_json::to_vec(&trace(events)).unwrap(), options);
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

fn no_reward(kind: &str) -> Vec<Value> {
    vec![
        e("s", "started", Some(5)),
        e("c", kind, None),
        e("z", "finalized", None),
    ]
}

#[test]
fn independent_expectation_distinguishes_identical_no_reward_trace() {
    let events = no_reward("dismissed");
    let legacy = report(events.clone(), 0);
    assert_eq!(legacy["attempts"][0]["status"], "pass");
    assert!(legacy["attempts"][0].get("expected_reward").is_none());
    let expected = report_options(events, &["--json", "--expect-reward", "attempt"], 1);
    let mut expected_attempt = legacy["attempts"][0].clone();
    expected_attempt["status"] = json!("fail");
    expected_attempt["violations"] = json!(["missing_expected_reward_callback"]);
    expected_attempt["expected_reward"] = json!(true);
    assert_eq!(expected["attempts"][0], expected_attempt);
    assert_eq!(
        expected["summary"],
        json!({"attempts":1,"pass":0,"fail":1,"incomplete":0,"unique_events":3,"replayed_events":0})
    );
    assert_eq!(expected["limits"], legacy["limits"]);
}

#[test]
fn expected_reward_passes_with_close_before_earn() {
    let mut events = good();
    events.swap(2, 3);
    events.swap(1, 2);
    let mut expected = report(events.clone(), 0);
    expected["attempts"][0]["expected_reward"] = json!(true);
    assert_eq!(
        report_options(events, &["--expect-reward", "attempt", "--json"], 0),
        expected
    );
}

#[test]
fn missing_expected_attempt_is_reported_as_failure_without_observations() {
    let events = good();
    let actual = report_options(events, &["--json", "--expect-reward", "absent"], 1);
    assert_eq!(
        actual["summary"],
        json!({"attempts":2,"pass":1,"fail":1,"incomplete":0,"unique_events":5,"replayed_events":0})
    );
    assert_eq!(
        actual["attempts"][0],
        json!({"attempt_id":"absent","expected_units":null,"earned_callbacks":0,"grant_events":0,"dismissed":false,"failed":false,"finalized":false,"status":"fail","violations":["missing_expected_attempt"],"expected_reward":true})
    );
    assert_eq!(actual["attempts"][1]["attempt_id"], "attempt");
    assert!(actual["attempts"][1].get("expected_reward").is_none());
}

#[test]
fn expectation_never_finalizes_an_incomplete_trace() {
    for events in [
        vec![e("s", "started", Some(5))],
        vec![e("s", "started", Some(5)), e("d", "dismissed", None)],
    ] {
        let mut expected = report(events.clone(), 1);
        expected["attempts"][0]["expected_reward"] = json!(true);
        assert_eq!(expected["attempts"][0]["status"], "incomplete");
        assert_eq!(expected["attempts"][0]["violations"], json!([]));
        assert_eq!(
            report_options(events, &["--json", "--expect-reward", "attempt"], 1),
            expected
        );
    }
}

#[test]
fn expected_failed_show_lacks_expected_reward_callback() {
    let actual = report_options(
        no_reward("failed"),
        &["--json", "--expect-reward", "attempt"],
        1,
    );
    assert_eq!(actual["attempts"][0]["status"], "fail");
    assert_eq!(
        actual["attempts"][0]["violations"],
        json!(["missing_expected_reward_callback"])
    );
}

#[test]
fn expected_reward_does_not_hide_existing_missing_grant() {
    let mut events = good();
    events.remove(2);
    let actual = report_options(events, &["--json", "--expect-reward", "attempt"], 1);
    assert_eq!(
        actual["attempts"][0]["violations"],
        json!(["missing_grant"])
    );
    assert_eq!(actual["attempts"][0]["expected_reward"], true);
}

#[test]
fn expected_rewards_are_sorted_and_interleaved_flags_are_order_independent() {
    let mut events = good();
    events.extend(good()); // exact replay counters must remain distinct from plan observations
    events.extend([
        event("s-Z", "Z", "started", Some(7)),
        event("c-Z", "Z", "dismissed", None),
        event("z-Z", "Z", "finalized", None),
    ]);
    let data = serde_json::to_vec(&trace(events)).unwrap();
    let first = invoke_options(
        &data,
        &[
            "--expect-reward",
            "z-missing",
            "--json",
            "--expect-reward",
            "attempt",
            "--expect-reward",
            "A-missing",
        ],
    );
    let second = invoke_options(
        &data,
        &[
            "--expect-reward",
            "A-missing",
            "--expect-reward",
            "attempt",
            "--expect-reward",
            "z-missing",
            "--json",
        ],
    );
    assert_eq!(first.status.code(), Some(1));
    assert_eq!(second.status.code(), Some(1));
    assert!(first.stderr.is_empty());
    assert!(second.stderr.is_empty());
    assert_eq!(first.stdout, second.stdout);
    let actual: Value = serde_json::from_slice(&first.stdout).unwrap();
    assert_eq!(
        actual["summary"],
        json!({"attempts":4,"pass":2,"fail":2,"incomplete":0,"unique_events":8,"replayed_events":5})
    );
    let rows = actual["attempts"].as_array().unwrap();
    assert_eq!(
        rows.iter()
            .map(|r| r["attempt_id"].as_str().unwrap())
            .collect::<Vec<_>>(),
        vec!["A-missing", "Z", "attempt", "z-missing"]
    );
    assert!(rows[1].get("expected_reward").is_none());
    assert_eq!(rows[2]["expected_reward"], true);
    assert_eq!(rows[2]["status"], "pass");
}

#[test]
fn invalid_expected_options_fail_without_echoing_raw_input() {
    let data = serde_json::to_vec(&trace(good())).unwrap();
    let oversized = "x".repeat(65);
    for options in [
        vec!["--expect-reward"],
        vec!["--expect-reward", ""],
        vec!["--expect-reward", "bad space SECRET_TEST_VALUE"],
        vec![
            "--expect-reward",
            "SECRET_TEST_VALUE
",
        ],
        vec!["--expect-reward", "한글"],
        vec!["--expect-reward", "x/y"],
        vec!["--expect-reward", &oversized],
        vec!["--expect-reward", "attempt", "--expect-reward", "attempt"],
        vec!["--expect-reward", "attempt", "--json", "--json"],
        vec!["--expect-reward", "--json"],
        vec!["--expect-reward", "--expect-reward"],
        vec!["--expect-reward", "attempt", "--bad-SECRET_TEST_VALUE"],
    ] {
        let out = invoke_options(&data, &options);
        assert_eq!(out.status.code(), Some(2), "options: {options:?}");
        assert!(out.stdout.is_empty(), "options: {options:?}");
        assert!(!out.stderr.is_empty());
        assert!(!String::from_utf8_lossy(&out.stderr).contains("SECRET_TEST_VALUE"));
    }
}

#[test]
fn expected_identifier_valid_maximum_length_and_ascii() {
    let id = format!("{}-_1A", "x".repeat(60));
    assert_eq!(id.len(), 64);
    let actual = report_options(
        vec![event("s", &id, "started", Some(5))],
        &["--expect-reward", &id, "--json"],
        1,
    );
    assert_eq!(actual["attempts"][0]["attempt_id"], id);
    assert_eq!(actual["attempts"][0]["expected_reward"], true);
}

#[test]
fn human_output_identifies_only_selected_attempt_as_expected_reward() {
    let mut events = no_reward("dismissed");
    events.extend([
        event("s-other", "other", "started", Some(5)),
        event("c-other", "other", "dismissed", None),
        event("z-other", "other", "finalized", None),
    ]);
    let data = serde_json::to_vec(&trace(events)).unwrap();
    let legacy = invoke(&data, false);
    assert!(!String::from_utf8_lossy(&legacy.stdout).contains("expected reward"));
    let actual = invoke_options(&data, &["--expect-reward", "attempt"]);
    assert_eq!(actual.status.code(), Some(1));
    assert!(actual.stderr.is_empty());
    let human = String::from_utf8(actual.stdout).unwrap();
    let expected_line = human
        .lines()
        .find(|line| line.starts_with("attempt:"))
        .unwrap();
    let other_line = human
        .lines()
        .find(|line| line.starts_with("other:"))
        .unwrap();
    assert!(expected_line.contains("expected reward"));
    assert!(expected_line.contains("missing_expected_reward_callback"));
    assert!(!other_line.contains("expected reward"));
}

#[test]
fn expected_attempt_blocks_missing_callback_even_if_other_attempt_was_rewarded() {
    let events = vec![
        event("s-A", "A", "started", Some(5)),
        event("s-B", "B", "started", Some(5)),
        event("d-A", "A", "dismissed", None),
        event("earned", "B", "earned", Some(5)),
        event("grant", "B", "granted", Some(5)),
        event("d-B", "B", "dismissed", None),
        event("f-A", "A", "finalized", None),
        event("f-B", "B", "finalized", None),
    ];
    assert_eq!(report(events.clone(), 0)["summary"]["pass"], 2);
    let blocked = report_options(events.clone(), &["--expect-reward", "A", "--json"], 1);
    assert_eq!(
        blocked["attempts"][0]["violations"],
        json!(["missing_expected_reward_callback"])
    );
    assert_eq!(blocked["attempts"][1]["status"], "pass");
    let mut attributed = events;
    attributed[3]["attempt_id"] = json!("A");
    attributed[4]["attempt_id"] = json!("A");
    let accepted = report_options(attributed, &["--expect-reward", "A", "--json"], 0);
    assert_eq!(accepted["summary"]["pass"], 2);
    assert_eq!(accepted["attempts"][0]["earned_callbacks"], 1);
    assert_eq!(accepted["attempts"][0]["grant_events"], 1);
}

#[test]
fn expectation_accepts_other_valid_hyphen_identifiers_as_operands() {
    let id = "--other";
    let actual = report_options(
        vec![event("s", id, "started", Some(5))],
        &["--expect-reward", id, "--json"],
        1,
    );
    assert_eq!(actual["attempts"][0]["attempt_id"], id);
    assert_eq!(actual["attempts"][0]["expected_reward"], true);
}

#[cfg(unix)]
#[test]
fn non_utf8_expected_id_is_rejected_without_raw_echo() {
    use std::os::unix::ffi::OsStringExt;
    let f = Fixture::new(&serde_json::to_vec(&trace(good())).unwrap());
    let out = cmd()
        .arg("check")
        .arg(&f.0)
        .arg("--expect-reward")
        .arg(std::ffi::OsString::from_vec(vec![0xff]))
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(2));
    assert!(out.stdout.is_empty());
    assert!(!out.stderr.is_empty());
    assert!(!out.stderr.contains(&0xff));
}
