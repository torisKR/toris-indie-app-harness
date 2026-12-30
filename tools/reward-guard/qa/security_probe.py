#!/usr/bin/env python3
"""Synthetic, offline adversarial and seeded model tests for reward-guard v1.
No provider/account/device data. Usage: python3 security_probe.py BINARY --report REPORT
"""
from __future__ import annotations
import argparse
from collections import defaultdict, Counter
import hashlib
import json
import os
from pathlib import Path
import random
import re
import subprocess
import tempfile

LIMIT = 1_048_576
MAX_EVENTS = 10_000
KIND = ("started", "earned", "granted", "dismissed", "failed", "finalized")
MONEY = {"started", "earned", "granted"}
PRIVATE_MARKER = "SYNTHETIC_DO_NOT_ECHO_57FCA8"
LIMITS = dict.fromkeys(("sdk_callbacks", "receipt_authenticity", "actual_player_balance", "production_ad_revenue"), "not_evaluated")

def e(i, kind, amount=None, attempt='a'):
    if amount is None and kind in MONEY: amount = 5
    return dict(event_id=f"e{i}", attempt_id=attempt, kind=kind, amount=amount)

def trace(*events):
    return dict(schema_version=1,events=list(events))

def raw(x): return json.dumps(x, separators=(',',':'), ensure_ascii=True).encode()
def model(obj):
    """Independent batch/prefix oracle; derives violations from event positions."""
    seen = {}
    groups = defaultdict(list)
    replay = 0
    for event in obj['events']:
        key = event['event_id']
        if key in seen:
            if seen[key] != event: return 2, None
            replay += 1
            continue
        seen[key] = event
        groups[event['attempt_id']].append(event)
    attempts = []
    for aid, events in sorted(groups.items()):
        kinds_all = [x['kind'] for x in events]
        stop = kinds_all.index('finalized')+1 if 'finalized' in kinds_all else len(events)
        p = events[:stop]
        kinds = [x['kind'] for x in p]
        pos_start = [i for i,k in enumerate(kinds) if k=='started']
        pos_earn = [i for i,k in enumerate(kinds) if k=='earned']
        pos_grant = [i for i,k in enumerate(kinds) if k=='granted']
        expected = p[pos_start[0]]['amount'] if pos_start else None
        dismiss, fail, final = ('dismissed' in kinds,'failed' in kinds,'finalized' in kinds)
        problems = set()
        if kinds[0] != 'started': problems.add('missing_start')
        if len(pos_start)>1: problems.add('duplicate_start')
        if len(events)>stop: problems.add('after_finalized')
        if any(not pos_start or i<pos_start[0] or p[i]['amount']!=expected for i in pos_earn+pos_grant): problems.add('amount_mismatch')
        if any(not pos_earn or i<pos_earn[0] for i in pos_grant): problems.add('grant_before_earn')
        if len(pos_grant)>1: problems.add('multiple_grants')
        if dismiss and fail: problems.add('conflicting_terminal')
        if fail and pos_earn: problems.add('earned_and_failed')
        if fail and pos_grant: problems.add('grant_on_failure')
        if final and not(dismiss or fail): problems.add('missing_terminal')
        if final and pos_earn and not pos_grant: problems.add('missing_grant')
        status = 'fail' if problems else 'pass' if final else 'incomplete'
        attempts.append(dict(attempt_id=aid,expected_units=expected,earned_callbacks=len(pos_earn),
                             grant_events=len(pos_grant),dismissed=dismiss,failed=fail,finalized=final,
                             status=status,violations=sorted(problems)))
    ct=Counter(x['status'] for x in attempts)
    result={"schema_version":1,"summary":{"attempts":len(attempts),"pass":ct['pass'],
            "fail":ct['fail'],"incomplete":ct['incomplete'],"unique_events":len(seen),"replayed_events":replay},
            "attempts":attempts,"limits":LIMITS}
    return (1 if ct['fail'] or ct['incomplete'] else 0), result

class Probe:
    def __init__(self,binary,tmp):
        self.binary=str(Path(binary).resolve(strict=True)); self.tmp=Path(tmp)
        self.results=[]; self.calls=0
        self.shared=self.tmp/'fixture.json'
    def invocation(self,args,timeout=4):
        self.calls+=1
        try:
            p=subprocess.run([self.binary,*args],capture_output=True,timeout=timeout)
            return p.returncode,p.stdout,p.stderr,None
        except subprocess.TimeoutExpired:
            return None,b'',b'','timeout'
        except (OSError,ValueError):
            return None,b'',b'','spawn_failed'
    def record(self,name,expected,actual,issues):
        self.results.append(dict(case=name,expected=expected,actual=actual,passed=not issues,issues=issues))
    def file(self,name,data,expect,expected=None,check_repeat=False):
        self.shared.write_bytes(data)
        before=(self.shared.stat().st_size,self.shared.stat().st_mtime_ns,hashlib.sha256(data).hexdigest())
        code,out,err,exception=self.invocation(['check',str(self.shared),'--json'])
        issues=[]
        if exception: issues.append(exception)
        if code!=expect: issues.append('exit')
        if expect==2:
            if out: issues.append('invalid_stdout')
            if PRIVATE_MARKER.encode() in (out+err): issues.append('invalid_content_echo')
        else:
            try:
                got=json.loads(out)
                if json.dumps(got,sort_keys=True)!=json.dumps(expected,sort_keys=True): issues.append('report_mismatch')
                if not out.endswith(b'\n'): # format is not required, do not fail on newline
                    pass
            except (ValueError,UnicodeError): issues.append('non_json_report')
        after=(self.shared.stat().st_size,self.shared.stat().st_mtime_ns,hashlib.sha256(self.shared.read_bytes()).hexdigest())
        if before!=after: issues.append('input_mutated')
        if check_repeat:
            code2,out2,err2,exc2=self.invocation(['check',str(self.shared),'--json'])
            if (code2,out2,err2,exc2)!=(code,out,err,exception): issues.append('nondeterministic')
        self.record(name,expect,code,issues)
    def obj(self,name,obj,repeat=False):
        expect, report=model(obj)
        self.file(name,raw(obj),expect,report,repeat)
    def invalid(self,name,data):
        self.file(name,data if isinstance(data,bytes) else raw(data),2)
    def args(self,name,args,expected=2):
        code,out,err,exc=self.invocation(args)
        issues=[]
        if exc:issues.append(exc)
        if code!=expected: issues.append('exit')
        if expected==2 and out:issues.append('invalid_stdout')
        if PRIVATE_MARKER.encode() in (out+err):issues.append('invalid_content_echo')
        self.record(name,expected,code,issues)
    def emit(self,report,seed,deterministic_count):
        fail=[x for x in self.results if not x['passed']]
        counts=Counter(str(x['expected']) for x in self.results if x['passed'])
        r=dict(cases=len(self.results),deterministic_cases=deterministic_count,seeded_cases=len(self.results)-deterministic_count,
               passed=len(self.results)-len(fail),failed=len(fail),cli_calls=self.calls,seed=seed,
               expected_exit_counts=counts,failures=fail,results=self.results)
        Path(report).write_text(json.dumps(r,indent=2,sort_keys=True)+'\n')
        print(json.dumps({k:v for k,v in r.items() if k!='results'},sort_keys=True))
        return int(bool(fail))

def deterministic(q):
    base=trace(e(1,'started'),e(2,'earned'),e(3,'granted'),e(4,'dismissed'),e(5,'finalized'))
    q.obj('normal_reward',base,True)
    for name, seq in [
        ('dismiss_then_earn_grant',['started','dismissed','earned','granted','finalized']),
        ('dismiss_between_earn_grant',['started','earned','dismissed','granted','finalized']),
        ('multiple_earned_callbacks',['started','earned','earned','granted','dismissed','finalized']),
        ('repeated_dismiss',['started','dismissed','dismissed','finalized']),
        ('repeated_failure',['started','failed','failed','finalized']),
        ('failure_no_reward',['started','failed','finalized']),
        ('dismiss_no_reward',['started','dismissed','finalized']),
        ('missing_grant',['started','earned','dismissed','finalized']),
        ('grant_before_earn',['started','granted','earned','dismissed','finalized']),
        ('duplicate_grant',['started','earned','granted','granted','dismissed','finalized']),
        ('multiple_starts',['started','started','dismissed','finalized']),
        ('final_without_terminal',['started','finalized']),
        ('final_without_terminal_earned',['started','earned','finalized']),
        ('final_earned_grant_without_terminal',['started','earned','granted','finalized']),
        ('missing_start_dismiss',['dismissed','finalized']),
        ('missing_start_then_started',['earned','started','granted','dismissed','finalized']),
        ('missing_start_grant',['granted','failed','finalized']),
        ('missing_start_then_failed',['failed','finalized']),
        ('missing_start_finalized',['finalized']),
        ('earn_then_failure',['started','earned','failed','finalized']),
        ('failure_then_earn',['started','failed','earned','finalized']),
        ('grant_then_failure',['started','earned','granted','failed','finalized']),
        ('failure_then_grant',['started','failed','granted','finalized']),
        ('failed_then_dismissed',['started','failed','dismissed','finalized']),
        ('dismissed_then_failed',['started','dismissed','failed','finalized']),
        ('late_grant_ignored',['started','earned','dismissed','finalized','granted']),
        ('late_start_ignored',['dismissed','finalized','started']),
        ('late_started_after_pass',['started','dismissed','finalized','started']),
        ('late_dismiss_ignored',['started','finalized','dismissed']),
        ('late_failed_ignored',['started','dismissed','finalized','failed']),
        ('late_earn_ignored',['started','dismissed','finalized','earned']),
        ('late_finalized',['started','dismissed','finalized','finalized']),
        ('incomplete_just_start',['started']),
        ('incomplete_committed',['started','earned','granted','dismissed']),
        ('incomplete_earned',['started','earned']),
        ('incomplete_failed',['started','failed']),
        ('incomplete_dismissed',['started','dismissed']),
        ('incomplete_violations',['started','granted','failed']),
    ]:
        q.obj(name,trace(*(e(i,k) for i,k in enumerate(seq))))
    q.obj('different_earn_amount',trace(e(1,'started',2),e(2,'earned',3),e(3,'granted',2),e(4,'dismissed'),e(5,'finalized')))
    q.obj('different_grant_amount',trace(e(1,'started',2),e(2,'earned',2),e(3,'granted',3),e(4,'dismissed'),e(5,'finalized')))
    q.obj('first_started_retained',trace(e(1,'started',2),e(2,'started',3),e(3,'earned',2),e(4,'granted',2),e(5,'dismissed'),e(6,'finalized')))
    q.obj('duplicate_earn_mismatch',trace(e(1,'started',2),e(2,'earned',2),e(3,'earned',3),e(4,'granted',2),e(5,'dismissed'),e(6,'finalized')))
    for amount in [1,1_000_000_000]:
        q.obj(f'amount_{amount}',trace(e(1,'started',amount),e(2,'earned',amount),e(3,'granted',amount),e(4,'dismissed'),e(5,'finalized')))
    q.obj('replayed_after_final',trace(*base['events'],*base['events']))
    q.obj('global_id_conflict_attempt',trace(*base['events'],e(1,'started',5,'b')))
    q.obj('global_id_conflict_kind',trace(*base['events'],e(1,'earned')))
    q.obj('global_id_conflict_amount',trace(*base['events'],e(1,'started',10)))
    q.obj('global_id_conflict_late',trace(*base['events'],*base['events'],e(3,'granted',6)))
    q.obj('mixed_sort_interleave',trace(e(1,'started',7,'z'),e(2,'started',5,'0'),e(3,'started',1,'_'),
          e(4,'earned',5,'0'),e(5,'dismissed',None,'z'),e(6,'finalized',None,'_'),
          e(7,'granted',5,'0'),e(8,'dismissed',None,'0'),e(9,'finalized',None,'0')))
    q.obj('id_allowed_all',trace(dict(event_id='A0_-Z9',attempt_id='a-_09',kind='started',amount=1)))
    q.obj('id_length_64',trace(dict(event_id='e'*64,attempt_id='a'*64,kind='started',amount=1)))
    # Ignoring object ordering and escaped ASCII for duplicate equality.
    er=e(1,'started')
    data=b'{"events":['+raw(er)+b',{"amount":5,"kind":"started","attempt_id":"\\u0061","event_id":"e1"}],"schema_version":1}'
    want=model(trace(er,er))
    q.file('semantic_replay_object_order_escape',data,*want,True)
    # All malformed inputs are structured around a late/private marker to check no partial output or echo.
    marker=PRIVATE_MARKER
    for name,value in [
        ('root_null',None),('root_bool',True),('root_string',marker),('root_int',1),('root_array',[1,[er]]),
        ('root_empty',{}),('root_missing_schema',{'events':[er]}),
        ('root_missing_events',{'schema_version':1}),('root_unknown',{'schema_version':1,'events':[er],marker:1}),
        ('root_event_as_object',{'schema_version':1,'events':er}),('root_events_as_scalar',{'schema_version':1,'events':marker}),
        ('root_events_null',{'schema_version':1,'events':None}),('empty_events',trace())
    ]:q.invalid(name,value)
    for val in [0,-1,2,True,False,None,"1",1.0,[],{},2**64,2**128]:
        q.invalid('schema_version_'+repr(val),dict(schema_version=val,events=[er]))
    for bad in [None,True,0,marker,[],[er['event_id'],er['attempt_id'],er['kind'],er['amount']],{}]:
        q.invalid('non_object_event_'+repr(bad),trace(*base['events'],bad))
    for key in er:
        x=dict(er);x.pop(key)
        q.invalid(f'missing_{key}',trace(*base['events'],x))
    q.invalid('unknown_event_key',trace(*base['events'],{**er,marker:1}))
    for key in ['event_id','attempt_id']:
        for val in [None,True,0,[],{},"","a"*65,"a b","a.b","a/b","a\\b","a\n", "a\0", "é", "한글", "Ａ", marker+"!"]:
            q.invalid(f'invalid_{key}_{repr(val)}',trace(*base['events'],{**er,key:val}))
    for val in ['STARTED','Started','start','opened','grant','',marker,None,True,0,[],{"started":None},{"earned":5}]:
        q.invalid('invalid_kind_'+repr(val),trace(*base['events'],{**er,'kind':val}))
    for kind in sorted(MONEY):
        for val in [0,-1,1_000_000_001,2**64,2**128,True,False,None,'5',5.0,[],{}]:
            item=dict(event_id='malformed',attempt_id='new',kind=kind,amount=val)
            q.invalid(f'invalid_{kind}_amount_{repr(val)}',trace(*base['events'],item))
    for kind in sorted(set(KIND)-MONEY):
        for val in [1,0,False,'null',{},[],1.0]:
            q.invalid(f'invalid_null_{kind}_{repr(val)}',trace(*base['events'],dict(event_id='malformed',attempt_id='new',kind=kind,amount=val)))
    # Duplicate keys (identical and conflicting), including escaped spellings.
    obj=raw(er)
    for key,val in er.items():
        for replacement in (raw(val),raw(marker)):
            q.invalid(f'duplicate_event_key_{key}_{len(replacement)}', b'{"schema_version":1,"events":['+obj[:-1]+b','+raw(key)+b':'+replacement+b'}]}')
    q.invalid('duplicate_escape_event_key',b'{"schema_version":1,"events":[{"event_id":"e1","event_\\u0069d":"e1","attempt_id":"a","kind":"started","amount":5}]}')
    q.invalid('duplicate_root_schema',b'{"schema_version":1,"events":['+obj+b'],"schema_version":1}')
    q.invalid('duplicate_root_events',b'{"schema_version":1,"events":['+obj+b'],"events":['+obj+b']}')
    q.invalid('duplicate_root_escaped',b'{"schema_version":1,"schema_versio\\u006e":1,"events":['+obj+b']}')
    for suffix in [b'{}',b'null',b'\0',b'x',b'\xff',b'\n'+marker.encode()]:
        q.invalid('trailing_'+suffix.hex()[:32],raw(base)+suffix)
    for b in [b'',b'\xef\xbb\xbf'+raw(base),b'\xff\xfe',raw(base).decode().encode('utf-16le'),
              b'{"schema_version":1,"events":[{"event_id":"e1","attempt_id":"a","kind":"started","amount":NaN}]}',
              b'{"schema_version":1,"events":[{"event_id":"e1","attempt_id":"a","kind":"started","amount":5e0}]}',
              b'{"schema_version":1,"events":[{"event_id":"e1","attempt_id":"a","kind":"started","amount":05}]}',
              b'{"schema_version":1,"events":[{"event_id":"e1","attempt_id":"a","kind":"started","amount":+5}]}',
              b'{"schema_version":1,"events":[{"event_id":"\\ud800","attempt_id":"a","kind":"started","amount":5}]}']:
        q.invalid(f'bad_encoding_or_json_{hashlib.sha256(b).hexdigest()[:8]}',b)
    # Byte boundary (UTF8 ASCII JSON with trailing spaces), with strict raw-event upper bound.
    b=raw(base); expect,report=model(base)
    q.file('byte_limit_exact',b+b' '*(LIMIT-len(b)),expect,report)
    q.invalid('byte_limit_plus_one',b+b' '*(LIMIT+1-len(b)))
    max_obj=trace(*([er]*MAX_EVENTS))
    q.obj('raw_events_exact_10000_including_replays',max_obj)
    q.invalid('raw_events_10001_including_replays',trace(*([er]*(MAX_EVENTS+1))))
    # 10000 distinct interleaved attempts is bounded and must not silently truncate.
    distinct=trace(*(e(i,'started',5,f'a{i}') for i in range(MAX_EVENTS)))
    assert len(raw(distinct))<LIMIT
    q.obj('distinct_attempts_10000',distinct)
    # File and argument constraints. POSIX special files are never opened as blocking streams.
    good=q.tmp/'good.json';good.write_bytes(raw(base))
    q.args('no_arguments',[])
    q.args('wrong_subcommand',['summarize',str(good),'--json'])
    q.args('missing_input',['check'])
    q.args('unknown_flag',['check',str(good),'--bogus'])
    q.args('duplicate_json_flag',['check',str(good),'--json','--json'])
    q.args('extra_arg',['check',str(good),'--json',marker])
    q.args('missing_file',['check',str(q.tmp/(marker+'.json')),'--json'])
    q.args('directory',['check',str(q.tmp),'--json'])
    if hasattr(os,'symlink'):
        link=q.tmp/'link.json'; link.symlink_to(good)
        q.args('direct_symlink',['check',str(link),'--json'])
        bad=q.tmp/'dangling';bad.symlink_to(q.tmp/'nonexistent')
        q.args('dangling_symlink',['check',str(bad),'--json'])
    if hasattr(os,'mkfifo'):
        fifo=q.tmp/'fifo';os.mkfifo(fifo)
        q.args('fifo_nonregular',['check',str(fifo),'--json'])
        if Path('/dev/null').exists():q.args('char_device',['check','/dev/null','--json'])
    # Human format only contract signals, not exact string.
    code,out,err,exc=q.invocation(['check',str(good)])
    issues=[]
    if code!=0 or exc:issues.append('human_exit')
    if not out or b'a' not in out.lower():issues.append('human_absent')
    # Human wording is not tightly prescribed, deliberately avoid asserting one literal phrase.
    q.record('human_valid',0,code,issues)

def seeded(q, seed, cases):
    rng=random.Random(seed)
    for idx in range(cases):
        n=rng.randint(1,5)
        streams=[]
        event_no=0
        for i in range(n):
            aid=f"a{rng.randint(1,9999):04d}-{i}"
            unit=rng.choice([1,5,9,1000,1_000_000_000])
            category=idx%6
            if category in (0,1,2):
                sequence=[('started',unit)]
                if category==0:
                    sequence.extend([('earned',unit)]*rng.randint(1,3))
                    sequence.append(('granted',unit))
                    sequence.insert(rng.randrange(1,len(sequence)+1),('dismissed',None))
                elif category==1: sequence.extend([(rng.choice(('dismissed','failed')),None)]*rng.randint(1,3))
                else: sequence.extend([('earned',unit),('granted',unit),('dismissed',None)])
                if category!=2: sequence.append(('finalized',None))
            else:
                sequence=[]
                for _ in range(rng.randint(1,15)):
                    k=rng.choice(KIND)
                    sequence.append((k,rng.choice([unit,1,5,1_000_000_000]) if k in MONEY else None))
            st=[]
            for k,unit in sequence:
                event_no+=1
                st.append(e(event_no,k,unit,aid))
            streams.append(st)
        events=[]
        while streams:
            j=rng.randrange(len(streams));st=streams[j]
            events.append(st.pop(0))
            if not st: streams.pop(j)
            # Replay an observed event (cross-attempt and after final permitted).
            if rng.randrange(3)==0:events.append(dict(rng.choice(events)))
        if idx%11==0:
            # exact key conflicting value with syntactically valid alternate attempt.
            x=dict(rng.choice(events));x['attempt_id']='new-conflict'
            events.append(x)
        q.obj(f'seed_{idx:04}',trace(*events),idx%53==0)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary');p.add_argument('--report',required=True)
    p.add_argument('--seed',type=int,default=20261229)
    p.add_argument('--seed-cases',type=int,default=500)
    args=p.parse_args()
    with tempfile.TemporaryDirectory(prefix='reward-guard-probe-') as tmp:
        q=Probe(args.binary,tmp)
        deterministic(q);det_count=len(q.results)
        seeded(q,args.seed,args.seed_cases)
        return q.emit(args.report,args.seed,det_count)
if __name__=='__main__':raise SystemExit(main())
