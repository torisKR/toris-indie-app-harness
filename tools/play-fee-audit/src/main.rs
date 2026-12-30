#![forbid(unsafe_code)]

use serde::Serialize;
use std::{
    collections::{BTreeMap, BTreeSet},
    env,
    ffi::{OsStr, OsString},
    fs::{self, File, Metadata},
    io::{self, Read, Write},
    mem,
    path::{Path, PathBuf},
    process::ExitCode,
};

const MAX_INPUT_BYTES: u64 = 1024 * 1024;
const MAX_DATA_ROWS: usize = 10_000;
const MAX_COLUMNS: usize = 128;
const MAX_FIELD_BYTES: usize = 4096;
const SCALE: i128 = 1_000_000;
const USAGE: &str = "usage: play-fee-audit summarize FILE [--json]";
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

type ParseResult<T> = Result<T, &'static str>;

fn parse_args(args: impl IntoIterator<Item = OsString>) -> ParseResult<(PathBuf, bool)> {
    let mut args = args.into_iter();
    if args.next().as_deref() != Some(OsStr::new("summarize")) {
        return Err(USAGE);
    }
    let path = args.next().ok_or(USAGE)?;
    if path.is_empty() || path.as_encoded_bytes().starts_with(b"-") {
        return Err(USAGE);
    }
    let json_mode = match args.next().as_deref() {
        None => false,
        Some(flag) if flag == OsStr::new("--json") => true,
        _ => return Err(USAGE),
    };
    if args.next().is_some() {
        return Err(USAGE);
    }
    Ok((PathBuf::from(path), json_mode))
}

fn regular_file(meta: &Metadata) -> bool {
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        // Treat other direct reparse points as unsupported as well as symlinks.
        if meta.file_attributes() & 0x400 != 0 {
            return false;
        }
    }
    meta.is_file() && !meta.file_type().is_symlink()
}

fn read_input(path: &Path) -> ParseResult<Vec<u8>> {
    let meta = fs::symlink_metadata(path).map_err(|_| "input file not accessible")?;
    if !regular_file(&meta) {
        return Err("input must be a regular file (not a symlink)");
    }
    if meta.len() > MAX_INPUT_BYTES {
        return Err("input byte limit exceeded");
    }
    // Stable caller-controlled local file only; this is not a filesystem
    // sandbox. Inspect the opened file and bound the read if it grows.
    let file = File::open(path).map_err(|_| "input file not accessible")?;
    let opened = file.metadata().map_err(|_| "input file not accessible")?;
    if !regular_file(&opened) {
        return Err("input must be a regular file (not a symlink)");
    }
    if opened.len() > MAX_INPUT_BYTES {
        return Err("input byte limit exceeded");
    }
    let mut data = Vec::new();
    file.take(MAX_INPUT_BYTES + 1)
        .read_to_end(&mut data)
        .map_err(|_| "input file read failed")?;
    if data.len() as u64 > MAX_INPUT_BYTES {
        return Err("input byte limit exceeded");
    }
    Ok(data)
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum CsvState {
    Start,
    Bare,
    Quoted,
    AfterQuote,
}

fn append_field_byte(field: &mut Vec<u8>, byte: u8) -> ParseResult<()> {
    if field.len() >= MAX_FIELD_BYTES {
        return Err("CSV field byte limit exceeded");
    }
    field.push(byte);
    Ok(())
}

fn finish_field(field: &mut Vec<u8>, record: &mut Vec<String>) -> ParseResult<()> {
    if record.len() >= MAX_COLUMNS {
        return Err("CSV column limit exceeded");
    }
    // The entire input is valid UTF-8; only ASCII syntax bytes were removed.
    let value = String::from_utf8(mem::take(field)).map_err(|_| "invalid UTF-8 CSV field")?;
    record.push(value);
    Ok(())
}

fn finish_record(
    field: &mut Vec<u8>,
    record: &mut Vec<String>,
    records: &mut Vec<Vec<String>>,
) -> ParseResult<()> {
    if records.len() > MAX_DATA_ROWS {
        return Err("CSV data row limit exceeded");
    }
    finish_field(field, record)?;
    records.push(mem::take(record));
    Ok(())
}

/// Strict CSV grammar. Delimited empty fields are meaningful; a completely
/// blank logical record is rejected. CRLF is preserved in quoted fields and
/// consumed as one terminator elsewhere. A bare CR is never accepted.
fn parse_csv(raw: &[u8]) -> ParseResult<Vec<Vec<String>>> {
    let text = std::str::from_utf8(raw)
        .map_err(|_| "invalid UTF-8 input; convert the CSV to UTF-8 first")?;
    let text = text.strip_prefix('\u{feff}').unwrap_or(text);
    if text
        .chars()
        .any(|ch| ch.is_control() && ch != '\r' && ch != '\n')
    {
        return Err("CSV control character not allowed; convert UTF-16 exports to UTF-8 first");
    }
    let bytes = text.as_bytes();
    let mut index = 0;
    let mut state = CsvState::Start;
    let mut field = Vec::new();
    let mut record = Vec::new();
    let mut records = Vec::new();
    let mut row_active = false;
    while index < bytes.len() {
        let byte = bytes[index];
        if byte == b'\r' || byte == b'\n' {
            if byte == b'\r' {
                if bytes.get(index + 1) != Some(&b'\n') {
                    return Err("CSV syntax: bare CR");
                }
                index += 1;
            }
            if state == CsvState::Quoted {
                if byte == b'\r' {
                    append_field_byte(&mut field, b'\r')?;
                }
                append_field_byte(&mut field, b'\n')?;
            } else {
                if !row_active {
                    return Err("CSV syntax: blank record");
                }
                finish_record(&mut field, &mut record, &mut records)?;
                state = CsvState::Start;
                row_active = false;
            }
        } else {
            row_active = true;
            match (state, byte) {
                (CsvState::Start, b'"') => state = CsvState::Quoted,
                (CsvState::Quoted, b'"') => state = CsvState::AfterQuote,
                (CsvState::AfterQuote, b'"') => {
                    append_field_byte(&mut field, b'"')?;
                    state = CsvState::Quoted;
                }
                (CsvState::Bare, b'"') => return Err("CSV syntax: misplaced quote"),
                (CsvState::Start | CsvState::Bare | CsvState::AfterQuote, b',') => {
                    finish_field(&mut field, &mut record)?;
                    state = CsvState::Start;
                }
                (CsvState::AfterQuote, _) => return Err("CSV syntax: data after closing quote"),
                (CsvState::Start | CsvState::Bare, _) => {
                    append_field_byte(&mut field, byte)?;
                    state = CsvState::Bare;
                }
                (CsvState::Quoted, _) => append_field_byte(&mut field, byte)?,
            }
        }
        index += 1;
    }
    if state == CsvState::Quoted {
        return Err("CSV syntax: unclosed quote");
    }
    if row_active {
        finish_record(&mut field, &mut record, &mut records)?;
    }
    if records.is_empty() {
        return Err("CSV header required");
    }
    Ok(records)
}

fn header_indices(header: &[String]) -> ParseResult<[usize; 9]> {
    let mut seen = BTreeSet::new();
    for name in header {
        if name.is_empty() || !seen.insert(name.as_str()) {
            return Err("CSV header names must be nonempty and unique");
        }
    }
    let mut indices = [0; HEADERS.len()];
    for (slot, required) in indices.iter_mut().zip(HEADERS) {
        *slot = header
            .iter()
            .position(|name| name == required)
            .ok_or("CSV header missing required column")?;
    }
    Ok(indices)
}

fn valid_package(value: &str) -> bool {
    value.len() <= 255
        && value.contains('.')
        && value.split('.').all(|part| {
            part.as_bytes().first().is_some_and(u8::is_ascii_alphabetic)
                && part.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
        })
}
fn valid_uppercase_code(value: &str, len: usize) -> bool {
    value.len() == len && value.bytes().all(|b| b.is_ascii_uppercase())
}
fn valid_group_id(value: &str) -> bool {
    value.len() <= 32 && value.bytes().all(|b| b.is_ascii_digit())
}
fn valid_type(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= 64
        && !value.starts_with(' ')
        && !value.ends_with(' ')
        && !value.contains("  ")
        && value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b" -_".contains(&b))
}
fn valid_fee_description(value: &str) -> bool {
    value.len() <= 64
        && value
            .bytes()
            .all(|b| b.is_ascii_uppercase() || b.is_ascii_digit() || b == b'_')
}
fn known_product(value: &str) -> bool {
    matches!(value, "Subscription" | "One-time product" | "Paid app")
}
fn known_transaction(value: &str) -> bool {
    matches!(
        value,
        "Charge"
            | "Google fee"
            | "Tax"
            | "Charge refund"
            | "Google fee refund"
            | "Charge rebill"
            | "Tax rebill"
            | "Google fee rebill"
            | "Adjustment"
    )
}
fn fee_transaction(value: &str) -> bool {
    matches!(
        value,
        "Google fee" | "Google fee refund" | "Google fee rebill"
    )
}
fn known_fee_description(value: &str) -> bool {
    matches!(
        value,
        "SUBSCRIPTIONS"
            | "NEW_INSTALL"
            | "EXTERNAL_WEB_LINK"
            | "APPS_GAMES_PROGRAM"
            | "APPS_GAMES_PROGRAM_NEW_INSTALL"
            | "MEDIA_PARTNERSHIPS"
    )
}

fn parse_amount(value: &str) -> ParseResult<i128> {
    const ERROR: &str = "invalid data field: Amount (Merchant Currency)";
    let negative = value.starts_with('-');
    let value = value.strip_prefix('-').unwrap_or(value);
    let (whole, fractional) = match value.split_once('.') {
        Some((whole, tail)) => (whole, Some(tail)),
        None => (value, None),
    };
    if whole.is_empty() || whole.len() > 18 || !whole.bytes().all(|b| b.is_ascii_digit()) {
        return Err(ERROR);
    }
    let whole = whole.parse::<i128>().map_err(|_| ERROR)?;
    let fractional = if let Some(tail) = fractional {
        if tail.is_empty() || tail.len() > 6 || !tail.bytes().all(|b| b.is_ascii_digit()) {
            return Err(ERROR);
        }
        tail.parse::<i128>().map_err(|_| ERROR)? * 10_i128.pow(6 - tail.len() as u32)
    } else {
        0
    };
    // Up to 18 integral and 6 fractional digits; no floating point, and the
    // bounded 10,000-row sum fits i128 with considerable headroom.
    let magnitude = whole * SCALE + fractional;
    Ok(if negative { -magnitude } else { magnitude })
}

fn format_amount(amount: i128) -> String {
    let magnitude = amount.unsigned_abs();
    let scale = SCALE as u128;
    let sign = if amount < 0 { "-" } else { "" };
    format!("{sign}{}.{:06}", magnitude / scale, magnitude % scale)
}

fn nullable(value: &str) -> Option<&str> {
    (!value.is_empty()).then_some(value)
}

/// Declaration order defines the deterministic lexical grouping key, with
/// absent values sorting before strings through Option's Ord implementation.
#[derive(Debug, PartialEq, Eq, PartialOrd, Ord, Serialize)]
struct GroupKey<'a> {
    package: &'a str,
    buyer_country: &'a str,
    product_type: &'a str,
    group_id: Option<&'a str>,
    first_usd_1m_eligible: &'static str,
    transaction_type: &'a str,
    fee_description: Option<&'a str>,
    merchant_currency: &'a str,
}

struct DataRow<'a> {
    key: GroupKey<'a>,
    amount: i128,
    review: bool,
    blank_fee_description: bool,
}

fn validate_row<'a>(row: &'a [String], indices: &[usize; 9]) -> ParseResult<DataRow<'a>> {
    let [package, country, product, group, eligible, txn, description, currency, amount] =
        indices.map(|index| row[index].as_str());
    if !valid_package(package) {
        return Err("invalid data field: Package ID");
    }
    if !valid_uppercase_code(country, 2) {
        return Err("invalid data field: Buyer Country");
    }
    if !valid_type(product) {
        return Err("invalid data field: Product Type");
    }
    if !valid_group_id(group) {
        return Err("invalid data field: Group ID");
    }
    let eligibility = match eligible {
        "" => "unknown",
        "Yes" => "yes",
        "No" => "no",
        _ => return Err("invalid data field: First USD 1M Eligible"),
    };
    if !valid_type(txn) {
        return Err("invalid data field: Transaction Type");
    }
    if !valid_fee_description(description) {
        return Err("invalid data field: Fee Description");
    }
    if !valid_uppercase_code(currency, 3) {
        return Err("invalid data field: Merchant Currency");
    }
    let amount = parse_amount(amount)?;
    let review = !known_product(product)
        || !known_transaction(txn)
        || (!description.is_empty() && !known_fee_description(description))
        || (group.is_empty() && eligibility != "unknown");
    Ok(DataRow {
        key: GroupKey {
            package,
            buyer_country: country,
            product_type: product,
            group_id: nullable(group),
            first_usd_1m_eligible: eligibility,
            transaction_type: txn,
            fee_description: nullable(description),
            merchant_currency: currency,
        },
        amount,
        review,
        blank_fee_description: description.is_empty() && fee_transaction(txn),
    })
}

#[derive(Default)]
struct Aggregate {
    row_count: usize,
    amount: i128,
    review_required: bool,
}

#[derive(Serialize)]
struct Group<'a> {
    #[serde(flatten)]
    key: GroupKey<'a>,
    row_count: usize,
    amount: String,
    review_required: bool,
}

#[derive(Serialize)]
struct Limitations {
    fee_rate: &'static str,
    eligibility: &'static str,
    install_cohort: &'static str,
    payout: &'static str,
    tax: &'static str,
    currency_conversion: &'static str,
}

impl Limitations {
    const fn not_evaluated() -> Self {
        Self {
            fee_rate: "not_evaluated",
            eligibility: "not_evaluated",
            install_cohort: "not_evaluated",
            payout: "not_evaluated",
            tax: "not_evaluated",
            currency_conversion: "not_evaluated",
        }
    }
}

#[derive(Serialize)]
struct Report<'a> {
    schema_version: u32,
    row_count: usize,
    review_row_count: usize,
    blank_fee_description_rows: usize,
    groups: Vec<Group<'a>>,
    limitations: Limitations,
}

fn summarize(records: &[Vec<String>]) -> Result<Report<'_>, String> {
    let (header, rows) = records.split_first().ok_or("CSV header required")?;
    let indices = header_indices(header)?;
    let mut groups = BTreeMap::<GroupKey<'_>, Aggregate>::new();
    let mut review_count = 0;
    let mut blank_fee_count = 0;
    for (i, row) in rows.iter().enumerate() {
        if row.len() != header.len() {
            return Err(format!("CSV record {} column count mismatch", i + 2));
        }
        let data = validate_row(row, &indices)
            .map_err(|error| format!("CSV record {}: {error}", i + 2))?;
        review_count += usize::from(data.review);
        blank_fee_count += usize::from(data.blank_fee_description);
        let group = groups.entry(data.key).or_default();
        group.row_count += 1;
        group.amount = group
            .amount
            .checked_add(data.amount)
            .ok_or("amount aggregation limit exceeded")?;
        group.review_required |= data.review;
    }
    let groups = groups
        .into_iter()
        .map(|(key, total)| Group {
            key,
            row_count: total.row_count,
            amount: format_amount(total.amount),
            review_required: total.review_required,
        })
        .collect();
    Ok(Report {
        schema_version: 1,
        row_count: rows.len(),
        review_row_count: review_count,
        blank_fee_description_rows: blank_fee_count,
        groups,
        limitations: Limitations::not_evaluated(),
    })
}

fn write_human(report: &Report<'_>, out: &mut impl Write) -> io::Result<()> {
    writeln!(
        out,
        "Play earnings fee-description audit (schema {}): {} rows, {} review rows, {} blank fee-description rows.",
        report.schema_version,
        report.row_count,
        report.review_row_count,
        report.blank_fee_description_rows
    )?;
    for group in &report.groups {
        let key = &group.key;
        writeln!(
            out,
            "{} | {} | {} | group_id={} | first_usd_1m_eligible={} | {} | fee_description={} | {} | rows={} | amount={} | review_required={}",
            key.package,
            key.buyer_country,
            key.product_type,
            key.group_id.unwrap_or("null"),
            key.first_usd_1m_eligible,
            key.transaction_type,
            key.fee_description.unwrap_or("null"),
            key.merchant_currency,
            group.row_count,
            group.amount,
            group.review_required
        )?;
    }
    writeln!(
        out,
        "Limitations: fee_rate=not_evaluated, eligibility=not_evaluated, install_cohort=not_evaluated, payout=not_evaluated, tax=not_evaluated, currency_conversion=not_evaluated"
    )
}

fn run() -> Result<u8, String> {
    let (path, json_mode) = parse_args(env::args_os().skip(1))?;
    let data = read_input(&path)?;
    let records = parse_csv(&data)?;
    let report = summarize(&records)?;
    let mut output = Vec::new();
    // All parsing and validation succeeds before stdout is touched.
    if json_mode {
        serde_json::to_writer(&mut output, &report).map_err(|_| "output serialization failed")?;
        output.push(b'\n');
    } else {
        write_human(&report, &mut output).map_err(|_| "output serialization failed")?;
    }
    io::stdout()
        .lock()
        .write_all(&output)
        .map_err(|_| "output write failed")?;
    Ok(u8::from(report.review_row_count != 0))
}

fn main() -> ExitCode {
    match run() {
        Ok(code) => ExitCode::from(code),
        Err(error) => {
            // Errors contain only stable categories, header names or logical
            // record numbers, never user paths, arbitrary values or raw rows.
            eprintln!("error: {error}");
            ExitCode::from(2)
        }
    }
}
