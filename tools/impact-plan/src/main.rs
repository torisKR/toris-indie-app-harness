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
    fs::{self, File, Metadata},
    io::{self, Read, Write},
    marker::PhantomData,
    path::{Path, PathBuf},
    process::ExitCode,
};

const MAX_CONFIG_BYTES: u64 = 1024 * 1024;
const MAX_CHANGES_BYTES: u64 = 4 * 1024 * 1024;
const MAX_APPS: usize = 1000;
const MAX_WATCH_PER_APP: usize = 128;
const MAX_DECLARATIONS: usize = 10_000;
const MAX_RECORDS: usize = 10_000;
const MAX_PATH_FIELDS: usize = 20_000;
const MAX_PATH_BYTES: usize = 4096;
const MAX_PATH_DEPTH: usize = 128;
const USAGE: &str = "usage: impact-plan plan --config FILE --changes FILE [--complete] [--json]";

type PlanResult<T> = Result<T, &'static str>;

// Struct derives can also deserialize positional sequences. Require an
// object at every record boundary, then use the strict derived field parser.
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

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct App {
    id: String,
    root: String,
    watch: Vec<String>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct Config {
    schema_version: u32,
    apps: Vec<Object<App>>,
    global_paths: Vec<String>,
}

#[derive(Debug)]
struct IndexedConfig {
    app_ids: BTreeSet<String>,
    // Exact normalized path -> every app that owns or watches the path.
    app_paths: BTreeMap<String, BTreeSet<String>>,
    global_paths: BTreeMap<String, ()>,
}

fn validate_id(id: &str) -> bool {
    let bytes = id.as_bytes();
    !bytes.is_empty()
        && bytes.len() <= 64
        && bytes[0].is_ascii_lowercase()
        && bytes[bytes.len() - 1].is_ascii_alphanumeric()
        && bytes
            .iter()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || *b == b'-')
}

fn common_path_valid(path: &str) -> bool {
    let bytes = path.as_bytes();
    !path.is_empty()
        && bytes.len() <= MAX_PATH_BYTES
        && !path.contains('\\')
        && !path.chars().any(char::is_control)
        && !(bytes.len() >= 2 && bytes[0].is_ascii_alphabetic() && bytes[1] == b':')
        && path.split('/').count() <= MAX_PATH_DEPTH
        && path
            .split('/')
            .all(|segment| !matches!(segment, "" | "." | ".."))
}

fn reserved_segment(segment: &str) -> bool {
    let base = segment
        .split('.')
        .next()
        .unwrap_or_default()
        .to_ascii_uppercase();
    matches!(base.as_str(), "CON" | "PRN" | "AUX" | "NUL")
        || (base.len() == 4
            && (base.starts_with("COM") || base.starts_with("LPT"))
            && matches!(base.as_bytes()[3], b'1'..=b'9'))
}

fn portable_path(path: &str) -> PlanResult<String> {
    if !common_path_valid(path)
        || !path.split('/').all(|segment| {
            !segment.ends_with('.')
                && !reserved_segment(segment)
                && segment
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'-'))
        })
    {
        return Err("invalid declared portable path");
    }
    Ok(path.to_ascii_lowercase())
}

// Every strict slash-segment ancestor, excluding the path itself.
fn ancestors(path: &str) -> impl Iterator<Item = &str> {
    path.match_indices('/').map(|(index, _)| &path[..index])
}

fn index_config(bytes: &[u8]) -> PlanResult<IndexedConfig> {
    let Object(config) =
        serde_json::from_slice::<Object<Config>>(bytes).map_err(|_| "invalid config schema")?;
    if config.schema_version != 1
        || config.apps.is_empty()
        || config.apps.len() > MAX_APPS
        || config.global_paths.len() > MAX_WATCH_PER_APP
    {
        return Err("unsupported schema or declaration count");
    }

    let mut ids = BTreeSet::new();
    let mut roots = BTreeSet::new();
    let mut app_paths: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
    let mut global_paths = BTreeMap::new();
    let mut declarations = config.global_paths.len();
    for Object(app) in config.apps {
        if !validate_id(&app.id) || !ids.insert(app.id.clone()) {
            return Err("invalid or duplicate app id");
        }
        if app.watch.len() > MAX_WATCH_PER_APP {
            return Err("app watch count exceeds limit");
        }
        declarations += 1 + app.watch.len();
        if declarations > MAX_DECLARATIONS {
            return Err("total declaration count exceeds limit");
        }
        let root = portable_path(&app.root)?;
        if !roots.insert(root.clone()) {
            return Err("app roots conflict");
        }
        app_paths.entry(root).or_default().insert(app.id.clone());
        let mut watched = BTreeSet::new();
        for watch in app.watch {
            let watch = portable_path(&watch)?;
            if !watched.insert(watch.clone()) {
                return Err("duplicate watch path");
            }
            app_paths.entry(watch).or_default().insert(app.id.clone());
        }
    }
    // A root is invalid if any strict ancestor is also an app root, even
    // when a lexicographically intermediate sibling obscures adjacency.
    for root in &roots {
        if ancestors(root).any(|ancestor| roots.contains(ancestor)) {
            return Err("app roots conflict");
        }
    }
    for global in config.global_paths {
        let global = portable_path(&global)?;
        if global_paths.insert(global, ()).is_some() {
            return Err("duplicate global path");
        }
    }

    Ok(IndexedConfig {
        app_ids: ids,
        app_paths,
        global_paths,
    })
}

fn valid_score(score: &[u8]) -> bool {
    !score.is_empty()
        && score.len() <= 3
        && score.iter().all(u8::is_ascii_digit)
        && score
            .iter()
            .fold(0u16, |n, digit| n * 10 + u16::from(digit - b'0'))
            <= 100
}

fn status_fields(status: &[u8]) -> PlanResult<usize> {
    match status {
        b"A" | b"D" | b"M" | b"T" => Ok(1),
        [b'M', score @ ..] if valid_score(score) => Ok(1),
        [b'R' | b'C', score @ ..] if valid_score(score) => Ok(2),
        _ => Err("unsupported or malformed change status"),
    }
}

#[derive(Debug)]
struct Diff {
    record_count: usize,
    paths: BTreeSet<String>,
}

fn parse_diff(bytes: &[u8]) -> PlanResult<Diff> {
    if bytes.is_empty() {
        return Ok(Diff {
            record_count: 0,
            paths: BTreeSet::new(),
        });
    }
    // Removing exactly one final terminator before split preserves malformed
    // additional empty fields, unlike trimming all trailing NULs.
    let contents = bytes
        .strip_suffix(&[0])
        .ok_or("change input must be NUL-terminated")?;
    let mut fields = contents.split(|&byte| byte == 0);
    let mut record_count = 0;
    let mut path_fields = 0;
    let mut paths = BTreeSet::new();
    while let Some(status) = fields.next() {
        record_count += 1;
        if record_count > MAX_RECORDS {
            return Err("change record count exceeds limit");
        }
        let count = status_fields(status)?;
        path_fields += count;
        if path_fields > MAX_PATH_FIELDS {
            return Err("change path field count exceeds limit");
        }
        for _ in 0..count {
            let field = fields.next().ok_or("truncated change record")?;
            let path = std::str::from_utf8(field).map_err(|_| "invalid UTF-8 change path")?;
            if !common_path_valid(path) {
                return Err("invalid change path");
            }
            paths.insert(path.to_ascii_lowercase());
        }
    }
    Ok(Diff {
        record_count,
        paths,
    })
}

// Check exact path or declared ancestor, then find the contiguous range of
// declared descendants. E.g. "apps/alpha" does not cover "apps/alphabeta".
fn has_match<V>(index: &BTreeMap<String, V>, path: &str) -> bool {
    if index.contains_key(path) || ancestors(path).any(|ancestor| index.contains_key(ancestor)) {
        return true;
    }
    let prefix = format!("{path}/");
    index
        .range(prefix.clone()..)
        .next()
        .is_some_and(|(key, _)| key.starts_with(&prefix))
}

#[cfg(test)]
std::thread_local! {
    static DECLARATION_UNIONS: std::cell::Cell<usize> = const { std::cell::Cell::new(0) };
}

fn union_ids(selected: &mut BTreeSet<String>, ids: &BTreeSet<String>) {
    #[cfg(test)]
    DECLARATION_UNIONS.with(|count| count.set(count.get() + 1));
    selected.extend(ids.iter().cloned());
}

// A declaration's target set is immutable throughout one plan. After it
// has contributed to the selected-app union, visiting it again cannot add
// any IDs. Cache declaration keys (borrowed from the index) so the total
// number of ID-set unions is at most the number of distinct declarations,
// regardless of the number of overlapping change paths.
fn union_once<'index>(
    visited: &mut BTreeSet<&'index str>,
    key: &'index str,
    selected: &mut BTreeSet<String>,
    ids: &BTreeSet<String>,
) {
    if visited.insert(key) {
        union_ids(selected, ids);
    }
}

fn select_matching<'index>(
    index: &'index BTreeMap<String, BTreeSet<String>>,
    path: &str,
    selected: &mut BTreeSet<String>,
    visited: &mut BTreeSet<&'index str>,
    app_count: usize,
) {
    if let Some((key, ids)) = index.get_key_value(path) {
        union_once(visited, key, selected, ids);
    }
    for ancestor in ancestors(path) {
        if selected.len() == app_count {
            return;
        }
        if let Some((key, ids)) = index.get_key_value(ancestor) {
            union_once(visited, key, selected, ids);
        }
    }
    let prefix = format!("{path}/");
    for (key, ids) in index.range(prefix.clone()..) {
        if !key.starts_with(&prefix) || selected.len() == app_count {
            break;
        }
        union_once(visited, key, selected, ids);
    }
}

#[derive(Debug, Serialize)]
struct Report {
    schema_version: u32,
    scope: &'static str,
    executed: bool,
    complete_asserted: bool,
    change_records: usize,
    selected_apps: BTreeSet<String>,
    fallback_reasons: BTreeSet<&'static str>,
}

fn make_plan(config: IndexedConfig, diff: Diff, complete_asserted: bool) -> Report {
    let mut reasons = BTreeSet::new();
    let mut selected = BTreeSet::new();
    let mut visited = BTreeSet::new();
    if !complete_asserted {
        reasons.insert("incomplete_diff");
    }
    for path in &diff.paths {
        let global = has_match(&config.global_paths, path);
        let app = has_match(&config.app_paths, path);
        if global {
            reasons.insert("global_path");
        } else if !app {
            reasons.insert("unknown_path");
        }
        // Reasons must still be evaluated on all paths after a fallback;
        // enumerating app IDs is unnecessary once the plan selects all.
        if reasons.is_empty() && app && selected.len() < config.app_ids.len() {
            select_matching(
                &config.app_paths,
                path,
                &mut selected,
                &mut visited,
                config.app_ids.len(),
            );
        }
    }
    if !reasons.is_empty() {
        selected = config.app_ids;
    }
    Report {
        schema_version: 1,
        scope: "declared-path-impact-only",
        executed: false,
        complete_asserted,
        change_records: diff.record_count,
        selected_apps: selected,
        fallback_reasons: reasons,
    }
}

struct Args {
    config: PathBuf,
    changes: PathBuf,
    complete: bool,
    json: bool,
}

fn parse_args(mut args: impl Iterator<Item = OsString>) -> PlanResult<Args> {
    if args.next().as_deref() != Some("plan".as_ref()) {
        return Err(USAGE);
    }
    let mut config = None;
    let mut changes = None;
    let mut complete = false;
    let mut json = false;
    while let Some(arg) = args.next() {
        match arg.to_str() {
            Some("--config") if config.is_none() => {
                config = Some(PathBuf::from(args.next().ok_or(USAGE)?));
            }
            Some("--changes") if changes.is_none() => {
                changes = Some(PathBuf::from(args.next().ok_or(USAGE)?));
            }
            Some("--complete") if !complete => complete = true,
            Some("--json") if !json => json = true,
            _ => return Err(USAGE),
        }
    }
    Ok(Args {
        config: config.ok_or(USAGE)?,
        changes: changes.ok_or(USAGE)?,
        complete,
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
        // FILE_ATTRIBUTE_REPARSE_POINT; reject direct Windows equivalents
        // of links even if exposed by metadata as a file.
        if metadata.file_attributes() & 0x400 != 0 {
            return false;
        }
    }
    true
}

fn read_input(path: &Path, limit: u64) -> PlanResult<Vec<u8>> {
    let metadata = fs::symlink_metadata(path).map_err(|_| "input file not accessible")?;
    if !regular_file(&metadata) {
        return Err("input must be a direct regular file");
    }
    if metadata.len() > limit {
        return Err("input exceeds byte limit");
    }

    // Stable, trusted checkout contract; not a race-proof sandbox. Inspect
    // the open file and bound the actual number of bytes read as well.
    let file = File::open(path).map_err(|_| "cannot open input file")?;
    let opened = file.metadata().map_err(|_| "cannot inspect input file")?;
    if !regular_file(&opened) {
        return Err("input must be a regular file");
    }
    if opened.len() > limit {
        return Err("input exceeds byte limit");
    }
    let mut bytes = Vec::new();
    file.take(limit + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| "cannot read input file")?;
    if bytes.len() as u64 > limit {
        return Err("input exceeds byte limit");
    }
    Ok(bytes)
}

fn write_human(mut out: impl Write, report: &Report) -> io::Result<()> {
    writeln!(
        out,
        "Declared-path impact only; no build or deployment executed."
    )?;
    writeln!(
        out,
        "Complete diff asserted: {}; change records: {}",
        report.complete_asserted, report.change_records
    )?;
    writeln!(
        out,
        "Selected apps: {}",
        if report.selected_apps.is_empty() {
            "(none)".to_owned()
        } else {
            report
                .selected_apps
                .iter()
                .cloned()
                .collect::<Vec<_>>()
                .join(", ")
        }
    )?;
    writeln!(
        out,
        "Fallback reasons: {}",
        if report.fallback_reasons.is_empty() {
            "(none)".to_owned()
        } else {
            report
                .fallback_reasons
                .iter()
                .copied()
                .collect::<Vec<_>>()
                .join(", ")
        }
    )?;
    writeln!(
        out,
        "Completeness and dependency declarations are caller-supplied, not verified."
    )
}

fn run() -> PlanResult<()> {
    let args = parse_args(env::args_os().skip(1))?;
    let config = index_config(&read_input(&args.config, MAX_CONFIG_BYTES)?)?;
    let diff = parse_diff(&read_input(&args.changes, MAX_CHANGES_BYTES)?)?;
    let report = make_plan(config, diff, args.complete);
    let mut stdout = io::stdout().lock();
    if args.json {
        let mut encoded = serde_json::to_vec(&report).map_err(|_| "cannot encode plan")?;
        encoded.push(b'\n');
        stdout
            .write_all(&encoded)
            .map_err(|_| "cannot write plan")?;
    } else {
        write_human(&mut stdout, &report).map_err(|_| "cannot write plan")?;
    }
    stdout.flush().map_err(|_| "cannot write plan")
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            let _ = writeln!(io::stderr().lock(), "impact-plan: {error}");
            ExitCode::from(2)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn repeated_overlapping_watch_sets_are_unioned_once_per_declaration() {
        let mut prefix = String::from("shared");
        let mut watches = vec![prefix.clone()];
        for level in 1..9 {
            prefix.push_str(&format!("/level{level}"));
            watches.push(prefix.clone());
        }
        // 999 of 1,000 apps watch the same nine nested paths. The
        // untouched app would keep the original all-selected shortcut false.
        let apps: Vec<_> = (0..1000)
            .map(|index| {
                json!({
                    "id":format!("app{index:04}"),
                    "root":format!("apps/app{index:04}"),
                    "watch":if index==999 { Vec::new() } else { watches.clone() }
                })
            })
            .collect();
        let config = index_config(
            &serde_json::to_vec(&json!({"schema_version":1,"apps":apps,"global_paths":[]}))
                .unwrap(),
        )
        .unwrap();
        // Mix exact, descendant-range and repeated ancestor queries.
        let mut change_bytes = b"T\0shared\0".to_vec();
        for n in 0..32 {
            change_bytes
                .extend_from_slice(format!("R100\0{prefix}/old{n}\0{prefix}/new{n}\0").as_bytes());
        }
        let diff = parse_diff(&change_bytes).unwrap();
        DECLARATION_UNIONS.with(|count| count.set(0));
        let report = make_plan(config, diff, true);
        assert_eq!(report.change_records, 33);
        assert_eq!(report.selected_apps.len(), 999);
        assert!(!report.selected_apps.contains("app0999"));
        assert!(report.fallback_reasons.is_empty());
        assert_eq!(DECLARATION_UNIONS.with(std::cell::Cell::get), 9);
    }
}
