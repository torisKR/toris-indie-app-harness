#![forbid(unsafe_code)]

use serde::{
    de::{
        value::{MapAccessDeserializer, StrDeserializer},
        MapAccess, Visitor,
    },
    Deserialize, Deserializer, Serialize,
};
use std::{
    collections::{btree_map::Entry, BTreeMap},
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
const MAX_NOTICES: usize = 10_000;
const MAX_IDENTIFIER_BYTES: usize = 128;
const MAX_PACKAGE_BYTES: usize = 255;
const USAGE: &str = "usage: store-notice-audit summarize FILE [--json]";
type AuditResult<T> = Result<T, &'static str>;

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
enum Kind {
    PlayUpdateLive,
    PlayRatingLive,
    IosReviewIssue,
    IosReviewApproved,
}

// Serde's derived struct deserializer accepts positional arrays as well as
// objects. Reject arrays explicitly at every record, while retaining the
// derived parser's checks for missing, duplicate and unknown field names.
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

// A derived unit enum also accepts externally tagged objects such as
// {"play_update_live":null}. First insist on a string token.
fn deserialize_kind<'de, D: Deserializer<'de>>(deserializer: D) -> Result<Kind, D::Error> {
    let value = String::deserialize(deserializer)?;
    Kind::deserialize(StrDeserializer::<D::Error>::new(&value))
}

// A bare Option field silently permits omission. deserialize_with
// requires presence while still accepting an explicit null token.
fn required_nullable_string<'de, D: Deserializer<'de>>(
    deserializer: D,
) -> Result<Option<String>, D::Error> {
    Option::<String>::deserialize(deserializer)
}

#[derive(Debug, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Notice {
    id: String,
    thread_id: String,
    #[serde(deserialize_with = "deserialize_kind")]
    kind: Kind,
    app_id: String,
    #[serde(deserialize_with = "required_nullable_string")]
    version: Option<String>,
    #[serde(deserialize_with = "required_nullable_string")]
    submission_id: Option<String>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    schema_version: u32,
    notices: Vec<Object<Notice>>,
}

#[derive(Default, Debug, Serialize)]
struct Summary {
    unique_notices: usize,
    play_update_notices: usize,
    play_rating_notices: usize,
    ios_review_issue_notices: usize,
    ios_review_approval_notices: usize,
    distinct_ios_issue_submissions: usize,
    distinct_ios_approved_submissions: usize,
}

#[derive(Default, Debug)]
struct PlayCounts {
    update_notices: usize,
    rating_notices: usize,
}

#[derive(Default, Debug)]
struct IosCounts {
    issue_notices: usize,
    approval_notices: usize,
}

#[derive(Debug, Serialize)]
struct PlayApp<'a> {
    app_id: &'a str,
    update_notices: usize,
    rating_notices: usize,
}

#[derive(Debug, Serialize)]
struct IosSubmission<'a> {
    app_id: &'a str,
    version: &'a str,
    submission_id: &'a str,
    issue_notices: usize,
    approval_notices: usize,
}

#[derive(Debug, Serialize)]
struct Limits {
    transfer_completion: &'static str,
    installed_version: &'static str,
    rollout: &'static str,
    ios_public: &'static str,
    review_reason: &'static str,
}

impl Limits {
    const fn not_evaluated() -> Self {
        Self {
            transfer_completion: "not_evaluated",
            installed_version: "not_evaluated",
            rollout: "not_evaluated",
            ios_public: "not_evaluated",
            review_reason: "not_evaluated",
        }
    }
}

#[derive(Debug, Serialize)]
struct Report<'a> {
    schema_version: u32,
    summary: Summary,
    play_apps: Vec<PlayApp<'a>>,
    ios_submissions: Vec<IosSubmission<'a>>,
    limits: Limits,
}

fn parse_args(args: impl IntoIterator<Item = OsString>) -> AuditResult<(PathBuf, bool)> {
    let mut args = args.into_iter();
    if args.next().as_deref() != Some(OsStr::new("summarize")) {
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
    // Stable caller-selected local files only. Reject ordinary special
    // files, bound the handle read if a file grows, and do not promise
    // an OS sandbox or protection against hostile filesystem races.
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
    // Do not print parser details, paths or values: even failed normalized
    // inputs may contain unexpected private content.
    let Object(manifest): Object<Manifest> =
        serde_json::from_slice(bytes).map_err(|_| "invalid JSON schema")?;
    if manifest.schema_version != 1 {
        return Err("unsupported schema version");
    }
    if manifest.notices.is_empty() || manifest.notices.len() > MAX_NOTICES {
        return Err("notice count must be between 1 and 10000");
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

fn valid_apple_app_id(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= MAX_IDENTIFIER_BYTES
        && matches!(s.as_bytes()[0], b'1'..=b'9')
        && s.bytes().all(|b| b.is_ascii_digit())
}

fn valid_version(s: &str) -> bool {
    if s.len() > MAX_IDENTIFIER_BYTES {
        return false;
    }
    let mut segments = 0;
    for segment in s.split('.') {
        segments += 1;
        if segments > 3 || segment.is_empty() || !segment.bytes().all(|b| b.is_ascii_digit()) {
            return false;
        }
    }
    true
}

fn validate(notice: &Notice) -> AuditResult<()> {
    if !valid_identifier(&notice.id) || !valid_identifier(&notice.thread_id) {
        return Err("invalid notice identifier");
    }
    match notice.kind {
        Kind::PlayUpdateLive | Kind::PlayRatingLive => {
            if !valid_package(&notice.app_id) {
                return Err("invalid Play package");
            }
            if notice.version.is_some() || notice.submission_id.is_some() {
                return Err("Play version and submission_id must be null");
            }
        }
        Kind::IosReviewIssue | Kind::IosReviewApproved => {
            if !valid_apple_app_id(&notice.app_id) {
                return Err("invalid iOS app identifier");
            }
            if !notice.version.as_deref().is_some_and(valid_version) {
                return Err("invalid iOS version");
            }
            if !notice
                .submission_id
                .as_deref()
                .is_some_and(valid_identifier)
            {
                return Err("invalid iOS submission identifier");
            }
        }
    }
    Ok(())
}

fn summarize(manifest: &Manifest) -> AuditResult<Report<'_>> {
    let mut seen_ids: BTreeMap<&str, &Notice> = BTreeMap::new();
    let mut play: BTreeMap<&str, PlayCounts> = BTreeMap::new();
    let mut ios: BTreeMap<(&str, &str, &str), IosCounts> = BTreeMap::new();
    let mut submission_scope: BTreeMap<&str, (&str, &str)> = BTreeMap::new();
    let mut summary = Summary::default();

    for Object(notice) in &manifest.notices {
        validate(notice)?;
        match seen_ids.entry(&notice.id) {
            Entry::Vacant(entry) => {
                entry.insert(notice);
            }
            Entry::Occupied(entry) if *entry.get() == notice => continue,
            Entry::Occupied(_) => return Err("conflicting notice id"),
        }
        summary.unique_notices += 1;

        match notice.kind {
            Kind::PlayUpdateLive => {
                play.entry(&notice.app_id).or_default().update_notices += 1;
                summary.play_update_notices += 1;
            }
            Kind::PlayRatingLive => {
                play.entry(&notice.app_id).or_default().rating_notices += 1;
                summary.play_rating_notices += 1;
            }
            Kind::IosReviewIssue | Kind::IosReviewApproved => {
                let version = notice.version.as_deref().ok_or("invalid iOS version")?;
                let submission = notice
                    .submission_id
                    .as_deref()
                    .ok_or("invalid iOS submission identifier")?;
                let scope = (notice.app_id.as_str(), version);
                match submission_scope.entry(submission) {
                    Entry::Vacant(entry) => {
                        entry.insert(scope);
                    }
                    Entry::Occupied(entry) if *entry.get() == scope => {}
                    Entry::Occupied(_) => return Err("conflicting iOS submission scope"),
                }
                let counts = ios
                    .entry((notice.app_id.as_str(), version, submission))
                    .or_default();
                if notice.kind == Kind::IosReviewIssue {
                    counts.issue_notices += 1;
                    summary.ios_review_issue_notices += 1;
                } else {
                    counts.approval_notices += 1;
                    summary.ios_review_approval_notices += 1;
                }
            }
        }
    }

    let play_apps = play
        .into_iter()
        .map(|(app_id, c)| PlayApp {
            app_id,
            update_notices: c.update_notices,
            rating_notices: c.rating_notices,
        })
        .collect();

    let ios_submissions = ios
        .into_iter()
        .map(|((app_id, version, submission_id), c)| {
            if c.issue_notices > 0 {
                summary.distinct_ios_issue_submissions += 1;
            }
            if c.approval_notices > 0 {
                summary.distinct_ios_approved_submissions += 1;
            }
            IosSubmission {
                app_id,
                version,
                submission_id,
                issue_notices: c.issue_notices,
                approval_notices: c.approval_notices,
            }
        })
        .collect();

    Ok(Report {
        schema_version: 1,
        summary,
        play_apps,
        ios_submissions,
        limits: Limits::not_evaluated(),
    })
}

fn write_human(report: &Report<'_>, mut out: impl Write) -> io::Result<()> {
    let s = &report.summary;
    writeln!(out, "Store notice audit (local normalized notices only)")?;
    writeln!(out, "Unique notice IDs: {}", s.unique_notices)?;
    writeln!(out, "Play update-live notices: {}", s.play_update_notices)?;
    writeln!(out, "Play rating-live notices: {}", s.play_rating_notices)?;
    writeln!(
        out,
        "iOS review issue notices: {}; distinct issue submissions: {}",
        s.ios_review_issue_notices, s.distinct_ios_issue_submissions
    )?;
    writeln!(
        out,
        "iOS review approval notices: {}; distinct approval submissions: {}",
        s.ios_review_approval_notices, s.distinct_ios_approved_submissions
    )?;
    for app in &report.play_apps {
        writeln!(
            out,
            "Play {}: update notices {}, rating notices {}",
            app.app_id, app.update_notices, app.rating_notices
        )?;
    }
    for item in &report.ios_submissions {
        writeln!(
            out,
            "iOS {} version {} submission {}: issue notices {}, approval notices {}",
            item.app_id,
            item.version,
            item.submission_id,
            item.issue_notices,
            item.approval_notices
        )?;
    }
    writeln!(
        out,
        "Not evaluated: transfer completion, installed version, rollout, iOS public release, review reason."
    )?;
    writeln!(
        out,
        "Notice counts do not establish distinct releases/rejections, latest review state, or ownership."
    )
}

fn write_report(report: &Report<'_>, json_mode: bool, mut out: impl Write) -> AuditResult<()> {
    if json_mode {
        serde_json::to_writer(&mut out, report).map_err(|_| "output write failed")?;
        writeln!(out).map_err(|_| "output write failed")?;
    } else {
        write_human(report, &mut out).map_err(|_| "output write failed")?;
    }
    out.flush().map_err(|_| "output write failed")
}

fn run() -> AuditResult<()> {
    let (file, json_mode) = parse_args(env::args_os().skip(1))?;
    let bytes = read_input(&file)?;
    let manifest = parse_manifest(&bytes)?;
    let report = summarize(&manifest)?;
    write_report(&report, json_mode, io::stdout().lock())
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(message) => {
            let _ = writeln!(io::stderr().lock(), "error: {message}");
            ExitCode::from(2)
        }
    }
}
