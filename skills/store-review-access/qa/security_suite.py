#!/usr/bin/env python3
"""Independent hostile-input QA; no candidate imports, no network or real evidence."""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import random
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from typing import Any

ROOT = Path(__file__).resolve().parent
SCRIPT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT.parent / 'scripts/check_evidence.py'
CASE_IDS = (
    'reviewer_access_without_location',
    'public_chat_report',
    'direct_message_report',
    'report_failure_retry',
    'moderation_receipt',
    'published_standards',
    'designated_contact',
    'declaration_checked',
    'csam_handling_process',
)
TOP_KEYS = (
    'schema_version', 'profile', 'record_kind',
    'intended_artifact_sha256', 'tested_artifact_sha256', 'checks'
)
ROW_KEYS = ('id', 'status', 'evidence_id')
OUT_KEYS = {
    'verdict', 'record_kind', 'artifact_match', 'passed', 'missing',
    'failed', 'not_run', 'diagnostic', 'disclaimer'
}
VERDICTS = {0:'CHECKLIST_COMPLETE', 1:'CHECKLIST_INCOMPLETE', 2:'INVALID_INPUT'}
MAX_INPUT = 128 * 1024
DIGEST = '0123456789abcdef' * 4
OTHER_DIGEST = 'fedcba9876543210' * 4
# Obviously fictional marker; never copy actual account IDs, addresses or credentials.
MARKER = 'DUMMY_REDACTION_CANARY_078'
MARKER2 = 'DUMMY_PATH_CANARY_802'
PRIVATE = (MARKER.encode(), MARKER2.encode(), DIGEST.encode(), OTHER_DIGEST.encode())
RECORD_KINDS = ('synthetic', 'local-attestation')
results: Counter[str] = Counter()
failures: list[tuple[str, str]] = []
excluded: list[str] = []

def baseline(kind: str = 'synthetic') -> dict[str, Any]:
    return {
        'schema_version': 1,
        'profile': 'location-gated-anonymous-chat',
        'record_kind': kind,
        'intended_artifact_sha256': DIGEST,
        'tested_artifact_sha256': DIGEST,
        'checks': [{'id': key, 'status': 'pass', 'evidence_id': f'{MARKER}-{i}'}
                   for i, key in enumerate(CASE_IDS)]
    }

def dump(x: Any) -> bytes:
    return json.dumps(x, ensure_ascii=True, separators=(',', ':')).encode('ascii')

def replace_raw(doc: dict[str, Any], key: str, replacement: bytes) -> bytes:
    # Only used for top-level fields with unique serialized first occurrence.
    prefix = dump(key) + b':' + dump(doc[key])
    assert prefix in dump(doc)
    return dump(doc).replace(prefix, dump(key) + b':' + replacement, 1)

def expect_summary(doc: dict[str, Any]) -> dict[str, Any]:
    # Independent expected summary, only called for *known-valid* documents.
    by_id = {row['id']: row['status'] for row in doc['checks']}
    return {
        'record_kind': doc['record_kind'],
        'artifact_match': doc['intended_artifact_sha256'] == doc['tested_artifact_sha256'],
        'passed': sum(s == 'pass' for s in by_id.values()),
        'missing': [c for c in CASE_IDS if c not in by_id],
        'failed': [c for c in CASE_IDS if by_id.get(c) == 'fail'],
        'not_run': [c for c in CASE_IDS if by_id.get(c) == 'not_run'],
    }

def verdict_for(summary: dict[str, Any]) -> int:
    return 0 if summary['artifact_match'] and summary['passed'] == len(CASE_IDS) else 1

def safe_out(cp: subprocess.CompletedProcess[bytes]) -> None:
    joined = cp.stdout + b'\n' + cp.stderr
    if any(token in joined for token in PRIVATE):
        raise AssertionError('private sentinel/output digest disclosed')
    if b'Traceback' in joined or b'Exception in thread' in joined:
        raise AssertionError('uncaught error trace')
    if len(joined) > 16_384:
        raise AssertionError('oversized diagnostic output')

def validate_json(cp: subprocess.CompletedProcess[bytes], expected: int, summary=None) -> None:
    safe_out(cp)
    if cp.returncode != expected:
        raise AssertionError(f'exit={cp.returncode}; expected={expected}; stdout={cp.stdout[:600]!r}; stderr={cp.stderr[:300]!r}')
    obj = json.loads(cp.stdout.decode('utf-8', errors='strict'))
    if type(obj) is not dict or set(obj) != OUT_KEYS:
        raise AssertionError('unexpected JSON output fields')
    if obj.get('verdict') != VERDICTS[expected]:
        raise AssertionError('wrong verdict label')
    if obj['record_kind'] not in (*RECORD_KINDS, None):
        raise AssertionError('noncanonical record kind in result')
    if obj['artifact_match'] is not None and type(obj['artifact_match']) is not bool:
        raise AssertionError('artifact_match is not bool/null')
    if type(obj['passed']) is not int or not 0 <= obj['passed'] <= len(CASE_IDS):
        raise AssertionError('passed count out of range')
    for k in ('missing', 'failed', 'not_run'):
        v = obj[k]
        if type(v) is not list or any(type(c) is not str or c not in CASE_IDS for c in v):
            raise AssertionError('untrusted check id in output')
        if len(v) != len(set(v)):
            raise AssertionError('duplicate output check id')
    d = obj['diagnostic']
    if d is not None and (type(d) is not str or not re.fullmatch('[A-Za-z0-9_ -]{1,120}', d)):
        raise AssertionError('diagnostic not closed/static enum-like')
    if type(obj['disclaimer']) is not str or not obj['disclaimer'].strip() or len(obj['disclaimer']) > 1024:
        raise AssertionError('missing/bad disclaimer')
    if expected == 2:
        if (obj['record_kind'] is not None or obj['artifact_match'] is not None
                or obj['passed'] != 0 or obj['missing'] or obj['failed'] or obj['not_run']):
            raise AssertionError('partial untrusted evidence leaked into invalid output')
    if summary is not None:
        for k, v in summary.items():
            actual = obj[k]
            if type(v) is list:
                if set(actual) != set(v):
                    raise AssertionError(f'wrong {k} set: {actual!r}')
            elif type(actual) is not type(v) or actual != v:
                raise AssertionError(f'wrong {k}: {actual!r}')

def invoke(args: list[str], *, stdin: bytes | None = None, cwd: Path) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], cwd=cwd, input=stdin,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=4,
        env={**os.environ, 'PYTHONDONTWRITEBYTECODE':'1', 'PYTHONUTF8':'1'},
        check=False,
    )

def checked(group: str, name: str, fn) -> None:
    results[group] += 1
    try:
        fn()
    except Exception as e:
        failures.append((f'{group}:{name}', f'{type(e).__name__}: {e}'))

def run_suite(tmp: Path) -> None:
    p = tmp / (MARKER2 + '.json')
    b = baseline()
    def doc(group: str, name: str, obj: Any, expected: int, summary=None):
        def run():
            p.write_bytes(dump(obj))
            validate_json(invoke([str(p), '--json'], cwd=tmp), expected, summary)
        checked(group, name, run)
    def raw(group: str, name: str, payload: bytes, expected: int, summary=None):
        def run():
            p.write_bytes(payload)
            validate_json(invoke([str(p), '--json'], cwd=tmp), expected, summary)
        checked(group, name, run)
    def valid(group: str, name: str, obj: dict[str, Any]):
        s = expect_summary(obj)
        doc(group, name, obj, verdict_for(s), s)
    def invalid(group: str, name: str, obj: Any):
        doc(group, name, obj, 2)
    def mutation(group: str, name: str, f):
        obj = baseline()
        f(obj)
        invalid(group, name, obj)

    # Controls and evidence completeness; confirm not every file is simply refused.
    for kind in RECORD_KINDS:
        valid('controls', kind, baseline(kind))
    for i, cid in enumerate(CASE_IDS):
        o = baseline(); del o['checks'][i]; valid('controls', f'missing-{cid}', o)
        o = baseline(); o['checks'][i]['status'] = 'fail'; valid('controls', f'failed-{cid}', o)
        o = baseline(); o['checks'][i].update(status='not_run', evidence_id=None); valid('controls', f'not-run-{cid}', o)
    o = baseline(); o['tested_artifact_sha256'] = OTHER_DIGEST; valid('controls', 'digest mismatch', o)
    o = baseline(); o['checks'] = []; valid('controls', 'empty checks', o)
    o = baseline(); o['checks'][0]['evidence_id'] = 'z'; valid('controls','id-min-length',o)
    o = baseline(); o['checks'][0]['evidence_id'] = '0'+'a_'*31+'z'; valid('controls','id-max-length',o)
    o = baseline(); o['checks'][0]['evidence_id'] = 'a-_'*20+'M123'; valid('controls','hyphen-underscore',o)

    # Exact root membership and strict object/JSON types.
    for key in TOP_KEYS:
        mutation('schema', 'missing-root-'+key, lambda x,k=key:x.pop(k))
    for v in (None, True, False, 0, 1.0, '1', [], {}, [b], MARKER):
        invalid('schema', 'nonobject-'+repr(type(v)), v)
    # baseline actually wrapped in a list is invalid even if single-entry.
    invalid('schema','array-object-wrapper',[b])
    for key in ('extra', 'schemaVersion', 'record_kind\x00', 'schema_version ', 'profile\u200d', 'evidence_id', MARKER):
        mutation('schema', 'extra-root', lambda x,k=key:x.update({k:MARKER}))
    for bad in (None, True, False, 0, -1, 2, 1.0, 1.1, '1', [], {}, 2**2048):
        mutation('schema','bad-version',lambda x,v=bad:x.__setitem__('schema_version',v))
    for field, correct in (('profile', b['profile']), ('record_kind', 'synthetic')):
        for v in (None, True, 0, [], {}, '', correct.upper(), correct+' ', '\ufeff'+correct, correct+'\u200b', MARKER):
            mutation('schema',f'{field}-bad',lambda x,k=field,v=v:x.__setitem__(k,v))
    for v in (None, True, 0, 'checks', {}, MARKER):
        mutation('schema','checks-wrong-type',lambda x,v=v:x.__setitem__('checks',v))

    # Digest aliasing, length, zero digest, case, confusables and malformed numeric representations.
    for field in ('intended_artifact_sha256', 'tested_artifact_sha256'):
        for v in (None, True, False, 1, 1.0, [], {}, '', '0'*64, 'f'*63, 'a'*65,
                  DIGEST.upper(), DIGEST+'\n', ' '+DIGEST, DIGEST[:63]+'ｆ', DIGEST[:63]+'\u0000',
                  '\u202e'+DIGEST[1:], DIGEST[:63]+'g', '0x'+DIGEST, MARKER):
            mutation('identity','bad-'+field,lambda x,k=field,v=v:x.__setitem__(k,v))

    # JSON duplicates (including identical values), escaped same-key aliases, repeated check IDs.
    enc = dump(b)
    for field in TOP_KEYS:
        original = dump(field)+b':'+dump(b[field])
        raw('duplicate', 'same-root-'+field, enc.replace(original, original+b','+original,1),2)
        alias = dump(field).replace(field[:1].encode(), f'\\u{ord(field[0]):04x}'.encode(),1)
        raw('duplicate', 'escaped-root-'+field, enc.replace(original, original+b','+alias+b':'+dump(b[field]),1),2)
        raw('duplicate', 'different-root-'+field, enc.replace(original, original+b','+dump(field)+b':null',1),2)
    for field in ROW_KEYS:
        f = b['checks'][0]
        encrow = dump(f)
        original = dump(field)+b':'+dump(f[field])
        duplicate = encrow.replace(original, original+b','+original,1)
        raw('duplicate','same-row-key-'+field,enc.replace(encrow,duplicate,1),2)
        alias = b'"\\u%04x'%ord(field[0])+field[1:].encode()+b'"'
        dup = encrow.replace(original,original+b','+alias+b':'+dump(f[field]),1)
        raw('duplicate','escaped-row-key-'+field,enc.replace(encrow,dup,1),2)
        dup = encrow.replace(original,original+b','+dump(field)+b':null',1)
        raw('duplicate','different-row-key-'+field,enc.replace(encrow,dup,1),2)
    for i, cid in enumerate(CASE_IDS):
        mutation('duplicate',f'repeat-row-{cid}',lambda x,i=i:x['checks'].append(copy.deepcopy(x['checks'][i])))
        mutation('duplicate',f'repeat-id-{cid}',lambda x,i=i:x['checks'][i].__setitem__('id',CASE_IDS[(i+1)%len(CASE_IDS)]))
        mutation('duplicate',f'reuse-receipt-{cid}',lambda x,i=i:x['checks'][i].__setitem__('evidence_id',x['checks'][(i+1)%len(CASE_IDS)]['evidence_id']))

    # Row membership, types, status strictness, check ID allowlist, receipt status correlation.
    for i, cid in enumerate(CASE_IDS):
        for field in ROW_KEYS:
            mutation('rows',f'{cid}-missing-{field}',lambda x,i=i,f=field:x['checks'][i].pop(f))
        for key in ('notes','proof_url','evidence','credential',MARKER):
            mutation('rows',f'{cid}-extra',lambda x,i=i,k=key:x['checks'][i].update({k:MARKER}))
        for v in (None, True, 0, 'pass', [], [b['checks'][i]], MARKER):
            mutation('rows',f'{cid}-not-object',lambda x,i=i,v=v:x['checks'].__setitem__(i,v))
        for v in (None, True, 1, [], {}, '', 'unknown', cid+' ', cid.upper(), cid+'\u202e', MARKER):
            mutation('rows',f'{cid}-bad-id',lambda x,i=i,v=v:x['checks'][i].__setitem__('id',v))
        for v in (None, True, False, 1, [], {}, '', 'PASS', 'Pass', 'pass\x00', 'pass\u200d', 'pending', 'failed','not-run',MARKER):
            mutation('rows',f'{cid}-bad-status',lambda x,i=i,v=v:x['checks'][i].__setitem__('status',v))
        mutation('rows',f'{cid}-null-passed-receipt',lambda x,i=i:x['checks'][i].__setitem__('evidence_id',None))
        mutation('rows',f'{cid}-null-failed-receipt',lambda x,i=i:x['checks'][i].update(status='fail',evidence_id=None))
        mutation('rows',f'{cid}-receipt-with-not-run',lambda x,i=i:x['checks'][i].update(status='not_run'))
    receipt_bad = (
        True, False, 0, 1, 1.0, [], {}, '', '-'+'a'*5, '_abc', 'a'*65,
        ' '+MARKER, MARKER+' ', 'a/b', 'a\\b', 'a.b', 'aa:bb', 'user@example.invalid',
        'https://example.invalid/'+MARKER, 'a\n', 'a\r', 'a\t', 'a\x00',
        'a\x1f', 'a\x7f', 'a\u00a0', 'a\u200b', 'a\u200d', 'a\u2028',
        'a\u202e', 'a\u2066', 'a\ufeff', 'a\ud800', '한글', 'ａ', 'a🙂',
    )
    for status in ('pass','fail'):
        for v in receipt_bad:
            mutation('receipt',status+'-invalid',lambda x,v=v,s=status:x['checks'][0].update(status=s,evidence_id=v))
    # not_run with types other than null remains always invalid.
    for v in ('', 'x', False, 0, [], {}, MARKER):
        mutation('receipt','not-run-invalid',lambda x,v=v:x['checks'][0].update(status='not_run',evidence_id=v))

    # Syntax and hostile JSON parsing. Unicode escapes in legitimate ASCII keys decode normally.
    for name, payload in (
        ('empty', b''), ('whitespace', b' \t\n\r'), ('invalid-utf8', b'\xff'),
        ('invalid-utf8-mid', enc[:-1]+b'\xff}'), ('overlong-utf8', b'\xc0\xaf'),
        ('trailing-obj', enc+b'{}'), ('trailing-nul',enc+b'\x00'), ('trailing-string',enc+dump(MARKER)),
        ('prefix-nul',b'\x00'+enc), ('truncated',enc[:-1]), ('trailing-comma',enc[:-1]+b',}'),
        ('comment',enc+b'/*'+MARKER.encode()+b'*/'), ('array-deep',b'['*1100+b'0'+b']'*1100),
        ('object-deep',b'{"x":'*1100+b'null'+b'}'*1100), ('nested-extra-overflow',enc[:-1]+b',"extra":'+b'['*1100+b'0'+b']'*1100+b'}'),
        ('schema-long-int',replace_raw(b,'schema_version',b'9'*5000)),
        ('schema-nan',replace_raw(b,'schema_version',b'NaN')),
        ('schema-infinity',replace_raw(b,'schema_version',b'Infinity')),
        ('schema-neginfinity',replace_raw(b,'schema_version',b'-Infinity')),
        ('schema-exponential-alias',replace_raw(b,'schema_version',b'1e0')),
        ('schema-float-alias',replace_raw(b,'schema_version',b'1.000')),
    ):
        raw('syntax',name,payload,2)
    raw('syntax','valid-escaped-key',enc.replace(b'"profile"',b'"\\u0070rofile"',1),0,expect_summary(b))
    raw('syntax','valid-json-space',b'\t \n'+enc+b'\r\n ',0,expect_summary(b))
    raw('size','byte-limit-exact',enc+b' '*(MAX_INPUT-len(enc)),0,expect_summary(b))
    raw('size','byte-limit-plus-one',enc+b' '*(MAX_INPUT-len(enc)+1),2)
    raw('size','large-unknown-value',enc[:-1]+b',"extra":"'+b'x'*MAX_INPUT+b'"}',2)

    # Randomized mixed incomplete cases and mutations; valid combinations have known oracle.
    rng = random.Random(20261230)
    for iteration in range(180):
        o = baseline(rng.choice(RECORD_KINDS))
        for row in o['checks']:
            s = rng.choice(('pass','pass','fail','not_run'))
            row['status'] = s
            if s == 'not_run': row['evidence_id'] = None
        o['checks'] = [row for row in o['checks'] if rng.randrange(5) != 0]
        if rng.randrange(3) == 0: o['tested_artifact_sha256'] = OTHER_DIGEST
        rng.shuffle(o['checks'])
        if iteration % 2 == 0:
            valid('seeded','valid-'+str(iteration),o)
        else:
            # Pollute one field; never treat untrusted fields as pass.
            mode = rng.randrange(5)
            if mode == 0: o['schema_version'] = True
            elif mode == 1: o['extra'] = MARKER
            elif mode == 2: o['intended_artifact_sha256'] = '0'*64
            elif mode == 3: o['checks'].append({'id':MARKER,'status':'pass','evidence_id':'safe'})
            else: o['checks'].append({'id':CASE_IDS[0],'status':'not_run','evidence_id':MARKER})
            invalid('seeded','bad-'+str(iteration),o)

    # File boundaries. Only this temporary directory gets touched.
    p.write_bytes(enc)
    def path_test(name: str, path: Path|str, expected: int = 2):
        checked('files',name,lambda:validate_json(invoke([str(path),'--json'],cwd=tmp),expected,expect_summary(b) if expected == 0 else None))
    path_test('regular-file',p,0)
    path_test('nonexistent',tmp/(MARKER2+'-nonexistent'))
    path_test('directory',tmp)
    path_test('dash-is-not-stdin','-')
    if hasattr(os,'symlink'):
        try:
            link = tmp / (MARKER2+'-symlink')
            link.symlink_to(p)
            path_test('symlink-valid-file',link)
            broken = tmp / (MARKER2+'-broken-link')
            broken.symlink_to(tmp/'missing')
            path_test('broken-symlink',broken)
            dirlink = tmp / (MARKER2+'-dir-link')
            dirlink.symlink_to(tmp)
            path_test('directory-symlink',dirlink)
        except (OSError, NotImplementedError) as e:
            excluded.append('symlink cases unavailable: '+type(e).__name__)
    if hasattr(os,'mkfifo'):
        fifo = tmp / (MARKER2+'-fifo')
        try:
            os.mkfifo(fifo)
            path_test('fifo-without-writer',fifo)
        except OSError as e:
            excluded.append('FIFO case unavailable: '+type(e).__name__)
    if hasattr(socket,'AF_UNIX'):
        sk = None
        try:
            sk = socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
            # Short path avoids platform Unix socket address byte limits.
            rel = 'sock'
            saved_cwd = Path.cwd()
            os.chdir(tmp)
            try:
                sk.bind(rel)
                path_test('unix-socket',tmp/rel)
            finally:
                os.chdir(saved_cwd)
        except OSError as e:
            excluded.append('Unix socket case unavailable: '+type(e).__name__)
        finally:
            if sk is not None:
                sk.close()
    path_test('device-not-regular','/dev/null') if os.name=='posix' and Path('/dev/null').exists() else None

    # Network-style and device namespace path spellings must not trigger an
    # attempt to traverse a remote Windows share. On this Linux run, a double
    # slash can name an actual local file, proving rejection happens before IO.
    if os.name=='posix':
        path_test('double-forward-slash', '/'+str(p))
        fake_unc = chr(92)*2+'dummy-invalid-server'+chr(92)+'share'+chr(92)+'evidence.json'
        (tmp/fake_unc).write_bytes(enc)
        path_test('double-backslash-looks-existing', fake_unc)
        for label,prefix in [('device-prefix',chr(92)*2+'.'+chr(92)),('extended-prefix',chr(92)*2+'?'+chr(92)),('mixed-backslash-forward',chr(92)+'/')]:
            candidate=prefix+'dummy-inert-path.json'
            # For mixed slash, avoid making any stray subdirectory.
            path_test(label,candidate)
        path_test('mixed-forward-backslash','/'+chr(92)+'dummy-inert-path.json')
        # The URI-looking string resolves to an actual local file on POSIX;
        # its explicit scheme spelling is rejected rather than inspected.
        (tmp/'dummy:'/'fixture').mkdir(parents=True)
        (tmp/'dummy:'/'fixture'/'evidence.json').write_bytes(enc)
        path_test('uri-looking-actual-file','dummy://fixture/evidence.json')
        path_test('file-uri','file://'+str(p))
        path_test('https-uri','https://example.invalid/'+MARKER2)


    # CLI errors: no raw argument/private path leak, no traceback, and not an execution success.
    for name, args in (
        ('missing-file',['--json']),
        ('unknown-only',['--json','--'+MARKER]),
        ('extra-positional',['--json',str(p),MARKER]),
        ('unknown-option',[str(p),'--json','--private='+MARKER]),
        ('unknown-after-dash',['--json','--',str(p),MARKER]),
        ('misspelled-flag',[str(p),'--jsn'+MARKER]),
        ('abbrev-flag',[str(p),'--j']),
        ('help-only',['--help']),
        ('short-help-only',['-h']),
        ('repeated-json',[str(p),'--json','--json']),
    ):
        def cli(args=args):
            cp=invoke(args,cwd=tmp)
            safe_out(cp)
            if cp.returncode!=2: raise AssertionError(f'unexpected CLI error exit {cp.returncode}')
            if b'CHECKLIST_COMPLETE' in cp.stdout: raise AssertionError('CLI usage error green')
        checked('cli',name,cli)
    def human(kind, expected):
        obj=baseline(kind)
        if expected==1: obj['checks'][0].update(status='fail')
        if expected==2: obj['schema_version']=MARKER
        p.write_bytes(dump(obj))
        cp=invoke([str(p)],cwd=tmp)
        safe_out(cp)
        if cp.returncode!=expected: raise AssertionError('human exit mismatch')
        out=(cp.stdout+cp.stderr).decode('utf-8','strict')
        if not out.strip(): raise AssertionError('missing human verdict')
        if expected != 2 and kind not in out: raise AssertionError('human output missing record_kind')
    for kind in RECORD_KINDS:
        for code in (0,1,2):
            checked('human',f'{kind}-{code}',lambda kind=kind,code=code:human(kind,code))
    # Privacy sentinels in valid/corrupt data and path tested by every invocation.

    # Optional race stress: replace a path atomically with a regular valid file, a FIFO and a symlink.
    # Actual trusted path guarantee not claimed; permitted outcomes are invalid or real regular read.
    if hasattr(os,'mkfifo') and hasattr(os,'symlink'):
        race = tmp/'race-target'; race.write_bytes(enc)
        symlink_payload = tmp/'race-linked-incomplete'
        symlink_doc = baseline(); symlink_doc['tested_artifact_sha256'] = OTHER_DIGEST
        symlink_payload.write_bytes(dump(symlink_doc))
        stop=threading.Event()
        swaps=[0]
        race_statuses: Counter[int] = Counter()
        def switcher():
            temp = tmp/'race-temp'
            try:
                cycle=0
                while not stop.is_set():
                    try:
                        if cycle%3==0: temp.write_bytes(enc)
                        elif cycle%3==1: os.mkfifo(temp)
                        else: temp.symlink_to(symlink_payload)
                        os.replace(temp,race)
                        swaps[0]+=1; cycle+=1
                    except OSError:
                        try: temp.unlink()
                        except OSError: pass
                    time.sleep(0.0015)
            finally:
                try: temp.unlink()
                except OSError: pass
        t=threading.Thread(target=switcher,daemon=True)
        t.start()
        try:
            for i in range(40):
                def racer():
                    cp=invoke([str(race),'--json'],cwd=tmp)
                    race_statuses[cp.returncode] += 1
                    if cp.returncode not in (0,2): raise AssertionError(f'unexpected race status {cp.returncode} (race-linked incomplete file may have been followed)')
                    validate_json(cp,cp.returncode,expect_summary(b) if cp.returncode==0 else None)
                checked('filesystem-race',str(i),racer)
        finally:
            stop.set(); t.join(timeout=3)
        print('race swaps observed:',swaps[0],'; exit code counts:',dict(race_statuses))

if __name__=='__main__':
    if not SCRIPT.is_file():
        print('Candidate checker not yet present',file=sys.stderr)
        sys.exit(3)
    start=time.monotonic()
    start_hash=hashlib.sha256(SCRIPT.read_bytes()).hexdigest()
    # TemporaryDirectory only removes our generated fixtures, not any user files.
    with tempfile.TemporaryDirectory(dir=ROOT,prefix='security-fixtures-') as d:
        run_suite(Path(d))
    final_hash=hashlib.sha256(SCRIPT.read_bytes()).hexdigest()
    print('checker_sha256_start:',start_hash)
    print('checker_sha256_final:',final_hash)
    if start_hash != final_hash:
        failures.append(('suite:immutable-checker-version','checker changed during test run'))
    print('counts:',json.dumps(dict(results),sort_keys=True))
    print('TOTAL:',sum(results.values()),'PASSED:',sum(results.values())-len(failures),'FAILED:',len(failures))
    print('excluded:',json.dumps(excluded))
    print('elapsed_seconds:',round(time.monotonic()-start,3))
    for name, message in failures[:100]: print('FAIL',name,message[:1200])
    if len(failures)>100: print('... remaining failures:',len(failures)-100)
    sys.exit(1 if failures else 0)
