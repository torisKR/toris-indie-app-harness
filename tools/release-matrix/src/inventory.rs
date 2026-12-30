use crate::plan::{safe_component, safe_relative};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs,
    path::{Path, PathBuf},
};

pub const MAX_ARCHIVE_BYTES: u64 = 2 * 1024 * 1024 * 1024;
const MAX_TOTAL_BYTES: u64 = 32 * 1024 * 1024 * 1024;
const MAX_ENTRIES: usize = 20_000;
const MAX_DEPTH: usize = 16;

pub struct Item {
    pub path: PathBuf,
    pub size: u64,
}
fn is_mobile(name: &str) -> bool {
    let s = name.to_ascii_lowercase();
    [".ipa", ".aab", ".apk", ".apks", ".xapk", ".xcarchive"]
        .iter()
        .any(|suffix| s.ends_with(suffix))
}
pub fn scan(root: &Path) -> Result<BTreeMap<String, Item>, &'static str> {
    let metadata = fs::symlink_metadata(root).map_err(|_| "INVENTORY_INVALID")?;
    if metadata.file_type().is_symlink() || !metadata.is_dir() {
        return Err("PATH_UNSAFE");
    }
    let canonical_root = root.canonicalize().map_err(|_| "INVENTORY_INVALID")?;
    let mut items = BTreeMap::new();
    let mut portable = BTreeSet::new();
    let mut stack = vec![(root.to_path_buf(), String::new(), 0usize)];
    let mut count = 0usize;
    let mut total = 0u64;
    while let Some((folder, relative, depth)) = stack.pop() {
        for entry in fs::read_dir(folder).map_err(|_| "INVENTORY_INVALID")? {
            let entry = entry.map_err(|_| "INVENTORY_INVALID")?;
            count += 1;
            if count > MAX_ENTRIES {
                return Err("LIMIT_EXCEEDED");
            }
            let name = entry.file_name().into_string().map_err(|_| "PATH_UNSAFE")?;
            if !safe_component(&name) {
                return Err("PATH_UNSAFE");
            }
            let relative_path = if relative.is_empty() {
                name
            } else {
                format!("{relative}/{name}")
            };
            if !safe_relative(&relative_path) {
                return Err("PATH_UNSAFE");
            }
            let p = entry.path();
            let metadata = fs::symlink_metadata(&p).map_err(|_| "INVENTORY_INVALID")?;
            if metadata.file_type().is_symlink() {
                return Err("PATH_UNSAFE");
            }
            if !p
                .canonicalize()
                .map_err(|_| "INVENTORY_INVALID")?
                .starts_with(&canonical_root)
            {
                return Err("PATH_UNSAFE");
            }
            if !portable.insert(relative_path.to_ascii_lowercase()) {
                return Err("PATH_UNSAFE");
            }
            if metadata.is_dir() {
                if is_mobile(&relative_path) {
                    return Err("PATH_UNSAFE");
                }
                if depth + 1 >= MAX_DEPTH {
                    return Err("LIMIT_EXCEEDED");
                }
                stack.push((p, relative_path, depth + 1));
            } else if metadata.is_file() {
                if is_mobile(&relative_path) {
                    let size = metadata.len();
                    total = total.checked_add(size).ok_or("LIMIT_EXCEEDED")?;
                    if size > MAX_ARCHIVE_BYTES || total > MAX_TOTAL_BYTES {
                        return Err("LIMIT_EXCEEDED");
                    }
                    items.insert(relative_path, Item { path: p, size });
                }
            } else {
                return Err("PATH_UNSAFE");
            }
        }
    }
    Ok(items)
}
