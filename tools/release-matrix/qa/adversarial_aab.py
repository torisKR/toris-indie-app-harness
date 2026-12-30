#!/usr/bin/env python3
"""Original, synthetic-only release-matrix AAB adversarial probes.

No Gradle/SDK, signing, Android device, live store, or actual production artifact.
The fixtures are intentionally miniature classic ZIP/protobuf subsets, not claims
of installable Android applications. The explicit oracle is independent of Rust.
"""
from __future__ import annotations
import argparse
import binascii
from collections import Counter
from dataclasses import dataclass
import hashlib
import io
import json
from pathlib import Path
import random
import re
import struct
import subprocess
import tempfile
import time
import warnings
import zipfile
import zlib

SEED = 0xAAB7907
NS = "http://schemas.android.com/apk/res/android"
PACKAGE = "com.example.forest"
VERSION = "1.4.0"
BUILD = 130
VERSION_CODE = 0x0101021B
VERSION_NAME = 0x0101021C
VERSION_MAJOR = 0x01010576
FEATURE_SPLIT = 0x0101055B
MANIFEST = "base/manifest/AndroidManifest.xml"
MARKER = "BundleConfig.pb"
PRIVATEMARKER = "private-fixture-marker-984512-never-echo-on-error"

# This is not an Android schema implementation. It only encodes controlled
# test values using AOSP Resources.proto field/wire numbers.
def vi(n: int) -> bytes:
    assert 0 <= n < 1 << 64
    result = bytearray()
    while n >= 128:
        result.append((n & 127) | 128)
        n >>= 7
    result.append(n)
    return bytes(result)


def v(field: int, value: int) -> bytes:
    return vi(field << 3) + vi(value)


def b(field: int, value: bytes | str) -> bytes:
    if isinstance(value, str):
        value = value.encode("utf-8")
    return vi((field << 3) | 2) + vi(len(value)) + value


def item_str(plain: bytes | str) -> bytes:
    return b(2, b(1, plain))


def item_int(n: int) -> bytes:
    return b(7, v(6, n))


def attr(name: str | bytes, raw: str | bytes | None = None, ns: str | bytes | None = None,
         rid: int | None = None, compiled: bytes | None = None, *, extra: bytes = b"") -> bytes:
    return (b(1, ns) if ns is not None else b"") + b(2, name) + (
        b(3, raw) if raw is not None else b"") + (
        v(5, rid) if rid is not None else b"") + (
        b(6, compiled) if compiled is not None else b"") + extra


def p_attr(p: str = PACKAGE, *, compiled: bytes | None = None) -> bytes:
    return attr("package", p, compiled=compiled)


def n_attr(n: str = VERSION, *, raw: bool = True, compiled: bool = True) -> bytes:
    return attr("versionName", n if raw else None, NS, VERSION_NAME,
                item_str(n) if compiled else None)


def c_attr(c: int = BUILD, *, raw: bool = True, compiled: bool = True) -> bytes:
    return attr("versionCode", str(c) if raw else None, NS, VERSION_CODE,
                item_int(c) if compiled else None)


def attrs_default(p: str = PACKAGE, n: str = VERSION, c: int = BUILD) -> list[bytes]:
    return [p_attr(p), n_attr(n), c_attr(c)]


def elem(attrs: list[bytes], *, name: str | bytes = "manifest", ns: str | bytes | None = None,
         children: list[bytes] = [], namespaces: list[bytes] = [], extra: bytes = b"") -> bytes:
    return b"".join(b(1, x) for x in namespaces) + (
        b(2, ns) if ns is not None else b"") + b(3, name) + b"".join(
            b(4, a) for a in attrs) + b"".join(b(5, x) for x in children) + extra


def node(attrs: list[bytes], **kwargs) -> bytes:
    return b(1, elem(attrs, **kwargs))


def good(p: str = PACKAGE, n: str = VERSION, c: int = BUILD) -> bytes:
    return node(attrs_default(p, n, c))


def zi(name: str, kind: str = "file", extra: bytes = b"") -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=(2020, 1, 2, 3, 4, 6))
    info.create_system = 3
    mode = {"file": 0o100644, "directory": 0o40755, "symlink": 0o120777}[kind]
    info.external_attr = mode << 16
    info.extra = extra
    return info


def archive(entries, *, compressed: bool = False, streamed: bool = False) -> bytes:
    class NoSeek(io.BytesIO):
        def seek(self, *a):
            raise OSError("not seekable")
        def seekable(self):
            return False
    out = NoSeek() if streamed else io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(out, "w", allowZip64=False) as f:
            for name, content in entries:
                info = zi(name) if isinstance(name, str) else name
                f.writestr(info, content,
                           compress_type=zipfile.ZIP_DEFLATED if compressed else zipfile.ZIP_STORED)
    return out.getvalue()


# Marker presence only; not a genuine validated BundleConfig schema.
def bundle(blob: bytes, *, compressed: bool = False, streamed: bool = False) -> bytes:
    return archive([(MARKER, b"\x0a\x00"), (MANIFEST, blob)], compressed=compressed, streamed=streamed)


# Parse central directory independently for precise classic ZIP header mutation.
def directory(data: bytes) -> dict[str, tuple[int, int]]:
    tail = data.rfind(b"PK\x05\x06")
    assert tail >= 0
    pos = struct.unpack_from("<I", data, tail+16)[0]
    count = struct.unpack_from("<H", data, tail+10)[0]
    result = {}
    for _ in range(count):
        assert data[pos:pos+4] == b"PK\x01\x02"
        n, e, c = struct.unpack_from("<HHH", data, pos+28)
        name = data[pos+46:pos+46+n].decode("utf-8")
        offset = struct.unpack_from("<I", data, pos+42)[0]
        result[name] = (pos, offset)
        pos += 46+n+e+c
    return result


def patch(data: bytes, pos: int, fmt: str, value: int) -> bytes:
    out = bytearray(data)
    struct.pack_into(fmt, out, pos, value)
    return bytes(out)


def flags(data: bytes, member: str, bits: int, both=True) -> bytes:
    central, local = directory(data)[member]
    out = patch(data, central+8, "<H", bits)
    return patch(out, local+6, "<H", bits) if both else out


def unicode_path(alias: str, actual: str) -> bytes:
    body = b"\x01" + struct.pack("<I", binascii.crc32(actual.encode()) & 0xffffffff) + alias.encode()
    return struct.pack("<HH", 0x7075, len(body)) + body


def plan(p: str = PACKAGE, n: str = VERSION, c: int = BUILD, *, artifact="game.aab") -> str:
    # JSON string escaping is compatible with these controlled TOML strings.
    return ("schema_version = 1\n[[slot]]\nid = \"game-android\"\n"
            "platform = \"android\"\nartifact = " + json.dumps(artifact) +
            "\napp_id = " + json.dumps(p, ensure_ascii=False) +
            "\nversion = " + json.dumps(n, ensure_ascii=False) +
            "\nbuild = " + json.dumps(str(c)) +
            "\ndestination = " + json.dumps(p, ensure_ascii=False) + "\n")


@dataclass
class Case:
    name: str
    category: str
    data: bytes
    code: int | None
    p: str = PACKAGE
    n: str = VERSION
    c: int = BUILD
    observed: tuple[str, str, str] | None = None
    notes: str = ""
    forbidden: str | None = None


def corpus() -> list[Case]:
    cases = []
    def raw(name, cat, zipped, want=2, **kw):
        cases.append(Case(name, cat, zipped, want, **kw))
    def pb(name, cat, proto, want=2, **kw):
        raw(name, cat, bundle(proto), want, **kw)
    def badattrs(name, attribute_index, replacement):
        a = attrs_default()
        a[attribute_index] = replacement
        pb(name, "identity", node(a))

    pb("canonical typed+raw identity", "valid", good(), 0, observed=(PACKAGE, VERSION, str(BUILD)))
    pb("compiled-only version", "valid", node([p_attr(), n_attr(raw=False), c_attr(raw=False)]), 0, observed=(PACKAGE, VERSION, str(BUILD)))
    pb("raw name literal", "valid", node([p_attr(), n_attr(compiled=False), c_attr()]), 0, observed=(PACKAGE, VERSION, str(BUILD)))
    pb("compiled package string", "valid", node([attr("package", compiled=item_str(PACKAGE)), n_attr(), c_attr()]), 0, observed=(PACKAGE, VERSION, str(BUILD)))
    pb("positive boundary 2.1 billion", "valid", good(c=2_100_000_000), 0, c=2_100_000_000, observed=(PACKAGE, VERSION, "2100000000"))
    pb("actual package mismatch", "valid", good(p=PACKAGE+".test"), 1, observed=(PACKAGE+".test", VERSION, str(BUILD)))
    pb("actual version mismatch", "valid", good(n="1.4.1"), 1, observed=(PACKAGE, "1.4.1", str(BUILD)))
    pb("actual build mismatch", "valid", good(c=131), 1, observed=(PACKAGE, VERSION, "131"))
    pb("nested attributes are not identity", "valid", node(attrs_default(), children=[node([p_attr("com.example.other")], name="application")]), 0, observed=(PACKAGE, VERSION, str(BUILD)))
    pb("regular text child", "valid", node(attrs_default(), children=[b(2, "original synthetic text")]), 0, observed=(PACKAGE, VERSION, str(BUILD)))
    pb("namespace declarations and source positions", "valid", b(1,elem(attrs_default(), namespaces=[b(1,"android")+b(2,NS)+b(3,v(1,1))]))+b(3,v(1,1)), 0, observed=(PACKAGE, VERSION, str(BUILD)))

    for label, malformed in [
        ("empty protobuf", b""), ("raw textual xml", b'<manifest package="com.example.forest"/>'),
        ("synthetic AXML prefix", b"\x03\x00\x08\x00\x08\x00\x00\x00"),
        ("truncated root length", b"\x0a\x80"), ("truncated root data", b"\x0a\x09abc"),
        ("root text only", b(2,"manifest")), ("wrong root wire", v(1,1)),
        ("root field zero", good()+b"\x00"), ("root invalid wire 6", good()+b"\x26"),
        ("root end-group", good()+b"\x0c"), ("root start-group", good()+b"\x0b"),
        ("root tag overlong encoding", b"\x8a\x00"+good()[1:]),
        ("root tag overflow", good()+b"\xff"*10+b"\x01"),
        ("root field too large", good()+vi(1<<32)+b"\x00"),
        ("root length overlong", b"\x0a\x80\x00"),
        ("root length unsigned max", b"\x0a"+vi((1<<64)-1)),
        ("root duplicate element", good()+good()),
        ("root conflicting text and element", good()+b(2,"shadow")),
        ("root text then element", b(2,"shadow")+good()),
        ("root unknown field", good()+b(88,PRIVATEMARKER)),
        ("wrong root element name", node(attrs_default(),name="application")),
        ("root namespace conflict", node(attrs_default(),ns=NS)),
        ("root repeated name", node(attrs_default(),extra=b(3,"manifest"))),
        ("root repeated namespace", node(attrs_default(),ns="",extra=b(2,""))),
        ("root unknown element field", node(attrs_default(),extra=b(77,PRIVATEMARKER))),
        ("element wrong wire", node(attrs_default(),extra=v(4,1))),
        ("missing element name", b(1,b"".join(b(4,a) for a in attrs_default()))),
        ("root attr malformed wire", node(attrs_default(),extra=b(4,b"\x12\xff"))),
        ("child malformed wire", node(attrs_default(),children=[b"\x0a\x80"])),
        ("child empty wrapper", node(attrs_default(),children=[b""])),
        ("child wrong wire", node(attrs_default(),children=[v(1,1)])),
        ("child multiple oneof", node(attrs_default(),children=[b(2,"text")+node([],name="application")])),
        ("child duplicated element", node(attrs_default(),children=[node([],name="application")*2])),
        ("child invalid nested name UTF8", node(attrs_default(),children=[node([],name=b"\xff")])),
        ("child unknown wrapper field", node(attrs_default(),children=[node([],name="application")+b(88,PRIVATEMARKER)])),
        ("child descendant malformed tag", node(attrs_default(),children=[node([],name="application",children=[b"\x00"])])),
        ("nested does not fill missing package", node(attrs_default()[1:],children=[node([p_attr()],name="application")])),
        ("nested does not fill missing version", node([p_attr(),c_attr()],children=[node([n_attr()],name="application")])),
        ("nested does not fill missing code", node([p_attr(),n_attr()],children=[node([c_attr()],name="application")])),
    ]:
        pb(label,"protobuf",malformed)

    for i,k in enumerate(("package","versionName","versionCode")):
        a = attrs_default()
        pb(f"missing {k}", "identity", node(a[:i]+a[i+1:]))
        pb(f"duplicated {k} identical", "identity", node(a+[a[i]]))
        pb(f"duplicate {k} after nested child", "identity", node(a,children=[node([],name="application")],extra=b(4,a[i])))
        replacement = p_attr("com.example.other") if i==0 else n_attr("9.0") if i==1 else c_attr(BUILD+1)
        pb(f"duplicated {k} conflicting", "identity", node(a+[replacement]))
    for label,i,a in [
        ("package in android namespace",0,attr("package",PACKAGE,NS)),
        ("package wrong ID",0,attr("package",PACKAGE,rid=VERSION_CODE)),
        ("package conflicting compiled",0,attr("package",PACKAGE,compiled=item_str(PACKAGE+".other"))),
        ("package reference typed",0,attr("package",PACKAGE,compiled=b(1,v(2,0x7f010001)))),
        ("package missing all values",0,attr("package")),
        ("package empty value",0,attr("package","")),
        ("package invalid ASCII",0,attr("package","com.examp-le.forest")),
        ("package invalid unicode",0,attr("package","com.example.한글")),
        ("package invalid UTF8",0,attr("package",b"\xff")),
        ("package raw duplicate",0,attr("package",PACKAGE,extra=b(3,PACKAGE))),
        ("package name duplicate",0,attr("package",PACKAGE,extra=b(2,"package"))),
        ("package namespace duplicate",0,attr("package",PACKAGE,ns="",extra=b(1,""))),
        ("package compiled duplicate",0,attr("package",PACKAGE,compiled=item_str(PACKAGE),extra=b(6,item_str(PACKAGE)))),
        ("package resource ID duplicate",0,attr("package",PACKAGE,rid=0,extra=v(5,0))),
        ("package invalid attribute extra field",0,attr("package",PACKAGE,extra=b(88,PRIVATEMARKER))),
        ("package value wrong wire",0,attr("package",extra=v(3,130))),
        ("version Name no namespace",1,attr("versionName",VERSION,rid=VERSION_NAME)),
        ("version Name namespace case",1,attr("versionName",VERSION,NS.upper(),VERSION_NAME)),
        ("version Name wrong ID",1,attr("versionName",VERSION,NS,VERSION_CODE)),
        ("version Name no resource ID",1,attr("versionName",VERSION,NS)),
        ("version Name zero resource ID",1,attr("versionName",VERSION,NS,0)),
        ("version Name raw compiled conflict",1,attr("versionName",VERSION,NS,VERSION_NAME,item_str("9.9"))),
        ("version Name compiled primitive",1,attr("versionName",VERSION,NS,VERSION_NAME,item_int(130))),
        ("version Name compiled ref",1,attr("versionName",VERSION,NS,VERSION_NAME,b(1,v(2,0x7f010001)))),
        ("version Name compiled raw str",1,attr("versionName",VERSION,NS,VERSION_NAME,b(3,b(1,VERSION)))),
        ("version Name compiled string duplicated",1,attr("versionName",VERSION,NS,VERSION_NAME,item_str(VERSION)*2)),
        ("version Name compiled oneof conflict",1,attr("versionName",VERSION,NS,VERSION_NAME,item_str(VERSION)+item_int(130))),
        ("version Name compiled string duplicate inner field",1,attr("versionName",VERSION,NS,VERSION_NAME,b(2,b(1,VERSION)*2))),
        ("version Name compiled empty String",1,attr("versionName",VERSION,NS,VERSION_NAME,b(2,b""))),
        ("version Name compiled unknown field",1,attr("versionName",VERSION,NS,VERSION_NAME,item_str(VERSION)+b(88,PRIVATEMARKER))),
        ("version Name compiled flag status",1,attr("versionName",VERSION,NS,VERSION_NAME,item_str(VERSION)+v(8,1))),
        ("version Name compiled flag negated",1,attr("versionName",VERSION,NS,VERSION_NAME,item_str(VERSION)+v(9,1))),
        ("version Name compiled flag name",1,attr("versionName",VERSION,NS,VERSION_NAME,item_str(VERSION)+b(10,"flag"))),
        ("version Name raw placeholder",1,attr("versionName","${VERSION_NAME}",NS,VERSION_NAME)),
        ("version Name raw resource ref",1,attr("versionName","@string/version",NS,VERSION_NAME)),
        ("version Name raw attr ref",1,attr("versionName","?attr/name",NS,VERSION_NAME)),
        ("version Name raw control",1,attr("versionName",VERSION+"\x00",NS,VERSION_NAME)),
        ("version Name raw control newline",1,attr("versionName",VERSION+"\n",NS,VERSION_NAME)),
        ("version Name raw invalid UTF8",1,attr("versionName",b"\xff",NS,VERSION_NAME)),
        ("version Name empty",1,attr("versionName","",NS,VERSION_NAME)),
        ("version Name 129 UTF8 bytes",1,attr("versionName","x"*129,NS,VERSION_NAME)),
        ("version Code no namespace",2,attr("versionCode","130",rid=VERSION_CODE,compiled=item_int(130))),
        ("version Code no ID",2,attr("versionCode","130",NS,compiled=item_int(130))),
        ("version Code zero ID",2,attr("versionCode","130",NS,0,item_int(130))),
        ("version Code aliased other name",2,attr("notVersionCode","130",NS,VERSION_CODE,item_int(130))),
        ("version Code wrong ID",2,attr("versionCode","130",NS,VERSION_NAME,item_int(130))),
        ("version Code ID overflow",2,attr("versionCode","130",NS,VERSION_CODE+2**32,item_int(130))),
        ("version Code raw-only decimal",2,attr("versionCode","130",NS,VERSION_CODE)),
        ("version Code raw+typed conflict",2,attr("versionCode","130",NS,VERSION_CODE,item_int(131))),
        ("version Code leading zero raw",2,attr("versionCode","0130",NS,VERSION_CODE,item_int(130))),
        ("version Code signed raw",2,attr("versionCode","+130",NS,VERSION_CODE,item_int(130))),
        ("version Code whitespace raw",2,attr("versionCode"," 130",NS,VERSION_CODE,item_int(130))),
        ("version Code floating raw",2,attr("versionCode","130.0",NS,VERSION_CODE,item_int(130))),
        ("version Code hex primitive",2,attr("versionCode","130",NS,VERSION_CODE,b(7,v(7,130)))),
        ("version Code string primitive",2,attr("versionCode","130",NS,VERSION_CODE,item_str("130"))),
        ("version Code boolean primitive",2,attr("versionCode","130",NS,VERSION_CODE,b(7,v(8,1)))),
        ("version Code negative int32",2,attr("versionCode","-1",NS,VERSION_CODE,item_int((1<<64)-1))),
        ("version Code zero",2,c_attr(0)),
        ("version Code over Play bound",2,c_attr(2_100_000_001)),
        ("version Code signed int32 overflow",2,c_attr(2**31)),
        ("version Code unsigned wrap positive",2,attr("versionCode","130",NS,VERSION_CODE,item_int(2**32+130))),
        ("version Code primitive oneof duplicate field",2,attr("versionCode","130",NS,VERSION_CODE,b(7,v(6,130)*2))),
        ("version Code primitive oneof two fields",2,attr("versionCode","130",NS,VERSION_CODE,b(7,v(6,130)+v(8,1)))),
        ("version Code primitive unknown field",2,attr("versionCode","130",NS,VERSION_CODE,b(7,v(6,130)+b(90,PRIVATEMARKER)))),
        ("version Code primitive overlong varint",2,attr("versionCode","130",NS,VERSION_CODE,b(7,b"\x30\x82\x81\x00"))),
        ("version Code primitive tenth-byte overflow",2,attr("versionCode","130",NS,VERSION_CODE,b(7,b"\x30"+b"\xff"*9+b"\x02"))),
        ("version Code resource id overlong",2,attr("versionCode","130",NS,compiled=item_int(130),extra=b"\x28"+vi(VERSION_CODE)[:-1]+bytes([vi(VERSION_CODE)[-1]|128,0]))),
    ]:
        badattrs(label,i,a)
    for label,a in [
        ("unrelated field using versionName RID",attr("other",VERSION,NS,VERSION_NAME,item_str(VERSION))),
        ("unrelated field using versionCode RID",attr("other","130",NS,VERSION_CODE,item_int(130))),
        ("unrelated namespace using versionCode RID",attr("other","130","urn:custom",VERSION_CODE,item_int(130))),
        ("nonzero versionCodeMajor",attr("versionCodeMajor","1",NS,VERSION_MAJOR,item_int(1))),
        ("versionCodeMajor conflicting raw",attr("versionCodeMajor","1",NS,VERSION_MAJOR,item_int(0))),
        ("versionCodeMajor wrong resource id",attr("versionCodeMajor","0",NS,VERSION_CODE,item_int(0))),
        ("versionCodeMajor aliased resource id",attr("other","1",NS,VERSION_MAJOR,item_int(1))),
        ("versionCodeMajor resource reference",attr("versionCodeMajor","0",NS,VERSION_MAJOR,b(1,v(2,0x7f010001)))),
        ("manifest split name",attr("split","feature")),
        ("manifest configForSplit",attr("configForSplit","feature")),
        ("manifest isFeatureSplit true",attr("isFeatureSplit","true",NS,FEATURE_SPLIT,b(7,v(8,1)))),
        ("manifest isFeatureSplit false present",attr("isFeatureSplit","false",NS,FEATURE_SPLIT,b(7,v(8,0)))),
        ("manifest featureSplit aliased ID",attr("other","true",NS,FEATURE_SPLIT,b(7,v(8,1)))),
        ("manifest duplicate major zero",attr("versionCodeMajor","0",NS,VERSION_MAJOR,item_int(0))*2),
    ]:
        pb(label,"identity",node(attrs_default()+[a]))
    pb("versionCodeMajor literal/typed zero", "valid", node(attrs_default()+[attr("versionCodeMajor","0",NS,VERSION_MAJOR,item_int(0))]),0,observed=(PACKAGE,VERSION,str(BUILD)))
    pb("foreign QName same local name no ID", "identity", node(attrs_default()+[attr("versionCode","999","urn:custom",compiled=item_int(999))]))
    display_points=[0x00ad,0x034f,0x061c,0x180e,*range(0x200b,0x2010),
                    *range(0x2028,0x202f),*range(0x2060,0x2070),0xfeff,
                    *range(0xfff9,0xfffc),0xe0001,*range(0xe0020,0xe0080)]
    for cp in display_points:
        bad=VERSION+chr(cp)
        for mode in ("raw","compiled","both"):
            a=[p_attr(),n_attr(bad,raw=mode!="compiled",compiled=mode!="raw"),c_attr()]
            pb(f"versionName U+{cp:04X} {mode}", "display", node(a),2,forbidden=chr(cp))
        # Plan itself must not echo deceptive values even if observed
        # manifest would otherwise carry the same string.
        pb(f"AAB plan versionName U+{cp:04X}", "display", good(n=bad),2,n=bad,forbidden=chr(cp))
    korean="1.4.0-한글"
    pb("ordinary Korean versionName", "valid",good(n=korean),0,n=korean,
       observed=(PACKAGE,korean,str(BUILD)))
    maxver="한"*42+"ab"
    assert len(maxver.encode())==128
    pb("128-byte Korean versionName", "valid",good(n=maxver),0,n=maxver,
       observed=(PACKAGE,maxver,str(BUILD)))
    pb("129-byte Korean versionName", "identity",good(n="한"*43))
    maxpackage="com."+"a"*251
    for mode in ("raw","compiled","both"):
        a=[attr("package",maxpackage if mode!="compiled" else None,
                compiled=item_str(maxpackage) if mode!="raw" else None),n_attr(),c_attr()]
        pb(f"package 255-byte {mode}", "valid",node(a),0,p=maxpackage,
           observed=(maxpackage,VERSION,str(BUILD)))
    pb("package 256-byte observed", "identity",good(p="com."+"a"*252))
    pb("malformed source position wrapper", "protobuf", good()+b(3,b"\x00"))
    pb("malformed namespace declaration wrapper", "protobuf", node(attrs_default(),namespaces=[b"\x00"]))

    inner = node([],name="application")
    for _ in range(40):
        inner = node([],name="application",children=[inner])
    pb("44-deep protobuf tree", "bounds",node(attrs_default(),children=[inner]))
    pb("22k child event budget", "bounds",node(attrs_default(),children=[b(2,"x")]*22_000))
    raw("2 MiB +1 metadata size", "bounds", bundle(good()+b"x"*(2*1024*1024-len(good())+1)))
    raw("metadata deflate high ratio", "bounds",bundle(good()+b"x"*300_000,compressed=True))

    base = bundle(good())
    cent, loc = directory(base)[MANIFEST]
    mark_c, mark_l = directory(base)[MARKER]
    raw("deflated valid selected member", "valid",bundle(good(),compressed=True),0,observed=(PACKAGE,VERSION,str(BUILD)))
    raw("valid additional feature manifest", "valid",archive([(MARKER,b"\x0a\x00"),(MANIFEST,good()),("feature/manifest/AndroidManifest.xml",good(p="com.example.other",c=999))]),0,observed=(PACKAGE,VERSION,str(BUILD)))
    for label, entries in [
        ("missing marker", [(MANIFEST,good())]),
        ("marker wrong case", [("bundleconfig.pb",b"\x0a\x00"),(MANIFEST,good())]),
        ("duplicate marker", [(MARKER,b"\x0a\x00"),(MARKER,b"xyz"),(MANIFEST,good())]),
        ("marker case alias pair",[(MARKER,b"\x0a\x00"),("bundleconfig.pb",b""),(MANIFEST,good())]),
        ("marker directory",[(zi(MARKER+"/","directory"),b""),(MANIFEST,good())]),
        ("marker symlink",[(zi(MARKER,"symlink"),b"another.pb"),(MANIFEST,good())]),
        ("marker file directory collision",[(MARKER,b"\x0a\x00"),(MARKER+"/child",b"x"),(MANIFEST,good())]),
        ("marker only no base manifest",[(MARKER,b"\x0a\x00"),("feature/manifest/AndroidManifest.xml",good())]),
        ("root manifest not base",[(MARKER,b"\x0a\x00"),("AndroidManifest.xml",good())]),
        ("base wrong case",[(MARKER,b"\x0a\x00"),("Base/manifest/AndroidManifest.xml",good())]),
        ("base wrong manifest case",[(MARKER,b"\x0a\x00"),("base/manifest/androidmanifest.xml",good())]),
        ("base manifest alias pair",[(MARKER,b"\x0a\x00"),(MANIFEST,good()),("base/manifest/androidmanifest.xml",good())]),
        ("base implicit case alias",[(MARKER,b"\x0a\x00"),(MANIFEST,good()),("Base/assets/x",b"x")]),
        ("base directory file collision",[(MARKER,b"\x0a\x00"),(MANIFEST,good()),("base",b"x")]),
        ("manifest member file directory collision",[(MARKER,b"\x0a\x00"),(MANIFEST,good()),(MANIFEST+"/child",b"x")]),
        ("manifest directory",[(MARKER,b"\x0a\x00"),(zi(MANIFEST+"/","directory"),b"")]),
        ("manifest symlink",[(MARKER,b"\x0a\x00"),(zi(MANIFEST,"symlink"),good())]),
        ("duplicate base manifest",[(MARKER,b"\x0a\x00"),(MANIFEST,good()),(MANIFEST,good(p="com.example.other"))]),
        ("traversal alias",[(MARKER,b"\x0a\x00"),(MANIFEST,good()),("base/../base/manifest/AndroidManifest.xml",good())]),
        ("backslash alias",[(MARKER,b"\x0a\x00"),(MANIFEST,good()),("base\\manifest\\AndroidManifest.xml",good())]),
        ("selected unicode path alternate",[(MARKER,b"\x0a\x00"),(zi(MANIFEST,extra=unicode_path("other/manifest/AndroidManifest.xml",MANIFEST)),good())]),
        ("nonselected unicode path alias selected",[(MARKER,b"\x0a\x00"),(MANIFEST,good()),(zi("other.xml",extra=unicode_path(MANIFEST,"other.xml")),good(p="com.example.other"))]),
        ("marker unicode path alternate",[(zi(MARKER,extra=unicode_path("OtherConfig.pb",MARKER)),b"\x0a\x00"),(MANIFEST,good())]),
    ]:
        raw(label,"zip",archive(entries))
    # Selected header consistency.
    raw("selected local header name mismatch","zip",base[:loc+30]+b"B"+base[loc+31:])
    raw("marker local header name mismatch","zip",base[:mark_l+30]+b"X"+base[mark_l+31:])
    raw("selected local header signature invalid","zip",base[:loc]+b"NO!!"+base[loc+4:])
    raw("marker local header signature invalid","zip",base[:mark_l]+b"NO!!"+base[mark_l+4:])
    raw("selected local CRC mismatch","zip",patch(base,loc+14,"<I",0))
    raw("marker local CRC mismatch","zip",patch(base,mark_l+14,"<I",0))
    raw("marker actual bytes corrupted","zip",base[:mark_l+30+len(MARKER)]+b"\xff"+base[mark_l+31+len(MARKER):])
    raw("marker contradictory DOS directory bit","zip",patch(base,mark_c+38,"<I",0x10))
    raw("selected contradictory DOS directory bit","zip",patch(base,cent+38,"<I",0x10))
    raw("marker Unix regular and DOS directory contradiction","zip",patch(base,mark_c+38,"<I",(0o100644<<16)|0x10))
    raw("selected Unix regular and DOS directory contradiction","zip",patch(base,cent+38,"<I",(0o100644<<16)|0x10))
    extra_regular=archive([(MARKER,b"\x0a\x00"),(MANIFEST,good()),("base/assets/fixture.txt",b"x")])
    other_c,_=directory(extra_regular)["base/assets/fixture.txt"]
    raw("unrelated contradictory DOS directory bit","zip",patch(extra_regular,other_c+38,"<I",0x10))
    raw("marker DOS volume label contradiction","zip",patch(base,mark_c+38,"<I",0x08))
    raw("selected DOS volume label contradiction","zip",patch(base,cent+38,"<I",0x08))
    raw("unrelated DOS volume label contradiction","zip",patch(extra_regular,other_c+38,"<I",0x08))
    raw("selected corrupt actual bytes","zip",base[:loc+30+len(MANIFEST)]+b"\x00"+base[loc+31+len(MANIFEST):])
    raw("selected central+local incorrect CRC","zip",patch(patch(base,cent+16,"<I",0),loc+14,"<I",0))
    raw("selected local uncompressed size mismatch","zip",patch(base,loc+22,"<I",0))
    raw("marker local compressed size mismatch","zip",patch(base,mark_l+18,"<I",999))
    raw("selected central offset aliases marker","zip",patch(base,cent+42,"<I",mark_l))
    raw("marker central offset aliases selected","zip",patch(base,mark_c+42,"<I",loc))
    # Selected local header bytes physically embedded inside the marker's
    # stored compressed payload; central offsets are distinct but overlap.
    # An identity-only reader must not silently accept ambiguous ZIP ranges.
    # Extract exact local bytes plus the declared stored data.
    fake_local = base[loc:loc+30+len(MANIFEST)+len(good())]
    overlap = archive([(MARKER,fake_local),(MANIFEST,good())])
    ov_c,ov_l=directory(overlap)[MANIFEST]
    _,ov_marker_l=directory(overlap)[MARKER]
    nested_offset=ov_marker_l+30+len(MARKER)
    assert overlap[nested_offset:nested_offset+4]==b"PK\x03\x04"
    raw("selected local member physically overlaps marker payload","zip",patch(overlap,ov_c+42,"<I",nested_offset))
    raw("selected local method mismatch","zip",patch(base,loc+8,"<H",8))
    raw("selected local extra length overrun","zip",patch(base,loc+28,"<H",65535))
    for label, bits in [("encrypted",1),("streamed flag with omitted descriptor",8),
                        ("stored deflate option bits",6),("patched data",0x20),
                        ("masked local header",0x2000),("reserved high flag",0x8000)]:
        raw("selected "+label,"zip",flags(base,MANIFEST,bits))
    raw("selected central/local flag discrepancy","zip",flags(base,MANIFEST,0x0800,both=False))
    deflated=bundle(good(),compressed=True)
    def replace_deflate(data, name, replacement):
        mapping=directory(data)
        cp,lp=mapping[name]
        old_size=struct.unpack_from("<I",data,cp+20)[0]
        nl,xl=struct.unpack_from("<HH",data,lp+26)
        first=lp+30+nl+xl
        last=first+old_size
        delta=len(replacement)-old_size
        mutated=bytearray(data[:first]+replacement+data[last:])
        def moved(i):
            return i+delta if i>=last else i
        struct.pack_into("<I",mutated,lp+18,len(replacement))
        for candidate,(old_cp,old_lp) in mapping.items():
            if candidate==name:
                struct.pack_into("<I",mutated,moved(old_cp)+20,len(replacement))
            struct.pack_into("<I",mutated,moved(old_cp)+42,moved(old_lp))
        old_end=data.rfind(b"PK\x05\x06")
        old_central=struct.unpack_from("<I",data,old_end+16)[0]
        struct.pack_into("<I",mutated,moved(old_end)+16,moved(old_central))
        return bytes(mutated)
    def encoded(data,name):
        cp,lp=directory(data)[name]
        size=struct.unpack_from("<I",data,cp+20)[0]
        nl,xl=struct.unpack_from("<HH",data,lp+26)
        start=lp+30+nl+xl
        return data[start:start+size]
    for name,label in ((MANIFEST,"selected"),(MARKER,"marker")):
        compressed=encoded(deflated,name)
        assert compressed[0]&1
        raw(f"deflated {label} trailing garbage within declared size","zip",
            replace_deflate(deflated,name,compressed+b"extra"))
        # A stream with BFINAL deliberately cleared can still yield all
        # decoded bytes and CRC before EOF. Not a completed DEFLATE member.
        incomplete=bytes([compressed[0]&0xfe])+compressed[1:]
        raw(f"deflated {label} no final block despite decoded CRC","zip",
            replace_deflate(deflated,name,incomplete))
        # A concatenated second stream after the final block is not part
        # of the selected classic ZIP member's single DEFLATE framing.
        raw(f"deflated {label} trailing second stream","zip",
            replace_deflate(deflated,name,compressed+compressed))
        # Valid whole DEFLATE stream with many empty nonfinal stored blocks.
        # Raw output is unchanged and CRC correct. The AAB metadata cap
        # intentionally rejects oversized compressed representations.
        def exact_size(expected_size):
            # Empty stored block costs 5 bytes. Empty fixed-Huffman block
            # followed by empty stored block realigns and costs 6 bytes.
            # Combining these makes an exact-size valid DEFLATE stream.
            empty5=b"\x00\x00\x00\xff\xff"
            empty6=b"\x02\x00\x00\x00\xff\xff"
            diff=expected_size-len(compressed)
            k=diff%5
            count=(diff-6*k)//5
            assert count>=0 and k*6+count*5==diff
            stream=empty6*k+empty5*count+compressed
            assert len(stream)==expected_size
            oracle=zlib.decompressobj(wbits=-15)
            decoded=oracle.decompress(stream)
            assert oracle.eof and not oracle.unused_data and not oracle.unconsumed_tail
            assert decoded==zlib.decompress(compressed,wbits=-15)
            return stream
        raw(f"deflated {label} exactly 4 MiB compressed input", "valid",
            replace_deflate(deflated,name,exact_size(4*1024*1024)),0,
            observed=(PACKAGE,VERSION,str(BUILD)))
        raw(f"deflated {label} compressed input bound","bounds",
            replace_deflate(deflated,name,exact_size(4*1024*1024+1)))
    raw("marker unsupported encryption flag","zip",flags(base,MARKER,1))
    raw("marker bit3 without descriptor","zip",flags(base,MARKER,8))
    raw("marker central/local flag discrepancy","zip",flags(base,MARKER,0x0800,both=False))
    # AAB supports signed and unsigned classic descriptors with precise checks.
    # An omitted or contradictory descriptor must never pass.
    stream=bundle(good(),streamed=True,compressed=True)
    raw("legitimate signed data descriptors","valid",stream,0,observed=(PACKAGE,VERSION,str(BUILD)))
    stream_c,stream_l=directory(stream)[MANIFEST]
    declared_csize=struct.unpack_from("<I",stream,stream_c+20)[0]
    name_length,extra_length=struct.unpack_from("<HH",stream,stream_l+26)
    desc=stream_l+30+name_length+extra_length+declared_csize
    assert stream[desc:desc+4]==b"PK\x07\x08"
    raw("streamed descriptor corrupt CRC","zip",patch(stream,desc+4,"<I",0))
    # Bit 3 demands zero local CRC and sizes. Even values that agree with
    # the central directory are outside this supported subset.
    for label,lp_off,cp_off in (("CRC",14,16),("compressed size",18,20),("uncompressed size",22,24)):
        value=struct.unpack_from("<I",stream,stream_c+cp_off)[0]
        assert value!=0
        raw("streamed nonzero matching local "+label,"zip",patch(stream,stream_l+lp_off,"<I",value))
    raw("streamed descriptor corrupt size","zip",patch(stream,desc+8,"<I",0))
    raw("streamed descriptor wrong signature","zip",patch(stream,desc,"<I",0))
    # Remove classic descriptor signatures only and repair central offsets.
    # ZIP permits the CRC/sizes descriptor with or without optional signature.
    stream_members=directory(stream)
    sig_positions=[]
    for _,(cp,lp) in stream_members.items():
        size=struct.unpack_from("<I",stream,cp+20)[0]
        nl,xl=struct.unpack_from("<HH",stream,lp+26)
        at=lp+30+nl+xl+size
        assert stream[at:at+4]==b"PK\x07\x08"
        sig_positions.append(at)
    assert len(sig_positions)==2 and len(set(sig_positions))==2
    unsigned=bytearray(stream)
    for at in sorted(sig_positions,reverse=True):
        del unsigned[at:at+4]
    def moved(i):
        return i-4*sum(p<i for p in sig_positions)
    for _,(cp,lp) in stream_members.items():
        struct.pack_into("<I",unsigned,moved(cp)+42,moved(lp))
    old_end=stream.rfind(b"PK\x05\x06")
    old_central=struct.unpack_from("<I",stream,old_end+16)[0]
    struct.pack_into("<I",unsigned,moved(old_end)+16,moved(old_central))
    raw("legitimate unsigned data descriptors","valid",bytes(unsigned),0,observed=(PACKAGE,VERSION,str(BUILD)))
    raw("legitimate stored data descriptors","valid",bundle(good(),streamed=True),0,observed=(PACKAGE,VERSION,str(BUILD)))
    eocd=base.rfind(b"PK\x05\x06")
    raw("multi-disk zip","zip",patch(base,eocd+4,"<H",1))
    raw("EOCD unequal counts","zip",patch(base,eocd+8,"<H",0))
    raw("EOCD ZIP64 sentinel count","zip",patch(patch(base,eocd+8,"<H",65535),eocd+10,"<H",65535))
    raw("truncated EOCD","zip",base[:-1])
    raw("trailing random bytes","zip",base+b"not a zip comment")

    # Explicit seeded construction, no unconstrained fuzzer guessing oracle.
    rng=random.Random(SEED)
    for i in range(220):
        p=f"com.example.f{rng.randrange(100000)}"
        n=f"{rng.randrange(20)}.{rng.randrange(1000)}.{rng.randrange(1000)}"
        c=rng.randrange(1,2_100_000_001)
        a=attrs_default(p,n,c)
        rng.shuffle(a)
        # Add synthetic nonidentity fields and children with independently
        # generated ordering; none can override root identity.
        if i%2==0:
            a.append(attr("label","demo"))
        tree=node(a,children=[node([],name="application")])
        expected=(p,n,str(c))
        target_p,target_n,target_c=p,n,c
        if i%4==0:
            target_c=c+1 if c<2_100_000_000 else c-1
        if i%4==1:
            target_n=n+"-wrong"
        if i%4==2:
            target_p=p+".wrong"
        want=0 if (p,n,c)==(target_p,target_n,target_c) else 1
        pb(f"seed-valid-{i:03}", "seed_valid",tree,want,p=target_p,n=target_n,c=target_c,observed=expected)

        invalid_mode=i%11
        if invalid_mode==0:
            tree=node(a+[p_attr(p)])  # duplicate
        elif invalid_mode==1:
            tree=node(a+[c_attr(c)])  # duplicate
        elif invalid_mode==2:
            tree=node(a+[n_attr(n)])  # duplicate
        elif invalid_mode==3:
            tree=node(a+[attr("other","x",NS,VERSION_CODE)])
        elif invalid_mode==4:
            tree=node(a+[attr("split","a"+str(i))])
        elif invalid_mode==5:
            tree=node(a+[attr("versionCodeMajor","1",NS,VERSION_MAJOR,item_int(1))])
        elif invalid_mode==6:
            tree=node(a,children=[b"\x0a"+vi(rng.randrange(50,1000))+b"x"])
        elif invalid_mode==7:
            tree=node(a)+b"\x00"
        elif invalid_mode==8:
            tree=node(a,extra=b(99,PRIVATEMARKER))
        elif invalid_mode==9:
            tree=node(a,extra=b(4,b"\x12\xff"))
        else:
            tree=node(a)+b(2,"shadow")
        pb(f"seed-invalid-{i:03}", "seed_invalid",tree,2,p=p,n=n,c=c)
    return cases


def run(binary: Path, report: Path, *, selected: str | None=None, advisory=True, official: Path | None=None) -> int:
    cases=corpus()
    if official is not None:
        # This optional original fixture is externally generated by the pinned
        # authenticated AAPT2 and bundletool oracle. Verify exact known bytes.
        genuine=official.read_bytes()
        assert hashlib.sha256(genuine).hexdigest()=="06d32846a06d5ec3f3d46a052540af7f147daffe32c1ede2f65f8886c77f5797"
        gp="com.example.releasematrix"
        cases += [
            Case("official original tool-generated bundle","official",genuine,0,p=gp,observed=(gp,VERSION,str(BUILD))),
            Case("official original observed mismatch","official",genuine,1,p=gp,c=BUILD+1,observed=(gp,VERSION,str(BUILD))),
            Case("official original signed descriptor CRC mutation","official",patch(genuine,536,"<I",0),2,p=gp),
        ]
        # Optional companion genuine fixtures, only exact known bytes and
        # outside the supported identity subset. These are not invalid Android
        # applications simply because this intentionally narrow parser blocks.
        for name,dev_subdir,public_subdir,expected in (
            ("version-code-major", "variant-major","major","d8158d26be468c118cee2736cbf6735b6b8d72dd976bc3f6dd3f7fb35e7885dd"),
            ("version-name-reference","variant-ref","version-reference","fc39bbf6eefba14cb979e1c09a0093c2e4625cd04ed08bc66b7599cbcc5aaab9"),
        ):
            # Development path and public examples layout, resolved only
            # relative to the supplied base fixture. No absolute dependency.
            variants=[official.parent/dev_subdir/"original.aab",
                      official.parent.parent/public_subdir/"original.aab"]
            variant=next((v for v in variants if v.is_file()),None)
            if variant is None:
                raise FileNotFoundError(f"companion fixture {name} missing")
            payload=variant.read_bytes()
            assert hashlib.sha256(payload).hexdigest()==expected
            cases.append(Case("official "+name+" outside subset","official",payload,2,p=gp))

    if selected:
        cases=[c for c in cases if selected in c.name]
    if not advisory:
        cases=[c for c in cases if c.code is not None]
    outcomes=[]
    t0=time.monotonic()
    with tempfile.TemporaryDirectory(prefix="synthetic-aab-security-") as td:
        root=Path(td)
        dist=root/"dist"
        dist.mkdir()
        artifact=dist/"game.aab"
        planpath=root/"release.toml"
        for case in cases:
            artifact.write_bytes(case.data)
            planpath.write_text(plan(case.p,case.n,case.c),encoding="utf-8")
            sha=hashlib.sha256(case.data).hexdigest()
            started=time.monotonic()
            status="fail"
            err=""
            rc=None
            findings=[]
            obs=None
            actual_sha=None
            try:
                p=subprocess.run([str(binary),"verify","--plan",str(planpath),"--dist",str(dist),"--format","json"],
                                 capture_output=True,timeout=12)
                rc=p.returncode
                o=json.loads(p.stdout)
                assert isinstance(o,dict)
                findings=[x["code"] for x in o.get("findings",[])]
                status_real=o.get("outcome")
                ss=o.get("slots",[])
                if len(ss)==1:
                    obs=ss[0].get("observed")
                    actual_sha=ss[0].get("artifact_sha256")
                if case.code is not None:
                    assert rc==case.code,(f"exit {rc} != expected {case.code}",status_real,findings,obs)
                    assert status_real=={0:"match",1:"mismatch",2:"incomplete"}[case.code],status_real
                    if case.observed is not None:
                        assert obs==dict(zip(("app_id","version","build"),case.observed)),obs
                        assert actual_sha==sha,(actual_sha,sha)
                    if case.code==2:
                        assert obs is None and actual_sha is None,(obs,actual_sha)
                assert PRIVATEMARKER.encode() not in p.stdout+p.stderr, "untrusted marker leaked"
                if case.forbidden is not None:
                    assert case.forbidden.encode("utf-8") not in p.stdout+p.stderr, "deceptive Unicode character leaked"
                assert str(root).encode() not in p.stdout+p.stderr, "temporary path leaked"
                assert hashlib.sha256(artifact.read_bytes()).hexdigest()==sha,"artifact mutated"
                status="advisory" if case.code is None else "pass"
            except (AssertionError,KeyError,TypeError,ValueError,subprocess.TimeoutExpired) as exc:
                err=repr(exc)[:400]
            outcomes.append({"name":case.name,"category":case.category,"expected":case.code,"actual":rc,
                             "status":status,"findings":findings,"observed":obs,
                             "elapsed_seconds":round(time.monotonic()-started,4),"error":err,"notes":case.notes})
    failed=[x for x in outcomes if x["status"]=="fail"]
    pass_count=sum(x["status"]=="pass" for x in outcomes)
    advisories=[x for x in outcomes if x["status"]=="advisory"]
    counts=Counter((x["category"],x["status"]) for x in outcomes)
    report_obj={"binary_sha256":hashlib.sha256(binary.read_bytes()).hexdigest(),"seed":SEED,
                "cli_calls":len(outcomes),"passed":pass_count,"failed":len(failed),"advisory":len(advisories),
                "counts":{"/".join(k):v for k,v in sorted(counts.items())},
                "elapsed_seconds":round(time.monotonic()-t0,3),
                "failures":failed,"advisories":advisories,
                "slowest":sorted(outcomes,key=lambda x:x["elapsed_seconds"],reverse=True)[:8]}
    report.write_text(json.dumps(report_obj,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report_obj,ensure_ascii=False,indent=2))
    return int(bool(failed))


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("binary",type=Path)
    ap.add_argument("--report",type=Path,required=True)
    ap.add_argument("--select")
    ap.add_argument("--no-advisory",action="store_true")
    ap.add_argument("--official",type=Path,help="optional exact original AAPT2/bundletool fixture; see QA report")
    args=ap.parse_args()
    raise SystemExit(run(args.binary.resolve(),args.report,selected=args.select,advisory=not args.no_advisory,official=args.official))
