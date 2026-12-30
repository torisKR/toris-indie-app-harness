use std::{
    collections::{BTreeMap, BTreeSet},
    fs::File,
    io::{Read, Seek, SeekFrom},
};
use zip::{CompressionMethod, ZipArchive};

pub const MAX_METADATA: u64 = 2 * 1024 * 1024;
const MAX_METADATA_RATIO: u64 = 200;
const MAX_AAB_COMPRESSED_METADATA: u64 = 4 * 1024 * 1024;
const MAX_CENTRAL_DIRECTORY: u64 = 64 * 1024 * 1024;
const MAX_ZIP_ENTRIES: u16 = 50_000;
const MAX_MEMBER_NAME: usize = 1024;
type Result<T> = std::result::Result<T, &'static str>;

#[derive(Clone)]
struct Selected {
    index: usize,
    name: Vec<u8>,
    offset: u64,
    flags: u16,
    method: u16,
    crc: u32,
    compressed: u64,
    uncompressed: u64,
    central_start: u64,
}

fn u16at(b: &[u8], i: usize) -> u16 {
    u16::from_le_bytes([b[i], b[i + 1]])
}
fn u32at(b: &[u8], i: usize) -> u32 {
    u32::from_le_bytes([b[i], b[i + 1], b[i + 2], b[i + 3]])
}
fn io<T>(r: std::io::Result<T>) -> Result<T> {
    r.map_err(|_| "ARCHIVE_INVALID")
}
fn safe_member(name: &str) -> bool {
    let normalized = name.strip_suffix('/').unwrap_or(name);
    !normalized.is_empty()
        && !normalized.contains(['\\', ':'])
        && !normalized.chars().any(char::is_control)
        && normalized
            .split('/')
            .all(|p| !p.is_empty() && p != "." && p != "..")
}
fn is_root_plist(name: &str) -> bool {
    let mut parts = name.split('/');
    parts.next() == Some("Payload")
        && parts
            .next()
            .is_some_and(|p| p.ends_with(".app") && p.len() > 4)
        && parts.next() == Some("Info.plist")
        && parts.next().is_none()
}

struct MemberName {
    original: String,
    is_directory: bool,
}

// Full member names are indexed by their ASCII-folded spelling. Adjacent keys
// in this sorted index also expose different case spellings of an implicit
// directory shared by two otherwise distinct files.
fn validate_namespace(names: &BTreeMap<String, MemberName>) -> Result<()> {
    let mut previous: Option<(&String, &MemberName)> = None;
    for (folded, member) in names {
        if let Some((prior_key, prior)) = previous {
            let shared = prior_key
                .bytes()
                .zip(folded.bytes())
                .take_while(|(a, b)| a == b)
                .count();
            if let Some(last_slash) = folded.as_bytes()[..shared].iter().rposition(|b| *b == b'/') {
                let boundary = last_slash + 1;
                if prior.original.as_bytes()[..boundary] != member.original.as_bytes()[..boundary] {
                    return Err("ARCHIVE_INVALID");
                }
            }
        }
        // An exact path can be followed by sibling names sorting before its
        // children, so use a prefix-range lookup instead of an adjacent-key test.
        let prefix = format!("{folded}/");
        if let Some((child_key, child)) = names.range(prefix.clone()..).next()
            && child_key.starts_with(&prefix)
            && (!member.is_directory
                || child.original.as_bytes()[..member.original.len()]
                    != *member.original.as_bytes())
        {
            return Err("ARCHIVE_INVALID");
        }
        previous = Some((folded, member));
    }
    Ok(())
}

fn verify_selected_flags(flags: u16, method: u16, aab: bool) -> Result<()> {
    // IPA remains fail-closed for streamed descriptors. The AAB-specific
    // contiguous local-header validator below verifies classic descriptors
    // against the central directory and all neighboring member boundaries.
    if flags & 0x0008 != 0 && !aab {
        return Err("METADATA_UNSUPPORTED");
    }
    // UTF-8 filename flag, and for Deflate only the compression-option bits.
    // All other general-purpose flags (including patched data and masked header
    // values) are outside this selected metadata parser's supported subset.
    let allowed = 0x0800 | if method == 8 { 0x0006 } else { 0 } | if aab { 0x0008 } else { 0 };
    if flags & !allowed != 0 {
        return Err("ARCHIVE_INVALID");
    }
    Ok(())
}

// Validate the bounded, classic single-disk central directory before asking a ZIP
// library to allocate its index. Also reject duplicate names the library could merge.
fn locate(file: &mut File, size: u64, aab: bool) -> Result<(Selected, Option<Selected>, usize)> {
    let tail_len = size.min(22 + 65535) as usize;
    if tail_len < 22 {
        return Err("ARCHIVE_INVALID");
    }
    io(file.seek(SeekFrom::End(-(tail_len as i64))))?;
    let mut tail = vec![0; tail_len];
    io(file.read_exact(&mut tail))?;
    let mut candidates = (0..=tail_len - 22).filter(|i| {
        &tail[*i..*i + 4] == b"PK\x05\x06"
            && *i + 22 + usize::from(u16at(&tail, *i + 20)) == tail_len
    });
    let eocd = candidates.next().ok_or("ARCHIVE_INVALID")?;
    if candidates.next().is_some() || u16at(&tail, eocd + 4) != 0 || u16at(&tail, eocd + 6) != 0 {
        return Err("ARCHIVE_INVALID");
    }
    let count = u16at(&tail, eocd + 10);
    if count != u16at(&tail, eocd + 8) || count == 0 || count == u16::MAX {
        return Err("ARCHIVE_INVALID");
    }
    let central_len = u64::from(u32at(&tail, eocd + 12));
    let central_start = u64::from(u32at(&tail, eocd + 16));
    if count > MAX_ZIP_ENTRIES || central_len > MAX_CENTRAL_DIRECTORY {
        return Err("LIMIT_EXCEEDED");
    }
    let central_end = size - tail_len as u64 + eocd as u64;
    if central_start.checked_add(central_len) != Some(central_end)
        || central_len < u64::from(count) * 46
    {
        return Err("ARCHIVE_INVALID");
    }
    let mut names = BTreeMap::new();
    let mut root_apps = BTreeSet::new();
    let mut offsets = BTreeSet::new();
    let mut selected = None;
    let mut marker = None;
    let mut layout = Vec::new();
    io(file.seek(SeekFrom::Start(central_start)))?;
    for index in 0..usize::from(count) {
        let position = io(file.stream_position())?;
        if position.checked_add(46).is_none_or(|n| n > central_end) {
            return Err("ARCHIVE_INVALID");
        }
        let mut header = [0; 46];
        io(file.read_exact(&mut header))?;
        if &header[..4] != b"PK\x01\x02" || u16at(&header, 34) != 0 {
            return Err("ARCHIVE_INVALID");
        }
        let flags = u16at(&header, 8);
        let method = u16at(&header, 10);
        let crc = u32at(&header, 16);
        let compressed = u64::from(u32at(&header, 20));
        let uncompressed = u64::from(u32at(&header, 24));
        let name_len = usize::from(u16at(&header, 28));
        let extra_len = u64::from(u16at(&header, 30));
        let comment_len = u64::from(u16at(&header, 32));
        let offset = u64::from(u32at(&header, 42));
        if name_len == 0
            || name_len > MAX_MEMBER_NAME
            || flags & 1 != 0
            || !matches!(method, 0 | 8)
            || [compressed, uncompressed, offset].contains(&u64::from(u32::MAX))
            || offset.checked_add(30).is_none_or(|n| n > central_start)
            || !offsets.insert(offset)
        {
            return Err("ARCHIVE_INVALID");
        }
        let next = position
            .checked_add(46 + name_len as u64 + extra_len + comment_len)
            .filter(|n| *n <= central_end)
            .ok_or("ARCHIVE_INVALID")?;
        let mut raw_name = vec![0; name_len];
        io(file.read_exact(&mut raw_name))?;
        let name = std::str::from_utf8(&raw_name).map_err(|_| "ARCHIVE_INVALID")?;
        if !safe_member(name) {
            return Err("ARCHIVE_INVALID");
        }
        let is_directory = name.ends_with('/');
        let original = name.strip_suffix('/').unwrap_or(name).to_owned();
        let folded = original.to_ascii_lowercase();
        let external_attributes = u32at(&header, 38);
        let mode = (external_attributes >> 16) & 0o170000;
        if is_directory && (uncompressed != 0 || crc != 0 || (mode != 0 && mode != 0o040000)) {
            return Err("ARCHIVE_INVALID");
        }
        let mut parts = folded.split('/');
        if parts.next() == Some("payload")
            && let Some(root) = parts.next().filter(|name| name.ends_with(".app"))
        {
            root_apps.insert(root.to_owned());
        }
        if names
            .insert(
                folded,
                MemberName {
                    original,
                    is_directory,
                },
            )
            .is_some()
        {
            return Err("ARCHIVE_INVALID");
        }
        let select = if aab {
            name == "base/manifest/AndroidManifest.xml"
        } else {
            is_root_plist(name)
        };
        let is_marker = aab && name == "BundleConfig.pb";
        if aab {
            verify_selected_flags(flags, method, true)?;
            // DOS directory/volume-label attributes must not contradict
            // the indexed regular member spelling and Unix file type.
            if external_attributes & 0x08 != 0 || (!is_directory && external_attributes & 0x10 != 0)
            {
                return Err("ARCHIVE_INVALID");
            }
            if !is_directory && mode != 0 && mode != 0o100000 {
                return Err("ARCHIVE_INVALID");
            }
            if method == 0 && compressed != uncompressed {
                return Err("ARCHIVE_INVALID");
            }
            // Local and central Unicode path extras can give a member an
            // alternate effective name. ZIP64 would change the size contract.
            let mut extra = vec![0; extra_len as usize];
            io(file.read_exact(&mut extra))?;
            validate_aab_extra(&extra)?;
        }
        if select || is_marker || aab {
            let entry = Selected {
                index,
                name: raw_name,
                offset,
                flags,
                method,
                crc,
                compressed,
                uncompressed,
                central_start,
            };
            if select {
                if selected.is_some() {
                    return Err("METADATA_INVALID");
                }
                verify_selected_flags(flags, method, aab)?;
                if mode != 0 && mode != 0o100000 {
                    return Err("ARCHIVE_INVALID");
                }
                selected = Some(entry.clone());
            }
            if is_marker {
                if marker.is_some() || (mode != 0 && mode != 0o100000) {
                    return Err("ARCHIVE_INVALID");
                }
                marker = Some(entry.clone());
            }
            if aab {
                layout.push(entry);
            }
        }
        io(file.seek(SeekFrom::Start(next)))?;
    }
    if io(file.stream_position())? != central_end {
        return Err("ARCHIVE_INVALID");
    }
    validate_namespace(&names)?;
    if !aab && root_apps.len() > 1 {
        return Err("METADATA_INVALID");
    }
    if aab {
        if marker.is_none() {
            return Err("METADATA_UNSUPPORTED");
        }
        layout.sort_unstable_by_key(|entry| entry.offset);
        if layout.first().is_none_or(|entry| entry.offset != 0) {
            return Err("ARCHIVE_INVALID");
        }
        for (index, entry) in layout.iter().enumerate() {
            let boundary = layout
                .get(index + 1)
                .map_or(central_start, |next| next.offset);
            validate_aab_local(file, entry, boundary)?;
        }
    }
    Ok((
        selected.ok_or("METADATA_MISSING")?,
        marker,
        usize::from(count),
    ))
}

fn validate_aab_extra(mut bytes: &[u8]) -> Result<()> {
    while !bytes.is_empty() {
        if bytes.len() < 4 {
            return Err("ARCHIVE_INVALID");
        }
        let tag = u16at(bytes, 0);
        let len = usize::from(u16at(bytes, 2));
        if matches!(tag, 0x0001 | 0x7075 | 0x756e | 0x9901) {
            return Err("METADATA_UNSUPPORTED");
        }
        bytes = bytes.get(4 + len..).ok_or("ARCHIVE_INVALID")?;
    }
    Ok(())
}

// The supported AAB container uses contiguous classic member records, no
// preamble, no unindexed local data, and no gaps before the central directory.
// Validate every indexed local header before trusting the selected member;
// alternate local names/offsets cannot disguise a duplicate base or marker.
// ZIP bit 3 is supported only here, not for IPA: local CRC/sizes must be zero,
// and the immediately following, uniquely bounded classic descriptor must
// carry the exact central CRC and sizes (signed or unsigned).
fn validate_aab_local(file: &mut File, entry: &Selected, boundary: u64) -> Result<()> {
    if entry
        .offset
        .checked_add(30)
        .is_none_or(|end| end > boundary)
    {
        return Err("ARCHIVE_INVALID");
    }
    io(file.seek(SeekFrom::Start(entry.offset)))?;
    let mut header = [0; 30];
    io(file.read_exact(&mut header))?;
    if &header[..4] != b"PK\x03\x04"
        || u16at(&header, 6) != entry.flags
        || u16at(&header, 8) != entry.method
        || usize::from(u16at(&header, 26)) != entry.name.len()
    {
        return Err("ARCHIVE_INVALID");
    }
    let descriptor = entry.flags & 0x0008 != 0;
    let local_crc = u32at(&header, 14);
    let local_compressed = u64::from(u32at(&header, 18));
    let local_uncompressed = u64::from(u32at(&header, 22));
    if descriptor {
        if local_crc != 0 || local_compressed != 0 || local_uncompressed != 0 {
            return Err("ARCHIVE_INVALID");
        }
    } else if local_crc != entry.crc
        || local_compressed != entry.compressed
        || local_uncompressed != entry.uncompressed
    {
        return Err("ARCHIVE_INVALID");
    }
    let extra_len = usize::from(u16at(&header, 28));
    let data_start = entry
        .offset
        .checked_add(30 + entry.name.len() as u64 + extra_len as u64)
        .ok_or("ARCHIVE_INVALID")?;
    let data_end = data_start
        .checked_add(entry.compressed)
        .filter(|end| *end <= boundary)
        .ok_or("ARCHIVE_INVALID")?;
    let mut name = vec![0; entry.name.len()];
    io(file.read_exact(&mut name))?;
    if name != entry.name {
        return Err("ARCHIVE_INVALID");
    }
    let mut extra = vec![0; extra_len];
    io(file.read_exact(&mut extra))?;
    validate_aab_extra(&extra)?;
    if !descriptor {
        return if data_end == boundary {
            Ok(())
        } else {
            Err("ARCHIVE_INVALID")
        };
    }
    let remaining = boundary - data_end;
    let mut trailer = [0; 16];
    if !matches!(remaining, 12 | 16) {
        return Err("ARCHIVE_INVALID");
    }
    io(file.seek(SeekFrom::Start(data_end)))?;
    io(file.read_exact(&mut trailer[..remaining as usize]))?;
    let start = if remaining == 16 {
        if &trailer[..4] != b"PK\x07\x08" {
            return Err("ARCHIVE_INVALID");
        }
        4
    } else {
        0
    };
    if u32at(&trailer, start) != entry.crc
        || u64::from(u32at(&trailer, start + 4)) != entry.compressed
        || u64::from(u32at(&trailer, start + 8)) != entry.uncompressed
    {
        return Err("ARCHIVE_INVALID");
    }
    Ok(())
}

fn validate_local(file: &mut File, selected: &Selected) -> Result<()> {
    io(file.seek(SeekFrom::Start(selected.offset)))?;
    let mut header = [0; 30];
    io(file.read_exact(&mut header))?;
    if &header[..4] != b"PK\x03\x04"
        || u16at(&header, 6) != selected.flags
        || u16at(&header, 8) != selected.method
        || usize::from(u16at(&header, 26)) != selected.name.len()
    {
        return Err("ARCHIVE_INVALID");
    }
    if u32at(&header, 14) != selected.crc
        || u64::from(u32at(&header, 18)) != selected.compressed
        || u64::from(u32at(&header, 22)) != selected.uncompressed
    {
        return Err("ARCHIVE_INVALID");
    }
    let data_start = selected
        .offset
        .checked_add(30 + selected.name.len() as u64 + u64::from(u16at(&header, 28)))
        .ok_or("ARCHIVE_INVALID")?;
    if data_start
        .checked_add(selected.compressed)
        .is_none_or(|end| end > selected.central_start)
    {
        return Err("ARCHIVE_INVALID");
    }
    let mut name = vec![0; selected.name.len()];
    io(file.read_exact(&mut name))?;
    if name != selected.name {
        return Err("ARCHIVE_INVALID");
    }
    Ok(())
}
fn read_selected(archive: &mut ZipArchive<&mut File>, selected: &Selected) -> Result<Vec<u8>> {
    if selected.uncompressed > MAX_METADATA
        || selected.uncompressed > selected.compressed.saturating_mul(MAX_METADATA_RATIO)
    {
        return Err("LIMIT_EXCEEDED");
    }
    let entry = archive
        .by_index(selected.index)
        .map_err(|_| "ARCHIVE_INVALID")?;
    if entry.name_raw() != selected.name
        || entry.header_start() != selected.offset
        || entry.size() != selected.uncompressed
        || entry.compressed_size() != selected.compressed
        || entry.encrypted()
        || !matches!(
            entry.compression(),
            CompressionMethod::Stored | CompressionMethod::Deflated
        )
    {
        return Err("ARCHIVE_INVALID");
    }
    let mut bytes = Vec::new();
    io(entry.take(MAX_METADATA + 1).read_to_end(&mut bytes))?;
    if bytes.len() as u64 > MAX_METADATA {
        return Err("LIMIT_EXCEEDED");
    }
    if bytes.len() as u64 != selected.uncompressed {
        return Err("ARCHIVE_INVALID");
    }
    // The bounded read reaches EOF for valid entries; additionally check the CRC
    // rather than relying on the ZIP library's EOF validation behavior.
    if crc32fast::hash(&bytes) != selected.crc {
        return Err("ARCHIVE_INVALID");
    }
    Ok(bytes)
}

pub fn read_plist(file: &mut File, size: u64) -> Result<Vec<u8>> {
    let (selected, _, count) = locate(file, size, false)?;
    // Preserve the existing IPA format/size-check ordering.
    if selected.uncompressed > MAX_METADATA
        || selected.uncompressed > selected.compressed.saturating_mul(MAX_METADATA_RATIO)
    {
        return Err("LIMIT_EXCEEDED");
    }
    validate_local(file, &selected)?;
    io(file.rewind())?;
    let mut archive = ZipArchive::new(file).map_err(|_| "ARCHIVE_INVALID")?;
    if archive.len() != count {
        return Err("ARCHIVE_INVALID");
    }
    read_selected(&mut archive, &selected)
}

pub fn read_aab_manifest(file: &mut File, size: u64) -> Result<Vec<u8>> {
    let (selected, marker, count) = locate(file, size, true)?;
    io(file.rewind())?;
    let mut archive = ZipArchive::new(file).map_err(|_| "ARCHIVE_INVALID")?;
    if archive.len() != count {
        return Err("ARCHIVE_INVALID");
    }
    // BundleConfig.pb is a required container marker, not a parsed or
    // validated resource contract. Check its bounded bytes and CRC as well.
    read_aab_selected(&mut archive, &marker.ok_or("METADATA_UNSUPPORTED")?)?;
    read_aab_selected(&mut archive, &selected)
}

fn read_aab_selected(archive: &mut ZipArchive<&mut File>, selected: &Selected) -> Result<Vec<u8>> {
    // Output and compressed input are independently bounded. The ordinary
    // ZIP reader may stop at stream EOF without accounting for remaining
    // bytes in the declared compressed span, so validate the exact raw
    // stream consumed for both identity bytes and the required marker.
    if selected.uncompressed > MAX_METADATA
        || selected.compressed > MAX_AAB_COMPRESSED_METADATA
        || selected.uncompressed > selected.compressed.saturating_mul(MAX_METADATA_RATIO)
    {
        return Err("LIMIT_EXCEEDED");
    }
    let entry = archive
        .by_index_raw(selected.index)
        .map_err(|_| "ARCHIVE_INVALID")?;
    if entry.name_raw() != selected.name
        || entry.header_start() != selected.offset
        || entry.size() != selected.uncompressed
        || entry.compressed_size() != selected.compressed
        || entry.encrypted()
        || !matches!(
            entry.compression(),
            CompressionMethod::Stored | CompressionMethod::Deflated
        )
    {
        return Err("ARCHIVE_INVALID");
    }
    let mut compressed = Vec::new();
    io(entry
        .take(MAX_AAB_COMPRESSED_METADATA + 1)
        .read_to_end(&mut compressed))?;
    if compressed.len() as u64 != selected.compressed {
        return Err("ARCHIVE_INVALID");
    }
    let bytes = match selected.method {
        0 => compressed,
        8 => {
            use flate2::{Decompress, FlushDecompress, Status};
            let mut decoder = Decompress::new(false);
            // One extra byte distinguishes declared output size from a longer
            // stream without growing the buffer or looping on malformed input.
            let mut out = vec![0; selected.uncompressed as usize + 1];
            let status = decoder
                .decompress(&compressed, &mut out, FlushDecompress::Finish)
                .map_err(|_| "ARCHIVE_INVALID")?;
            if status != Status::StreamEnd
                || decoder.total_in() != selected.compressed
                || decoder.total_out() != selected.uncompressed
            {
                return Err("ARCHIVE_INVALID");
            }
            out.truncate(selected.uncompressed as usize);
            out
        }
        _ => return Err("ARCHIVE_INVALID"),
    };
    if bytes.len() as u64 != selected.uncompressed || crc32fast::hash(&bytes) != selected.crc {
        return Err("ARCHIVE_INVALID");
    }
    Ok(bytes)
}
