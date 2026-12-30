#!/usr/bin/env python3
"""Independent synthetic AAB identity contract QA; standard library only.

No provider/real device/authentic Android bundle assertion. These test ZIPs and
Protobuf fragments are created independently from the documented AOSP schema,
not from the Rust decoder or expected plan strings.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import plistlib
import random
import stat
import struct
import subprocess
import tempfile
import time
import warnings
import zipfile
import zlib
from collections import Counter
from dataclasses import dataclass, field

ANDROID = "http://schemas.android.com/apk/res/android"
AAB_ENTRY = "base/manifest/AndroidManifest.xml"
MARKER = "BundleConfig.pb"
PKG = "com.example.forest"
VERSION = "1.4.0"
BUILD = 130
RID_CODE = 0x0101021B
RID_NAME = 0x0101021C
RID_MAJOR = 0x01010576
RID_FEATURE = 0x0101055B
SEED = 0xAAB07
EXPECTED_KEYS = {"app_id", "version", "build"}
REPORT_KEYS = {"schema_version", "kind", "tool_version", "outcome", "plan_sha256", "slots", "findings"}
SLOT_KEYS = {"slot_id", "platform", "artifact", "destination", "expected", "observed", "artifact_bytes", "artifact_sha256", "status"}
MISMATCH_CODES = {"app_id": "APP_ID_MISMATCH", "version": "VERSION_MISMATCH", "build": "BUILD_MISMATCH"}
STATUS = {0: "match", 1: "mismatch", 2: "incomplete"}
MAX_METADATA = 2*1024*1024
MAX_CODE = 2_100_000_000


def sha(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def varint(n: int) -> bytes:
    """Independent canonical protobuf unsigned varint encoding."""
    if n < 0:
        n += 1 << 64
    assert 0 <= n < 1 << 64
    out = bytearray()
    while n >= 128:
        out.append((n & 127) | 128)
        n >>= 7
    out.append(n)
    return bytes(out)


def tag(f: int, w: int) -> bytes:
    return varint((f << 3) | w)


def wire_num(f: int, n: int) -> bytes:
    return tag(f, 0) + varint(n)


def wire_data(f: int, data: bytes | str) -> bytes:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return tag(f, 2) + varint(len(data)) + data


def fixed(f: int, val: int, width: int) -> bytes:
    return tag(f, {4: 5, 8: 1}[width]) + val.to_bytes(width, "little")


def source(line: int = 1, col: int = 1) -> bytes:
    return wire_num(1, line) + wire_num(2, col)


def namespace(prefix="android", uri=ANDROID, src=False) -> bytes:
    return wire_data(1, prefix) + wire_data(2, uri) + (wire_data(3, source()) if src else b"")


def string_item(value: str | bytes, arm=2) -> bytes:
    return wire_data(arm, wire_data(1, value))


def dec_item(value: int, arm=6) -> bytes:
    return wire_data(7, wire_num(arm, value))


def attr(name: str | bytes | None, value: str | bytes | None = None,
         ns: str | bytes | None = None, rid: int | None = None,
         compiled: bytes | None = None, src: bool = False,
         extra: bytes = b"") -> bytes:
    parts = []
    if ns is not None: parts.append(wire_data(1, ns))
    if name is not None: parts.append(wire_data(2, name))
    if value is not None: parts.append(wire_data(3, value))
    if src: parts.append(wire_data(4, source(2, 4)))
    if rid is not None: parts.append(wire_num(5, rid))
    if compiled is not None: parts.append(wire_data(6, compiled))
    return b"".join(parts) + extra


def tag_element(name="manifest", attrs=(), children=(), ns=None,
                nss=(), extra=b"") -> bytes:
    parts = [wire_data(1, x) for x in nss]
    if ns is not None: parts.append(wire_data(2, ns))
    if name is not None: parts.append(wire_data(3, name))
    parts += [wire_data(4, x) for x in attrs]
    parts += [wire_data(5, x) for x in children]
    return b"".join(parts) + extra


def node(element: bytes, src=False, extra=b"") -> bytes:
    return wire_data(1, element) + (wire_data(3, source()) if src else b"") + extra


def identity_attrs(package=PKG, version=VERSION, build=BUILD, modes=("raw", "raw", "typed"),
                   ids=True, src=False, ns=ANDROID):
    fields = (("package", package, None, None),
              ("versionName", version, ns, RID_NAME if ids else None),
              ("versionCode", str(build), ns, RID_CODE if ids else None))
    result = []
    for i, ((name, value, uri, rid), mode) in enumerate(zip(fields, modes)):
        raw = value if mode in ("raw", "both", "rawstr-both") else None
        compiled = None
        if mode not in ("raw",):
            if i == 2:
                compiled = dec_item(int(build))
            else:
                compiled = string_item(value, arm=3 if mode in ("rawstr", "rawstr-both") else 2)
        result.append(attr(name, raw, ns=uri, rid=rid, compiled=compiled, src=src))
    return result


def manifest(package=PKG, version=VERSION, build=BUILD, modes=("raw", "raw", "typed"),
             attrs=None, children=(), ids=True, src=False, name="manifest",
             ns=None, declarations=True, extra=b"") -> bytes:
    if attrs is None:
        attrs = identity_attrs(package, version, build, modes, ids=ids, src=src)
    return node(tag_element(name, attrs, children, ns=ns,
                            nss=[namespace(src=src)] if declarations else [],
                            extra=extra), src=src)


def identity(package=PKG, version=VERSION, build=BUILD):
    return {"app_id": package, "version": version, "build": str(build)}


def zip_file(entries, compression=zipfile.ZIP_STORED, streaming=False) -> bytes:
    # zipfile writes authentic local+central headers, CRC and compression.
    class NonSeek(io.BytesIO):
        def seekable(self): return False
        def seek(self, *a, **kw): raise io.UnsupportedOperation("stream only")
    out = NonSeek() if streaming else io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=UserWarning)
        with zipfile.ZipFile(out, "w", compression=compression, allowZip64=False) as z:
            for name, payload in entries:
                if isinstance(name, zipfile.ZipInfo):
                    name.compress_type = compression
                    z.writestr(name, payload)
                else:
                    info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
                    info.compress_type = compression
                    z.writestr(info, payload)
    return out.getvalue()


def aab(pb: bytes, compression=zipfile.ZIP_STORED, entries=None, streaming=False) -> bytes:
    if entries is None:
        entries = [(MARKER, b"\x0a\x00"), (AAB_ENTRY, pb)]
    return zip_file(entries, compression, streaming)


def ipa(package=PKG, version=VERSION, build="27", binary=False):
    blob = plistlib.dumps({"CFBundleIdentifier": package, "CFBundleShortVersionString": version,
                           "CFBundleVersion": str(build)},
                          fmt=plistlib.FMT_BINARY if binary else plistlib.FMT_XML)
    return zip_file([("Payload/Forest.app/Info.plist", blob)], zipfile.ZIP_DEFLATED)


def slot(name="forest-android", artifact="forest.aab", platform="android",
         expected: dict | None = None, destination: str | None = None):
    expected = expected or identity()
    if destination is None: destination = expected["app_id"] if platform == "android" else "1234567890"
    return {"id": name, "platform": platform, "artifact": artifact,
            **expected, "destination": destination}


def plan_bytes(slots: list[dict]) -> bytes:
    return ("schema_version = 1\n" + "".join(
        "[[slot]]\n" + "".join(f"{k} = {json.dumps(v, ensure_ascii=False)}\n" for k, v in s.items())
        for s in slots)).encode("utf-8")


@dataclass
class ExpectedSlot:
    checked: dict | None  # None = incomplete or missing; never synthesize observed
    status: int
    expected_codes: set[str] = field(default_factory=set)


@dataclass
class Case:
    group: str
    name: str
    artifacts: dict[str, bytes]
    slots: list[dict]
    status: int
    final: list[ExpectedSlot]
    extra_codes: set[str] = field(default_factory=set)
    repeat: bool = False
    invalid_plan: bool = False


def single(group, name, zip_blob: bytes | None, actual: dict | None,
           expected: dict | None = None, invalid=False, repeat=False):
    expected = expected or identity()
    s = slot(expected=expected)
    if zip_blob is None:
        return Case(group, name, {}, [s], 1, [ExpectedSlot(None, 1, {"MISSING_ARTIFACT"})])
    if invalid:
        return Case(group, name, {"forest.aab": zip_blob}, [s], 2, [ExpectedSlot(None, 2)], repeat=repeat)
    assert actual is not None
    mismatches = {c for k, c in MISMATCH_CODES.items() if actual[k] != expected[k]}
    rc = int(bool(mismatches))
    return Case(group, name, {"forest.aab": zip_blob}, [s], rc, [ExpectedSlot(actual, rc, mismatches)], repeat=repeat)


def positive(name, pb=None, *, actual=None, expected=None, compression=zipfile.ZIP_STORED, repeat=False):
    return single("valid", name, aab(manifest() if pb is None else pb, compression),
                  identity() if actual is None else actual, expected, repeat=repeat)


def bad(name, pb, group="malformed"):
    return single(group, name, aab(pb), None, invalid=True)


def zip_bad(name, zip_blob, group="archive", required_code=None):
    c=single(group, name, zip_blob, None, invalid=True)
    if required_code: c.final[0].expected_codes.add(required_code)
    return c


def check_archive(blob: bytes, edit, member=AAB_ENTRY) -> bytes:
    """Given fixture generated by stdlib zipfile, mutate named header."""
    d = bytearray(blob)
    off = d.find(b"PK\x01\x02")
    while off >= 0 and d[off:off+4] == b"PK\x01\x02":
        name_len, extra_len, comment_len = struct.unpack_from("<HHH", d, off+28)
        name = bytes(d[off+46:off+46+name_len]).decode()
        if name == member:
            local = struct.unpack_from("<I", d, off+42)[0]
            edit(d, local, off)
            return bytes(d)
        off += 46 + name_len + extra_len + comment_len
    raise RuntimeError("selected central header absent")


def remove_selected_extent(blob, start_fn, length):
    """Delete selected physical bytes and update later local offsets and EOCD.
    Useful to build genuine unsigned or deliberately absent descriptors, rather
    than an archive whose central offsets are accidentally wrong."""
    data=bytearray(blob)
    eocd=data.rfind(b"PK\x05\x06")
    central=struct.unpack_from("<I",data,eocd+16)[0]
    delete_at=None
    off=central
    while data[off:off+4]==b"PK\x01\x02":
        n,e,c=struct.unpack_from("<HHH", data, off+28)
        name=bytes(data[off+46:off+46+n]).decode()
        local=struct.unpack_from("<I",data,off+42)[0]
        if name == AAB_ENTRY:
            delete_at=start_fn(data,local,off)
            break
        off+=46+n+e+c
    assert delete_at is not None and delete_at+length<=central
    del data[delete_at:delete_at+length]
    eocd-=length; central-=length
    replace_u32(data,eocd+16,central)
    off=central
    while data[off:off+4]==b"PK\x01\x02":
        n,e,c=struct.unpack_from("<HHH", data, off+28)
        local=struct.unpack_from("<I", data, off+42)[0]
        if local>delete_at: replace_u32(data,off+42,local-length)
        off+=46+n+e+c
    return bytes(data)


def append_deflate_trailer(blob: bytes, trailer: bytes):
    """Append data inside the declared compressed extent, preserving size/offset framing."""
    data=bytearray(blob)
    eocd=data.rfind(b"PK\x05\x06")
    central=struct.unpack_from("<I",data,eocd+16)[0]
    off=central
    selected=None
    while data[off:off+4]==b"PK\x01\x02":
        n,e,c=struct.unpack_from("<HHH",data,off+28)
        name=bytes(data[off+46:off+46+n]).decode()
        l=struct.unpack_from("<I",data,off+42)[0]
        if name==AAB_ENTRY:
            selected=(l,off);break
        off+=46+n+e+c
    assert selected is not None
    l,c=selected
    assert struct.unpack_from("<H",data,c+10)[0]==8
    original=struct.unpack_from("<I",data,c+20)[0]
    at=descriptor_offset(data,l,c)
    data[at:at]=trailer
    delta=len(trailer);newcentral=central+delta;neweocd=eocd+delta
    replace_u32(data,neweocd+16,newcentral)
    replace_u32(data,l+18,original+delta)
    replace_u32(data,c+delta+20,original+delta)
    off=newcentral
    while data[off:off+4]==b"PK\x01\x02":
        n,e,q=struct.unpack_from("<HHH",data,off+28)
        local=struct.unpack_from("<I",data,off+42)[0]
        if local>=at:replace_u32(data,off+42,local+delta)
        off+=46+n+e+q
    return bytes(data)


def descriptor_offset(d, l, c):
    comp=struct.unpack_from("<I",d,c+20)[0]
    namelen, extra=struct.unpack_from("<HH",d,l+26)
    return l+30+namelen+extra+comp


def replace_u16(d, off, x): struct.pack_into("<H", d, off, x)
def replace_u32(d, off, x): struct.pack_into("<I", d, off, x)


def static_cases():
    cases = []
    # Independently chosen representations of literal identity fields.
    for mode in [
        ("raw", "raw", "typed"), ("raw", "raw", "both"), ("typed", "typed", "typed"),
        ("both", "both", "both"), ("raw", "typed", "typed"), ("typed", "raw", "both"),
    ]:
        for comp in [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED]:
            cases.append(positive(f"literal-{mode}-{comp}", manifest(modes=mode), compression=comp))
    cases += [
        bad("resource-ids-omitted",manifest(ids=False)),
        positive("explicit-default-root-namespace", manifest(ns="")),
        positive("no-declaration-but-explicit-attribute-uri", manifest(declarations=False)),
        positive("source-position-and-namespace", manifest(src=True),repeat=True),
        positive("major-typed-zero",manifest(attrs=identity_attrs()+[
            attr("versionCodeMajor",None,ANDROID,RID_MAJOR,dec_item(0))])),
        positive("major-zero-raw-typed",manifest(attrs=identity_attrs()+[
            attr("versionCodeMajor","0",ANDROID,RID_MAJOR,dec_item(0))])),
        positive("reverse-attribute-order", manifest(attrs=identity_attrs()[::-1])),
        positive("attribute-shuffle-source", manifest(attrs=[identity_attrs()[2], identity_attrs()[0], identity_attrs()[1]])),
        positive("protobuf-semantic-field-order-independent",wire_data(3,source())+wire_data(1,
            wire_data(4,wire_data(3,PKG)+wire_data(2,"package")+wire_data(1,"")+wire_num(5,0))+
            wire_data(4,wire_num(5,RID_NAME)+wire_data(3,VERSION)+wire_data(2,"versionName")+wire_data(1,ANDROID))+
            wire_data(4,wire_data(6,dec_item(BUILD))+wire_num(5,RID_CODE)+wire_data(2,"versionCode")+wire_data(1,ANDROID))+
            wire_data(3,"manifest")+wire_data(1,namespace()))),
        positive("nonidentity-root-and-child", manifest(attrs=identity_attrs()+[
            attr("platformBuildVersionCode","36"),attr("compileSdkVersion", ns=ANDROID, compiled=dec_item(36))],
            children=[node(tag_element("application",[attr("label", "Synthetic App", ns=ANDROID)]))])),
        positive("nested-decoy-does-not-count", manifest(children=[
            node(tag_element("application",[attr("package","com.example.decoy"),attr("versionCode", "9",ns=ANDROID)]))])),
        positive("version-unicode", manifest(version="1.0-한글"), actual=identity(version="1.0-한글"),
                 expected=identity(version="1.0-한글")),
        positive("version-case-exact-mismatch", manifest(version="V1"), actual=identity(version="V1"), expected=identity(version="v1")),
        positive("package-case-exact-mismatch", manifest(package="com.Example.Forest"), actual=identity("com.Example.Forest")),
        positive("package-underscore", manifest(package="com.Example_2.forest"), actual=identity("com.Example_2.forest"),
                 expected=identity("com.Example_2.forest")),
        positive("code-min", manifest(build=1), actual=identity(build=1), expected=identity(build=1)),
        positive("code-max", manifest(build=MAX_CODE), actual=identity(build=MAX_CODE), expected=identity(build=MAX_CODE)),
        positive("mismatch-identity", manifest(package="com.example.copy"), actual=identity("com.example.copy")),
        positive("mismatch-marketing-version", manifest(version="2.0.0"), actual=identity(version="2.0.0")),
        positive("mismatch-build", manifest(build=999), actual=identity(build=999)),
        positive("mismatch-all", manifest("com.example.copy","5.0.1",999), actual=identity("com.example.copy","5.0.1",999)),
        positive("metadata-version-128b", manifest(version="v"*128), actual=identity(version="v"*128), expected=identity(version="v"*128)),
        positive("max-package-255b", manifest(package="com."+"a"*251), actual=identity("com."+"a"*251), expected=identity("com."+"a"*251)),
        positive("max-package-255b-compiled", manifest(package="com."+"a"*251,modes=("typed","raw","typed")),
                 actual=identity("com."+"a"*251), expected=identity("com."+"a"*251)),
        positive("max-package-255b-raw-compiled-agree", manifest(package="com."+"a"*251,modes=("both","raw","typed")),
                 actual=identity("com."+"a"*251), expected=identity("com."+"a"*251)),
        positive("package-129b", manifest(package="com."+"a"*125), actual=identity("com."+"a"*125), expected=identity("com."+"a"*125)),
    ]

    # Raw+compiled provenance must agree; type and resource IDs cannot be ignored.
    base = identity_attrs()
    for i, nm, bad_id in [(0,"package",RID_NAME),(1,"versionName",RID_CODE),(2,"versionCode",RID_NAME)]:
        fields=base.copy()
        fields[i]=attr(nm, (PKG,VERSION,str(BUILD))[i], ns=ANDROID if i else None, rid=bad_id)
        cases.append(bad(f"id-mismatch-{nm}",manifest(attrs=fields)))
    for nm, alias in [("aliasVersionCode",RID_CODE),("aliasVersionName",RID_NAME),("aliasVersionCodeMajor",RID_MAJOR),("aliasFeatureSplit",RID_FEATURE)]:
        cases.append(bad(f"resource-id-alias-{nm}",manifest(attrs=base+[attr(nm,"1",ns=ANDROID,rid=alias)])))
    for i in range(3):
        for dup in [base[i], base[(i+1)%3]]:
            cases.append(bad(f"duplicate-identity-{i}-{sha(dup)[:8]}", manifest(attrs=base+[dup])))
        cases.append(bad(f"missing-identity-{i}", manifest(attrs=base[:i]+base[i+1:])))
    replacements = [
        (0, attr("package",PKG,compiled=string_item("com.example.other")),"package-raw-compiled-conflict"),
        (1, attr("versionName",VERSION,ANDROID,RID_NAME,string_item("0.0.1")),"versionname-raw-compiled-conflict"),
        (2, attr("versionCode",str(BUILD),ANDROID,RID_CODE,dec_item(BUILD+1)),"build-raw-compiled-conflict"),
        (0, attr("package",PKG,ns=ANDROID),"package-wrong-ns"),
        (1, attr("versionName",VERSION,None,RID_NAME),"versionname-wrong-ns"),
        (2, attr("versionCode",str(BUILD),"https://example.invalid/android",RID_CODE),"build-wrong-ns"),
        (0, attr("package","","",0),"package-empty"),
        (1, attr("versionName","",ANDROID,RID_NAME),"versionname-empty"),
        (2, attr("versionCode","",ANDROID,RID_CODE),"versioncode-empty"),
        (2, attr("versionCode",str(BUILD),ANDROID,RID_CODE,string_item(str(BUILD))),"build-compiled-string"),
        (2, attr("versionCode",str(BUILD),ANDROID,RID_CODE),"build-raw-only"),
        (2, attr("versionCode",None,ANDROID,RID_CODE,dec_item(BUILD,7)),"build-compiled-hex"),
        (2, attr("versionCode",str(BUILD),ANDROID,RID_CODE,dec_item(BUILD,7)),"build-compiled-hex-with-raw"),
        (1, attr("versionName",None,ANDROID,RID_NAME,string_item(VERSION,3)),"versionname-compiled-rawstr"),
        (0, attr("package",PKG,compiled=string_item(PKG,3)),"package-compiled-rawstr"),
        (1, attr("versionName",VERSION,ANDROID,None),"versionname-no-resource-id"),
        (2, attr("versionCode",str(BUILD),ANDROID,None,dec_item(BUILD)),"versioncode-no-resource-id"),
        (1, attr("versionName",VERSION,ANDROID,RID_NAME,dec_item(130)),"versionname-compiled-int"),
        (1, attr("versionName","@string/version_name",ANDROID,RID_NAME),"raw-resource-reference"),
        (1, attr("versionName","?attr/versionName",ANDROID,RID_NAME),"raw-theme-reference"),
        (1, attr("versionName","${versionName}",ANDROID,RID_NAME),"unresolved-placeholder"),
        (1, attr("versionName",VERSION,ANDROID,RID_NAME,wire_data(1,wire_num(2,0x7F010001))),"compiled-res-ref"),
        (1, attr("versionName",None,ANDROID,RID_NAME,wire_data(4,wire_data(1,VERSION))),"compiled-styled-string"),
        (1, attr("versionName",VERSION,ANDROID,RID_NAME,wire_data(2,wire_data(1,VERSION))+wire_data(3,wire_data(1,VERSION))),"multi-item-oneof"),
        (1, attr("versionName",VERSION,ANDROID,RID_NAME,string_item(VERSION)+string_item(VERSION)),"duplicate-item-arm"),
        (1, attr("versionName",VERSION,ANDROID,RID_NAME,wire_data(2,wire_data(1,VERSION)+wire_data(1,"other"))),"duplicate-string-field"),
        (2, attr("versionCode",str(BUILD),ANDROID,RID_CODE,wire_data(7,wire_num(6,BUILD)+wire_num(6,BUILD))),"duplicate-primitive-decimal"),
        (2, attr("versionCode",str(BUILD),ANDROID,RID_CODE,wire_data(7,wire_num(6,BUILD)+wire_num(7,BUILD))),"multi-primitive-oneof"),
        (2, attr("versionCode",str(BUILD),ANDROID,RID_CODE,wire_data(7,wire_num(8,1))),"compiled-boolean"),
        (2, attr("versionCode",str(BUILD),ANDROID,RID_CODE,wire_data(7,wire_num(6,BUILD)+wire_num(16,1))),"unknown-primitive-field"),
        (1, attr(None,VERSION,ANDROID,RID_NAME),"missing-attribute-name"),
        (1, attr("versionName",b"\xff",ANDROID,RID_NAME),"invalid-utf8-version"),
        (1, attr(b"versionName\xff",VERSION,ANDROID,RID_NAME),"invalid-utf8-attribute-name"),
        (1, attr("versionName","x"*129,ANDROID,RID_NAME),"versionname-over-cap"),
        (1, attr("versionName","ver\nname",ANDROID,RID_NAME),"versionname-control"),
        (0, attr("package","com."+"a"*252),"package-over-cap"),
        (0, attr("package",compiled=string_item("com."+"a"*252)),"compiled-package-over-cap"),
        (0, attr("package","com.1forest"),"package-invalid-component"),
        (0, attr("package","example"),"package-missing-dot"),
    ]
    for f,payload in [(8,wire_num(8,1)),(9,wire_num(9,1)),(10,wire_data(10,"experimental_feature")),
                      (8,wire_num(8,0)),(9,wire_num(9,0)),(10,wire_data(10,""))]:
        replacements.append((1,attr("versionName",VERSION,ANDROID,RID_NAME,string_item(VERSION)+payload),
                             f"conditional-item-identity-field-{f}-{sha(payload)[:8]}"))
    for value in ["ver\u202ename", "ver\u200bname", "ver\u2028name","ver\u2066name","ver\ufeffname"]:
        replacements.append((1,attr("versionName",value,ANDROID,RID_NAME),f"display-control-version-{sha(value.encode())[:8]}"))
    for i,new,nm in replacements:
        fields=base.copy();fields[i]=new
        cases.append(bad(nm,manifest(attrs=fields)))
    for raw in ["0","+1","-1","01","1.0","0x82"," 130","130 ","1_000","١٣٠","2147483648","2100000001","18446744073709551616"]:
        fields=base.copy();fields[2]=attr("versionCode",raw,ANDROID,RID_CODE)
        cases.append(bad(f"raw-code-invalid-{raw!r}",manifest(attrs=fields)))
        fields[2]=attr("versionCode",raw,ANDROID,RID_CODE,dec_item(BUILD))
        cases.append(bad(f"raw-compiled-mismatch-{raw!r}",manifest(attrs=fields)))
    for val in [0,-1,2_147_483_648,2_100_000_001,1<<32,(1<<64)-1]:
        fields=base.copy();fields[2]=attr("versionCode",None,ANDROID,RID_CODE,dec_item(val))
        cases.append(bad(f"compiled-code-invalid-{val}",manifest(attrs=fields)))
    for extra_attr, nm in [
        (attr("versionCodeMajor", "1", ANDROID, RID_MAJOR, dec_item(1)), "version-major-one"),
        (attr("versionCodeMajor", "0", ANDROID, RID_MAJOR, dec_item(1)), "version-major-conflict"),
        (attr("versionCodeMajor","0",ANDROID,RID_MAJOR),"version-major-raw-only"),
        (attr("versionCodeMajor","00",ANDROID,RID_MAJOR,dec_item(0)),"version-major-noncanonical-raw"),
        (attr("versionCodeMajor","0",ANDROID,None,dec_item(0)),"version-major-no-id"),
        (attr("split","feature"),"split-module-main"),
        (attr("configForSplit","feature"),"config-for-split-main"),
        (attr("isFeatureSplit","true",ANDROID,RID_FEATURE,wire_data(7,wire_num(8,1))),"feature-split-main"),
        (attr("isFeatureSplit","false",ANDROID,RID_FEATURE,wire_data(7,wire_num(8,0))),"feature-split-explicit-false-unsupported"),
        (attr("split",""),"split-empty-unsupported"),
    ]:
        cases.append(bad(nm,manifest(attrs=base+[extra_attr])))

    # Root/wire framing tests. Root branch, duplicate field, malformed wire/length.
    good = manifest()
    plain = tag_element("manifest",base)
    cases += [
        bad("plain-xml-not-protobuf", b'<manifest package="com.example.forest"/>'),
        bad("axml-header-not-protobuf", b"\x03\x00\x08\x00"+b"x"*50),
        bad("arbitrary-text",b"x is not a compiled manifest"),
        bad("empty-proto", b""),
        bad("root-text-only",wire_data(2,"manifest")),
        bad("unnamed-root",manifest(name=None)),
        bad("wrong-root-name",manifest(name="Manifest")),
        bad("namespace-on-root",manifest(ns=ANDROID)),
        bad("duplicate-root-element",good+wire_data(1,plain)),
        bad("root-multiple-oneof",good+wire_data(2,"text")),
        bad("root-source-duplicate",good+wire_data(3,source())+wire_data(3,source())),
        bad("root-source-malformed",good+wire_data(3,b"\x08\x80")),
        bad("root-unknown-field",good+wire_data(15,"unknown")),
        bad("root-trailing-zero",good+b"\0"),
        bad("root-trailing-varint",good+b"\x80"),
        bad("root-group",good+tag(9,3)+tag(9,4)),
        bad("wrong-wire-known-root",good+wire_num(1,1)),
        bad("root-overlong-tag",b"\x8a\x00"+good[1:]),
        bad("root-overlong-length",b"\x0a\x81\x00\x00"),
        bad("root-length-overflow",b"\x0a"+b"\xff"*10+b"\x02"),
        bad("root-tag-overflow",b"\xff"*10+b"\x02"),
        bad("root-truncated",good[:-1]),
        bad("root-truncated-length",b"\x0a"+varint(1<<50)),
        bad("duplicate-root-tag-name",manifest(extra=wire_data(3,"manifest"))),
        bad("duplicate-root-namespace",manifest(ns="",extra=wire_data(2,""))),
        bad("root-known-wrong-wire",manifest(extra=wire_num(3,1))),
        bad("unknown-root-element-field",manifest(extra=wire_data(42,"unknown"))),
        bad("root-namespace-malformed",node(tag_element("manifest",base,nss=[b"\x0a\x80"]))),
        bad("child-node-no-branch",manifest(children=[b""])),
        bad("child-node-multi-branch",manifest(children=[node(tag_element("application"))+wire_data(2,"text")])),
        bad("child-truncated-wrapper",manifest(children=[b"\x0a\x80"])),
        bad("child-truncated-element",manifest(children=[node(wire_data(3,"application")+b"\x2a\xc0")])),
        bad("child-element-wrong-wire",manifest(children=[node(tag_element("application",extra=wire_num(3,1)))])),
        bad("child-invalid-utf8",manifest(children=[wire_data(2,b"\xff")])),
        bad("nested-identity-only",manifest(attrs=[],children=[node(tag_element("application",base))])),
        bad("attribute-duplicate-namespace",manifest(attrs=[base[0],base[1]+wire_data(1,ANDROID),base[2]])),
        bad("attribute-duplicate-name",manifest(attrs=[base[0],base[1]+wire_data(2,"versionName"),base[2]])),
        bad("attribute-duplicate-value",manifest(attrs=[base[0],base[1]+wire_data(3,VERSION),base[2]])),
        bad("attribute-duplicate-resource-id",manifest(attrs=[base[0],base[1]+wire_num(5,RID_NAME),base[2]])),
        bad("attribute-dupe-compiled",manifest(attrs=[base[0],base[1]+wire_data(6,string_item(VERSION))+wire_data(6,string_item(VERSION)),base[2]])),
        bad("attribute-unknown-field",manifest(attrs=[base[0],base[1]+wire_data(14,"x"),base[2]])),
        bad("attribute-version-code-wrong-wire",manifest(attrs=[base[0],base[1],attr("versionCode",None,ANDROID,RID_CODE)+wire_num(3,BUILD)])),
        bad("attribute-compiled-int-overlong",manifest(attrs=[base[0],base[1],attr("versionCode",None,ANDROID,RID_CODE,
            wire_data(7,tag(6,0)+b"\x81\x00"))])),
    ]
    # Bound validation. Long valid shape still exceeds explicit resource limits.
    deep = node(tag_element("leaf"))
    for i in range(40):
        deep = node(tag_element(f"e{i}", children=[deep]))
    cases.append(bad("tree-depth-over",manifest(children=[deep]),"bounds"))
    many = [node(tag_element(f"e{i}")) for i in range(21000)]
    cases.append(bad("field-budget-over",manifest(children=many),"bounds"))
    lim=bad("metadata-byte-cap-over",good+b"x"*MAX_METADATA,"bounds")
    lim.final[0].expected_codes.add("LIMIT_EXCEEDED")
    cases.append(lim)
    # Exact archive namespace selection and classic ZIP selected header.
    cases.append(positive("stored-or-deflated-control",compression=zipfile.ZIP_DEFLATED))
    cases.extend([
        single("archive","feature-manifest-not-selected",aab(good,entries=[(MARKER,b"\x0a\x00"),
            ("feature/manifest/AndroidManifest.xml",manifest("com.example.decoy","9",2)),(AAB_ENTRY,good)]),identity()),
        zip_bad("marker-absent",aab(good,entries=[(AAB_ENTRY,good)])),
        zip_bad("marker-directory",aab(good,entries=[(MARKER+"/",b""),(AAB_ENTRY,good)])),
        zip_bad("marker-wrong-case",aab(good,entries=[("bundleconfig.pb",b"\x0a\x00"),(AAB_ENTRY,good)])),
        zip_bad("marker-duplicate",aab(good,entries=[(MARKER,b"A"),(MARKER,b"B"),(AAB_ENTRY,good)])),
        zip_bad("marker-case-alias",aab(good,entries=[(MARKER,b"A"),("Bundleconfig.pb",b"B"),(AAB_ENTRY,good)])),
        zip_bad("manifest-absent",aab(good,entries=[(MARKER,b"\x0a\x00"),("feature/manifest/AndroidManifest.xml",good)])),
        zip_bad("manifest-wrong-case",aab(good,entries=[(MARKER,b"\x0a\x00"),("Base/manifest/AndroidManifest.xml",good)])),
        zip_bad("manifest-duplicate",aab(good,entries=[(MARKER,b"\x0a\x00"),(AAB_ENTRY,good),(AAB_ENTRY,good)])),
        zip_bad("manifest-file-dir-alias",aab(good,entries=[(MARKER,b"\x0a\x00"),(AAB_ENTRY,good),(AAB_ENTRY+"/",b"")])),
        zip_bad("base-case-alias",aab(good,entries=[(MARKER,b"\x0a\x00"),(AAB_ENTRY,good),("Base/root/readme.txt",b"x")])),
        zip_bad("manifest-case-alias",aab(good,entries=[(MARKER,b"\x0a\x00"),(AAB_ENTRY,good),("base/manifest/androidmanifest.xml",good)])),
        zip_bad("base-file-as-ancestor",aab(good,entries=[(MARKER,b"\x0a\x00"),(AAB_ENTRY,good),("base",b"x")])),
        zip_bad("manifest-file-as-ancestor",aab(good,entries=[(MARKER,b"\x0a\x00"),(AAB_ENTRY,good),("base/manifest",b"x")])),
        zip_bad("zip-traversal",aab(good,entries=[(MARKER,b"\x0a\x00"),(AAB_ENTRY,good),("../description.txt",b"x")])),
        zip_bad("zip-backslash",aab(good,entries=[(MARKER,b"\x0a\x00"),(AAB_ENTRY,good),("base\\root\\x",b"x")])),
        zip_bad("zip-malformed",b"PK\x03\x04junk"),
        zip_bad("manifest-truncated-zip",aab(good)[:-5]),
    ])
    for fname,nm in [(AAB_ENTRY,"selected-symlink"),(MARKER,"config-marker-symlink")]:
        sym=zipfile.ZipInfo(fname)
        sym.create_system=3
        sym.external_attr=(stat.S_IFLNK|0o777)<<16
        entries=[(MARKER,b"\x0a\x00"),(AAB_ENTRY,good)]
        entries=[(sym if n==fname else n,v) for n,v in entries]
        cases.append(zip_bad(nm,aab(good,entries=entries)))
    for nm,edit in [
        ("local-name-disagreement",lambda d,l,c:d.__setitem__(l+30,ord("B"))),
        ("local-method-disagreement",lambda d,l,c:replace_u16(d,l+8,8)),
        ("local-flags-disagreement",lambda d,l,c:replace_u16(d,l+6,0x0800)),
        ("local-size-disagreement",lambda d,l,c:replace_u32(d,l+18,1)),
        ("local-crc-disagreement",lambda d,l,c:replace_u32(d,l+14,0)),
        ("central-local-offset-oob",lambda d,l,c:replace_u32(d,c+42,0xFFFFFF00)),
        ("encrypted-selected-flags",lambda d,l,c:(replace_u16(d,l+6,1),replace_u16(d,c+8,1))),
        ("patched-selected-flags",lambda d,l,c:(replace_u16(d,l+6,0x20),replace_u16(d,c+8,0x20))),
        ("masked-selected-flags",lambda d,l,c:(replace_u16(d,l+6,0x2000),replace_u16(d,c+8,0x2000))),
        ("stored-deflate-only-flag",lambda d,l,c:(replace_u16(d,l+6,0x02),replace_u16(d,c+8,0x02))),
        ("actual-selected-data-crc",lambda d,l,c:d.__setitem__(l+30+len(AAB_ENTRY)+8,d[l+30+len(AAB_ENTRY)+8]^1)),
    ]:
        cases.append(zip_bad(nm,check_archive(aab(good),edit)))
    # Python streaming ZIP writes real bit-3 signed descriptors for all members.
    stream_stored=aab(good,streaming=True)
    stream_deflate=aab(good,compression=zipfile.ZIP_DEFLATED,streaming=True)
    stream_unsigned=remove_selected_extent(stream_stored,descriptor_offset,4)
    stream_no_descriptor=remove_selected_extent(stream_stored,descriptor_offset,16)
    stream_local_exact=check_archive(stream_stored,lambda d,l,c: d.__setitem__(slice(l+14,l+26),d[c+16:c+28]))
    for nm,blob in [("descriptor-stored",stream_stored),("descriptor-deflated",stream_deflate),
                    ("descriptor-unsigned",stream_unsigned)]:
        cases.append(single("archive",nm,blob,identity(),repeat=True))
    cases.append(zip_bad("descriptor-omitted-but-central-correct",stream_no_descriptor))
    cases.append(zip_bad("descriptor-local-nonzero-exact-but-unsupported",stream_local_exact))
    for nm,edit in [
        ("descriptor-bad-signature",lambda d,l,c:replace_u32(d,descriptor_offset(d,l,c),0x12345678)),
        ("descriptor-crc-disagreement",lambda d,l,c:replace_u32(d,descriptor_offset(d,l,c)+4,0)),
        ("descriptor-size-disagreement-compressed",lambda d,l,c:replace_u32(d,descriptor_offset(d,l,c)+8,1)),
        ("descriptor-size-disagreement-uncompressed",lambda d,l,c:replace_u32(d,descriptor_offset(d,l,c)+12,1)),
        ("descriptor-local-crc-nonzero-conflicting",lambda d,l,c:replace_u32(d,l+14,1)),
        ("descriptor-local-size-nonzero-conflicting",lambda d,l,c:replace_u32(d,l+18,1)),
        ("descriptor-flag-disagreement",lambda d,l,c:replace_u16(d,l+6,0)),
    ]:
        cases.append(zip_bad(nm,check_archive(stream_stored,edit)))
    # One irrelevant valid UTF-8 text node, metadata below byte cap but
    # highly compressible. Archive ratio guard itself must stop it.
    ratio_probe=manifest(children=[wire_data(2,"x"*700000)])
    cases.append(zip_bad("ratio-over-limit",aab(ratio_probe,zipfile.ZIP_DEFLATED),"bounds","LIMIT_EXCEEDED"))
    # Genuine ZIP extra record carrying a different Unicode path, even if
    # local and central legacy path are canonical; alias must not be accepted.
    unicode_name=zipfile.ZipInfo(AAB_ENTRY)
    extra_payload=b"\x01"+struct.pack("<I",zlib.crc32(AAB_ENTRY.encode()))+b"Base/manifest/AndroidManifest.xml"
    unicode_name.extra=struct.pack("<HH",0x7075,len(extra_payload))+extra_payload
    cases.append(zip_bad("unicode-path-extra-alias",aab(good,entries=[(MARKER,b"\x0a\x00"),(unicode_name,good)])))
    cases.append(zip_bad("marker-local-name-disagreement",check_archive(aab(good),
        lambda d,l,c:d.__setitem__(l+30,ord("b")),member=MARKER)))
    cases.append(zip_bad("marker-central-size-disagreement",check_archive(aab(good),
        lambda d,l,c:replace_u32(d,c+24,999),member=MARKER)))
    cases.append(zip_bad("aab-deflate-trailing-junk-inside-declared-compressed-extent",
        append_deflate_trailer(aab(good,zipfile.ZIP_DEFLATED),b"unexpected trailing data")))
    cases.append(zip_bad("aab-deflate-second-stream-inside-declared-compressed-extent",
        append_deflate_trailer(aab(good,zipfile.ZIP_DEFLATED),b"\x03\x00")))
    for member,nm in [(AAB_ENTRY,"manifest"),(MARKER,"marker")]:
        cases.append(zip_bad(f"dos-directory-bit-{nm}",check_archive(aab(good),
            lambda d,l,c:replace_u32(d,c+38,struct.unpack_from("<I",d,c+38)[0]|0x10), member=member)))
    # Existing mixed release-matrix behavior: identity and artifact SHA are per slot.
    s_ios=slot("forest-ios","forest.ipa","ios",identity(build=27))
    s_android=slot()
    ios=ipa()
    ok=aab(good)
    cases.append(Case("mixed","xml-ipa-aab-both-match",{"forest.ipa":ios,"forest.aab":ok},[s_ios,s_android],0,
                      [ExpectedSlot(identity(build=27),0),ExpectedSlot(identity(),0)],repeat=True))
    cases.append(Case("mixed","binary-ipa-aab-both-match",{"forest.ipa":ipa(binary=True),"forest.aab":ok},
                      [s_ios,s_android],0,[ExpectedSlot(identity(build=27),0),ExpectedSlot(identity(),0)]))
    cases.append(Case("mixed","ipa-match-aab-incomplete",{"forest.ipa":ios,"forest.aab":aab(b"invalid")},[s_ios,s_android],2,
                      [ExpectedSlot(identity(build=27),0),ExpectedSlot(None,2)]))
    cases.append(Case("mixed","missing-aab",{"forest.ipa":ios},[s_ios,s_android],1,
                      [ExpectedSlot(identity(build=27),0),ExpectedSlot(None,1,{"MISSING_ARTIFACT"})]))
    cases.append(Case("mixed","unplanned-apk",{"forest.ipa":ios,"forest.aab":ok,"other.apk":b"x"},
                      [s_ios,s_android],1,[ExpectedSlot(identity(build=27),0),ExpectedSlot(identity(),0)],
                      {"UNPLANNED_ARTIFACT"}))
    s_other=slot("other-android","copy.aab",expected=identity("com.example.copy"))
    cases.append(Case("mixed","duplicate-content-across-apps",{"forest.aab":ok,"copy.aab":ok},[s_android,s_other],1,
                      [ExpectedSlot(identity(),1,{"DUPLICATE_ARTIFACT"}),ExpectedSlot(identity(),1,{"DUPLICATE_ARTIFACT","APP_ID_MISMATCH"})]))
    for val in ["INVISIBLE_EXPECTED\u202ename","INVISIBLE_EXPECTED\u200bname","INVISIBLE_EXPECTED\u2028name"]:
        cases.append(Case("plan",f"plan-unsafe-version-{sha(val.encode())[:8]}",{"forest.aab":ok},[slot(expected=identity(version=val))],
                          2,[],{"PLAN_INVALID"},invalid_plan=True))
    return cases


def seeded_cases(n):
    rng = random.Random(SEED)
    for i in range(n):
        appid=f"com.forest{rng.randrange(10000)}.app{i}"
        v=f"{rng.randrange(1,20)}.{rng.randrange(100)}.{rng.randrange(1000)}"
        b=rng.randrange(1,MAX_CODE+1)
        act=identity(appid,v,b)
        expected=act.copy()
        # Vary both encoding and expected identity independently.
        modes=(rng.choice(("raw","typed","both")),
               rng.choice(("raw","typed","both")),
               rng.choice(("typed","both")))
        attrs=identity_attrs(appid,v,b,modes,ids=True,src=rng.choice([True,False]))
        rng.shuffle(attrs)
        valid = manifest(attrs=attrs,children=[node(tag_element("application",[]))],src=rng.choice([True,False]))
        blob=aab(valid, rng.choice([zipfile.ZIP_DEFLATED,zipfile.ZIP_STORED]))
        if i%4==0: expected["app_id"] = appid+".other"
        elif i%4==1: expected["version"] = v+"-old"
        elif i%4==2: expected["build"] = str(b+1 if b<MAX_CODE else b-1)
        yield single("seed-valid",f"valid-{i}",blob,act,expected)
        # Deliberate guaranteed malformed/ambiguous cases; no random accidental-valid flips.
        k=i%8
        if k==0: malformed=valid+wire_data(1,tag_element("manifest",attrs))
        elif k==1: malformed=manifest(attrs=attrs+[attrs[0]])
        elif k==2: malformed=valid+b"\x80"
        elif k==3: malformed=manifest(attrs=attrs,children=[b"\x0a\x80"])
        elif k==4: malformed=manifest(attrs=attrs,extra=wire_data(3,"manifest"))
        elif k==5: malformed=manifest(attrs=attrs+[attr("alias",str(b),ANDROID,RID_CODE)])
        elif k==6: malformed=manifest(attrs=attrs,ns=ANDROID)
        else: malformed=valid+wire_data(3,source())+wire_data(3,source())
        yield single("seed-invalid",f"invalid-{i}",aab(malformed),None,expected=act,invalid=True)


def execute(binary: Path, c: Case) -> tuple[dict, int]:
    # Never modify source tree or user artifacts; each case uses fresh synthetic files.
    with tempfile.TemporaryDirectory(prefix="aab-acceptance-") as tmp:
        root=Path(tmp); dist=root/"dist";dist.mkdir()
        p=root/"release.toml"
        plan=plan_bytes(c.slots);p.write_bytes(plan)
        for n, blob in c.artifacts.items(): (dist/n).write_bytes(blob)
        args=[str(binary),"verify","--plan",str(p),"--dist",str(dist),"--format","json"]
        runs=2 if c.repeat else 1
        prior=None
        for _ in range(runs):
            out=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=20,check=False)
            assert out.returncode==c.status, f"exit {out.returncode} != {c.status}; stdout={out.stdout[:1800]!r}; stderr={out.stderr[:300]!r}"
            assert not out.stderr, f"unexpected stderr: {out.stderr[:300]!r}"
            assert str(root).encode() not in out.stdout, "absolute path leakage"
            if prior is not None: assert out.stdout==prior,"non-deterministic stdout"
            prior=out.stdout
            r=json.loads(out.stdout)
            assert set(r)==REPORT_KEYS, f"report key set {r.keys()}"
            assert r["schema_version"]==1 and type(r["schema_version"]) is int
            assert r["kind"]=="mobile-release-matrix-report"
            assert r["outcome"]==STATUS[c.status]
            if c.invalid_plan:
                assert r["plan_sha256"] is None and r["slots"]==[]
                assert b"INVISIBLE_EXPECTED" not in out.stdout,"invalid expected value echoed"
            else:
                assert r["plan_sha256"]==sha(plan)
                assert len(c.slots)==len(c.final)
            assert len(r["slots"])==len(c.final)
            for (expected_slot, want), observed in zip(sorted(zip(c.slots,c.final),key=lambda t:t[0]["id"]),r["slots"]):
                assert set(observed)==SLOT_KEYS
                assert observed["slot_id"]==expected_slot["id"]
                for k in ("artifact","platform","destination"):
                    assert observed[k]==expected_slot[k]
                assert observed["expected"]=={k:expected_slot[k] for k in EXPECTED_KEYS}
                assert observed["observed"]==want.checked, f"observed {observed['observed']!r} != {want.checked!r}"
                assert observed["status"]==STATUS[want.status]
                a=c.artifacts.get(observed["artifact"])
                assert observed["artifact_bytes"] == (len(a) if a is not None else None)
                assert observed["artifact_sha256"] == (sha(a) if want.checked is not None else None)
                relevant={f["code"] for f in r["findings"] if f["slot_id"]==expected_slot["id"]}
                if want.status==2:
                    assert relevant, "incomplete slot must have a finding"
                    assert want.expected_codes<=relevant, f"required findings missing: {want.expected_codes - relevant}"
                else:
                    assert relevant==want.expected_codes, f"findings {relevant}!={want.expected_codes}"
            no_slot={f["code"] for f in r["findings"] if f["slot_id"] is None}
            assert no_slot==c.extra_codes
            sortkey=lambda f:(f["code"],f["slot_id"] or "",f["artifact"] or "")
            assert r["findings"]==sorted(r["findings"],key=sortkey)
            assert p.read_bytes()==plan
            assert set(x.name for x in dist.iterdir())==set(c.artifacts)
            for n,a in c.artifacts.items(): assert (dist/n).read_bytes()==a,"artifact mutated"
        return r,runs


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path);parser.add_argument("--report",type=Path)
    parser.add_argument("--seed-cases",type=int,default=300)
    parser.add_argument("--official-fixture",type=Path,help="separate original official-tool-generated fixture, exact known SHA")
    parser.add_argument("--official-major",type=Path,help="separate official major=1 fixture, exact known SHA")
    parser.add_argument("--official-ref",type=Path,help="separate official resource-ref versionName fixture, exact known SHA")
    parser.add_argument("--only",help="substring selection for reproducible single cases")
    parser.add_argument("--limit",type=int,help="optional cap for focused smoke test")
    args=parser.parse_args()
    binary=args.binary.resolve(strict=True)
    cases=static_cases()+list(seeded_cases(args.seed_cases))
    if args.official_fixture:
        official=args.official_fixture.read_bytes()
        assert sha(official)=="06d32846a06d5ec3f3d46a052540af7f147daffe32c1ede2f65f8886c77f5797","official fixture hash drift"
        ident=identity("com.example.releasematrix","1.4.0",130)
        cases.append(single("official-tool","bundletool-1.18.3-original",official,ident,ident,repeat=True))
    for f,n,expected_sha in [
        (args.official_major,"bundletool-1.18.3-version-major","d8158d26be468c118cee2736cbf6735b6b8d72dd976bc3f6dd3f7fb35e7885dd"),
        (args.official_ref,"bundletool-1.18.3-resource-version-name","fc39bbf6eefba14cb979e1c09a0093c2e4625cd04ed08bc66b7599cbcc5aaab9")]:
        if f:
            blob=f.read_bytes()
            assert sha(blob)==expected_sha,f"{n} fixture hash drift"
            cases.append(single("official-tool",n,blob,None,identity("com.example.releasematrix","1.4.0",130),invalid=True,repeat=True))
    if args.only: cases=[c for c in cases if args.only in c.name]
    if args.limit is not None: cases=cases[:args.limit]
    started=time.monotonic()
    failures=[];passed=Counter();calls=0
    for c in cases:
        try:
            _,invocations=execute(binary,c)
            calls+=invocations;passed[c.group]+=1
        except (AssertionError,subprocess.TimeoutExpired,ValueError,KeyError) as e:
            calls+=1
            failures.append({"name":c.name,"group":c.group,"error":str(e)[:3000]})
    report={"binary_sha256":sha(binary.read_bytes()),"seed":SEED,"seed_cases":args.seed_cases,
            "planned":len(cases),"passed":sum(passed.values()),"failed":len(failures),
            "cli_calls":calls,"passed_by_group":dict(sorted(passed.items())),
            "failures":failures,"elapsed_seconds":round(time.monotonic()-started,3)}
    if args.report:
        args.report.parent.mkdir(parents=True,exist_ok=True)
        args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return int(bool(failures or not cases))

if __name__=="__main__":
    raise SystemExit(main())
