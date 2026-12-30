mod aab;
mod archive;
mod inventory;
mod ipa;
mod plan;

use plan::{Identity, Platform, Slot};
use serde::Serialize;
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, BTreeSet},
    ffi::OsString,
    fs::{self, File},
    io::{Read, Seek, Write},
    path::{Path, PathBuf},
};

#[derive(Clone, Copy, Debug, Serialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
enum Status {
    Match,
    Mismatch,
    Incomplete,
}
impl Status {
    fn exit(self) -> i32 {
        match self {
            Self::Match => 0,
            Self::Mismatch => 1,
            Self::Incomplete => 2,
        }
    }
}
#[derive(Serialize)]
struct Finding {
    code: &'static str,
    slot_id: Option<String>,
    artifact: Option<String>,
    message: &'static str,
}
#[derive(Serialize)]
struct SlotReport {
    slot_id: String,
    platform: Platform,
    artifact: String,
    destination: String,
    expected: Identity,
    observed: Option<Identity>,
    artifact_bytes: Option<u64>,
    artifact_sha256: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    expected_sha256: Option<String>,
    status: Status,
}
impl SlotReport {
    fn new(slot: &Slot) -> Self {
        Self {
            slot_id: slot.id.clone(),
            platform: slot.platform,
            artifact: slot.artifact.clone(),
            destination: slot.destination.clone(),
            expected: slot.identity(),
            observed: None,
            artifact_bytes: None,
            artifact_sha256: None,
            expected_sha256: slot.expected_sha256.clone(),
            status: Status::Incomplete,
        }
    }
}
#[derive(Serialize)]
struct Report {
    schema_version: u32,
    kind: &'static str,
    tool_version: &'static str,
    outcome: Status,
    plan_sha256: Option<String>,
    slots: Vec<SlotReport>,
    findings: Vec<Finding>,
}
impl Report {
    fn new() -> Self {
        Self {
            schema_version: 1,
            kind: "mobile-release-matrix-report",
            tool_version: env!("CARGO_PKG_VERSION"),
            outcome: Status::Match,
            plan_sha256: None,
            slots: vec![],
            findings: vec![],
        }
    }
    fn finding(
        &mut self,
        code: &'static str,
        slot: Option<&str>,
        artifact: Option<&str>,
        message: &'static str,
        status: Status,
    ) {
        self.findings.push(Finding {
            code,
            slot_id: slot.map(str::to_owned),
            artifact: artifact.map(str::to_owned),
            message,
        });
        if status.exit() > self.outcome.exit() {
            self.outcome = status;
        }
    }
}

fn digest(file: &mut File, expected_size: u64) -> Result<String, &'static str> {
    file.rewind().map_err(|_| "ARTIFACT_READ_FAILED")?;
    let mut hash = Sha256::new();
    let mut count = 0u64;
    let mut buffer = [0; 64 * 1024];
    loop {
        let n = file.read(&mut buffer).map_err(|_| "ARTIFACT_READ_FAILED")?;
        if n == 0 {
            break;
        }
        count = count.checked_add(n as u64).ok_or("LIMIT_EXCEEDED")?;
        if count > expected_size || count > inventory::MAX_ARCHIVE_BYTES {
            return Err("ARTIFACT_CHANGED");
        }
        hash.update(&buffer[..n]);
    }
    if count != expected_size {
        return Err("ARTIFACT_CHANGED");
    }
    Ok(format!("{:x}", hash.finalize()))
}
fn inspect(path: &Path, size: u64, platform: Platform) -> Result<(Identity, String), &'static str> {
    let meta_path = fs::symlink_metadata(path).map_err(|_| "ARTIFACT_READ_FAILED")?;
    if meta_path.file_type().is_symlink() || !meta_path.is_file() {
        return Err("PATH_UNSAFE");
    }
    let mut file = File::open(path).map_err(|_| "ARTIFACT_READ_FAILED")?;
    let before = file.metadata().map_err(|_| "ARTIFACT_READ_FAILED")?;
    if !before.is_file() || before.len() != size || size > inventory::MAX_ARCHIVE_BYTES {
        return Err("ARTIFACT_CHANGED");
    }
    let hash_before = digest(&mut file, size)?;
    let identity = match platform {
        Platform::Ios => ipa::read(&archive::read_plist(&mut file, size)?)?,
        Platform::Android => aab::read(&archive::read_aab_manifest(&mut file, size)?)?,
    };
    let hash_after = digest(&mut file, size)?;
    let after = file.metadata().map_err(|_| "ARTIFACT_READ_FAILED")?;
    if hash_after != hash_before
        || after.len() != size
        || after.modified().ok() != before.modified().ok()
    {
        return Err("ARTIFACT_CHANGED");
    }
    Ok((identity, hash_after))
}

fn message(code: &str) -> &'static str {
    match code {
        "ARCHIVE_INVALID" => "Malformed, ambiguous, or unsupported classic ZIP.",
        "METADATA_INVALID" => "Malformed or ambiguous main app metadata.",
        "METADATA_MISSING" => "Required main app metadata is missing.",
        "METADATA_UNSUPPORTED" => {
            "This format, metadata encoding, or archive layout is outside the supported identity-inspection subset."
        }
        "PATH_UNSAFE" => "Unsafe path, link, collision, or non-regular input.",
        "LIMIT_EXCEEDED" => "A bounded inspection limit was exceeded.",
        "ARTIFACT_CHANGED" => "Artifact changed during verification; retry with fixed inputs.",
        _ => "Could not complete bounded inspection.",
    }
}
fn verify(plan_path: &Path, dist: &Path) -> Report {
    let mut report = Report::new();
    let (plan, hash) = match plan::load(plan_path) {
        Ok(v) => v,
        Err(err) => {
            report.finding("PLAN_INVALID", None, None, err, Status::Incomplete);
            return report;
        }
    };
    report.plan_sha256 = Some(hash);
    let objects = match inventory::scan(dist) {
        Ok(v) => v,
        Err(code) => {
            report.finding(code, None, None, message(code), Status::Incomplete);
            return report;
        }
    };
    let planned: BTreeSet<_> = plan.slot.iter().map(|s| s.artifact.as_str()).collect();
    for path in objects.keys().filter(|p| !planned.contains(p.as_str())) {
        report.finding(
            "UNPLANNED_ARTIFACT",
            None,
            Some(path),
            "Mobile artifact is not in the release plan.",
            Status::Mismatch,
        );
    }
    let mut hashes: BTreeMap<String, Vec<String>> = BTreeMap::new();
    for slot in &plan.slot {
        let mut record = SlotReport::new(slot);
        if let Some(item) = objects.get(&slot.artifact) {
            record.artifact_bytes = Some(item.size);
            match inspect(&item.path, item.size, slot.platform) {
                Ok((actual, hash)) => {
                    record.status = Status::Match;
                    for (matches, code, detail) in [
                        (
                            slot.app_id == actual.app_id,
                            "APP_ID_MISMATCH",
                            "Packaged app ID does not match this slot.",
                        ),
                        (
                            slot.version == actual.version,
                            "VERSION_MISMATCH",
                            "Packaged version does not match this slot.",
                        ),
                        (
                            slot.build == actual.build,
                            "BUILD_MISMATCH",
                            "Packaged build does not match this slot.",
                        ),
                    ] {
                        if !matches {
                            record.status = Status::Mismatch;
                            report.finding(
                                code,
                                Some(&slot.id),
                                Some(&slot.artifact),
                                detail,
                                Status::Mismatch,
                            );
                        }
                    }
                    if slot
                        .expected_sha256
                        .as_ref()
                        .is_some_and(|expected| expected != &hash)
                    {
                        record.status = Status::Mismatch;
                        report.finding(
                            "ARTIFACT_SHA256_MISMATCH",
                            Some(&slot.id),
                            Some(&slot.artifact),
                            "Inspected artifact SHA-256 does not match the independently declared digest.",
                            Status::Mismatch,
                        );
                    }
                    hashes
                        .entry(hash.clone())
                        .or_default()
                        .push(slot.id.clone());
                    record.artifact_sha256 = Some(hash);
                    record.observed = Some(actual);
                }
                Err(code) => report.finding(
                    code,
                    Some(&slot.id),
                    Some(&slot.artifact),
                    message(code),
                    Status::Incomplete,
                ),
            }
        } else {
            record.status = Status::Mismatch;
            report.finding(
                "MISSING_ARTIFACT",
                Some(&slot.id),
                Some(&slot.artifact),
                "Expected mobile artifact was not found.",
                Status::Mismatch,
            );
        }
        report.slots.push(record);
    }
    for ids in hashes.values().filter(|ids| ids.len() > 1) {
        for id in ids {
            if let Some(s) = report.slots.iter_mut().find(|s| &s.slot_id == id) {
                s.status = Status::Mismatch;
            }
            report.finding(
                "DUPLICATE_ARTIFACT",
                Some(id),
                None,
                "Identical binary content is assigned to multiple slots.",
                Status::Mismatch,
            );
        }
    }
    report.findings.sort_by(|a, b| {
        (&a.code, &a.slot_id, &a.artifact).cmp(&(&b.code, &b.slot_id, &b.artifact))
    });
    report
}

const HELP: &str = "release-matrix verify --plan <release-plan.toml> --dist <directory> [--format text|json]\nOffline identity preflight (IPA XML/binary plist; bounded AAB base protobuf manifest). Unsupported encodings or archive layouts remain incomplete.\nExit 0 match, 1 mismatch, 2 incomplete. No store connection or submission.";

fn parse(args: &[OsString]) -> Option<(PathBuf, PathBuf, bool)> {
    if args.first()? != "verify" {
        return None;
    }
    let mut plan = None;
    let mut dist = None;
    let mut format = None;
    let mut i = 1;
    while i < args.len() {
        let value = args.get(i + 1)?;
        match args[i].to_str()? {
            "--plan" if plan.is_none() => plan = Some(PathBuf::from(value)),
            "--dist" if dist.is_none() => dist = Some(PathBuf::from(value)),
            "--format" if format.is_none() && (value == "json" || value == "text") => {
                format = Some(value == "json")
            }
            _ => return None,
        }
        i += 2;
    }
    Some((plan?, dist?, format.unwrap_or(false)))
}
fn main() -> std::process::ExitCode {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    if args.len() == 1 && (args[0] == "--help" || args[0] == "-h") {
        println!("{HELP}");
        return std::process::ExitCode::SUCCESS;
    }
    if args.len() == 1 && args[0] == "--version" {
        println!("release-matrix {}", env!("CARGO_PKG_VERSION"));
        return std::process::ExitCode::SUCCESS;
    }
    let (report, json) = if let Some((plan, dist, json)) = parse(&args) {
        (verify(&plan, &dist), json)
    } else {
        let mut report = Report::new();
        report.finding(
            "USAGE_INVALID",
            None,
            None,
            "Expected verify --plan <path> --dist <directory> [--format text|json].",
            Status::Incomplete,
        );
        (
            report,
            args.windows(2)
                .any(|p| p[0] == "--format" && p[1] == "json"),
        )
    };
    let mut out = std::io::stdout().lock();
    let written = if json {
        serde_json::to_writer(&mut out, &report).is_ok() && out.write_all(b"\n").is_ok()
    } else {
        writeln!(out, "Mobile Release Matrix {}", env!("CARGO_PKG_VERSION")).is_ok()
            && report
                .slots
                .iter()
                .all(|s| writeln!(out, "{:?} {}", s.status, s.slot_id).is_ok())
            && report
                .findings
                .iter()
                .all(|f| writeln!(out, "{}: {}", f.code, f.message).is_ok())
            && writeln!(
                out,
                "{:?} (identity preflight only; no store submission).",
                report.outcome
            )
            .is_ok()
    };
    std::process::ExitCode::from(if written {
        report.outcome.exit() as u8
    } else {
        2
    })
}
