"""Independent arithmetic and narrow retained-artifact checks for the three R3 cases."""
from collections import Counter
from datetime import timedelta
from decimal import Decimal
from math import asin, atan2, cos, radians, sin, sqrt
import re

from common import CITIES, FUELS, HALF, HOUR, csv_write, digest, ensure, json_read, json_write, rows, stamp, utc

PROV = 'remediation/evidence/provenance'
JANA = 'd14/J-R1_Quality_Provenance'
START_A = utc('2026-11-23T16:00Z')
END_A = utc('2026-11-25T22:00Z')

def coverage(base, out):
    path = base / PROV / 'Day3_Stored_generation.json'
    export = json_read(path)
    ensure(utc(export['earliest_start']) == START_A and utc(export['latest_end']) == END_A, 'EV01 bounds')
    stored = {}
    for p in export['periods']:
        start, end = utc(p['a']), utc(p['b'])
        ensure(START_A <= start < end <= END_A and end-start == HALF and
               (start-START_A)%HALF == timedelta(0) and start not in stored, 'EV01 exact interval')
        ensure(set(p['fuels']) == FUELS and len(p['fuels']) == p['fuel_count'] == p['stored_rows']
               and not p['missing_fuels'] and p['missing_values']==0 and not p['nonstandard_duration'],
               'EV01 interval aggregate fuel fields')
        stored[start] = p
    grid = [START_A + i*HALF for i in range((END_A-START_A)//HALF)]
    grid_rows = [dict(start_utc=t,end_utc=t+HALF,utc_day=str(t.date()),status='STORED' if t in stored else 'ABSENT',
                      reported_fuel_rows=stored[t]['stored_rows'] if t in stored else 0) for t in grid]
    hourly = [dict(hour_utc=t, first_half_stored=t in stored, second_half_stored=t+HALF in stored,
                   complete_hour=t in stored and t+HALF in stored) for t in grid[::2]]
    daily = []
    for d in sorted({r['utc_day'] for r in grid_rows}):
        observed = sum(r['status']=='STORED' for r in grid_rows if r['utc_day']==d)
        expected = sum(r['utc_day']==d for r in grid_rows)
        expect_hours = sum(str(r['hour_utc'].date())==d for r in hourly)
        complete = sum(r['complete_hour'] for r in hourly if str(r['hour_utc'].date())==d)
        daily.append(dict(utc_day=d,expected_half_hours=expected,stored_half_hours=observed,
                          absent_half_hours=expected-observed, reported_fuel_rows=sum(
                              r['reported_fuel_rows'] for r in grid_rows if r['utc_day']==d),
                          expected_hours=expect_hours,complete_hours=complete))
    count_by_day = Counter(t.date().isoformat() for t in stored)
    ensure(all(count_by_day[r['utc_day']]==r['stored_half_hours'] for r in daily), 'Independent date tally')
    ensure(len(stored)==export['distinct_periods']==27 and len(grid)==108 and len(hourly)==54
           and not any(r['complete_hour'] for r in hourly)
           and sum(p['stored_rows'] for p in stored.values())==export['selected_source_rows']==export['all_stored_rows']==243,
           'EV01 independent aggregate tally')
    # Additional historical range response provides a separate closed-slot example.
    later = json_read(base/'remediation/regression/generation_2026-11-23_1400_1700_UTC_raw.json')['data']
    range_start = utc('2026-11-23T14:00Z')
    range_end = utc('2026-11-23T17:00Z')
    kept = [p for p in later if range_start <= utc(p['from']) < utc(p['to']) <= range_end]
    ensure(len(later)==7 and len(kept)==6
           and sorted(utc(p['from']) for p in kept)==[range_start+i*HALF for i in range(6)]
           and all(utc(p['to'])-utc(p['from'])==HALF and
                   {v['fuel'] for v in p['generationmix']}==FUELS and len(p['generationmix'])==9 for p in kept),
           'Later historical Generation range')
    csv_write(out,'r3_a_interval_grid',grid_rows)
    csv_write(out,'r3_a_hour_grid',hourly)
    csv_write(out,'r3_a_daily_coverage',daily)
    return dict(expected=108,stored=27,absent=81,reported_stored_fuel_rows=243,complete=0,expected_hours=54,
                subsequent_separate_range_raw=7,subsequent_separate_range_eligible=6,
                day3_export_sha256=digest(path))

def fuel_comparison(base, out):
    provenance = base/PROV
    path = provenance/'generation_2026-11-23_1600_1700_UTC_raw.json'
    metadata = json_read(provenance/'Request-Provenance.json')
    ensure(digest(path)==metadata['RawSHA256'].lower() and path.stat().st_size==metadata['RawBytes']==985
           and metadata['BodyComplete'] and metadata['HTTPStatus']==200,'EV03/04 capture')
    raw = json_read(path)['data']
    ensure(len(raw)==3,'EV03 returned intervals')
    key = (START_A, START_A+HALF)
    alt = json_read(base/'remediation/regression/generation_2026-11-23_1400_1700_UTC_raw.json')['data']
    primary = [p for p in raw if (utc(p['from']),utc(p['to']))==key]
    repeat = [p for p in alt if (utc(p['from']),utc(p['to']))==key]
    ensure(len(primary)==len(repeat)==1 and primary[0]['generationmix']==repeat[0]['generationmix'],
           'Independent corroboration of later response')
    sample = [r for r in rows(provenance/'Day3_Stored_generation_mix_sample.csv')
              if (utc(r['period_start']),utc(r['period_end']))==key]
    before = {r['fuel_code']: Decimal(r['percentage']) for r in sample}
    after = {r['fuel']: Decimal(r['perc']) for r in primary[0]['generationmix']}
    ensure(len(sample)==len(primary[0]['generationmix'])==9 and set(before)==set(after)==FUELS
           and all(r['source_name']=='carbon_intensity' for r in sample)
           and all(0<=x<=100 for x in tuple(before.values())+tuple(after.values())), 'Case B grain and range')
    observed_write = {stamp(utc(r['last_collected_at'])) for r in sample}
    ensure(len(observed_write)==1,'Case B timestamp')
    write_utc = next(iter(observed_write))
    deltas = [dict(fuel=f,start_utc=key[0],end_utc=key[1],stored_pct=before[f],later_pct=after[f],
                   later_minus_stored_pp=after[f]-before[f],changed=after[f]!=before[f],
                   stored_write_utc=write_utc,stored_source_url=sample[0]['source_url'],
                   later_request_url=metadata['RequestURL'],later_headers_date=metadata['RelevantResponseHeaders']['date'],
                   later_request_utc_exact=metadata['RequestStartUTC'],later_receipt_utc_exact=metadata['ResponseReceivedUTC'],
                   response_data_index=raw.index(primary[0])) for f in sorted(FUELS)]
    witness = {r['Fuel']:r for r in rows(provenance/'Fuel-Comparison.csv')}
    ensure(all(before[f]==Decimal(witness[f]['Stored']) and after[f]==Decimal(witness[f]['HistoricalAPI']) and
               (after[f]-before[f])==Decimal(witness[f]['Difference_API_Minus_Stored']) for f in FUELS),
           'Historical comparison diff')
    ensure(sum(r['later_minus_stored_pp'] for r in deltas)==sum(after.values())-sum(before.values()), 'Case B sum identity')
    csv_write(out,'r3_b_fuel_comparison',deltas)
    return dict(changed=sum(r['changed'] for r in deltas), denominator=9, stored_sum=sum(before.values()),
                later_sum=sum(after.values()), sum_delta=sum(after.values())-sum(before.values()),
                max_abs_change=max(abs(x['later_minus_stored_pp']) for x in deltas), sample_b_body_sha256=digest(path))

def coordinates(base, out):
    baseline = base/JANA/'Evidence/verify_apis.baseline.txt'
    inventory = {r['evidence_id']:r for r in rows(base/JANA/'Evidence/Evidence_Inventory.csv')}
    ensure(digest(baseline)==inventory['EV26']['sha256']==digest(base/'prefreeze/source/verify_apis.py'),
           'EV26 design probe digest')
    seed_path = base/'remediation/technical/schema.sql'
    extract = lambda p: {city:(Decimal(lat),Decimal(lon)) for city,lat,lon in re.findall(
        r"\('(London|Manchester|Edinburgh)',\s*([-\d.]+),\s*([-\d.]+)\)",p.read_text())}
    seeds = extract(seed_path)
    ensure(seeds==extract(base/'frozen/schema.sql') and set(seeds)==set(CITIES), 'Historical and frozen seed values')
    probes = {city:(Decimal(lat),Decimal(lon)) for city,lat,lon in re.findall(
        r"'weather_([a-z]+)_48h'.*?\{\s*'latitude':\s*([-\d.]+),\s*'longitude':\s*([-\d.]+)",
        baseline.read_text(),re.S)}
    ensure({x.title() for x in probes}==set(CITIES),'Probe site extraction')
    def distance(a,b):
        ya,xa=map(radians,a)
        yb,xb=map(radians,b)
        y,x=yb-ya,xb-xa
        hav=sin(y/2)**2 + cos(ya)*cos(yb)*sin(x/2)**2
        value=2*6371000*atan2(sqrt(hav),sqrt(1-hav))
        independent=2*6371000*asin(sqrt(hav))
        ensure(abs(value-independent)<1e-8,'Haversine identity')
        return f'{value:.2f}'
    output=[]
    for n,city in enumerate(CITIES,23):
        payload = base/'d14/Additional_Historical_Evidence'/f'weather_{city.lower()}_48h.json'
        contents = json_read(payload)
        ensure(digest(payload)==inventory[f'EV{n}']['sha256'] and contents['utc_offset_seconds']==0
               and len(contents['hourly']['time'])==48,'Archived parsed Weather payload')
        point, grid, seed = probes[city.lower()],(contents['latitude'],contents['longitude']),seeds[city]
        output.append(dict(city=city,requested_lat=point[0],requested_lon=point[1],grid_lat=grid[0],grid_lon=grid[1],
                           seed_lat=seed[0],seed_lon=seed[1],request_grid_m=distance(point,grid),
                           grid_seed_m=distance(grid,seed),request_seed_m=distance(point,seed),
                           weather_payload_sha256=digest(payload),probe_source_sha256=digest(baseline),
                           historical_seed_source_sha256=digest(seed_path),
                           frozen_schema_sha256=digest(base/'frozen/schema.sql')))
    csv_write(out,'r3_c_spatial_provenance',output)
    return {r['city']:{k:v for k,v in r.items() if k.endswith('_m')} for r in output}

def enforcement_witness(base):
    path=base/'prefreeze/review/RT04/Stage_B_R2_NATIVE_QUARANTINE.json'
    record=json_read(path)
    schema=digest(base/'frozen/validation_schemas.py')
    lock=digest(base/'frozen/requirements.lock')
    ensure(record['schema_code_sha256']==schema and record['lock_sha256']==lock
           and all(x['pandera_rejection'] for x in record['validation'])
           and record['malformed_response']['http_status']==200
           and record['committed_quarantine']['scope']=='batch'
           and record['facts_carbon_generation_weather_snapshots']==[0,0,0,0]
           and record['success_receipts']==0 and record['provider_requests']==0
           and {r['task_key']:r['outcome'] for r in record['terminal_outcomes']}==
               {'carbon':'failed','generation':'skipped','weather':'skipped'}, 'B-R2 evidence readback')
    return dict(status='PASS_RETAINED_SYNTHETIC_WITNESS', sha256=digest(path),
                frozen_validation_schema_sha256=schema, frozen_runtime_lock_sha256=lock,
                reopened_checks='capture summary and byte identity only, no fixture execution')

def diagnose(base,out):
    json_write(out,'02_r3_checks',dict(status='PASS',a=coverage(base,out),b=fuel_comparison(base,out),
                                      c=coordinates(base,out),native_fixture=enforcement_witness(base)))
