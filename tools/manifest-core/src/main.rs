use serde::{Deserialize, Serialize};
use std::{
    collections::{BTreeMap, BTreeSet},
    env,
    ffi::{OsStr, OsString},
    fs::{self, Metadata},
    io::{self, Read, Write},
    path::{Component, Path, PathBuf},
    process::ExitCode,
};

const MAX_MANIFEST_BYTES: u64 = 1024 * 1024;
const MAX_APPS: usize = 1_000;
const MAX_DIRECTORY_ENTRIES: usize = 4_096;
const MAX_TOTAL_DIRECTORY_ENTRIES: usize = 65_536;
const USAGE: &str = "usage: indie-harness plan --manifest <json> --root <dir>";

#[derive(Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
enum Stack {
    Expo,
    ReactNative,
    Flutter,
    Godot,
}

#[derive(Debug, Deserialize, Serialize, PartialEq, Eq, PartialOrd, Ord)]
#[serde(rename_all = "lowercase")]
enum Platform {
    Android,
    Ios,
    Linux,
    Macos,
    Web,
    Windows,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct App {
    id: String,
    root: String,
    stack: Stack,
    platforms: Vec<Platform>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    schema_version: u32,
    apps: Vec<App>,
}

#[derive(Debug, Serialize)]
struct Plan {
    schema_version: u32,
    mode: &'static str,
    scope: &'static str,
    executed: bool,
    apps: Vec<App>,
}

fn parse_args(args: impl IntoIterator<Item = OsString>) -> Result<(PathBuf, PathBuf), String> {
    let mut args = args.into_iter();
    if args.next().as_deref() != Some(OsStr::new("plan")) {
        return Err(USAGE.into());
    }
    let mut manifest = None;
    let mut root = None;
    while let Some(flag) = args.next() {
        let destination = match flag.to_str() {
            Some("--manifest") if manifest.is_none() => &mut manifest,
            Some("--root") if root.is_none() => &mut root,
            _ => return Err(USAGE.into()),
        };
        let value = args.next().ok_or(USAGE)?;
        if value.is_empty() || value == OsStr::new("--manifest") || value == OsStr::new("--root") {
            return Err(USAGE.into());
        }
        *destination = Some(PathBuf::from(value));
    }
    Ok((manifest.ok_or(USAGE)?, root.ok_or(USAGE)?))
}

fn is_link(metadata: &Metadata) -> bool {
    if metadata.file_type().is_symlink() {
        return true;
    }
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        // FILE_ATTRIBUTE_REPARSE_POINT also catches directory junctions.
        if metadata.file_attributes() & 0x400 != 0 {
            return true;
        }
    }
    false
}

fn checked_absolute(path: &Path, directory: bool, label: &str) -> Result<PathBuf, String> {
    if !path.is_absolute() {
        return Err(format!("{label}: absolute path required"));
    }
    let mut current = PathBuf::new();
    let count = path.components().count();
    for (index, part) in path.components().enumerate() {
        match part {
            Component::Prefix(_) | Component::RootDir => current.push(part.as_os_str()),
            Component::Normal(name) => {
                current.push(name);
                let meta = fs::symlink_metadata(&current)
                    .map_err(|_| format!("{label}: path not accessible"))?;
                if is_link(&meta) {
                    return Err(format!("{label}: symlink or reparse point is not allowed"));
                }
                if index + 1 != count || directory {
                    if !meta.is_dir() {
                        return Err(format!("{label}: expected directory"));
                    }
                } else if !meta.is_file() {
                    return Err(format!("{label}: expected regular file"));
                }
            }
            Component::CurDir | Component::ParentDir => {
                return Err(format!("{label}: noncanonical path"));
            }
        }
    }
    let canonical =
        fs::canonicalize(&current).map_err(|_| format!("{label}: path not accessible"))?;
    let meta =
        fs::symlink_metadata(&canonical).map_err(|_| format!("{label}: path not accessible"))?;
    if is_link(&meta) {
        return Err(format!("{label}: symlink or reparse point is not allowed"));
    }
    if directory && !meta.is_dir() {
        return Err(format!("{label}: expected directory"));
    } else if !directory && !meta.is_file() {
        return Err(format!("{label}: expected regular file"));
    }
    Ok(canonical)
}

fn resolve_root(path: &Path) -> Result<PathBuf, String> {
    let absolute = if path.is_absolute() {
        path.to_path_buf()
    } else {
        if matches!(path.components().next(), Some(Component::Prefix(_))) {
            return Err("root: drive-relative path".into());
        }
        env::current_dir()
            .map_err(|_| "root: cannot resolve current directory")?
            .join(path)
    };
    // On Unix an exact comparison also rejects redundant separators and explicit
    // dot components in absolute input; a caller-supplied "." remains convenient.
    let canonical = checked_absolute(&absolute, true, "root")?;
    #[cfg(unix)]
    if path != Path::new(".") && absolute.as_os_str() != canonical.as_os_str() {
        return Err("root: noncanonical path".into());
    }
    Ok(canonical)
}

fn portable_segments<'a>(path: &'a str, label: &str) -> Result<Vec<&'a str>, String> {
    if path.len() > 4096 || path.is_empty() {
        return Err(format!("{label}: empty or oversized path"));
    }
    let parts: Vec<_> = path.split('/').collect();
    if parts.len() > 128 {
        return Err(format!("{label}: path too deep"));
    }
    for segment in &parts {
        let base = segment.split('.').next().unwrap_or("").to_ascii_uppercase();
        let reserved = matches!(base.as_str(), "CON" | "PRN" | "AUX" | "NUL")
            || (base.len() == 4
                && (base.starts_with("COM") || base.starts_with("LPT"))
                && matches!(base.as_bytes()[3], b'1'..=b'9'));
        if segment.is_empty()
            || segment.len() > 255
            || *segment == "."
            || *segment == ".."
            || segment.ends_with('.')
            || reserved
            || !segment
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'-'))
        {
            return Err(format!(
                "{label}: expected a portable normalized relative path"
            ));
        }
    }
    Ok(parts)
}

#[derive(Default)]
struct DirectoryAudit {
    entries: BTreeMap<PathBuf, BTreeSet<OsString>>,
    total: usize,
}

impl DirectoryAudit {
    fn contains_exact(&mut self, path: &Path, name: &OsStr, label: &str) -> Result<bool, String> {
        if !self.entries.contains_key(path) {
            let entries =
                fs::read_dir(path).map_err(|_| format!("{label}: path not accessible"))?;
            let mut listing = BTreeSet::new();
            for (count, entry) in entries.enumerate() {
                if count >= MAX_DIRECTORY_ENTRIES || self.total >= MAX_TOTAL_DIRECTORY_ENTRIES {
                    return Err(format!("{label}: directory scan limit exceeded"));
                }
                let entry = entry.map_err(|_| format!("{label}: path not accessible"))?;
                self.total += 1;
                listing.insert(entry.file_name());
            }
            // Consume the entire bounded directory, not just until the requested
            // name is found. Otherwise oversize directories pass depending on OS
            // iteration order. Cache shared parents across apps in the plan.
            self.entries.insert(path.to_path_buf(), listing);
        }
        Ok(self
            .entries
            .get(path)
            .is_some_and(|listing| listing.contains(name)))
    }
}

fn resolve_inside(
    root: &Path,
    parts: &[&str],
    directory: bool,
    label: &str,
    audit: &mut DirectoryAudit,
) -> Result<PathBuf, String> {
    let mut path = root.to_path_buf();
    for (index, name) in parts.iter().enumerate() {
        // Check exact directory entry spelling even on case-insensitive hosts.
        if !audit.contains_exact(&path, OsStr::new(name), label)? {
            return Err(format!("{label}: path missing or noncanonical spelling"));
        }
        path.push(name);
        let meta =
            fs::symlink_metadata(&path).map_err(|_| format!("{label}: path not accessible"))?;
        if is_link(&meta) {
            return Err(format!("{label}: symlink or reparse point is not allowed"));
        }
        if index + 1 != parts.len() || directory {
            if !meta.is_dir() {
                return Err(format!("{label}: expected directory"));
            }
        } else if !meta.is_file() {
            return Err(format!("{label}: expected regular file"));
        }
    }
    let canonical = fs::canonicalize(&path).map_err(|_| format!("{label}: path not accessible"))?;
    if canonical != path || !canonical.starts_with(root) {
        return Err(format!("{label}: noncanonical or outside root"));
    }
    Ok(canonical)
}

fn resolve_manifest(
    root: &Path,
    root_arg: &Path,
    input: &Path,
    audit: &mut DirectoryAudit,
) -> Result<PathBuf, String> {
    if input.is_absolute() {
        let lexical_root = if root_arg.is_absolute() {
            root_arg.to_path_buf()
        } else {
            env::current_dir()
                .map_err(|_| "root: cannot resolve current directory")?
                .join(root_arg)
        };
        // Select an in-root suffix lexically before inspecting target metadata.
        // On Windows canonicalize may prepend a verbatim drive/UNC prefix, so
        // permit the validated root's original spelling too.
        let (prefix, suffix) = if let Ok(suffix) = input.strip_prefix(root) {
            (root, suffix)
        } else if let Ok(suffix) = input.strip_prefix(&lexical_root) {
            (lexical_root.as_path(), suffix)
        } else {
            return Err("manifest: outside root".into());
        };
        let name = suffix.to_str().ok_or("manifest: non-UTF-8 path")?;
        // A rooted Windows path uses native separators; its suffix obeys the
        // very same portable segment policy as a relative manifest path.
        #[cfg(windows)]
        let portable = name.replace('\\', "/");
        #[cfg(windows)]
        let name = portable.as_str();
        let parts = portable_segments(name, "manifest")?;

        // Resolve every suffix component through the common bounded directory
        // audit, with exact spelling and no symlinks/reparse points.
        let canonical = resolve_inside(root, &parts, false, "manifest", audit)?;
        #[cfg(unix)]
        if input.as_os_str() != canonical.as_os_str() {
            return Err("manifest: noncanonical path".into());
        }
        #[cfg(windows)]
        {
            // Preserve both ordinary and verbatim prefix forms, but reject
            // redundant/aliased components in the supplied absolute spelling.
            let mut expected = PathBuf::new();
            for component in prefix.components() {
                expected.push(component.as_os_str());
            }
            for part in &parts {
                expected.push(part);
            }
            let expected = expected
                .to_str()
                .ok_or("manifest: non-UTF-8 path")?
                .replace('/', "\\");
            let supplied = input
                .to_str()
                .ok_or("manifest: non-UTF-8 path")?
                .replace('/', "\\");
            if supplied != expected {
                return Err("manifest: noncanonical path".into());
            }
        }
        #[cfg(not(windows))]
        let _ = prefix;
        return Ok(canonical);
    }
    let name = input.to_str().ok_or("manifest: non-UTF-8 path")?;
    resolve_inside(
        root,
        &portable_segments(name, "manifest")?,
        false,
        "manifest",
        audit,
    )
}

fn read_manifest(path: &Path) -> Result<Manifest, String> {
    let file = fs::File::open(path).map_err(|_| "manifest: cannot open file")?;
    let meta = file.metadata().map_err(|_| "manifest: cannot stat file")?;
    if !meta.is_file() {
        return Err("manifest: expected regular file".into());
    }
    if meta.len() > MAX_MANIFEST_BYTES {
        return Err("manifest too large (limit 1 MiB)".into());
    }
    let mut bytes = Vec::new();
    file.take(MAX_MANIFEST_BYTES + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| "manifest: cannot read file")?;
    if bytes.len() as u64 > MAX_MANIFEST_BYTES {
        return Err("manifest too large (limit 1 MiB)".into());
    }
    serde_json::from_slice(&bytes).map_err(|err| {
        // serde's raw diagnostic may contain arbitrary user-controlled values
        // or extremely large field names. Report only a known category/position.
        let detail = err.to_string();
        let category = [
            "unknown field",
            "duplicate field",
            "unknown variant",
            "missing field",
            "trailing characters",
        ]
        .into_iter()
        .find(|prefix| detail.starts_with(prefix))
        .unwrap_or_else(|| match err.classify() {
            serde_json::error::Category::Io => "I/O error",
            serde_json::error::Category::Syntax => "invalid JSON syntax",
            serde_json::error::Category::Data => "invalid schema data",
            serde_json::error::Category::Eof => "unexpected end of JSON",
        });
        format!(
            "manifest: {category} at line {} column {}",
            err.line(),
            err.column()
        )
    })
}

fn valid_id(id: &str) -> bool {
    !id.is_empty()
        && id.len() <= 64
        && id.as_bytes()[0].is_ascii_lowercase()
        && !id.ends_with('-')
        && id
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
}

fn platform_supported(stack: &Stack, platform: &Platform) -> bool {
    match stack {
        Stack::Expo => matches!(platform, Platform::Android | Platform::Ios | Platform::Web),
        Stack::ReactNative => matches!(
            platform,
            Platform::Android | Platform::Ios | Platform::Macos | Platform::Windows | Platform::Web
        ),
        Stack::Flutter | Stack::Godot => true,
    }
}

fn validate(
    mut manifest: Manifest,
    root: &Path,
    audit: &mut DirectoryAudit,
) -> Result<Plan, String> {
    if manifest.schema_version != 1 {
        return Err("schema_version must equal 1".into());
    }
    if manifest.apps.is_empty() {
        return Err("apps must not be empty".into());
    }
    if manifest.apps.len() > MAX_APPS {
        return Err("too many apps (limit 1000)".into());
    }
    let mut ids = BTreeSet::new();
    let mut roots: Vec<String> = Vec::new();
    for app in &mut manifest.apps {
        if !valid_id(&app.id) {
            return Err("invalid app id: use a lowercase portable slug".into());
        }
        if !ids.insert(app.id.clone()) {
            return Err(format!("duplicate app id: {}", app.id));
        }
        let parts = portable_segments(&app.root, "invalid app root")?;
        // Compare case-folded components so portable plans cannot alias on Windows/macOS.
        let normalized = app.root.to_ascii_lowercase();
        if roots.iter().any(|existing| {
            let candidate = Path::new(&normalized);
            let other = Path::new(existing);
            candidate.starts_with(other) || other.starts_with(candidate)
        }) {
            return Err(format!("overlapping app root: {}", app.id));
        }
        resolve_inside(root, &parts, true, "app root", audit)?;
        roots.push(normalized);
        if app.platforms.is_empty() {
            return Err(format!("platforms must not be empty: {}", app.id));
        }
        app.platforms.sort();
        if app.platforms.windows(2).any(|pair| pair[0] == pair[1]) {
            return Err(format!("duplicate platform: {}", app.id));
        }
        if app
            .platforms
            .iter()
            .any(|p| !platform_supported(&app.stack, p))
        {
            return Err(format!("unsupported platform: {}", app.id));
        }
    }
    manifest.apps.sort_by(|a, b| a.id.cmp(&b.id));
    Ok(Plan {
        schema_version: 1,
        mode: "plan",
        scope: "manifest-and-paths-only",
        executed: false,
        apps: manifest.apps,
    })
}

fn run() -> Result<(), String> {
    let (manifest, root_arg) = parse_args(env::args_os().skip(1))?;
    let root = resolve_root(&root_arg)?;
    let mut audit = DirectoryAudit::default();
    let manifest = resolve_manifest(&root, &root_arg, &manifest, &mut audit)?;
    let plan = validate(read_manifest(&manifest)?, &root, &mut audit)?;
    let stdout = io::stdout();
    let mut out = stdout.lock();
    serde_json::to_writer(&mut out, &plan).map_err(|_| "could not write plan")?;
    writeln!(&mut out).map_err(|_| "could not write plan")?;
    Ok(())
}

fn safe_diagnostic(error: &str) -> String {
    let mut message = String::new();
    for character in error.chars() {
        let character = if character.is_control() {
            '?'
        } else {
            character
        };
        if message.len() + character.len_utf8() > 500 {
            message.push('…');
            break;
        }
        message.push(character);
    }
    message
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(err) => {
            eprintln!("{}", safe_diagnostic(&err));
            ExitCode::from(2)
        }
    }
}
