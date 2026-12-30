#![forbid(unsafe_code)]

use serde::{
    de::{value::MapAccessDeserializer, MapAccess, Visitor},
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
const MAX_EXPECTED_ATTEMPTS: usize = 10_000;
const MAX_IDENTIFIER_BYTES: usize = 64;
const MAX_UNITS: u32 = 1_000_000_000;
const USAGE: &str = "usage: reward-guard check FILE [--json] [--expect-reward ATTEMPT_ID]...";
type GuardResult<T> = Result<T, &'static str>;

// Deriving Deserialize on a struct alone also accepts positional arrays.
// Restrict every schema record to a JSON object before calling its strict
// derived field parser (which rejects duplicate/missing/unknown keys).
#[derive(Debug)]
struct Object<T>(T);

impl<'de, T: Deserialize<'de>> Deserialize<'de> for Object<T> {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct MapOnly<T>(PhantomData<T>);
        impl<'de, T: Deserialize<'de>> Visitor<'de> for MapOnly<T> {
            type Value = Object<T>;
            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("a JSON object")
            }
            fn visit_map<A: MapAccess<'de>>(self, map: A) -> Result<Self::Value, A::Error> {
                T::deserialize(MapAccessDeserializer::new(map)).map(Object)
            }
        }
        d.deserialize_map(MapOnly(PhantomData))
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Kind {
    Started,
    Earned,
    Dismissed,
    Failed,
    Granted,
    Finalized,
}

// Avoid externally tagged enum forms accepted by a derived unit enum.
impl<'de> Deserialize<'de> for Kind {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        let token = String::deserialize(d)?;
        match token.as_str() {
            "started" => Ok(Self::Started),
            "earned" => Ok(Self::Earned),
            "dismissed" => Ok(Self::Dismissed),
            "failed" => Ok(Self::Failed),
            "granted" => Ok(Self::Granted),
            "finalized" => Ok(Self::Finalized),
            _ => Err(serde::de::Error::custom("unknown event kind")),
        }
    }
}

// A plain Optional field permits omitted keys by default. This explicit
// deserializer requires that the key exist even when its value is null.
fn required_amount<'de, D: Deserializer<'de>>(d: D) -> Result<Option<u32>, D::Error> {
    Option::<u32>::deserialize(d)
}

#[derive(Debug, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Event {
    event_id: String,
    attempt_id: String,
    kind: Kind,
    #[serde(deserialize_with = "required_amount")]
    amount: Option<u32>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct Trace {
    schema_version: u32,
    events: Vec<Object<Event>>,
}

fn valid_identifier(id: &str) -> bool {
    !id.is_empty()
        && id.len() <= MAX_IDENTIFIER_BYTES
        && id
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || c == b'_' || c == b'-')
}

fn validate_event(event: &Event) -> GuardResult<()> {
    if !valid_identifier(&event.event_id) || !valid_identifier(&event.attempt_id) {
        return Err("invalid identifier");
    }
    let has_units = matches!(event.kind, Kind::Started | Kind::Earned | Kind::Granted);
    match (has_units, event.amount) {
        (true, Some(amount)) if (1..=MAX_UNITS).contains(&amount) => Ok(()),
        (false, None) => Ok(()),
        _ => Err("invalid event amount"),
    }
}

#[derive(Default)]
struct Attempt {
    expected_units: Option<u32>,
    earned_callbacks: usize,
    grant_events: usize,
    dismissed: bool,
    failed: bool,
    finalized: bool,
    expected_reward: bool,
    violations: BTreeSet<&'static str>,
}

impl Attempt {
    fn new(first_kind: Kind) -> Self {
        let mut attempt = Self::default();
        if first_kind != Kind::Started {
            attempt.violations.insert("missing_start");
        }
        attempt
    }

    fn apply(&mut self, event: &Event) {
        if self.finalized {
            self.violations.insert("after_finalized");
            return;
        }

        match event.kind {
            Kind::Started => {
                if self.expected_units.is_some() {
                    self.violations.insert("duplicate_start");
                } else {
                    self.expected_units = event.amount;
                }
            }
            Kind::Earned => {
                self.earned_callbacks += 1;
                if self.expected_units != event.amount {
                    self.violations.insert("amount_mismatch");
                }
            }
            Kind::Granted => {
                self.grant_events += 1;
                if self.earned_callbacks == 0 {
                    self.violations.insert("grant_before_earn");
                }
                if self.expected_units != event.amount {
                    self.violations.insert("amount_mismatch");
                }
                if self.grant_events > 1 {
                    self.violations.insert("multiple_grants");
                }
            }
            Kind::Dismissed => self.dismissed = true,
            Kind::Failed => self.failed = true,
            Kind::Finalized => {
                self.finalized = true;
                if !self.dismissed && !self.failed {
                    self.violations.insert("missing_terminal");
                }
                if self.earned_callbacks > 0 && self.grant_events == 0 {
                    self.violations.insert("missing_grant");
                }
            }
        }

        // These invariants must hold irrespective of observation order.
        if self.dismissed && self.failed {
            self.violations.insert("conflicting_terminal");
        }
        if self.failed && self.earned_callbacks > 0 {
            self.violations.insert("earned_and_failed");
        }
        if self.failed && self.grant_events > 0 {
            self.violations.insert("grant_on_failure");
        }
    }

    fn status(&self) -> Status {
        if !self.violations.is_empty() {
            Status::Fail
        } else if self.finalized {
            Status::Pass
        } else {
            Status::Incomplete
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
enum Status {
    Pass,
    Fail,
    Incomplete,
}

impl Status {
    fn label(self) -> &'static str {
        match self {
            Self::Pass => "pass",
            Self::Fail => "fail",
            Self::Incomplete => "incomplete",
        }
    }
}

#[derive(Debug, Serialize)]
struct AttemptReport<'a> {
    attempt_id: &'a str,
    expected_units: Option<u32>,
    earned_callbacks: usize,
    grant_events: usize,
    dismissed: bool,
    failed: bool,
    finalized: bool,
    status: Status,
    violations: BTreeSet<&'static str>,
    #[serde(skip_serializing_if = "Option::is_none")]
    expected_reward: Option<bool>,
}

impl<'a> AttemptReport<'a> {
    fn new(attempt_id: &'a str, attempt: Attempt) -> Self {
        let status = attempt.status();
        Self {
            attempt_id,
            expected_units: attempt.expected_units,
            earned_callbacks: attempt.earned_callbacks,
            grant_events: attempt.grant_events,
            dismissed: attempt.dismissed,
            failed: attempt.failed,
            finalized: attempt.finalized,
            status,
            violations: attempt.violations,
            expected_reward: attempt.expected_reward.then_some(true),
        }
    }
}

#[derive(Debug, Default, Serialize)]
struct Summary {
    attempts: usize,
    pass: usize,
    fail: usize,
    incomplete: usize,
    unique_events: usize,
    replayed_events: usize,
}

#[derive(Debug, Serialize)]
struct Limits {
    sdk_callbacks: &'static str,
    receipt_authenticity: &'static str,
    actual_player_balance: &'static str,
    production_ad_revenue: &'static str,
}

#[derive(Debug, Serialize)]
struct Report<'a> {
    schema_version: u32,
    summary: Summary,
    attempts: Vec<AttemptReport<'a>>,
    limits: Limits,
}

fn audit<'a>(input: &'a Trace, expected_rewards: &'a BTreeSet<String>) -> GuardResult<Report<'a>> {
    if input.schema_version != 1 {
        return Err("unsupported schema version");
    }
    if !(1..=MAX_EVENTS).contains(&input.events.len()) {
        return Err("invalid event count");
    }
    let mut seen = BTreeMap::new();
    let mut attempts = BTreeMap::new();
    let mut summary = Summary::default();

    for Object(event) in &input.events {
        validate_event(event)?;
        match seen.entry(event.event_id.as_str()) {
            Entry::Occupied(entry) => {
                if *entry.get() != event {
                    return Err("conflicting event identifier");
                }
                summary.replayed_events += 1;
                continue;
            }
            Entry::Vacant(entry) => {
                entry.insert(event);
                summary.unique_events += 1;
            }
        }
        attempts
            .entry(event.attempt_id.as_str())
            .or_insert_with(|| Attempt::new(event.kind))
            .apply(event);
    }

    // Expectations come from the caller, not from observed callbacks.
    // An unobserved expected attempt is distinct from an observed attempt
    // whose observation window has not closed.
    for id in expected_rewards {
        match attempts.entry(id.as_str()) {
            Entry::Occupied(mut entry) => {
                let attempt = entry.get_mut();
                attempt.expected_reward = true;
                if attempt.finalized && attempt.earned_callbacks == 0 {
                    attempt
                        .violations
                        .insert("missing_expected_reward_callback");
                }
            }
            Entry::Vacant(entry) => {
                let mut attempt = Attempt {
                    expected_reward: true,
                    ..Attempt::default()
                };
                attempt.violations.insert("missing_expected_attempt");
                entry.insert(attempt);
            }
        }
    }

    summary.attempts = attempts.len();
    let reports = attempts
        .into_iter()
        .map(|(id, attempt)| {
            let report = AttemptReport::new(id, attempt);
            match report.status {
                Status::Pass => summary.pass += 1,
                Status::Fail => summary.fail += 1,
                Status::Incomplete => summary.incomplete += 1,
            }
            report
        })
        .collect();
    Ok(Report {
        schema_version: 1,
        summary,
        attempts: reports,
        limits: Limits {
            sdk_callbacks: "not_evaluated",
            receipt_authenticity: "not_evaluated",
            actual_player_balance: "not_evaluated",
            production_ad_revenue: "not_evaluated",
        },
    })
}

struct Args {
    path: PathBuf,
    json_mode: bool,
    expected_rewards: BTreeSet<String>,
}

fn parse_args(args: impl IntoIterator<Item = OsString>) -> GuardResult<Args> {
    let mut args = args.into_iter();
    if args.next().as_deref() != Some(OsStr::new("check")) {
        return Err(USAGE);
    }
    let file = args.next().ok_or(USAGE)?;
    if file.is_empty() || file.as_encoded_bytes().starts_with(b"-") {
        return Err(USAGE);
    }
    let mut json_mode = false;
    let mut expected_rewards = BTreeSet::new();
    while let Some(flag) = args.next() {
        match flag.to_str() {
            Some("--json") if !json_mode => json_mode = true,
            Some("--expect-reward") => {
                let id = args
                    .next()
                    .and_then(|value| value.into_string().ok())
                    .ok_or(USAGE)?;
                // These exact tokens are reserved as options, even though
                // they otherwise satisfy the trace's identifier grammar.
                if matches!(id.as_str(), "--json" | "--expect-reward")
                    || !valid_identifier(&id)
                    || expected_rewards.len() >= MAX_EXPECTED_ATTEMPTS
                    || !expected_rewards.insert(id)
                {
                    return Err(USAGE);
                }
            }
            _ => return Err(USAGE),
        }
    }
    Ok(Args {
        path: PathBuf::from(file),
        json_mode,
        expected_rewards,
    })
}

fn regular_file(meta: &Metadata) -> bool {
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        if meta.file_attributes() & 0x400 != 0 {
            // Direct Windows reparse points are outside the stable-file contract.
            return false;
        }
    }
    meta.is_file() && !meta.file_type().is_symlink()
}

fn read_input(path: &Path) -> GuardResult<Vec<u8>> {
    let meta = fs::symlink_metadata(path).map_err(|_| "input file not accessible")?;
    if !regular_file(&meta) {
        return Err("input must be a direct regular file");
    }
    if meta.len() > MAX_INPUT_BYTES {
        return Err("input exceeds byte limit");
    }
    // This is a stable-local-file validator, not a race-proof filesystem
    // sandbox. Recheck the opened file and bound the actual bytes read.
    let file = File::open(path).map_err(|_| "cannot open input file")?;
    let opened_meta = file.metadata().map_err(|_| "cannot inspect input file")?;
    if !regular_file(&opened_meta) {
        return Err("input must be a direct regular file");
    }
    if opened_meta.len() > MAX_INPUT_BYTES {
        return Err("input exceeds byte limit");
    }
    let mut data = Vec::new();
    file.take(MAX_INPUT_BYTES + 1)
        .read_to_end(&mut data)
        .map_err(|_| "cannot read input file")?;
    if data.len() as u64 > MAX_INPUT_BYTES {
        return Err("input exceeds byte limit");
    }
    Ok(data)
}

fn write_human(mut out: impl Write, report: &Report<'_>) -> io::Result<()> {
    let s = &report.summary;
    writeln!(
        out,
        "Local fixture audit: {} attempts, {} pass, {} fail, {} incomplete ({} unique events, {} replayed)",
        s.attempts, s.pass, s.fail, s.incomplete, s.unique_events, s.replayed_events
    )?;
    for a in &report.attempts {
        let violations = a.violations.iter().copied().collect::<Vec<_>>().join(", ");
        writeln!(
            out,
            "{}: {} (earned callbacks={}, grant events={}, violations={}{})",
            a.attempt_id,
            a.status.label(),
            a.earned_callbacks,
            a.grant_events,
            if violations.is_empty() {
                "none"
            } else {
                &violations
            },
            if a.expected_reward.is_some() {
                ", expected reward=true"
            } else {
                ""
            }
        )?;
    }
    writeln!(
        out,
        "Not evaluated: SDK callback completeness, receipt authenticity, actual player balance, production ad revenue."
    )
}

fn run() -> GuardResult<u8> {
    let args = parse_args(env::args_os().skip(1))?;
    let data = read_input(&args.path)?;
    let text = std::str::from_utf8(&data).map_err(|_| "invalid UTF-8")?;
    let Object(trace) =
        serde_json::from_str::<Object<Trace>>(text).map_err(|_| "invalid trace JSON schema")?;
    let report = audit(&trace, &args.expected_rewards)?;

    // Complete all schema and event-ID validation before emitting any output.
    let mut out = io::stdout().lock();
    if args.json_mode {
        let mut bytes = serde_json::to_vec(&report).map_err(|_| "cannot serialize report")?;
        bytes.push(b'\n');
        out.write_all(&bytes).map_err(|_| "cannot write report")?;
    } else {
        write_human(&mut out, &report).map_err(|_| "cannot write report")?;
    }
    out.flush().map_err(|_| "cannot write report")?;
    Ok(u8::from(
        report.summary.fail + report.summary.incomplete > 0,
    ))
}

fn main() -> ExitCode {
    match run() {
        Ok(code) => ExitCode::from(code),
        Err(reason) => {
            // Deliberately omit raw input, identifiers, and OS path details.
            eprintln!("reward-guard: {reason}");
            ExitCode::from(2)
        }
    }
}

#[cfg(test)]
mod arg_tests {
    use super::*;

    #[test]
    fn expected_id_count_is_bounded() {
        // Exercise parser without hitting platform-specific process argument limits.
        let args = |count: usize| {
            let mut args = vec![OsString::from("check"), OsString::from("fixture.json")];
            for i in 0..count {
                args.push(OsString::from("--expect-reward"));
                args.push(OsString::from(format!("a{i}")));
            }
            args
        };
        assert!(parse_args(args(10_000)).is_ok());
        assert!(parse_args(args(10_001)).is_err());
    }
}
