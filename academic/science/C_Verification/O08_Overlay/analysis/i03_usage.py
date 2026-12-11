"""Reconcile retained I03 events, summaries and release SQL bytes."""
from collections import Counter
from datetime import timedelta
import re

from common import CITIES, HALF, HOUR, csv_write, digest, ensure, json_read, json_write, stamp, utc

NAMES = ('carbon','generation',*CITIES)
PROVIDERS = ('NESO','Open-Meteo')
ROUTES = {
    'carbon':'/intensity/{from}/fw48h',
    'generation':'/generation/{from}/{to}',
    **{city:'/v1/forecast' for city in CITIES},
}
def provider(key):
    return 'Open-Meteo' if key in CITIES else 'NESO'

def rolling(times, span):
    # Inclusive left and exclusive right. All candidates can start at an event.
    ordered=sorted(times)
    last=0
    best=0
    witnesses=[]
    for first, tick in enumerate(ordered):
        last=max(last,first)
        while last<len(ordered) and ordered[last]<tick+span:
            last+=1
        count=last-first
        if count>best:
            best=count
            witnesses=[tick]
        elif count==best and tick not in witnesses:
            witnesses.append(tick)
    # Independent exhaustive check. Inclusive left preserves duplicate timestamp multiplicity.
    ensure(best==max(sum(t<=u<t+span for u in ordered) for t in set(ordered)), 'Rolling counts')
    return best, witnesses[0], len(witnesses)

def reconcile(base,out):
    source=base/'supplement'
    i03=source/'I03'
    report=i03/'Day5_I03_Final_Acceptance_Review_v01.md'
    text=report.read_text(encoding='utf-8-sig')
    anchored = set(re.findall(r'[0-9a-f]{64}',text))
    state=i03/'E1_E2/state'
    ledger=state/'attempts.jsonl'
    status_log=i03/'E1/status.log'
    ensure(digest(ledger) in anchored and digest(status_log) in anchored,'I03 report anchors')
    raw_lines=ledger.read_text(encoding='utf-8-sig').splitlines()
    import json
    events=[json.loads(line) for line in raw_lines if line]
    ensure(len(raw_lines)==len(events) and len(events)==58, 'LEDGER line accounting')
    by_key={}
    evidence_totals=[]
    out_attempts=[]
    out_slots=[]
    out_outcomes=[]
    site_rows=[]
    cycles=set()
    all_receipt_hashes=set()
    i03_generation_due=set()
    runner_claim=utc(json_read(i03/'E1/runner.claimed.json')['utc'])
    log=status_log.read_text(encoding='utf-8-sig').splitlines()
    scheduled=re.fullmatch(r'(\S+) armed Task Scheduler at (\S+); first dispatch (\S+); deadline (\S+)\.',log[0])
    ensure(scheduled and utc(scheduled[2])<=runner_claim<utc(scheduled[3]),'I03 runner claim')
    deadline=utc(scheduled[4])
    for line_number,event in enumerate(events,1):
        slot, kind, number = event['attempt']
        action=event['event']
        key=(slot,kind,number)
        ensure(kind in NAMES and slot in range(1,7) and action in {'reserved','response'}, f'Ledger row {line_number}')
        pair=by_key.setdefault(key,{})
        ensure(action not in pair,'Duplicate event')
        pair[action]=(event,line_number)
    ensure(len(by_key)==29,'Ledger operations')
    for slot in range(1,7):
        path=i03/'E2'/f'slot-{slot}.evidence.json'
        sha=digest(path)
        ensure(sha in anchored and f'| slot-{slot}.evidence.json | `{sha}` |' in text,'I03 slot hash')
        w=json_read(path)
        ensure(w['slot']==slot and w['exit_code']==0 and len(w['cycle_ids'])==1
               and not cycles.intersection(w['cycle_ids']) and w['history_operation']=='disabled', 'Slot state')
        cycles.update(w['cycle_ids'])
        host=json_read(i03/'E1'/f'slot-{slot}.host-dispatch.json')
        claimed=json_read(state/f'slot-{slot}.claimed.json')
        gate=json_read(state/f'slot-{slot}.accepted.json')
        host_time=utc(host['utc'])
        ensure(host_time==utc(claimed['start_utc'])==utc(scheduled[3])+(slot-1)*HOUR
               and claimed['slot']==gate['slot']==slot and gate['gate']=='passed','Host and gate alignment')
        ensure(any(l.startswith(stamp(host_time)) and f'starting slot {slot} ' in l for l in log),'Host log timestamp')
        gate_line=next(l for l in log if f'slot {slot} accepted, latch clear.' in l)
        gate_time=utc(gate_line.split()[0])
        ensure(host_time<gate_time<=min(host_time+timedelta(minutes=5),deadline),'I03 gate time')
        sure=[r for r in events if r['attempt'][0]==slot]
        ensure(sure==w['ledger'],'Slot event equality')
        kinds=NAMES if slot>1 else tuple(k for k in NAMES if k!='generation')
        expected_count=len(kinds)
        ensure(expected_count==len(sure)//2==w['requests_reserved']==w['database_dispatches']
               ==len(w['attempts'])==len(w['receipts']),'Slot statement counts')
        match=re.search(rf'slot {slot} evidence saved, (\d+) charged attempt\(s\), (\d+) DB dispatch record\(s\)\.', '\n'.join(log))
        ensure(match and all(int(n)==expected_count for n in match.groups()),'Host aggregate log')
        anchor=lambda item: (item['run_id'],item['task_key'],item['operation'],item['attempt'])
        receipts={anchor(r):r['receipt_sha256'] for r in w['receipts']}
        ensure(len(receipts)==expected_count and all(re.fullmatch('[a-f0-9]{64}',d) for d in receipts.values())
               and not all_receipt_hashes.intersection(receipts.values()),'Unique receipt key/digest witnesses')
        all_receipt_hashes.update(receipts.values())
        seen_kinds=set()
        outcomes={r['task_key']:r for r in w['outcomes']}
        ensure(set(outcomes)=={'carbon','generation','weather'} and len(w['outcomes'])==3,'Exactly three dataset outcomes')
        for ix,a in enumerate(w['attempts']):
            k=a['city'] if a['task_key']=='weather' else a['task_key']
            ensure(k in kinds and k not in seen_kinds and a['attempt']==1 and a['provider']==provider(k)
                   and a['run_id']==outcomes[a['task_key']]['run_id'] and anchor(a) in receipts
                   and a['http_status']==200 and a['outcome']=='received','Episode–DB attempt identity')
            seen_kinds.add(k)
            events_for=by_key[slot,k,a['attempt']]
            reservation,num_a=events_for['reserved']
            response,num_b=events_for['response']
            qa,qb=utc(reservation['utc']),utc(response['utc'])
            call,receive=utc(a['call_at']),utc(a['receipt_at'])
            ensure(host_time<=qa<=qb<=gate_time and num_a<num_b and response['status']==200
                   and qa.microsecond==qb.microsecond==0
                   and host_time<=call<=receive<=gate_time,'Reconciliation time sequence')
            out_attempts.append(dict(slot=slot,provider=provider(k),dispatch_kind=k,route=ROUTES[k],
                                     attempt=a['attempt'],reservation_utc=qa,ledger_http_utc=qb,http_status=200,
                                     database_call_utc=call,database_receipt_utc=receive,
                                     ledger_reservation_line=num_a,ledger_response_line=num_b,
                                     per_slot_attempt_index=ix,matching_receipt_key=True))
        ensure(seen_kinds==set(kinds) and set(receipts)=={anchor(a) for a in w['attempts']},'Slot completeness')
        for task,d in sorted(outcomes.items()):
            success=d['outcome']=='success'
            if success:
                ensure(d['status']=='success' and d['run_id'] is not None and not d['quarantine_failed']
                       and host_time<=utc(d['finished_at'])<=gate_time, 'Successful DB run evidence')
            else:
                ensure(task=='generation' and slot==1 and d['outcome']=='not_due' and d['run_id'] is None
                       and d['reason']=='cutover_has_no_closed_hours','Confirmed zero due')
            window=d['returned_coverage']
            extra_expected=extra_usable=None
            if task=='generation' and success:
                ga,gb=utc(d['requested_start']),utc(d['requested_end'])
                slots={ga+k*HALF for k in range((gb-ga)//HALF)}
                i03_generation_due.update(slots)
                ensure(ga==utc(window['from']) and gb==utc(window['to'])
                       and len(slots)==window['expected_periods']==window['valid_periods']
                       and not any(window[x] for x in ('invalid','missing','duplicate','non_aligned_overlap'))
                       and window['ignored_outside']==1 and window['coverage']=='COMPLETE'
                       and window['percentage_quality']['status']=='WITHIN_BAND','Generation coverage witness')
                extra_expected,extra_usable=window['expected_periods'],window['valid_periods']
            if task=='carbon':
                f=window['forward']
                ensure((f['raw_rows'],f['left_touch'],f['expected'],f['eligible'],f['forecast_non_null'],f['actual_non_null'])
                       ==(97,1,96,96,96,0) and window['history_status']=='disabled','Carbon retained forward scope')
                extra_expected,extra_usable=f['expected'],f['forecast_non_null']
            if task=='weather':
                ensure({x['city'] for x in window['sites']}==set(CITIES)
                       and window['validated_forecasts']==144,'Weather scope')
                extra_expected,extra_usable=144,144
                for ss in window['sites']:
                    src_lat,src_lon=ss['requested']['latitude'],ss['requested']['longitude']
                    grid_lat,grid_lon=ss['returned_grid']['latitude'],ss['returned_grid']['longitude']
                    ensure(ss['validated_hours']==ss['expected_hours']==48 and ss['coverage_status']=='complete'
                           and all(abs(x)<=limit for x,limit in [(src_lat,90),(grid_lat,90),(src_lon,180),(grid_lon,180)]),
                           'Weather executed provenance')
                    site_rows.append(dict(slot=slot,city=ss['city'],requested_lat=src_lat,requested_lon=src_lon,
                                          returned_grid_lat=grid_lat,returned_grid_lon=grid_lon,
                                          observed_utc=utc(ss['collected_at']),validated_hours=48,
                                          locator=f'E2/slot-{slot}.evidence.json::outcomes[task_key=weather].returned_coverage.sites'))
            out_outcomes.append(dict(slot=slot,task=task,outcome=d['outcome'].upper(),completed_utc=utc(d['finished_at']) if success else None,
                                     due_start_utc=utc(d['requested_start']) if d['requested_start'] else None,
                                     due_end_utc=utc(d['requested_end']) if d['requested_end'] else None,
                                     expected_periods_or_city_hours=extra_expected,
                                     usable_forecast_periods_or_city_hours=extra_usable,
                                     accepted_rows=d['accepted_count'], inserted_rows=d['inserted_rows'],
                                     updated_rows=d['updated_rows'],reason=d['reason']))
        ensure(w['generation']['expected_closed_hours']==w['generation']['usable_closed_hours']==len(i03_generation_due)/2,
               'Deduplicated Generation due union')
        out_slots.append(dict(slot=slot,host_dispatch_utc=host_time,log_gate_utc=gate_time,exit_code=w['exit_code'],
                              request_reservations=expected_count,http200=expected_count,db_dispatches=expected_count,
                              matched_receipt_keys=expected_count,retries=0,successful_outcomes=2 if slot==1 else 3,
                              not_due_outcomes=1 if slot==1 else 0,
                              cumulative_due_generation_hours=w['generation']['expected_closed_hours'],
                              slot_file_sha256=sha))
        evidence_totals.extend(sure)
    ensure(evidence_totals==events and len(cycles)==6 and len(all_receipt_hashes)==29
           and len(i03_generation_due)==10 and len(site_rows)==18,'I03 totals')
    final=log[-1].split(maxsplit=1)
    ensure('Collector is stopped' in final[1] and utc(final[0])<deadline,'Retained stop record')

    counts=[]
    for slot in (0,1,2,3,4,5,6):
        for kind in NAMES:
            subset=[r for r in out_attempts if r['dispatch_kind']==kind and (not slot or r['slot']==slot)]
            counts.append(dict(slot_or_all=slot or 'ALL',provider=provider(kind),dispatch_kind=kind,route=ROUTES[kind],
                               reservations=len(subset),http200=len(subset),retries=sum(r['attempt']>1 for r in subset)))
    clock_outputs=[]
    for name in PROVIDERS:
        for basis in ('reservation_utc','database_call_utc'):
            ticks=[a[basis] for a in out_attempts if a['provider']==name]
            for width in (60,3600,86400):
                peak, first, witnesses=rolling(ticks,timedelta(seconds=width))
                clock_outputs.append(dict(provider=name,timestamp_basis=basis,total=len(ticks),seconds=width,
                                          max_in_window=peak,first_witness_start_utc=first,
                                          first_witness_end_exclusive_utc=first+timedelta(seconds=width),
                                          number_of_max_start_ticks=witnesses,native_precision='seconds' if basis=='reservation_utc' else 'microseconds as stored'))
    sql=[]
    for p in sorted((source/'E4_release_SQL_reference').rglob('*.sql')):
        member=p.relative_to(source/'E4_release_SQL_reference')
        f=base/'frozen'/member
        ensure(p.read_bytes()==f.read_bytes(),'E4 SQL reference digest')
        sql.append(dict(sql_member=member.as_posix(),sha256=digest(p),bytes=p.stat().st_size,
                        checked_status='EXACT_RELEASE_REFERENCE',historical_executed_bytes='NOT_ESTABLISHED'))
    ensure(len(sql)==7,'Seven E4 release references')
    for name,table in [('i03_attempts_reconciled',out_attempts),('i03_slots',out_slots),('i03_outcomes',out_outcomes),
                       ('i03_request_counts',counts),('i03_rolling_windows',clock_outputs),
                       ('i03_sql_reference_check',sql),('i03_executed_weather_provenance',site_rows)]:
        csv_write(out,name,table)
    json_write(out,'03_i03_checks',dict(status='PASS_RETAINED_SCOPE',ledger_events=len(events),slots=len(out_slots),
                                       receipt_key_matches=len(all_receipt_hashes),i03_ledger_sha256=digest(ledger),
                                       status_log_sha256=digest(status_log),report_sha256=digest(report),
                                       request_counts=Counter(a['provider'] for a in out_attempts),database_outcomes=Counter(
                                           o['outcome'] for o in out_outcomes),rolling=clock_outputs,sql_references=len(sql),
                                       missing=['E3 independent historical DB snapshot/export','576 raw J02 forecast snapshot rows',
                                                'historical executed SQL byte set','independent original digests for additional host/state files']))
