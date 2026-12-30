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
            let path = std::env::temp_dir().join(format!(
                "store-notice-audit-test-{}-{}.json",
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
    Command::new(env!("CARGO_BIN_EXE_store-notice-audit"))
}
fn invoke(data: &[u8], json_mode: bool) -> Output {
    let fixture = Fixture::new(data);
    let before = fs::metadata(&fixture.0).unwrap();
    let mut cmd = command();
    cmd.arg("summarize").arg(&fixture.0);
    if json_mode {
        cmd.arg("--json");
    }
    let out = cmd.output().unwrap();
    assert_eq!(fs::read(&fixture.0).unwrap(), data);
    assert_eq!(
        fs::metadata(&fixture.0).unwrap().modified().unwrap(),
        before.modified().unwrap()
    );
    out
}
fn play(id: &str, thread_id: &str, app_id: &str, kind: &str) -> Value {
    json!({"id":id,"thread_id":thread_id,"kind":kind,"app_id":app_id,"version":null,"submission_id":null})
}
fn ios(
    id: &str,
    thread_id: &str,
    app_id: &str,
    kind: &str,
    version: &str,
    submission_id: &str,
) -> Value {
    json!({"id":id,"thread_id":thread_id,"kind":kind,"app_id":app_id,"version":version,"submission_id":submission_id})
}
fn manifest(notices: Vec<Value>) -> Value {
    json!({"schema_version":1,"notices":notices})
}
fn basic() -> Value {
    play("msg-a", "thread-a", "com.example.game", "play_update_live")
}
fn approved() -> Value {
    ios(
        "msg-b",
        "thread-b",
        "1234",
        "ios_review_approved",
        "1.2.3",
        "submission-a",
    )
}
fn valid(notices: Vec<Value>) -> Value {
    let out = invoke(&serde_json::to_vec(&manifest(notices)).unwrap(), true);
    assert_eq!(
        out.status.code(),
        Some(0),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    assert!(out.stderr.is_empty());
    serde_json::from_slice(&out.stdout).unwrap()
}
fn invalid_raw(data: &[u8]) {
    let out = invoke(data, true);
    assert_eq!(out.status.code(), Some(2));
    assert!(
        out.stdout.is_empty(),
        "invalid input produced partial report"
    );
    assert!(
        !out.stderr.is_empty(),
        "invalid input needs safe diagnostic"
    );
}
fn invalid(v: Value) {
    invalid_raw(&serde_json::to_vec(&v).unwrap());
}

fn mixed() -> Vec<Value> {
    vec![
        play(
            "msg-d",
            "shared-thread",
            "com.example.z",
            "play_update_live",
        ),
        play(
            "msg-a",
            "shared-thread",
            "com.example.a",
            "play_update_live",
        ),
        play(
            "msg-c",
            "shared-thread",
            "com.example.m",
            "play_update_live",
        ),
        play(
            "msg-r",
            "shared-thread",
            "com.example.a",
            "play_rating_live",
        ),
        ios(
            "msg-i-1",
            "thread-2",
            "9002",
            "ios_review_issue",
            "1.0",
            "submission-z",
        ),
        ios(
            "msg-i-2",
            "thread-2",
            "9002",
            "ios_review_issue",
            "1.0",
            "submission-z",
        ),
        ios(
            "msg-ok",
            "thread-3",
            "9001",
            "ios_review_approved",
            "2.1",
            "submission-b",
        ),
        ios(
            "msg-i-3",
            "thread-4",
            "9001",
            "ios_review_issue",
            "1.2",
            "submission-a",
        ),
        ios(
            "msg-ok-2",
            "thread-5",
            "9002",
            "ios_review_approved",
            "1.0",
            "submission-z",
        ),
    ]
}

#[test]
fn mixed_notice_contract_exact() {
    let report = valid(mixed());
    assert_eq!(
        report,
        json!({
          "schema_version":1,
          "summary":{
            "unique_notices":9,
            "play_update_notices":3,
            "play_rating_notices":1,
            "ios_review_issue_notices":3,
            "ios_review_approval_notices":2,
            "distinct_ios_issue_submissions":2,
            "distinct_ios_approved_submissions":2
          },
          "play_apps":[
            {"app_id":"com.example.a","update_notices":1,"rating_notices":1},
            {"app_id":"com.example.m","update_notices":1,"rating_notices":0},
            {"app_id":"com.example.z","update_notices":1,"rating_notices":0}
          ],
          "ios_submissions":[
            {"app_id":"9001","version":"1.2","submission_id":"submission-a","issue_notices":1,"approval_notices":0},
            {"app_id":"9001","version":"2.1","submission_id":"submission-b","issue_notices":0,"approval_notices":1},
            {"app_id":"9002","version":"1.0","submission_id":"submission-z","issue_notices":2,"approval_notices":1}
          ],
          "limits":{
            "transfer_completion":"not_evaluated",
            "installed_version":"not_evaluated",
            "rollout":"not_evaluated",
            "ios_public":"not_evaluated",
            "review_reason":"not_evaluated"
          }
        })
    );
}

#[test]
fn one_thread_three_updates() {
    let report = valid(vec![
        play("a", "same", "com.example.a", "play_update_live"),
        play("b", "same", "com.example.b", "play_update_live"),
        play("c", "same", "com.example.c", "play_update_live"),
    ]);
    assert_eq!(report["summary"]["play_update_notices"], 3);
    assert_eq!(report["play_apps"].as_array().unwrap().len(), 3);
    assert_eq!(report["limits"]["transfer_completion"], "not_evaluated");
}

#[test]
fn same_app_distinct_ids_count_as_notices() {
    let report = valid(vec![
        basic(),
        play("msg-b", "thread-a", "com.example.game", "play_update_live"),
    ]);
    assert_eq!(report["summary"]["unique_notices"], 2);
    assert_eq!(report["play_apps"][0]["update_notices"], 2);
}

#[test]
fn ratings_only_do_not_prove_update() {
    let report = valid(vec![play(
        "a",
        "same",
        "com.example.game",
        "play_rating_live",
    )]);
    assert_eq!(report["summary"]["play_update_notices"], 0);
    assert_eq!(report["play_apps"][0]["update_notices"], 0);
    assert_eq!(report["play_apps"][0]["rating_notices"], 1);
}

#[test]
fn duplicate_message_replay_is_idempotent() {
    let mut events = mixed();
    let unique = valid(events.clone());
    events.extend(events.clone());
    assert_eq!(valid(events), unique);
}

#[test]
fn decoded_equivalent_replay_is_idempotent() {
    let raw = br#"{"schema_version":1,"notices":[{"id":"abc","thread_id":"t","kind":"play_update_live","app_id":"com.example.game","version":null,"submission_id":null},{"submission_id":null,"version":null,"app_id":"com.example.game","kind":"play_update_live","thread_id":"t","id":"\u0061bc"}]}"#;
    let output = invoke(raw, true);
    assert_eq!(output.status.code(), Some(0));
    let report: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(report["summary"]["unique_notices"], 1);
}

#[test]
fn duplicate_message_conflicts_on_thread_kind_or_app() {
    for (key, value) in [
        ("thread_id", json!("thread-b")),
        ("kind", json!("play_rating_live")),
        ("app_id", json!("com.example.other")),
    ] {
        let mut conflict = basic();
        conflict[key] = value;
        invalid(manifest(vec![basic(), conflict]));
    }
}

#[test]
fn duplicate_ios_message_conflicts_on_version_submission_or_kind() {
    for (key, value) in [
        ("version", json!("1.2.4")),
        ("submission_id", json!("submission-b")),
        ("kind", json!("ios_review_issue")),
    ] {
        let mut conflict = approved();
        conflict[key] = value;
        invalid(manifest(vec![approved(), conflict]));
    }
}

#[test]
fn duplicate_global_id_cannot_cross_platform() {
    let mut conflict = approved();
    conflict["id"] = basic()["id"].clone();
    invalid(manifest(vec![basic(), conflict]));
}

#[test]
fn same_ios_submission_multiple_notices_not_multiple_submissions() {
    let report = valid(vec![
        ios("a", "t1", "1234", "ios_review_issue", "2", "s1"),
        ios("b", "t2", "1234", "ios_review_issue", "2", "s1"),
        ios("c", "t1", "1234", "ios_review_approved", "2", "s1"),
        ios("d", "t3", "1234", "ios_review_approved", "2", "s1"),
    ]);
    assert_eq!(report["summary"]["ios_review_issue_notices"], 2);
    assert_eq!(report["summary"]["ios_review_approval_notices"], 2);
    assert_eq!(report["summary"]["distinct_ios_issue_submissions"], 1);
    assert_eq!(report["summary"]["distinct_ios_approved_submissions"], 1);
    assert_eq!(report["ios_submissions"].as_array().unwrap().len(), 1);
    assert_eq!(report["limits"]["ios_public"], "not_evaluated");
    assert_eq!(report["limits"]["review_reason"], "not_evaluated");
}

#[test]
fn submission_id_cross_app_conflict() {
    invalid(manifest(vec![
        approved(),
        ios(
            "other",
            "t2",
            "2345",
            "ios_review_issue",
            "1.2.3",
            "submission-a",
        ),
    ]));
}

#[test]
fn submission_id_cross_version_conflict() {
    invalid(manifest(vec![
        approved(),
        ios(
            "other",
            "t2",
            "1234",
            "ios_review_issue",
            "1.2.4",
            "submission-a",
        ),
    ]));
}

#[test]
fn ios_sort_is_lexical_not_numeric() {
    let report = valid(vec![
        ios("a", "t", "2", "ios_review_issue", "1", "a"),
        ios("b", "t", "10", "ios_review_issue", "2", "b"),
        ios("c", "t", "10", "ios_review_issue", "10", "c"),
        ios("d", "t", "10", "ios_review_issue", "10", "d"),
    ]);
    let items = report["ios_submissions"].as_array().unwrap();
    let ids: Vec<&str> = items
        .iter()
        .map(|i| i["submission_id"].as_str().unwrap())
        .collect();
    assert_eq!(ids, vec!["c", "d", "b", "a"]);
}

#[test]
fn report_permutation_is_byte_deterministic() {
    let mut notices = mixed();
    let first = invoke(
        &serde_json::to_vec(&manifest(notices.clone())).unwrap(),
        true,
    );
    notices.reverse();
    let second = invoke(&serde_json::to_vec(&manifest(notices)).unwrap(), true);
    assert_eq!(first.status.code(), Some(0));
    assert_eq!(second.status.code(), Some(0));
    assert_eq!(first.stdout, second.stdout);
    assert_eq!(first.stderr, second.stderr);
}

#[test]
fn fields_are_all_required_including_explicit_nulls() {
    for key in [
        "id",
        "thread_id",
        "kind",
        "app_id",
        "version",
        "submission_id",
    ] {
        for mut item in [basic(), approved()] {
            item.as_object_mut().unwrap().remove(key);
            invalid(manifest(vec![item]));
        }
    }
}

#[test]
fn missing_unknown_and_duplicate_root_fields_rejected() {
    for v in [
        json!({"notices":[basic()]}),
        json!({"schema_version":1}),
        json!({"schema_version":1,"notices":[basic()],"extra":0}),
    ] {
        invalid(v);
    }
    invalid_raw(br#"{"schema_version":1,"schema_version":1,"notices":[]}"#);
    invalid_raw(br#"{"schema_version":1,"notices":[],"notices":[]}"#);
}

#[test]
fn duplicate_notice_fields_rejected_even_when_values_equal() {
    let good = serde_json::to_string(&basic()).unwrap();
    for key in [
        "id",
        "thread_id",
        "kind",
        "app_id",
        "version",
        "submission_id",
    ] {
        let value = serde_json::to_string(&basic()[key]).unwrap();
        let doubled = format!(
            "{{\"schema_version\":1,\"notices\":[{{\"{key}\":{value},{}]}}",
            &good[1..]
        );
        invalid_raw(doubled.as_bytes());
    }
}

#[test]
fn unknown_notice_fields_rejected_without_echo() {
    let mut item = basic();
    item["SECRET_MARKER_FIXTURE_ONLY"] = json!("SECRET_MARKER_FIXTURE_ONLY");
    let out = invoke(&serde_json::to_vec(&manifest(vec![item])).unwrap(), true);
    assert_eq!(out.status.code(), Some(2));
    assert!(out.stdout.is_empty());
    assert!(!out.stderr.is_empty());
    assert!(!String::from_utf8_lossy(&out.stderr).contains("SECRET_MARKER_FIXTURE_ONLY"));
}

#[test]
fn positional_root_or_record_arrays_rejected() {
    invalid(json!([1, [basic()]]));
    let array_record = json!([
        "msg-a",
        "thread-a",
        "play_update_live",
        "com.example.game",
        null,
        null
    ]);
    invalid(manifest(vec![array_record.clone()]));
    invalid(manifest(vec![basic(), array_record]));
}
#[test]
fn tagged_enum_and_nonstring_kind_rejected() {
    for v in [
        json!({"play_update_live":null}),
        json!(["play_update_live"]),
        json!(1),
        json!(false),
        json!(null),
    ] {
        let mut item = basic();
        item["kind"] = v;
        invalid(manifest(vec![item]));
    }
}
#[test]
fn unknown_kind_rejected() {
    for kind in [
        "play_transfer_complete",
        "ios_public",
        "release",
        "play_update_LIVE",
        "SECRET_MARKER",
    ] {
        let mut item = basic();
        item["kind"] = json!(kind);
        let out = invoke(&serde_json::to_vec(&manifest(vec![item])).unwrap(), true);
        assert_eq!(out.status.code(), Some(2));
        assert!(out.stdout.is_empty());
        assert!(!out.stderr.is_empty());
        assert!(!String::from_utf8_lossy(&out.stderr).contains(kind));
    }
}

#[test]
fn schema_version_and_empty_input_invalid() {
    invalid(manifest(vec![]));
    for version in [
        json!(0),
        json!(2),
        json!("1"),
        json!(1.0),
        json!(true),
        json!(null),
    ] {
        invalid(json!({"schema_version":version,"notices":[basic()]}));
    }
    invalid(json!({"schema_version":1,"notices":{}}));
}

#[test]
fn invalid_json_and_trailing_tokens() {
    for raw in [
        b"".as_slice(),
        b"{",
        b"null",
        b"{} {}",
        b"\xff",
        b"{\"schema_version\":1,\"notices\":[],}",
    ] {
        invalid_raw(raw);
    }
}
#[test]
fn identifier_bounds_and_character_validation() {
    for field in ["id", "thread_id", "submission_id"] {
        for bad in [
            "",
            "-a",
            ".a",
            "_a",
            "a b",
            "a/b",
            "a\nb",
            "한글",
            &"x".repeat(129),
        ] {
            let mut item = approved();
            item[field] = json!(bad);
            invalid(manifest(vec![item]));
        }
        let mut item = approved();
        item[field] = json!(format!("A-0._{}", "z".repeat(123)));
        assert_eq!(valid(vec![item])["summary"]["unique_notices"], 1);
    }
}
#[test]
fn play_package_shape_and_bounds() {
    for bad in [
        "com",
        "com.example.",
        ".example",
        "com..example",
        "9org.example",
        "com._bad",
        "com.bad-name",
        "com.한글",
        "com. example",
        &format!("a.{}", "a".repeat(254)),
    ] {
        let mut item = basic();
        item["app_id"] = json!(bad);
        invalid(manifest(vec![item]));
    }
    let mut item = basic();
    item["app_id"] = json!(format!("a.{}", "a".repeat(253)));
    assert_eq!(valid(vec![item])["summary"]["unique_notices"], 1);
    assert_eq!(
        valid(vec![play("a", "t", "Com.Exam_ple.a1", "play_update_live")])["summary"]
            ["unique_notices"],
        1
    );
}
#[test]
fn apple_app_id_is_positive_decimal_canonical_and_bounded() {
    for bad in [
        "",
        "0",
        "00",
        "0123",
        "-1",
        "+1",
        "12.3",
        "123 ",
        "١٢٣",
        &"1".repeat(129),
    ] {
        let mut item = approved();
        item["app_id"] = json!(bad);
        invalid(manifest(vec![item]));
    }
    let mut item = approved();
    item["app_id"] = json!("1".repeat(128));
    assert_eq!(valid(vec![item])["summary"]["unique_notices"], 1);
}

#[test]
fn ios_version_shape_and_bounds() {
    for bad in [
        "",
        "1.",
        "1..2",
        ".1",
        "1.2.3.4",
        "v1",
        "1.0-beta",
        "1.2 ",
        "-1",
        "١.٢",
        &"1".repeat(129),
    ] {
        let mut item = approved();
        item["version"] = json!(bad);
        invalid(manifest(vec![item]));
    }
    for good in ["0", "1", "1.2", "1.2.3", "01.02", "0.0.0", &"1".repeat(128)] {
        let mut item = approved();
        item["version"] = json!(good);
        assert_eq!(valid(vec![item])["summary"]["unique_notices"], 1);
    }
}
#[test]
fn play_forbids_claimed_version_and_submission() {
    for key in ["version", "submission_id"] {
        for v in [json!("1"), json!(0), json!(""), json!({}), json!(false)] {
            let mut item = basic();
            item[key] = v;
            invalid(manifest(vec![item]));
        }
    }
}
#[test]
fn ios_requires_version_and_submission() {
    for key in ["version", "submission_id"] {
        for v in [json!(null), json!(1), json!(true), json!([]), json!({})] {
            let mut item = approved();
            item[key] = v;
            invalid(manifest(vec![item]));
        }
    }
}
#[test]
fn string_types_required_even_if_number_looks_valid() {
    for key in ["id", "thread_id", "app_id"] {
        let mut item = approved();
        item[key] = json!(1234);
        invalid(manifest(vec![item]));
    }
}

#[test]
fn input_byte_boundary_with_trailing_whitespace() {
    let mut bytes = serde_json::to_vec(&manifest(vec![basic()])).unwrap();
    bytes.resize(1024 * 1024, b' ');
    assert_eq!(invoke(&bytes, true).status.code(), Some(0));
    bytes.push(b' ');
    invalid_raw(&bytes);
}
#[test]
fn raw_event_count_boundary_even_when_replaying_duplicate() {
    let event = play("a", "t", "a.b", "play_rating_live");
    let bytes = serde_json::to_vec(&manifest(vec![event.clone(); 10000])).unwrap();
    assert!(
        bytes.len() <= 1024 * 1024,
        "fixture must stay under byte limit"
    );
    let out = invoke(&bytes, true);
    assert_eq!(out.status.code(), Some(0));
    let report: Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(report["summary"]["unique_notices"], 1);
    invalid(manifest(vec![event; 10001]));
}
#[test]
fn invalid_late_record_produces_no_partial_output() {
    let mut notices = mixed();
    notices.push(json!({}));
    invalid(manifest(notices));
}
#[test]
fn human_output_calls_these_notices_not_release_or_rejection_evidence() {
    let out = invoke(&serde_json::to_vec(&manifest(mixed())).unwrap(), false);
    assert_eq!(out.status.code(), Some(0));
    assert!(out.stderr.is_empty());
    let s = String::from_utf8(out.stdout).unwrap().to_lowercase();
    assert!(s.contains("notice"));
    assert!(s.contains("submission"));
    assert!(s.contains("not evaluated") || s.contains("not_evaluated"));
    assert!(s.contains("transfer"));
    assert!(s.contains("rollout"));
    assert!(!s.contains("3 releases"));
    assert!(!s.contains("3 rejections"));
}
#[test]
fn bad_cli_arguments_and_nonregular_file_rejected() {
    let fixture = Fixture::new(b"{}");
    let dir = fixture.0.parent().unwrap();
    for args in [
        vec![],
        vec!["summarize"],
        vec!["check", "FILE"],
        vec!["summarize", "--json", "FILE"],
        vec!["summarize", "-"],
    ] {
        let out = command().args(args).output().unwrap();
        assert_eq!(out.status.code(), Some(2));
        assert!(out.stdout.is_empty());
        assert!(!out.stderr.is_empty());
    }
    for flag in ["--wrong", "--json-too"] {
        let out = command()
            .arg("summarize")
            .arg(&fixture.0)
            .arg(flag)
            .output()
            .unwrap();
        assert_eq!(out.status.code(), Some(2));
        assert!(out.stdout.is_empty());
        assert!(!out.stderr.is_empty());
    }
    let extra = command()
        .arg("summarize")
        .arg(&fixture.0)
        .args(["--json", "--json"])
        .output()
        .unwrap();
    assert_eq!(extra.status.code(), Some(2));
    assert!(!extra.stderr.is_empty());
    let out = command()
        .arg("summarize")
        .arg(dir)
        .arg("--json")
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(2));
    assert!(out.stdout.is_empty());
    assert!(!out.stderr.is_empty());
}
#[test]
fn missing_file_diagnostic_does_not_echo_path() {
    let fixture = Fixture::new(b"{}");
    let path = fixture.0.with_extension("SECRET_MARKER_FIXTURE_ONLY");
    let out = command()
        .arg("summarize")
        .arg(path)
        .arg("--json")
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(2));
    assert!(out.stdout.is_empty());
    assert!(!out.stderr.is_empty());
    assert!(!String::from_utf8_lossy(&out.stderr).contains("SECRET_MARKER_FIXTURE_ONLY"));
}
#[cfg(unix)]
#[test]
fn direct_symlink_rejected() {
    let fixture = Fixture::new(&serde_json::to_vec(&manifest(vec![basic()])).unwrap());
    let link = fixture.0.with_extension("link");
    std::os::unix::fs::symlink(&fixture.0, &link).unwrap();
    let out = command()
        .arg("summarize")
        .arg(&link)
        .arg("--json")
        .output()
        .unwrap();
    fs::remove_file(link).unwrap();
    assert_eq!(out.status.code(), Some(2));
    assert!(out.stdout.is_empty());
    assert!(!out.stderr.is_empty());
}
