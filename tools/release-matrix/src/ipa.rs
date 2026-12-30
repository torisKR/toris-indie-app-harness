use crate::plan::{Identity, Platform, safe_value, valid_app_id};
use plist::stream::{BinaryReader, Event, OwnedEvent, XmlReader};
use std::{collections::BTreeMap, io::Cursor};

const MAX_EVENTS: usize = 20_000;
const MAX_DEPTH: usize = 32;
const MAX_SCALAR_BYTES: usize = 8 * 1024 * 1024;
const KEYS: [&str; 3] = [
    "CFBundleIdentifier",
    "CFBundleShortVersionString",
    "CFBundleVersion",
];

fn validate_binary_trailer(bytes: &[u8]) -> Result<(), &'static str> {
    if bytes.len() < 40 {
        return Err("METADATA_INVALID");
    }
    let offset = bytes.len() - 32;
    let trailer = &bytes[offset..];
    let size = u64::from(trailer[6]);
    let ref_size = trailer[7];
    let count = u64::from_be_bytes(trailer[8..16].try_into().map_err(|_| "METADATA_INVALID")?);
    let root = u64::from_be_bytes(trailer[16..24].try_into().map_err(|_| "METADATA_INVALID")?);
    let table = u64::from_be_bytes(trailer[24..32].try_into().map_err(|_| "METADATA_INVALID")?);
    if !matches!(size, 1 | 2 | 3 | 4 | 8)
        || !matches!(ref_size, 1 | 2 | 3 | 4 | 8)
        || count == 0
        || root >= count
        || table < 8
        || table.checked_add(count.checked_mul(size).ok_or("METADATA_INVALID")?)
            != Some(offset as u64)
    {
        return Err("METADATA_INVALID");
    }
    if count > MAX_EVENTS as u64 {
        return Err("LIMIT_EXCEEDED");
    }
    for raw in bytes[table as usize..offset].chunks_exact(size as usize) {
        let pos = raw.iter().fold(0u64, |n, b| (n << 8) | u64::from(*b));
        if !(8..table).contains(&pos) {
            return Err("METADATA_INVALID");
        }
    }
    Ok(())
}

enum Container {
    Dictionary { expect_key: bool },
    Array,
}
fn collect(
    mut input: impl Iterator<Item = Result<OwnedEvent, plist::Error>>,
) -> Result<Identity, &'static str> {
    match input.next().transpose().map_err(|_| "METADATA_INVALID")? {
        Some(Event::StartDictionary(n)) => {
            if n.is_some_and(|v| v > MAX_EVENTS as u64) {
                return Err("LIMIT_EXCEEDED");
            }
        }
        _ => return Err("METADATA_INVALID"),
    }
    let mut stack = vec![Container::Dictionary { expect_key: true }];
    let mut root_key = None::<String>;
    let mut values = BTreeMap::new();
    let mut scalar_bytes = 0usize;
    for (idx, event) in input.enumerate() {
        if idx >= MAX_EVENTS || stack.len() > MAX_DEPTH {
            return Err("LIMIT_EXCEEDED");
        }
        let event = event.map_err(|_| "METADATA_INVALID")?;
        if stack.is_empty() {
            return Err("METADATA_INVALID");
        }
        scalar_bytes = scalar_bytes
            .checked_add(match &event {
                Event::String(s) => s.len(),
                Event::Data(s) => s.len(),
                _ => 0,
            })
            .ok_or("LIMIT_EXCEEDED")?;
        if scalar_bytes > MAX_SCALAR_BYTES {
            return Err("LIMIT_EXCEEDED");
        }
        if matches!(event, Event::EndCollection) {
            if matches!(
                stack.last(),
                Some(Container::Dictionary { expect_key: false })
            ) {
                return Err("METADATA_INVALID");
            }
            stack.pop();
            continue;
        }
        let is_root = stack.len() == 1;
        if let Some(Container::Dictionary { expect_key }) = stack.last_mut() {
            if *expect_key {
                let Event::String(key) = event else {
                    return Err("METADATA_INVALID");
                };
                if is_root {
                    root_key = Some(key.into_owned());
                }
                *expect_key = false;
                continue;
            }
            *expect_key = true;
            if is_root {
                let key = root_key.take().ok_or("METADATA_INVALID")?;
                if KEYS.contains(&key.as_str()) {
                    let Event::String(value) = &event else {
                        return Err("METADATA_INVALID");
                    };
                    let valid = if key == KEYS[0] {
                        valid_app_id(Platform::Ios, value)
                    } else {
                        safe_value(value)
                    };
                    if !valid || values.insert(key, value.to_string()).is_some() {
                        return Err("METADATA_INVALID");
                    }
                }
            }
        }
        match event {
            Event::StartArray(n) | Event::StartDictionary(n)
                if n.is_some_and(|v| v > MAX_EVENTS as u64) =>
            {
                return Err("LIMIT_EXCEEDED");
            }
            Event::StartArray(_) => stack.push(Container::Array),
            Event::StartDictionary(_) => stack.push(Container::Dictionary { expect_key: true }),
            _ => {}
        }
        if stack.len() > MAX_DEPTH {
            return Err("LIMIT_EXCEEDED");
        }
    }
    if !stack.is_empty() {
        return Err("METADATA_INVALID");
    }
    let app_id = values.remove(KEYS[0]).ok_or("METADATA_MISSING")?;
    let version = values.remove(KEYS[1]).ok_or("METADATA_MISSING")?;
    let build = values.remove(KEYS[2]).ok_or("METADATA_MISSING")?;
    if !valid_app_id(Platform::Ios, &app_id) {
        return Err("METADATA_INVALID");
    }
    Ok(Identity {
        app_id,
        version,
        build,
    })
}

fn xml_space(s: &str) -> bool {
    s.bytes().all(|b| matches!(b, b' ' | b'\t' | b'\r' | b'\n'))
}

// The plist event decoder intentionally accepts a bare dictionary and may
// finish without requiring </plist>. Validate an explicit closed XML plist
// envelope, its one dictionary child, and EOF independently first. This is a
// bounded syntax/envelope check, not a general XML DTD validation engine.
fn validate_xml_envelope(text: &str) -> Result<(), &'static str> {
    use quick_xml::{Reader, events::Event as XmlEvent};
    let mut reader = Reader::from_str(text);
    reader.config_mut().check_end_names = true;
    reader.config_mut().allow_unmatched_ends = false;
    reader.config_mut().check_comments = true;
    reader.config_mut().expand_empty_elements = true;
    let mut depth = 0usize;
    let mut root_seen = false;
    let mut root_closed = false;
    let mut dictionary_seen = false;
    let mut doctype_seen = false;

    for i in 0..MAX_EVENTS * 4 {
        let event = reader.read_event().map_err(|_| "METADATA_INVALID")?;
        match event {
            XmlEvent::Start(tag) => {
                if depth == 0 {
                    if root_seen || tag.name().as_ref() != "plist" {
                        return Err("METADATA_INVALID");
                    }
                    let mut attrs = tag.attributes();
                    let version = attrs
                        .next()
                        .ok_or("METADATA_INVALID")?
                        .map_err(|_| "METADATA_INVALID")?;
                    if version.key.as_ref() != "version"
                        || version.value != "1.0"
                        || attrs.next().is_some()
                    {
                        return Err("METADATA_INVALID");
                    }
                    root_seen = true;
                } else {
                    // The plist DTD's value tags do not accept attributes.
                    if tag.attributes().next().is_some() {
                        return Err("METADATA_INVALID");
                    }
                    if depth == 1 {
                        if dictionary_seen || tag.name().as_ref() != "dict" {
                            return Err("METADATA_INVALID");
                        }
                        dictionary_seen = true;
                    }
                }
                depth += 1;
                if depth > MAX_DEPTH + 3 {
                    return Err("LIMIT_EXCEEDED");
                }
            }
            XmlEvent::End(tag) => {
                if depth == 0 {
                    return Err("METADATA_INVALID");
                }
                if depth == 1 {
                    if tag.name().as_ref() != "plist" || !dictionary_seen {
                        return Err("METADATA_INVALID");
                    }
                    root_closed = true;
                }
                depth -= 1;
            }
            XmlEvent::Text(text) => {
                if depth <= 1 && !xml_space(text.as_ref()) {
                    return Err("METADATA_INVALID");
                }
            }
            XmlEvent::CData(_) if depth <= 1 => return Err("METADATA_INVALID"),
            XmlEvent::GeneralRef(reference) => {
                if depth <= 1
                    || (!matches!(reference.as_ref(), "amp" | "lt" | "gt" | "apos" | "quot")
                        && !reference.as_ref().starts_with('#'))
                {
                    return Err("METADATA_INVALID");
                }
            }
            XmlEvent::Decl(decl) => {
                if i != 0
                    || root_seen
                    || doctype_seen
                    || decl.version().map_err(|_| "METADATA_INVALID")? != "1.0"
                {
                    return Err("METADATA_INVALID");
                }
                if let Some(enc) = decl.encoding()
                    && !enc
                        .map_err(|_| "METADATA_INVALID")?
                        .eq_ignore_ascii_case("UTF-8")
                {
                    return Err("METADATA_UNSUPPORTED");
                }
            }
            XmlEvent::DocType(doctype) => {
                // Never resolve external DTDs, and do not accept internal
                // subsets or entity declarations.
                let raw = doctype.as_ref();
                if root_seen
                    || doctype_seen
                    || raw.split_whitespace().next() != Some("plist")
                    || raw.contains('[')
                {
                    return Err("METADATA_INVALID");
                }
                doctype_seen = true;
            }
            XmlEvent::PI(_) | XmlEvent::Empty(_) => return Err("METADATA_INVALID"),
            XmlEvent::Eof => {
                return if root_seen && root_closed && dictionary_seen && depth == 0 {
                    Ok(())
                } else {
                    Err("METADATA_INVALID")
                };
            }
            XmlEvent::Comment(_) | XmlEvent::CData(_) => {}
        }
    }
    Err("LIMIT_EXCEEDED")
}

pub fn read(bytes: &[u8]) -> Result<Identity, &'static str> {
    if bytes.starts_with(b"bplist00") {
        validate_binary_trailer(bytes)?;
        collect(BinaryReader::new(Cursor::new(bytes)))
    } else {
        let text = std::str::from_utf8(bytes).map_err(|_| "METADATA_UNSUPPORTED")?;
        let text = text.strip_prefix('\u{feff}').unwrap_or(text);
        if !text.trim_start().starts_with('<') {
            return Err("METADATA_UNSUPPORTED");
        }
        validate_xml_envelope(text)?;
        collect(XmlReader::new(Cursor::new(bytes)))
    }
}
