// Original bounded reader for the identity-bearing subset of AAPT2 protobuf XML.
// Field numbers are from AOSP tools/aapt2/Resources.proto; this is not a
// generated schema, Android manifest validator, or resource resolver.
use crate::plan::{Identity, Platform, safe_aab_version, valid_app_id};
use std::collections::BTreeSet;

type Result<T> = std::result::Result<T, &'static str>;
const INVALID: &str = "METADATA_INVALID";
const UNSUPPORTED: &str = "METADATA_UNSUPPORTED";
const MISSING: &str = "METADATA_MISSING";
const LIMIT: &str = "LIMIT_EXCEEDED";
const ANDROID: &str = "http://schemas.android.com/apk/res/android";
const VERSION_CODE_ID: u32 = 0x0101021b;
const VERSION_NAME_ID: u32 = 0x0101021c;
const VERSION_MAJOR_ID: u32 = 0x01010576;
const FEATURE_SPLIT_ID: u32 = 0x0101055b;
const MAX_VERSION_CODE: i32 = 2_100_000_000;
const MAX_FIELDS: usize = 20_000;
const MAX_DEPTH: usize = 32;

#[derive(Default)]
struct Budget {
    fields: usize,
}
impl Budget {
    fn field(&mut self) -> Result<()> {
        self.fields += 1;
        if self.fields > MAX_FIELDS {
            return Err(LIMIT);
        }
        Ok(())
    }
}
#[derive(Clone, Copy)]
enum Wire<'a> {
    Var(u64),
    Bytes(&'a [u8]),
    Fixed32,
}
impl<'a> Wire<'a> {
    fn bytes(self) -> Result<&'a [u8]> {
        match self {
            Self::Bytes(v) => Ok(v),
            _ => Err(INVALID),
        }
    }
    fn text(self) -> Result<&'a str> {
        std::str::from_utf8(self.bytes()?).map_err(|_| INVALID)
    }
    fn uint(self) -> Result<u64> {
        match self {
            Self::Var(v) => Ok(v),
            _ => Err(INVALID),
        }
    }
    fn uint32(self) -> Result<u32> {
        self.uint()?.try_into().map_err(|_| INVALID)
    }
    fn int32(self) -> Result<i32> {
        let n = self.uint()?;
        // Canonical protobuf int32 negatives are sign-extended to 64 bits.
        if n <= i32::MAX as u64 || n >= i32::MIN as i64 as u64 {
            Ok(n as i32)
        } else {
            Err(INVALID)
        }
    }
    fn boolean(self) -> Result<bool> {
        match self.uint()? {
            0 => Ok(false),
            1 => Ok(true),
            _ => Err(INVALID),
        }
    }
    fn fixed32(self) -> Result<()> {
        match self {
            Self::Fixed32 => Ok(()),
            _ => Err(INVALID),
        }
    }
}
struct Reader<'a> {
    rest: &'a [u8],
}
impl<'a> Reader<'a> {
    fn new(rest: &'a [u8]) -> Self {
        Self { rest }
    }
    fn take(&mut self, len: usize) -> Result<&'a [u8]> {
        if len > self.rest.len() {
            return Err(INVALID);
        }
        let (v, remaining) = self.rest.split_at(len);
        self.rest = remaining;
        Ok(v)
    }
    fn varint(&mut self) -> Result<u64> {
        let mut n = 0u64;
        for i in 0..10 {
            let b = self.take(1)?[0];
            if i == 9 && b > 1 {
                return Err(INVALID);
            }
            n |= u64::from(b & 0x7f) << (i * 7);
            if b & 0x80 == 0 {
                // A longer encoding of the same value creates an ambiguous
                // input contract. Require the minimal varint representation.
                if i != 0 && b == 0 {
                    return Err(INVALID);
                }
                return Ok(n);
            }
        }
        Err(INVALID)
    }
    fn next(&mut self, budget: &mut Budget) -> Result<Option<(u32, Wire<'a>)>> {
        if self.rest.is_empty() {
            return Ok(None);
        }
        budget.field()?;
        let tag = self.varint()?;
        let field = tag >> 3;
        if field == 0 || field > 0x1fff_ffff || (19_000..=19_999).contains(&field) {
            return Err(INVALID);
        }
        let v = match tag & 7 {
            0 => Wire::Var(self.varint()?),
            2 => {
                let length: usize = self.varint()?.try_into().map_err(|_| LIMIT)?;
                Wire::Bytes(self.take(length)?)
            }
            5 => {
                self.take(4)?;
                Wire::Fixed32
            }
            // No supported XML-subset schema field is fixed64 or a group.
            // Unknown wire formats are never silently skipped.
            _ => return Err(INVALID),
        };
        Ok(Some((field as u32, v)))
    }
}
fn once(seen: &mut u64, f: u32) -> Result<()> {
    let bit = 1u64.checked_shl(f).ok_or(UNSUPPORTED)?;
    if *seen & bit != 0 {
        return Err(INVALID);
    }
    *seen |= bit;
    Ok(())
}

fn source(bytes: &[u8], budget: &mut Budget) -> Result<()> {
    let mut r = Reader::new(bytes);
    let mut seen = 0;
    while let Some((f, w)) = r.next(budget)? {
        once(&mut seen, f)?;
        match f {
            1 | 2 => {
                w.uint32()?;
            }
            _ => return Err(UNSUPPORTED),
        }
    }
    Ok(())
}
fn local_name(s: &str) -> bool {
    // XML names here are local names, not prefix-qualified spellings.
    let mut chars = s.chars();
    chars.next().is_some_and(|c| c.is_alphabetic() || c == '_')
        && chars.all(|c| c.is_alphanumeric() || matches!(c, '_' | '-' | '.'))
}
fn namespace(s: &str) -> bool {
    !s.chars().any(|c| c.is_control() || c.is_whitespace())
}
fn declaration<'a>(bytes: &'a [u8], budget: &mut Budget) -> Result<&'a str> {
    let mut r = Reader::new(bytes);
    let mut seen = 0;
    let mut prefix = "";
    let mut uri = "";
    while let Some((f, w)) = r.next(budget)? {
        once(&mut seen, f)?;
        match f {
            1 => prefix = w.text()?,
            2 => uri = w.text()?,
            3 => source(w.bytes()?, budget)?,
            _ => return Err(UNSUPPORTED),
        }
    }
    if (!prefix.is_empty() && !local_name(prefix)) || !namespace(uri) {
        return Err(INVALID);
    }
    Ok(prefix)
}

fn single_string<'a>(bytes: &'a [u8], budget: &mut Budget) -> Result<&'a str> {
    let mut r = Reader::new(bytes);
    let mut seen = 0;
    let mut value = "";
    while let Some((f, w)) = r.next(budget)? {
        once(&mut seen, f)?;
        if f != 1 {
            return Err(UNSUPPORTED);
        }
        value = w.text()?;
    }
    Ok(value)
}
fn bool_wrapper(bytes: &[u8], budget: &mut Budget) -> Result<()> {
    let mut r = Reader::new(bytes);
    let mut seen = 0;
    while let Some((f, w)) = r.next(budget)? {
        once(&mut seen, f)?;
        if f != 1 {
            return Err(UNSUPPORTED);
        }
        w.boolean()?;
    }
    Ok(())
}
fn reference(bytes: &[u8], budget: &mut Budget) -> Result<()> {
    let mut r = Reader::new(bytes);
    let mut seen = 0;
    while let Some((f, w)) = r.next(budget)? {
        once(&mut seen, f)?;
        match f {
            1 => {
                if w.uint32()? > 1 {
                    return Err(UNSUPPORTED);
                }
            }
            2 | 6 => {
                w.uint32()?;
            }
            3 => {
                w.text()?;
            }
            4 | 7 => {
                w.boolean()?;
            }
            5 => bool_wrapper(w.bytes()?, budget)?,
            _ => return Err(UNSUPPORTED),
        }
    }
    Ok(())
}
fn span(bytes: &[u8], budget: &mut Budget) -> Result<()> {
    let mut r = Reader::new(bytes);
    let mut seen = 0;
    while let Some((f, w)) = r.next(budget)? {
        once(&mut seen, f)?;
        match f {
            1 => {
                w.text()?;
            }
            2 | 3 => {
                w.uint32()?;
            }
            _ => return Err(UNSUPPORTED),
        }
    }
    Ok(())
}
fn styled_string(bytes: &[u8], budget: &mut Budget) -> Result<()> {
    let mut r = Reader::new(bytes);
    let mut seen = 0;
    while let Some((f, w)) = r.next(budget)? {
        match f {
            1 => {
                once(&mut seen, f)?;
                w.text()?;
            }
            2 => span(w.bytes()?, budget)?,
            _ => return Err(UNSUPPORTED),
        }
    }
    Ok(())
}
fn file_reference(bytes: &[u8], budget: &mut Budget) -> Result<()> {
    let mut r = Reader::new(bytes);
    let mut seen = 0;
    while let Some((f, w)) = r.next(budget)? {
        once(&mut seen, f)?;
        match f {
            1 => {
                w.text()?;
            }
            2 => {
                if w.uint32()? > 3 {
                    return Err(UNSUPPORTED);
                }
            }
            _ => return Err(UNSUPPORTED),
        }
    }
    Ok(())
}

#[derive(Clone, Copy)]
enum Primitive {
    Decimal(i32),
    Other,
}
fn primitive(bytes: &[u8], budget: &mut Budget) -> Result<Primitive> {
    let mut r = Reader::new(bytes);
    let (f, w) = r.next(budget)?.ok_or(INVALID)?;
    let p = match f {
        1 | 2 => {
            if !w.bytes()?.is_empty() {
                return Err(UNSUPPORTED);
            }
            Primitive::Other
        }
        3..=5 => {
            w.fixed32()?;
            Primitive::Other
        }
        6 => Primitive::Decimal(w.int32()?),
        7 | 9..=14 => {
            w.uint32()?;
            Primitive::Other
        }
        8 => {
            w.boolean()?;
            Primitive::Other
        }
        _ => return Err(UNSUPPORTED),
    };
    if r.next(budget)?.is_some() {
        return Err(INVALID);
    }
    Ok(p)
}

#[derive(Clone, Copy)]
enum ItemKind<'a> {
    String(&'a str),
    Primitive(Primitive),
    Other,
}
#[derive(Clone, Copy)]
struct Item<'a> {
    value: ItemKind<'a>,
    flagged: bool,
}
fn item<'a>(bytes: &'a [u8], budget: &mut Budget) -> Result<Item<'a>> {
    let mut r = Reader::new(bytes);
    let mut seen = 0;
    let mut value = None;
    let mut flagged = false;
    while let Some((f, w)) = r.next(budget)? {
        once(&mut seen, f)?;
        if (1..=7).contains(&f) {
            if value.is_some() {
                return Err(INVALID);
            }
            value = Some(match f {
                1 => {
                    reference(w.bytes()?, budget)?;
                    ItemKind::Other
                }
                2 => ItemKind::String(single_string(w.bytes()?, budget)?),
                3 => {
                    single_string(w.bytes()?, budget)?;
                    ItemKind::Other
                }
                4 => {
                    styled_string(w.bytes()?, budget)?;
                    ItemKind::Other
                }
                5 => {
                    file_reference(w.bytes()?, budget)?;
                    ItemKind::Other
                }
                6 => {
                    if !w.bytes()?.is_empty() {
                        return Err(UNSUPPORTED);
                    }
                    ItemKind::Other
                }
                7 => ItemKind::Primitive(primitive(w.bytes()?, budget)?),
                _ => unreachable!(),
            });
        } else {
            flagged = true;
            match f {
                8 => {
                    w.uint32()?;
                }
                9 => {
                    w.boolean()?;
                }
                10 => {
                    w.text()?;
                }
                _ => return Err(UNSUPPORTED),
            }
        }
    }
    Ok(Item {
        value: value.ok_or(INVALID)?,
        flagged,
    })
}

struct Attribute<'a> {
    ns: &'a str,
    name: &'a str,
    raw: Option<&'a str>,
    id: u32,
    compiled: Option<Item<'a>>,
}
fn attribute<'a>(bytes: &'a [u8], budget: &mut Budget) -> Result<Attribute<'a>> {
    let mut r = Reader::new(bytes);
    let mut seen = 0;
    let mut a = Attribute {
        ns: "",
        name: "",
        raw: None,
        id: 0,
        compiled: None,
    };
    while let Some((f, w)) = r.next(budget)? {
        once(&mut seen, f)?;
        match f {
            1 => a.ns = w.text()?,
            2 => a.name = w.text()?,
            3 => a.raw = Some(w.text()?),
            4 => source(w.bytes()?, budget)?,
            5 => a.id = w.uint32()?,
            6 => a.compiled = Some(item(w.bytes()?, budget)?),
            _ => return Err(UNSUPPORTED),
        }
    }
    if !local_name(a.name) || !namespace(a.ns) {
        return Err(INVALID);
    }
    Ok(a)
}

impl<'a> Attribute<'a> {
    fn literal(&self) -> Result<&'a str> {
        let value = match self.compiled {
            None => self.raw.ok_or(MISSING)?,
            Some(Item {
                value: ItemKind::String(s),
                flagged: false,
            }) => {
                if self.raw.is_some_and(|raw| raw != s) {
                    return Err(INVALID);
                }
                s
            }
            _ => return Err(UNSUPPORTED),
        };
        if value.is_empty() || value.starts_with(['@', '?']) || value.contains("${") {
            return Err(UNSUPPORTED);
        }
        Ok(value)
    }
    fn decimal(&self) -> Result<i32> {
        let Some(Item {
            value: ItemKind::Primitive(Primitive::Decimal(n)),
            flagged: false,
        }) = self.compiled
        else {
            return Err(UNSUPPORTED);
        };
        if self.raw.is_some_and(|raw| raw != n.to_string()) {
            return Err(INVALID);
        }
        Ok(n)
    }
}
#[derive(Default)]
struct Fields<'a> {
    package: Option<&'a str>,
    version: Option<&'a str>,
    build: Option<i32>,
}
impl<'a> Fields<'a> {
    fn identity_attr(&mut self, a: &Attribute<'a>) -> Result<()> {
        // Bundletool's framework getters are keyed by resource ID. Never
        // accept a lookalike that disagrees with the attribute's expanded name.
        // Bundletool also resolves isFeatureSplit by framework ID. A
        // differently named attribute with that ID cannot be ignored.
        if a.id == FEATURE_SPLIT_ID {
            return Err(UNSUPPORTED);
        }
        match (a.id, a.ns, a.name) {
            (VERSION_CODE_ID, ANDROID, "versionCode")
            | (VERSION_NAME_ID, ANDROID, "versionName")
            | (VERSION_MAJOR_ID, ANDROID, "versionCodeMajor") => {}
            (VERSION_CODE_ID | VERSION_NAME_ID | VERSION_MAJOR_ID, _, _) => return Err(INVALID),
            (_, _, "versionCode" | "versionName" | "versionCodeMajor") => return Err(INVALID),
            _ => {}
        }
        match (a.ns, a.name) {
            ("", "package") if a.id == 0 => {
                let value = a.literal()?;
                if !valid_app_id(Platform::Android, value) {
                    return Err(INVALID);
                }
                if self.package.replace(value).is_some() {
                    return Err(INVALID);
                }
            }
            (_, "package") => return Err(INVALID),
            (ANDROID, "versionName") => {
                let value = a.literal()?;
                if !safe_aab_version(value) {
                    return Err(UNSUPPORTED);
                }
                if self.version.replace(value).is_some() {
                    return Err(INVALID);
                }
            }
            (ANDROID, "versionCode") => {
                let n = a.decimal()?;
                if !(1..=MAX_VERSION_CODE).contains(&n) {
                    return Err(UNSUPPORTED);
                }
                if self.build.replace(n).is_some() {
                    return Err(INVALID);
                }
            }
            (ANDROID, "versionCodeMajor") => {
                if a.decimal()? != 0 {
                    return Err(UNSUPPORTED);
                }
            }
            // Never mistake a split/configuration module's manifest for
            // the base. The current subset does not infer safe feature markers.
            (_, "split" | "configForSplit" | "isFeatureSplit") => return Err(UNSUPPORTED),
            _ => {}
        }
        Ok(())
    }
    fn finish(self) -> Result<Identity> {
        Ok(Identity {
            app_id: self.package.ok_or(MISSING)?.to_owned(),
            version: self.version.ok_or(MISSING)?.to_owned(),
            build: self.build.ok_or(MISSING)?.to_string(),
        })
    }
}
fn element(
    bytes: &[u8],
    root: bool,
    depth: usize,
    budget: &mut Budget,
) -> Result<Option<Identity>> {
    let mut r = Reader::new(bytes);
    let mut seen = 0;
    let mut ns = "";
    let mut name = "";
    let mut declarations = BTreeSet::new();
    let mut attrs = BTreeSet::new();
    let mut resource_ids = BTreeSet::new();
    let mut fields = Fields::default();
    while let Some((f, w)) = r.next(budget)? {
        match f {
            1 => {
                let prefix = declaration(w.bytes()?, budget)?;
                if !declarations.insert(prefix) {
                    return Err(INVALID);
                }
            }
            2 => {
                once(&mut seen, f)?;
                ns = w.text()?;
            }
            3 => {
                once(&mut seen, f)?;
                name = w.text()?;
            }
            4 => {
                let a = attribute(w.bytes()?, budget)?;
                if !attrs.insert((a.ns, a.name)) || (a.id != 0 && !resource_ids.insert(a.id)) {
                    return Err(INVALID);
                }
                if root {
                    fields.identity_attr(&a)?;
                }
            }
            5 => {
                node(w.bytes()?, false, depth + 1, budget)?;
            }
            _ => return Err(UNSUPPORTED),
        }
    }
    if !local_name(name) || !namespace(ns) {
        return Err(INVALID);
    }
    if root {
        if name != "manifest" || !ns.is_empty() {
            return Err(UNSUPPORTED);
        }
        Ok(Some(fields.finish()?))
    } else {
        Ok(None)
    }
}
fn node(bytes: &[u8], root: bool, depth: usize, budget: &mut Budget) -> Result<Option<Identity>> {
    if depth > MAX_DEPTH {
        return Err(LIMIT);
    }
    let mut r = Reader::new(bytes);
    let mut seen = 0;
    let mut value = None;
    while let Some((f, w)) = r.next(budget)? {
        once(&mut seen, f)?;
        match f {
            1 | 2 => {
                if value.is_some() {
                    return Err(INVALID);
                }
                value = Some(if f == 1 {
                    element(w.bytes()?, root, depth, budget)?
                } else {
                    if root {
                        return Err(UNSUPPORTED);
                    }
                    w.text()?;
                    None
                });
            }
            3 => source(w.bytes()?, budget)?,
            _ => return Err(UNSUPPORTED),
        }
    }
    value.ok_or(INVALID)
}
pub fn read(bytes: &[u8]) -> Result<Identity> {
    if bytes.is_empty() || bytes.starts_with(b"<") || bytes.starts_with(&[3, 0, 8, 0]) {
        return Err(UNSUPPORTED);
    }
    node(bytes, true, 1, &mut Budget::default())?.ok_or(INVALID)
}
