use serde_json::{json, Value};
use std::{
    fs::{self, OpenOptions},
    io::Write,
    path::PathBuf,
    process::{Command, Output},
    sync::atomic::{AtomicU64, Ordering},
};

const HEADERS: [&str; 9] = [
    "Package ID",
    "Buyer Country",
    "Product Type",
    "Group ID",
    "First USD 1M Eligible",
    "Transaction Type",
    "Fee Description",
    "Merchant Currency",
    "Amount (Merchant Currency)",
];
const NORMAL: [&str; 9] = [
    "com.example.app",
    "KR",
    "One-time product",
    "00012",
    "Yes",
    "Google fee",
    "APPS_GAMES_PROGRAM_NEW_INSTALL",
    "KRW",
    "-150.125",
];
static NEXT: AtomicU64 = AtomicU64::new(0);

struct Fixture(PathBuf);
impl Fixture {
    fn new(data: &[u8]) -> Self {
        loop {
            let path = std::env::temp_dir().join(format!(
                "play-fee-audit-test-{}-{}.csv",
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
    Command::new(env!("CARGO_BIN_EXE_play-fee-audit"))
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
fn report(data: &[u8], exit: i32) -> Value {
    let out = invoke(data, true);
    assert_eq!(
        out.status.code(),
        Some(exit),
        "stderr: {}",
        String::from_utf8_lossy(&out.stderr)
    );
    assert!(out.stderr.is_empty(), "{:?}", out.stderr);
    assert!(out.stdout.ends_with(b"\n"));
    serde_json::from_slice(&out.stdout).unwrap()
}
fn invalid(data: &[u8], marker: &str) {
    let out = invoke(data, true);
    assert_eq!(out.status.code(), Some(2));
    assert!(out.stdout.is_empty(), "{:?}", out.stdout);
    let stderr = String::from_utf8(out.stderr).unwrap();
    assert!(
        stderr.contains(marker),
        "expected {marker:?}, got {stderr:?}"
    );
    assert!(!stderr.contains("SECRET_FIXTURE_VALUE"));
}
fn csv(rows: &[&[&str]]) -> String {
    let mut data = HEADERS.join(",");
    for row in rows {
        data.push('\n');
        data.push_str(&row.join(","));
    }
    data.push('\n');
    data
}
fn one_field(index: usize, value: &str) -> String {
    let mut row = NORMAL;
    row[index] = value;
    csv(&[&row])
}
fn limits() -> Value {
    json!({
        "fee_rate":"not_evaluated",
        "eligibility":"not_evaluated",
        "install_cohort":"not_evaluated",
        "payout":"not_evaluated",
        "tax":"not_evaluated",
        "currency_conversion":"not_evaluated"
    })
}
fn row_group(amount: &str, rows: usize) -> Value {
    json!({
        "package":"com.example.app",
        "buyer_country":"KR",
        "product_type":"One-time product",
        "group_id":"00012",
        "first_usd_1m_eligible":"yes",
        "transaction_type":"Google fee",
        "fee_description":"APPS_GAMES_PROGRAM_NEW_INSTALL",
        "merchant_currency":"KRW",
        "row_count":rows,
        "amount":amount,
        "review_required":false
    })
}

#[test]
fn exact_json_signed_amount_and_new_known_label() {
    assert_eq!(
        report(csv(&[&NORMAL]).as_bytes(), 0),
        json!({
            "schema_version":1,"row_count":1,"review_row_count":0,
            "blank_fee_description_rows":0,"groups":[row_group("-150.125000",1)],
            "limitations":limits()
        })
    );
}
#[test]
fn repeated_rows_are_not_deduplicated() {
    let data = report(csv(&[&NORMAL, &NORMAL]).as_bytes(), 0);
    assert_eq!(data["groups"], json!([row_group("-300.250000", 2)]));
    assert_eq!(data["row_count"], 2);
}
#[test]
fn decimal_cancellation_is_exact_and_negative_zero_canonical() {
    let mut positive = NORMAL;
    positive[8] = "150.125";
    let mut zero = NORMAL;
    zero[8] = "-0.000000";
    let data = report(csv(&[&NORMAL, &positive, &zero]).as_bytes(), 0);
    assert_eq!(data["groups"][0]["amount"], "0.000000");
}
#[test]
fn six_decimal_and_big_integer_aggregation_are_lossless() {
    let mut row = NORMAL;
    row[8] = "999999999999999999.999999";
    let data = report(csv(&[&row, &row]).as_bytes(), 0);
    assert_eq!(data["groups"][0]["amount"], "1999999999999999999.999998");
}
#[test]
fn record_count_and_sums_are_separate_per_currency_type_and_group() {
    let mut charge = NORMAL;
    charge[5] = "Charge";
    charge[8] = "1000";
    let mut refund = NORMAL;
    refund[5] = "Google fee refund";
    refund[8] = "150.125";
    let mut dollars = NORMAL;
    dollars[7] = "USD";
    let mut other_group = NORMAL;
    other_group[3] = "00013";
    let data = report(
        csv(&[&refund, &dollars, &other_group, &NORMAL, &charge]).as_bytes(),
        0,
    );
    assert_eq!(data["groups"].as_array().unwrap().len(), 5);
    assert_eq!(data["groups"][0]["transaction_type"], "Charge");
    assert_eq!(data["groups"][1]["merchant_currency"], "KRW");
    assert_eq!(data["groups"][2]["merchant_currency"], "USD");
    assert_eq!(data["groups"][3]["transaction_type"], "Google fee refund");
    assert_eq!(data["groups"][4]["group_id"], "00013");
}
#[test]
fn nullable_dimensions_sort_before_strings_and_eligibility_lexically() {
    let mut absent = NORMAL;
    absent[3] = "";
    absent[4] = "";
    absent[6] = "";
    let mut no = NORMAL;
    no[4] = "No";
    let mut unknown = NORMAL;
    unknown[4] = "";
    let data = report(csv(&[&NORMAL, &no, &absent, &unknown]).as_bytes(), 0);
    let groups = &data["groups"];
    assert_eq!(groups[0]["group_id"], Value::Null);
    assert_eq!(groups[0]["fee_description"], Value::Null);
    assert_eq!(groups[1]["first_usd_1m_eligible"], "no");
    assert_eq!(groups[2]["first_usd_1m_eligible"], "unknown");
    assert_eq!(groups[3]["first_usd_1m_eligible"], "yes");
}
#[test]
fn unknown_fee_label_is_retained_and_flags_review_not_zero() {
    let data = report(one_field(6, "FUTURE_LABEL").as_bytes(), 1);
    assert_eq!(data["review_row_count"], 1);
    assert_eq!(data["groups"][0]["fee_description"], "FUTURE_LABEL");
    assert_eq!(data["groups"][0]["amount"], "-150.125000");
    assert_eq!(data["groups"][0]["review_required"], true);
}
#[test]
fn all_known_fee_labels_are_accepted() {
    let labels = [
        "SUBSCRIPTIONS",
        "NEW_INSTALL",
        "EXTERNAL_WEB_LINK",
        "APPS_GAMES_PROGRAM",
        "APPS_GAMES_PROGRAM_NEW_INSTALL",
        "MEDIA_PARTNERSHIPS",
    ];
    for label in labels {
        assert_eq!(
            report(one_field(6, label).as_bytes(), 0)["groups"][0]["fee_description"],
            label
        );
    }
}
#[test]
fn all_known_products_and_transaction_types_are_accepted() {
    for product in ["Subscription", "One-time product", "Paid app"] {
        assert_eq!(
            report(one_field(2, product).as_bytes(), 0)["groups"][0]["product_type"],
            product
        );
    }
    for txn in [
        "Charge",
        "Google fee",
        "Tax",
        "Charge refund",
        "Google fee refund",
        "Charge rebill",
        "Tax rebill",
        "Google fee rebill",
        "Adjustment",
    ] {
        assert_eq!(
            report(one_field(5, txn).as_bytes(), 0)["groups"][0]["transaction_type"],
            txn
        );
    }
}
#[test]
fn unknown_type_is_retained_and_reviewed() {
    for (index, field) in [(2, "product_type"), (5, "transaction_type")] {
        let data = report(one_field(index, "Future class_1").as_bytes(), 1);
        assert_eq!(data["groups"][0][field], "Future class_1");
        assert_eq!(data["review_row_count"], 1);
    }
}
#[test]
fn group_eligibility_review_counts_each_row_once_even_multiple_reasons() {
    let mut row = NORMAL;
    row[3] = "";
    row[4] = "No";
    row[2] = "Future";
    row[5] = "Future";
    row[6] = "FUTURE";
    let data = report(csv(&[&row, &row, &NORMAL]).as_bytes(), 1);
    assert_eq!(data["row_count"], 3);
    assert_eq!(data["review_row_count"], 2);
    assert_eq!(data["groups"][0]["row_count"], 2);
}
#[test]
fn blank_fee_label_is_counted_only_for_exact_fee_transaction_types() {
    let rows = [
        "Google fee",
        "Google fee refund",
        "Google fee rebill",
        "Tax",
        "Charge",
        "Adjustment",
    ];
    let records: Vec<_> = rows
        .iter()
        .map(|t| {
            let mut row = NORMAL;
            row[5] = t;
            row[6] = "";
            row
        })
        .collect();
    let refs: Vec<&[&str]> = records.iter().map(|r| r.as_slice()).collect();
    let data = report(csv(&refs).as_bytes(), 0);
    assert_eq!(data["blank_fee_description_rows"], 3);
    assert_eq!(data["review_row_count"], 0);
    assert!(data["groups"]
        .as_array()
        .unwrap()
        .iter()
        .all(|g| g["fee_description"].is_null()));
}
#[test]
fn header_only_and_no_final_newline_are_valid() {
    let data = report(HEADERS.join(",").as_bytes(), 0);
    assert_eq!(data["row_count"], 0);
    assert_eq!(data["groups"], json!([]));
    assert_eq!(
        report(csv(&[&NORMAL]).trim_end().as_bytes(), 0)["row_count"],
        1
    );
}
#[test]
fn columns_are_addressed_by_name_not_position_and_ignored_data_is_not_echoed() {
    let mut reversed_h = HEADERS;
    reversed_h.reverse();
    let mut reversed_v = NORMAL;
    reversed_v.reverse();
    let data = format!(
        "{},Private note\r\n{},\"SECRET_FIXTURE_VALUE, \"\"escaped\"\"\r\ncontinued\"\r\n",
        reversed_h.join(","),
        reversed_v.join(",")
    );
    let out = invoke(data.as_bytes(), true);
    assert_eq!(out.status.code(), Some(0));
    assert!(!String::from_utf8_lossy(&out.stdout).contains("SECRET_FIXTURE_VALUE"));
    assert_eq!(
        serde_json::from_slice::<Value>(&out.stdout).unwrap()["groups"],
        json!([row_group("-150.125000", 1)])
    );
}
#[test]
fn utf8_bom_and_quoted_required_fields_are_supported() {
    let quoted = NORMAL
        .iter()
        .map(|s| format!("\"{s}\""))
        .collect::<Vec<_>>()
        .join(",");
    let data = format!("\u{feff}{}\r\n{}\r\n", HEADERS.join(","), quoted);
    assert_eq!(
        report(data.as_bytes(), 0)["groups"],
        json!([row_group("-150.125000", 1)])
    );
}
#[test]
fn input_with_utf16_bom_provides_conversion_guidance() {
    invalid(&[0xff, 0xfe, b'A', 0], "UTF-8");
    invalid(&[0xfe, 0xff, 0, b'A'], "UTF-8");
}
#[test]
fn invalid_utf8_is_rejected() {
    invalid(&[0xff, 0x01], "UTF-8");
}
#[test]
fn disallowed_control_characters_are_rejected_even_in_ignored_columns() {
    for control in ["\0", "\x01", "\t", "\x7f", "\u{0085}"] {
        let data = format!(
            "{},Ignored\n{},\"SECRET_FIXTURE_VALUE{control}\"\n",
            HEADERS.join(","),
            NORMAL.join(",")
        );
        invalid(data.as_bytes(), "control character");
    }
}
#[test]
fn csv_grammar_rejects_bare_cr_bad_quotes_and_blank_records() {
    for suffix in ["\r", ",\"unfinished", "foo\"bar", "\"closed\"x", "\n\n"] {
        let data = format!("{}\n{}{}", HEADERS.join(","), NORMAL.join(","), suffix);
        invalid(data.as_bytes(), "CSV syntax");
    }
    let data = format!(
        "{},Ignored\n{},\"a\rb\"\n",
        HEADERS.join(","),
        NORMAL.join(",")
    );
    invalid(data.as_bytes(), "CSV syntax");
}
#[test]
fn empty_report_is_rejected() {
    invalid(b"", "CSV header");
    invalid(b"\xef\xbb\xbf", "CSV header");
}
#[test]
fn header_requires_case_exact_unique_nonempty_names() {
    for replacement in ["Buyer Country", "", "package id"] {
        let mut fields = HEADERS;
        fields[0] = replacement;
        invalid(fields.join(",").as_bytes(), "header");
    }
}
#[test]
fn row_width_must_match_even_if_ignored_columns() {
    let row = csv(&[&NORMAL]);
    invalid(
        format!("{},Ignored\n{}\n", HEADERS.join(","), NORMAL.join(",")).as_bytes(),
        "column count",
    );
    invalid(
        format!("{}\n{},extra\n", HEADERS.join(","), NORMAL.join(",")).as_bytes(),
        "column count",
    );
    assert!(!row.is_empty());
}
#[test]
fn column_limit_and_field_limit_are_enforced() {
    let extras = (0..120)
        .map(|i| format!("Extra{i}"))
        .collect::<Vec<_>>()
        .join(",");
    invalid(
        format!("{},{extras}", HEADERS.join(",")).as_bytes(),
        "column limit",
    );
    let data = format!(
        "{},Ignored\n{},{}\n",
        HEADERS.join(","),
        NORMAL.join(","),
        "a".repeat(4097)
    );
    invalid(data.as_bytes(), "field byte limit");
    let data = format!(
        "{},Ignored\n{},{}\n",
        HEADERS.join(","),
        NORMAL.join(","),
        "a".repeat(4096)
    );
    assert_eq!(report(data.as_bytes(), 0)["row_count"], 1);
}
#[test]
fn row_limit_counts_data_rows_excluding_header() {
    let row = "a.b,KR,Paid app,1,No,Charge,,KRW,1\n";
    let data = format!("{}\n{}", HEADERS.join(","), row.repeat(10_000));
    assert_eq!(report(data.as_bytes(), 0)["row_count"], 10_000);
    invalid(format!("{data}{row}").as_bytes(), "row limit");
}
#[test]
fn file_limit_is_enforced_before_parse() {
    invalid(&vec![b'a'; 1_048_577], "input byte limit");
}
#[test]
fn rejected_validation_values_are_not_printed() {
    for (index, values) in [
        (
            0,
            vec!["a", "1.a", "a..b", "a.b-", "a.한글", "SECRET_FIXTURE_VALUE"],
        ),
        (1, vec!["kr", "K", "KRR", "KR ", "1R"]),
        (
            2,
            vec!["", " Two", "Two ", "Two  class", "Two;class", "한글"],
        ),
        (3, vec!["1a", "-1", "+1", " 1", "한글"]),
        (4, vec!["yes", "No ", "unknown", "TRUE"]),
        (5, vec!["", " A", "A  B", "A!", "한글"]),
        (6, vec!["new_install", "A B", "=1", "한글"]),
        (7, vec!["krw", "KR", "KRWW", "KR1"]),
        (
            8,
            vec![
                "",
                "1.",
                "-.2",
                "+1",
                "1e3",
                "1.0000001",
                "1234567890123456789",
                " 5",
                "1_000",
                "-",
                "--1",
            ],
        ),
    ] {
        for val in values {
            invalid(one_field(index, val).as_bytes(), "invalid data field");
        }
    }
}
#[test]
fn maximum_accepted_field_lengths_and_leading_zero_group_are_preserved() {
    let package = format!("a.{}", "a".repeat(253));
    let group = "0".repeat(32);
    let product = "X".repeat(64);
    let fee = "F".repeat(64);
    let mut row = NORMAL;
    row[0] = &package;
    row[2] = &product;
    row[3] = &group;
    row[6] = &fee;
    let data = report(csv(&[&row]).as_bytes(), 1);
    assert_eq!(data["groups"][0]["package"], package);
    assert_eq!(data["groups"][0]["group_id"], group);
    assert_eq!(data["groups"][0]["product_type"], product);
    assert_eq!(data["groups"][0]["fee_description"], fee);
    for (i, value) in [
        (0, format!("{package}a")),
        (2, "X".repeat(65)),
        (3, "1".repeat(33)),
        (5, "X".repeat(65)),
        (6, "X".repeat(65)),
    ] {
        invalid(one_field(i, &value).as_bytes(), "invalid data field");
    }
}
#[test]
fn ordering_and_output_are_deterministic_under_row_permutation() {
    let mut other = NORMAL;
    other[2] = "Paid app";
    other[8] = "12.34";
    let a = invoke(csv(&[&NORMAL, &other, &NORMAL]).as_bytes(), true);
    let b = invoke(csv(&[&other, &NORMAL, &NORMAL]).as_bytes(), true);
    assert_eq!(a.status.code(), Some(0));
    assert_eq!(a.stdout, b.stdout);
}
#[test]
fn human_mode_contains_aggregates_and_safe_limitations() {
    let out = invoke(csv(&[&NORMAL]).as_bytes(), false);
    assert_eq!(out.status.code(), Some(0));
    let msg = String::from_utf8(out.stdout).unwrap();
    for word in [
        "com.example.app",
        "KRW",
        "Google fee",
        "-150.125000",
        "APPS_GAMES_PROGRAM_NEW_INSTALL",
        "not_evaluated",
    ] {
        assert!(msg.contains(word), "{msg}");
    }
}
#[test]
fn cli_usage_is_sanitized_and_invalid_flags_are_rejected() {
    for args in [
        vec![],
        vec!["summary", "SECRET_FIXTURE_VALUE"],
        vec!["summarize"],
        vec!["summarize", "--json"],
        vec!["summarize", "fake", "--bad"],
    ] {
        let out = command().args(args).output().unwrap();
        assert_eq!(out.status.code(), Some(2));
        assert!(out.stdout.is_empty());
        let stderr = String::from_utf8(out.stderr).unwrap();
        assert!(stderr.contains("usage: play-fee-audit summarize FILE [--json]"));
        assert!(!stderr.contains("SECRET_FIXTURE_VALUE"));
    }
}
#[test]
fn directories_and_nonexistent_files_are_rejected() {
    let fixture = Fixture::new(b"synthetic");
    let no_file = fixture.0.with_extension("not-created");
    let out = command()
        .arg("summarize")
        .arg(&no_file)
        .arg("--json")
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(2));
    assert!(out.stdout.is_empty());
    assert!(String::from_utf8_lossy(&out.stderr).contains("input file not accessible"));
    let out = command()
        .arg("summarize")
        .arg(std::env::temp_dir())
        .arg("--json")
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(2));
    assert!(out.stdout.is_empty());
    assert!(String::from_utf8_lossy(&out.stderr).contains("regular file"));
}
#[cfg(unix)]
#[test]
fn direct_symlinks_are_rejected_without_reading_target() {
    use std::os::unix::fs::symlink;
    let target = Fixture::new(csv(&[&NORMAL]).as_bytes());
    let link = target.0.with_extension("link");
    symlink(&target.0, &link).unwrap();
    let guard = Fixture(link);
    let out = command()
        .arg("summarize")
        .arg(&guard.0)
        .arg("--json")
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(2));
    assert!(out.stdout.is_empty());
    assert!(String::from_utf8_lossy(&out.stderr).contains("regular file"));
}

#[test]
fn input_with_bomless_utf16_header_has_conversion_guidance() {
    let header = HEADERS.join(",");
    let le: Vec<u8> = header.encode_utf16().flat_map(u16::to_le_bytes).collect();
    let be: Vec<u8> = header.encode_utf16().flat_map(u16::to_be_bytes).collect();
    invalid(&le, "UTF-8");
    invalid(&be, "UTF-8");
}
