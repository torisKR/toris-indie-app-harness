#![forbid(unsafe_code)]

use serde::{
    de::{
        value::{MapAccessDeserializer, StrDeserializer},
        MapAccess, Visitor,
    },
    Deserialize, Deserializer, Serialize,
};
use std::{
    collections::{btree_map::Entry, BTreeMap, BTreeSet},
    env,
    ffi::{OsStr, OsString},
    fmt,
    fs::{self, File, Metadata},
    io::{self, Read, Write},
    marker::PhantomData,
    path::{Path, PathBuf},
    process::ExitCode,
};

const MAX_INPUT_BYTES: u64 = 1024 * 1024;
const MAX_EVENTS: usize = 10_000;
const MAX_IDENTIFIER_BYTES: usize = 128;
const MAX_PACKAGE_BYTES: usize = 255;
const USAGE: &str = "usage: play-transfer-audit check FILE [--json]";
type AuditResult<T> = Result<T, &'static str>;

#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq, PartialOrd, Ord)]
#[serde(rename_all = "snake_case")]
enum Kind {
    Requested,
    Accepted,
    Completed,
    TargetOwnership,
    TestGroups,
    LinkedServices,
    Billing,
    AdIntegrations,
    SettlementRecords,
    LegacyOrders,
}

const REQUIRED_CHECKS: [Kind; 7] = [
    Kind::TargetOwnership,
    Kind::TestGroups,
    Kind::LinkedServices,
    Kind::Billing,
    Kind::AdIntegrations,
    Kind::SettlementRecords,
    Kind::LegacyOrders,
];

impl Kind {
    fn label(self) -> &'static str {
        match self {
            Self::Requested => "requested",
            Self::Accepted => "accepted",
            Self::Completed => "completed",
            Self::TargetOwnership => "target_ownership",
            Self::TestGroups => "test_groups",
            Self::LinkedServices => "linked_services",
            Self::Billing => "billing",
            Self::AdIntegrations => "ad_integrations",
            Self::SettlementRecords => "settlement_records",
            Self::LegacyOrders => "legacy_orders",
        }
    }
}

// Serde-derived structs accept positional sequences in addition to maps.
// Explicitly request map deserialization for every record: the derived
// parser still rejects missing, duplicate and unknown fields.
#[derive(Debug)]
struct Object<T>(T);

impl<'de, T: Deserialize<'de>> Deserialize<'de> for Object<T> {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct MapOnly<T>(PhantomData<T>);
        impl<'de, T: Deserialize<'de>> Visitor<'de> for MapOnly<T> {
            type Value = Object<T>;

            fn expecting(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
                formatter.write_str("a JSON object")
            }

            fn visit_map<A: MapAccess<'de>>(self, map: A) -> Result<Self::Value, A::Error> {
                T::deserialize(MapAccessDeserializer::new(map)).map(Object)
            }
        }
        deserializer.deserialize_map(MapOnly(PhantomData))
    }
}

// Deriving Deserialize for a unit enum also accepts externally tagged
// objects such as {"requested": null}. Accept only string tokens.
fn deserialize_kind<'de, D: Deserializer<'de>>(deserializer: D) -> Result<Kind, D::Error> {
    let value = String::deserialize(deserializer)?;
    Kind::deserialize(StrDeserializer::<D::Error>::new(&value))
}

#[derive(Debug, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Event {
    id: String,
    batch_id: String,
    package: String,
    #[serde(deserialize_with = "deserialize_kind")]
    kind: Kind,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    schema_version: u32,
    events: Vec<Object<Event>>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Phase {
    Requested,
    Accepted,
    Completed,
}

#[derive(Debug)]
struct Transfer {
    phase: Phase,
    checks: BTreeSet<Kind>,
}

impl Transfer {
    fn requested() -> Self {
        Self {
            phase: Phase::Requested,
            checks: BTreeSet::new(),
        }
    }

    fn apply(&mut self, kind: Kind) -> AuditResult<()> {
        match (self.phase, kind) {
            (Phase::Requested, Kind::Accepted) => self.phase = Phase::Accepted,
            (Phase::Accepted, Kind::Completed) => self.phase = Phase::Completed,
            (Phase::Completed, kind) if REQUIRED_CHECKS.contains(&kind) => {
                self.checks.insert(kind);
            }
            _ => return Err("invalid lifecycle sequence"),
        }
        Ok(())
    }

    fn summarize<'a>(self, batch_id: &'a str, package: &'a str) -> TransferSummary<'a> {
        let missing_checks: Vec<Kind> = REQUIRED_CHECKS
            .iter()
            .copied()
            .filter(|check| !self.checks.contains(check))
            .collect();
        let state = match self.phase {
            Phase::Requested => State::Requested,
            Phase::Accepted => State::Accepted,
            Phase::Completed if missing_checks.is_empty() => State::Verified,
            Phase::Completed => State::Completed,
        };
        TransferSummary {
            batch_id,
            package,
            state,
            missing_checks,
        }
    }
}

#[derive(Clone, Copy, Debug, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
enum State {
    Requested,
    Accepted,
    Completed,
    Verified,
}

impl State {
    fn label(self) -> &'static str {
        match self {
            Self::Requested => "requested",
            Self::Accepted => "accepted",
            Self::Completed => "completed",
            Self::Verified => "verified",
        }
    }
}

#[derive(Debug, Serialize)]
struct TransferSummary<'a> {
    batch_id: &'a str,
    package: &'a str,
    state: State,
    missing_checks: Vec<Kind>,
}

#[derive(Debug, Serialize)]
struct Report<'a> {
    schema_version: u32,
    transfers: Vec<TransferSummary<'a>>,
}

fn parse_args(args: impl IntoIterator<Item = OsString>) -> AuditResult<(PathBuf, bool)> {
    let mut args = args.into_iter();
    if args.next().as_deref() != Some(OsStr::new("check")) {
        return Err(USAGE);
    }
    let file = args.next().ok_or(USAGE)?;
    if file.is_empty() || file.as_encoded_bytes().starts_with(b"-") {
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
    Ok((PathBuf::from(file), json_mode))
}

fn is_regular_file(meta: &Metadata) -> bool {
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        // Reject direct reparse points even where is_file() may report true.
        if meta.file_attributes() & 0x400 != 0 {
            return false;
        }
    }
    meta.is_file() && !meta.file_type().is_symlink()
}

fn read_input(path: &Path) -> AuditResult<Vec<u8>> {
    let meta = fs::symlink_metadata(path).map_err(|_| "input file not accessible")?;
    if !is_regular_file(&meta) {
        return Err("input must be a regular file (not a symlink)");
    }
    if meta.len() > MAX_INPUT_BYTES {
        return Err("input byte limit exceeded");
    }
    // This tool expects a stable local file supplied by the caller. Pre-open
    // and handle checks reject ordinary special files, not hostile filesystem
    // races. The handle read is capped even if the file grows.
    let file = File::open(path).map_err(|_| "input file not accessible")?;
    let opened_meta = file.metadata().map_err(|_| "input file not accessible")?;
    if !is_regular_file(&opened_meta) {
        return Err("input must be a regular file (not a symlink)");
    }
    if opened_meta.len() > MAX_INPUT_BYTES {
        return Err("input byte limit exceeded");
    }
    let mut bytes = Vec::new();
    file.take(MAX_INPUT_BYTES + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| "input file read failed")?;
    if bytes.len() as u64 > MAX_INPUT_BYTES {
        return Err("input byte limit exceeded");
    }
    Ok(bytes)
}

fn parse_manifest(bytes: &[u8]) -> AuditResult<Manifest> {
    // Never print the parser's raw diagnostics; unknown key and enum values
    // may contain sensitive content supplied by the caller.
    let Object(manifest): Object<Manifest> =
        serde_json::from_slice(bytes).map_err(|_| "invalid JSON schema")?;
    if manifest.schema_version != 1 {
        return Err("unsupported schema version");
    }
    if manifest.events.is_empty() || manifest.events.len() > MAX_EVENTS {
        return Err("event count must be between 1 and 10000");
    }
    Ok(manifest)
}

fn valid_identifier(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= MAX_IDENTIFIER_BYTES
        && s.as_bytes()[0].is_ascii_alphanumeric()
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
}

fn valid_package(s: &str) -> bool {
    if s.len() > MAX_PACKAGE_BYTES || !s.contains('.') {
        return false;
    }
    s.split('.').all(|segment| {
        !segment.is_empty()
            && segment.as_bytes()[0].is_ascii_alphabetic()
            && segment
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b == b'_')
    })
}

fn audit(manifest: &Manifest) -> AuditResult<Report<'_>> {
    let mut seen_ids: BTreeMap<&str, &Event> = BTreeMap::new();
    let mut transfers: BTreeMap<(&str, &str), Transfer> = BTreeMap::new();
    for Object(event) in &manifest.events {
        if !valid_identifier(&event.id) || !valid_identifier(&event.batch_id) {
            return Err("invalid identifier");
        }
        if !valid_package(&event.package) {
            return Err("invalid package");
        }
        match seen_ids.entry(&event.id) {
            Entry::Vacant(entry) => {
                entry.insert(event);
            }
            Entry::Occupied(entry) if *entry.get() == event => continue,
            Entry::Occupied(_) => return Err("conflicting event id"),
        }
        // A separate record for each precisely matched batch and package.
        match transfers.entry((&event.batch_id, &event.package)) {
            Entry::Vacant(entry) if event.kind == Kind::Requested => {
                entry.insert(Transfer::requested());
            }
            Entry::Vacant(_) => return Err("invalid lifecycle sequence"),
            Entry::Occupied(mut entry) => entry.get_mut().apply(event.kind)?,
        }
    }
    let transfers = transfers
        .into_iter()
        .map(|((batch_id, package), transfer)| transfer.summarize(batch_id, package))
        .collect();
    Ok(Report {
        schema_version: 1,
        transfers,
    })
}

fn write_report(report: &Report<'_>, json_mode: bool, mut out: impl Write) -> AuditResult<()> {
    if json_mode {
        serde_json::to_writer(&mut out, report).map_err(|_| "output write failed")?;
        writeln!(out).map_err(|_| "output write failed")?;
    } else {
        writeln!(
            out,
            "Play transfer audit (local attestations, not live Google verification)"
        )
        .map_err(|_| "output write failed")?;
        for transfer in &report.transfers {
            let missing = if transfer.missing_checks.is_empty() {
                "none".to_string()
            } else {
                transfer
                    .missing_checks
                    .iter()
                    .map(|check| check.label())
                    .collect::<Vec<_>>()
                    .join(", ")
            };
            writeln!(
                out,
                "{} / {}: {} | missing checks: {}",
                transfer.batch_id,
                transfer.package,
                transfer.state.label(),
                missing
            )
            .map_err(|_| "output write failed")?;
        }
    }
    out.flush().map_err(|_| "output write failed")
}

fn run() -> AuditResult<u8> {
    let (file, json_mode) = parse_args(env::args_os().skip(1))?;
    let bytes = read_input(&file)?;
    let manifest = parse_manifest(&bytes)?;
    let report = audit(&manifest)?;
    let all_verified = report.transfers.iter().all(|t| t.state == State::Verified);
    write_report(&report, json_mode, io::stdout().lock())?;
    Ok(if all_verified { 0 } else { 1 })
}

fn main() -> ExitCode {
    match run() {
        Ok(code) => ExitCode::from(code),
        Err(message) => {
            // Best effort: even a closed stderr stream must not panic.
            let _ = writeln!(io::stderr().lock(), "error: {message}");
            ExitCode::from(2)
        }
    }
}
