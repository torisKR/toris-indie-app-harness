#![forbid(unsafe_code)]

use serde::{
    de::{value::MapAccessDeserializer, MapAccess, Visitor},
    Deserialize, Deserializer, Serialize,
};
use std::{
    collections::{BTreeMap, BTreeSet},
    env,
    ffi::OsString,
    fmt,
    fs::{self, Metadata, OpenOptions},
    io::{self, Read, Write},
    marker::PhantomData,
    path::{Path, PathBuf},
    process::ExitCode,
};

const INPUT_LIMIT: u64 = 4 * 1024 * 1024;
const REQUIRED_LIMIT: usize = 256;
const OBSERVED_LIMIT: usize = 10_000;
const NAME_LIMIT: usize = 200;
const USAGE: &str = "usage: ci-head-audit check FILE [--json]";

type AuditResult<T> = Result<T, &'static str>;

// Serde's derived struct parser can accept positional arrays as well as maps.
// Insist on an object before delegating to the field parser (which rejects
// missing, duplicate, and unknown fields).
struct Object<T>(T);

impl<'de, T: Deserialize<'de>> Deserialize<'de> for Object<T> {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct ObjectVisitor<T>(PhantomData<T>);
        impl<'de, T: Deserialize<'de>> Visitor<'de> for ObjectVisitor<T> {
            type Value = Object<T>;

            fn expecting(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
                formatter.write_str("a JSON object")
            }

            fn visit_map<A: MapAccess<'de>>(self, map: A) -> Result<Self::Value, A::Error> {
                T::deserialize(MapAccessDeserializer::new(map)).map(Object)
            }
        }
        deserializer.deserialize_map(ObjectVisitor(PhantomData))
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Snapshot {
    schema_version: u64,
    head_sha: String,
    snapshot_complete: bool,
    required: Vec<Object<RequiredCheck>>,
    observed: Vec<Object<Observation>>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RequiredCheck {
    name: String,
    app_id: u64,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Observation {
    check_run_id: u64,
    name: String,
    app_id: u64,
    head_sha: String,
    status: String,
    // A bare Option would deserialize both an absent field and null as None.
    // The custom deserializer makes the key mandatory, yet allows explicit null.
    #[serde(deserialize_with = "explicit_nullable_string")]
    conclusion: Option<String>,
}

fn explicit_nullable_string<'de, D: Deserializer<'de>>(
    deserializer: D,
) -> Result<Option<String>, D::Error> {
    Option::<String>::deserialize(deserializer)
}

fn valid_sha(value: &str) -> bool {
    value.len() == 40
        && value
            .bytes()
            .all(|byte| byte.is_ascii_digit() || matches!(byte, b'a'..=b'f'))
        && value.bytes().any(|byte| byte != b'0')
}

fn display_control(character: char) -> bool {
    character.is_control()
        || matches!(
            character,
            '\u{00ad}'
                | '\u{034f}'
                | '\u{061c}'
                | '\u{180e}'
                | '\u{200b}'..='\u{200f}'
                | '\u{2028}'..='\u{202e}'
                | '\u{2060}'..='\u{206f}'
                | '\u{feff}'
                | '\u{fff9}'..='\u{fffb}'
                | '\u{e0001}'
                | '\u{e0020}'..='\u{e007f}'
        )
}

fn valid_name(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= NAME_LIMIT
        && value.trim() == value
        && !value.chars().any(display_control)
}

fn valid_conclusion(status: &str, conclusion: Option<&str>) -> bool {
    match status {
        "completed" => matches!(
            conclusion,
            Some(
                "success"
                    | "failure"
                    | "neutral"
                    | "cancelled"
                    | "skipped"
                    | "timed_out"
                    | "action_required"
                    | "stale"
                    | "startup_failure"
            )
        ),
        "queued" | "in_progress" | "waiting" | "requested" | "pending" => conclusion.is_none(),
        _ => false,
    }
}

fn parse_snapshot(bytes: &[u8]) -> AuditResult<Snapshot> {
    // The explicit UTF-8 check covers the entire document, not only fields
    // the JSON parser happens to materialize.
    std::str::from_utf8(bytes).map_err(|_| "input is not valid UTF-8")?;
    let Object(snapshot) =
        serde_json::from_slice::<Object<Snapshot>>(bytes).map_err(|_| "invalid snapshot schema")?;
    if snapshot.schema_version != 1
        || !valid_sha(&snapshot.head_sha)
        || snapshot.required.is_empty()
        || snapshot.required.len() > REQUIRED_LIMIT
        || snapshot.observed.len() > OBSERVED_LIMIT
    {
        return Err("invalid snapshot version, head SHA or record count");
    }
    Ok(snapshot)
}

#[derive(Clone, Copy)]
enum Evidence {
    Missing,
    Single(bool),
    Ambiguous,
}

impl Evidence {
    fn add(self, success: bool) -> Self {
        match self {
            Self::Missing => Self::Single(success),
            Self::Single(_) | Self::Ambiguous => Self::Ambiguous,
        }
    }

    fn verdict(self) -> Verdict {
        match self {
            Self::Missing => Verdict::Missing,
            Self::Single(true) => Verdict::Pass,
            Self::Single(false) => Verdict::NotSuccess,
            Self::Ambiguous => Verdict::Ambiguous,
        }
    }
}

#[derive(Clone, Copy, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
enum Verdict {
    Pass,
    Missing,
    Ambiguous,
    NotSuccess,
}

impl Verdict {
    fn label(self) -> &'static str {
        match self {
            Self::Pass => "pass",
            Self::Missing => "missing",
            Self::Ambiguous => "ambiguous",
            Self::NotSuccess => "not_success",
        }
    }
}

#[derive(Serialize)]
struct CheckReport<'a> {
    name: &'a str,
    app_id: u64,
    verdict: Verdict,
}

#[derive(Serialize)]
struct Report<'a> {
    status: &'static str,
    head_sha: &'a str,
    checks: Vec<CheckReport<'a>>,
    snapshot_complete: bool,
}

fn audit(snapshot: &Snapshot) -> AuditResult<Report<'_>> {
    // Index only the expected identity pairs; this keeps comparison work
    // bounded and never treats unrelated checks as evidence.
    let mut evidence: BTreeMap<(&str, u64), Evidence> = BTreeMap::new();
    for Object(required) in &snapshot.required {
        if required.app_id == 0 || !valid_name(&required.name) {
            return Err("invalid required check");
        }
        if evidence
            .insert((&required.name, required.app_id), Evidence::Missing)
            .is_some()
        {
            return Err("duplicate required check identity");
        }
    }

    let mut seen_ids = BTreeSet::new();
    for Object(observation) in &snapshot.observed {
        // Validate every record before ignoring unrelated names, apps, or
        // commits. Invalid extra records cannot be dismissed as irrelevant.
        if observation.check_run_id == 0
            || observation.app_id == 0
            || !valid_name(&observation.name)
            || !valid_sha(&observation.head_sha)
            || !valid_conclusion(&observation.status, observation.conclusion.as_deref())
        {
            return Err("invalid observed check");
        }
        if !seen_ids.insert(observation.check_run_id) {
            return Err("duplicate check run id");
        }
        if observation.head_sha != snapshot.head_sha {
            continue;
        }
        if let Some(current) = evidence.get_mut(&(observation.name.as_str(), observation.app_id)) {
            let success = observation.status == "completed"
                && observation.conclusion.as_deref() == Some("success");
            *current = current.add(success);
        }
    }

    // Render reports in the reviewed declaration order, not provider order
    // or lexical index order.
    let checks: Vec<_> = snapshot
        .required
        .iter()
        .map(|Object(required)| CheckReport {
            name: &required.name,
            app_id: required.app_id,
            verdict: evidence
                .get(&(required.name.as_str(), required.app_id))
                .copied()
                .unwrap_or(Evidence::Missing)
                .verdict(),
        })
        .collect();
    let passed =
        snapshot.snapshot_complete && checks.iter().all(|check| check.verdict == Verdict::Pass);
    Ok(Report {
        status: if passed { "pass" } else { "blocked" },
        head_sha: &snapshot.head_sha,
        checks,
        snapshot_complete: snapshot.snapshot_complete,
    })
}

struct Args {
    path: PathBuf,
    json: bool,
}

fn parse_args(mut args: impl Iterator<Item = OsString>) -> AuditResult<Args> {
    if args.next().as_deref() != Some("check".as_ref()) {
        return Err(USAGE);
    }
    let path = args.next().ok_or(USAGE)?;
    let json = match args.next() {
        None => false,
        Some(flag) if flag == "--json" => true,
        Some(_) => return Err(USAGE),
    };
    if args.next().is_some() {
        return Err(USAGE);
    }
    Ok(Args {
        path: PathBuf::from(path),
        json,
    })
}

fn regular_file(metadata: &Metadata) -> bool {
    if !metadata.file_type().is_file() {
        return false;
    }
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        // FILE_ATTRIBUTE_REPARSE_POINT: do not accept direct link-like input.
        if metadata.file_attributes() & 0x400 != 0 {
            return false;
        }
    }
    true
}

fn read_input(path: &Path) -> AuditResult<Vec<u8>> {
    let metadata = fs::symlink_metadata(path).map_err(|_| "input file not accessible")?;
    if !regular_file(&metadata) {
        return Err("input must be a direct regular file");
    }
    if metadata.len() > INPUT_LIMIT {
        return Err("input exceeds 4 MiB limit");
    }

    let mut options = OpenOptions::new();
    options.read(true);
    // Refuse a raced final-component symlink and avoid blocking if that
    // component becomes a FIFO between metadata inspection and open.
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK);
    }
    #[cfg(windows)]
    {
        use std::os::windows::fs::OpenOptionsExt;
        // FILE_FLAG_OPEN_REPARSE_POINT: inspect a raced final component
        // itself rather than transparently following its reparse point.
        options.custom_flags(0x00200000);
    }

    // These checks do not turn the path into a sandbox or authenticate
    // the bytes. The caller must supply a stable, trusted fixture.
    let file = options.open(path).map_err(|_| "cannot open input file")?;
    let opened = file.metadata().map_err(|_| "cannot inspect input file")?;
    if !regular_file(&opened) {
        return Err("input must be a regular file");
    }
    if opened.len() > INPUT_LIMIT {
        return Err("input exceeds 4 MiB limit");
    }
    let mut bytes = Vec::new();
    file.take(INPUT_LIMIT + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| "cannot read input file")?;
    if bytes.len() as u64 > INPUT_LIMIT {
        return Err("input exceeds 4 MiB limit");
    }
    Ok(bytes)
}

fn write_human(mut out: impl Write, report: &Report) -> io::Result<()> {
    writeln!(
        out,
        "Local normalized check evidence only; no live CI or merge authorization."
    )?;
    writeln!(
        out,
        "Status: {} | PR head: {} | Snapshot completeness asserted: {}",
        report.status, report.head_sha, report.snapshot_complete
    )?;
    for check in &report.checks {
        writeln!(
            out,
            "{} - app_id={} name={:?}",
            check.verdict.label(),
            check.app_id,
            check.name
        )?;
    }
    out.flush()
}

fn run() -> AuditResult<u8> {
    let args = parse_args(env::args_os().skip(1))?;
    let bytes = read_input(&args.path)?;
    let snapshot = parse_snapshot(&bytes)?;
    let report = audit(&snapshot)?;
    let mut stdout = io::stdout().lock();
    if args.json {
        let mut encoded = serde_json::to_vec(&report).map_err(|_| "cannot encode report")?;
        encoded.push(b'\n');
        stdout
            .write_all(&encoded)
            .and_then(|_| stdout.flush())
            .map_err(|_| "cannot write report")?;
    } else {
        write_human(&mut stdout, &report).map_err(|_| "cannot write report")?;
    }
    Ok(if report.status == "pass" { 0 } else { 1 })
}

fn main() -> ExitCode {
    match run() {
        Ok(code) => ExitCode::from(code),
        Err(reason) => {
            // Keep errors static: never leak input bodies, observed names,
            // or unrelated metadata through diagnostic text.
            let _ = writeln!(io::stderr().lock(), "ci-head-audit: {reason}");
            ExitCode::from(2)
        }
    }
}
