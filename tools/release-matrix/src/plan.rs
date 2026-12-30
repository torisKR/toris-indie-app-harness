use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{collections::BTreeSet, fs::File, io::Read, path::Path};

pub const MAX_PLAN: u64 = 1024 * 1024;
pub const MAX_SLOTS: usize = 256;

#[derive(Debug, Clone, Copy, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum Platform {
    Ios,
    Android,
}
#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Plan {
    pub schema_version: u32,
    pub slot: Vec<Slot>,
}
#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Slot {
    pub id: String,
    pub platform: Platform,
    pub artifact: String,
    pub app_id: String,
    pub version: String,
    pub build: String,
    pub destination: String,
    pub expected_sha256: Option<String>,
}
#[derive(Debug, Clone, Serialize)]
pub struct Identity {
    pub app_id: String,
    pub version: String,
    pub build: String,
}
impl Slot {
    pub fn identity(&self) -> Identity {
        Identity {
            app_id: self.app_id.clone(),
            version: self.version.clone(),
            build: self.build.clone(),
        }
    }
}

pub fn safe_value(s: &str) -> bool {
    !s.is_empty() && s.len() <= 128 && !s.chars().any(char::is_control)
}
// AAB versionName remains exact, not normalized. Exclude explicit invisible
// display/line controls that could misrepresent a local report; preserve the
// existing IPA value contract. Package identity uses its separate ASCII bound.
pub fn safe_aab_version(s: &str) -> bool {
    safe_value(s)
        && !s.chars().any(|c| {
            matches!(
                c,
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
        })
}
pub fn valid_app_id(platform: Platform, s: &str) -> bool {
    if s.is_empty() || s.len() > 255 {
        return false;
    }
    let parts: Vec<_> = s.split('.').collect();
    match platform {
        Platform::Ios => parts.iter().all(|part| {
            !part.is_empty() && part.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'-')
        }),
        Platform::Android => {
            parts.len() >= 2
                && parts.iter().all(|part| {
                    part.as_bytes().first().is_some_and(u8::is_ascii_alphabetic)
                        && part.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'_')
                })
        }
    }
}
fn canonical_positive_u64(s: &str) -> bool {
    s.parse::<u64>()
        .ok()
        .is_some_and(|n| n > 0 && n.to_string() == s)
}
fn safe_slot_id(s: &str) -> bool {
    s.as_bytes()
        .first()
        .is_some_and(|b| b.is_ascii_lowercase() || b.is_ascii_digit())
        && s.len() <= 64
        && s.bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || matches!(b, b'-' | b'_'))
}
pub fn safe_component(s: &str) -> bool {
    if s.is_empty()
        || s.len() > 240
        || s == "."
        || s == ".."
        || s.ends_with(' ')
        || s.ends_with('.')
        || !s
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, b' ' | b'-' | b'_' | b'.'))
    {
        return false;
    }
    // Windows reserved devices also match when followed by an extension.
    let base = s
        .split('.')
        .next()
        .unwrap_or_default()
        .trim_end()
        .to_ascii_uppercase();
    if matches!(base.as_str(), "CON" | "PRN" | "AUX" | "NUL") {
        return false;
    }
    !(base.len() == 4
        && (base.starts_with("COM") || base.starts_with("LPT"))
        && matches!(base.as_bytes()[3], b'1'..=b'9'))
}
pub fn safe_relative(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 240
        && s.split('/').count() <= 16
        && s.split('/').all(safe_component)
}
pub fn load(path: &Path) -> Result<(Plan, String), &'static str> {
    let path_metadata = std::fs::symlink_metadata(path).map_err(|_| "Could not read plan.")?;
    if path_metadata.file_type().is_symlink() || !path_metadata.is_file() {
        return Err("Plan must be a regular file, not a link or special input.");
    }
    let f = File::open(path).map_err(|_| "Could not read plan.")?;
    let meta = f.metadata().map_err(|_| "Could not read plan.")?;
    if !meta.is_file() || meta.len() > MAX_PLAN {
        return Err("Plan must be a regular file no larger than 1 MiB.");
    }
    let mut bytes = Vec::new();
    f.take(MAX_PLAN + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| "Could not read plan.")?;
    if bytes.len() as u64 > MAX_PLAN {
        return Err("Plan exceeds size limit.");
    }
    let text = std::str::from_utf8(&bytes).map_err(|_| "Plan must be UTF-8 TOML.")?;
    let mut plan: Plan = toml::from_str(text).map_err(|_| "Invalid or unknown plan fields.")?;
    if plan.schema_version != 1 || plan.slot.is_empty() || plan.slot.len() > MAX_SLOTS {
        return Err("Use schema version 1 with one to 256 slots.");
    }
    let mut ids = BTreeSet::new();
    let mut paths = BTreeSet::new();
    let mut identities = BTreeSet::new();
    let mut destinations = BTreeSet::new();
    for slot in &plan.slot {
        if !safe_slot_id(&slot.id)
            || !safe_relative(&slot.artifact)
            || !valid_app_id(slot.platform, &slot.app_id)
            || !safe_value(&slot.version)
            || !safe_value(&slot.build)
        {
            return Err("Invalid slot identity, metadata, or artifact path.");
        }
        if slot.expected_sha256.as_ref().is_some_and(|digest| {
            digest.len() != 64
                || !digest
                    .bytes()
                    .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
        }) {
            return Err("Expected SHA-256 must be exactly 64 lowercase hexadecimal characters.");
        }
        let platform = match slot.platform {
            Platform::Ios => {
                if !slot.artifact.ends_with(".ipa") || !canonical_positive_u64(&slot.destination) {
                    return Err("iOS requires a lowercase .ipa path and numeric destination.");
                }
                "ios"
            }
            Platform::Android => {
                if !slot.artifact.ends_with(".aab")
                    || !safe_aab_version(&slot.version)
                    || slot.destination != slot.app_id
                    || !canonical_positive_u64(&slot.build)
                    || slot
                        .build
                        .parse::<u32>()
                        .ok()
                        .is_none_or(|n| n > i32::MAX as u32)
                {
                    return Err(
                        "Android requires .aab, supported literal version text, a canonical positive build, and destination equal to app ID.",
                    );
                }
                "android"
            }
        };
        if !ids.insert(slot.id.clone())
            || !paths.insert(slot.artifact.to_ascii_lowercase())
            || !identities.insert((platform, slot.app_id.clone()))
            || !destinations.insert((platform, slot.destination.clone()))
        {
            return Err(
                "Slot names, paths, platform app IDs, and platform destinations must be unique.",
            );
        }
    }
    plan.slot.sort_by(|a, b| a.id.cmp(&b.id));
    Ok((plan, format!("{:x}", Sha256::digest(&bytes))))
}
