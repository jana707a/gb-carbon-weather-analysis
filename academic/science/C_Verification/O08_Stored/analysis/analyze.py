"""Derive O08 tables from the verified immutable snapshot. No network or project services."""
import argparse
import csv
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import platform
import sys
import time

from pyarrow import __version__ as ARROW
from pyarrow.parquet import ParquetFile

HOUR = timedelta(hours=1)
HALF = timedelta(minutes=30)
START = datetime(2026, 12, 3, tzinfo=timezone.utc)
END = START + 72 * HOUR
DAYS = tuple((START + 24 * i * HOUR).date().isoformat() for i in range(3))
ALL = 'FULL_ENVELOPE'
HOURS = tuple(START + i * HOUR for i in range(72))
CITIES = ('London', 'Manchester', 'Edinburgh')
FUELS = ('biomass', 'coal', 'imports', 'gas', 'nuclear', 'other', 'hydro', 'solar', 'wind')
WEATHER_COLUMNS = {
    'wind80': 'wind_speed_80m',
    'wind180': 'wind_speed_180m',
    'sunshine': 'sunshine_duration_seconds',
    'direction80': 'wind_direction_80m',
    'direction180': 'wind_direction_180m',
}
BASES = {'forecast': 'LATEST_STORED_FORECAST', 'actual': 'NESO_ACTUAL_ESTIMATE'}
WEATHER_UNITS = {'wind80': 'km/h', 'wind180': 'km/h', 'sunshine': 's',
                 'direction80': 'degree', 'direction180': 'degree'}
CARBON_UNIT = 'gCO2/kWh'
MANIFEST_PIN = '18a40f1645f080bf9f40e35beca8e3a3522af31f5b1fc0ff114a0c89de1640f3'
LOGICAL_PIN = '35aea0ff34584cd0a32090023299c462f30578fb91d0f715482d1dbc2312440d'
MODULE_PINS = {
    'verify.py': '9543b3ee30ef63f559d7f0a461d5cd92e4f579891441f815e0adf0e6d1117108',
    'model.py': '933ddc635bfbaa00d0b584b275d1d1ac4be2c12f304fb7a2574287f8322f281a',
    'parquet_store.py': 'a2a57bcbaab25e9b593e67ec1702ff8374e1b8676c8409d9bf5e0e52118b67c8',
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pack(value):
    return json.dumps(value, default=encode, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def encode(value):
    if isinstance(value, datetime):
        return value.isoformat().replace('+00:00', 'Z')
    if isinstance(value, Decimal):
        return format(value, 'f')
    if isinstance(value, Path):
        return str(value)
    raise TypeError(type(value).__name__)


def cell(value):
    if value is None:
        return r'\N'
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (list, tuple, dict)):
        return pack(value)
    if isinstance(value, (datetime, Decimal, Path)):
        return encode(value)
    return value


def write_table(path, records, fields=None):
    if fields is None:
        fields = list(records[0])
    with path.open('x', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator='\n')
        writer.writeheader()
        writer.writerows({k: cell(v) for k, v in record.items()} for record in records)


def files_with_hashes(snapshot, source):
    contents = {'snapshot/'+p.relative_to(snapshot).as_posix(): sha(p)
                for p in sorted(snapshot.rglob('*')) if p.is_file()}
    contents.update({'frozen/tools/academic_storage/'+p: sha(source/p) for p in MODULE_PINS})
    return contents


def inspect_snapshot(snapshot, source):
    require(ARROW == '22.0.0', 'PyArrow is not the pinned 22.0.0')
    before = files_with_hashes(snapshot, source)
    require(before['snapshot/manifest.json'] == MANIFEST_PIN, 'Snapshot manifest digest mismatch')
    for name, expected in MODULE_PINS.items():
        require(sha(source/name) == expected, f'{name} is not the frozen module')
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(source))
    from verify import verified_snapshot
    from model import digest, SPECS
    from parquet_store import schema

    manifest, typed = verified_snapshot(snapshot)
    require(manifest['logical_sha256'] == LOGICAL_PIN == digest(typed), 'Logical snapshot digest differs')
    require(list(map(encode, (START, END))) == manifest['valid_time_utc'], 'Unexpected valid-time window')
    rows = []
    part_names = set()
    for entry in manifest['files']:
        path = entry['path']
        f = snapshot/path
        reader = ParquetFile(f)
        parts = Path(path).parts
        name = parts[0].split('=')[1]
        day = parts[1].split('=')[1] if len(parts) == 3 else None
        part_names.add('/'.join(parts[:-1]))
        require(reader.metadata.num_rows == entry['rows'], f'Footer row count differs: {path}')
        require(reader.schema_arrow.equals(schema(name), check_metadata=True), f'Schema mismatch: {path}')
        require(sha(f) == entry['sha256'] and f.stat().st_size == entry['bytes'], f'Byte mismatch: {path}')
        physical_rows = reader.read().to_pylist()
        require(len(physical_rows) == entry['rows'], f'Typed row count differs: {path}')
        pk = schema(name).names[0]
        valid_key = SPECS[name][2]
        rows.append(dict(dataset=name, utc_partition=day, partition_state='PRESENT',
                         member=path, sha256=entry['sha256'], bytes=entry['bytes'],
                         declared_rows=entry['rows'], footer_rows=reader.metadata.num_rows,
                         typed_rows=len(physical_rows), first_row_id=min(r[pk] for r in physical_rows),
                         last_row_id=max(r[pk] for r in physical_rows),
                         first_valid_utc=min((r[valid_key] for r in physical_rows), default=None) if valid_key else None,
                         last_valid_utc=max((r[valid_key] for r in physical_rows), default=None) if valid_key else None,
                         arrow_schema=str(reader.schema_arrow).replace('\n',' | '), checks='PASS'))
    absent = set(manifest['empty_fact_partitions'])
    require(absent == {'dataset=generation_mix/utc_date='+d for d in DAYS[1:]} and
            absent.isdisjoint(part_names), 'Empty partition declaration differs')
    require({k.removeprefix('snapshot/') for k in before if k.startswith('snapshot/')} ==
            {'manifest.json'} | {r['member'] for r in rows}, 'Unexpected snapshot members')
    for path in sorted(absent):
        r = dict.fromkeys(rows[0])
        r.update(dataset='generation_mix', utc_partition=path.rsplit('=',1)[-1],
                 partition_state='DECLARED_EMPTY', member=path, declared_rows=0,
                 checks='PASS_EXPECTED_ABSENT')
        rows.append(r)
    return manifest, typed, before, rows, SPECS


def inspect_domain(typed, specs):
    source = {r['source_id']: r['source_name'] for r in typed['data_sources']}
    names = {r['location_id']: r['city'] for r in typed['locations']}
    fuels = {r['fuel_id']: r['fuel_code'] for r in typed['fuel_types']}
    require(set(source.values()) == {'carbon_intensity','open_meteo'}, 'Unexpected source identities')
    require(set(names.values()) == set(CITIES), 'Unexpected station identities')
    require(set(fuels.values()) == set(FUELS), 'Unexpected fuel identities')
    expected_sources = {'carbon_intensity':'carbon_intensity','generation_mix':'carbon_intensity',
                        'weather_hourly':'open_meteo'}
    bounds = {'forecast_value':(0,None),'actual_value':(0,None),'percentage':(0,100),
              'wind_speed_80m':(0,None),'wind_speed_180m':(0,None),
              'wind_direction_80m':(0,360),'wind_direction_180m':(0,360),
              'sunshine_duration_seconds':(0,3600),'latitude':(-90,90),'longitude':(-180,180)}
    profile = []
    issues = []
    for table, records in typed.items():
        column_spec, business, valid = specs[table]
        pk = column_spec.split()[0].split(':')[0]
        require(len({r[pk] for r in records})==len({tuple(r[k] for k in business.split()) for r in records})
                ==len(records), 'Primary/business key count mismatch for '+table)
        for r in records:
            if table in expected_sources and source[r['source_id']] != expected_sources[table]:
                issues.append((table,r[pk],'unexpected source'))
            if 'period_end' in r and not START <= r['period_start'] < r['period_end'] <= END:
                issues.append((table,r[pk],'unexpected period boundary'))
            if table == 'weather_hourly' and r['valid_at'] not in HOURS:
                issues.append((table,r[pk],'weather valid_at outside expected hour grid'))
        for field_kind in column_spec.split():
            field, kind = field_kind.split(':')
            values = [r[field] for r in records if r[field] is not None]
            low, high = bounds.get(field,(None,None))
            invalid = [r[pk] for r in records if (v:=r[field]) is not None and
                       ((low is not None and v<low) or (high is not None and v>high))]
            issues.extend((table, id_, field+' invalid value') for id_ in invalid)
            profile.append(dict(dataset=table, field=field, arrow_contract_kind=kind, pk=pk,
                                business_key=business, valid_time_key=valid, typed_rows=len(records),
                                nulls=len(records)-len(values), nonnull=len(values),
                                zeroes=sum(v==0 for v in values) if kind.startswith(('i','d')) else None,
                                minimum=min(values,default=None), maximum=max(values,default=None),
                                invalid_values=len(invalid), duplicate_pk=0, duplicate_business_keys=0))
    require(not issues, 'Domain issues: '+str(issues))
    return names, fuels, profile


def intersects(rows, hour):
    return [r for r in rows if r['period_start'] < hour+HOUR and r['period_end'] > hour]


def carbon_hour(rows, h):
    found = intersects(rows,h)
    exact = ((h,h+HALF),(h+HALF,h+HOUR))
    chosen = [[r for r in found if (r['period_start'],r['period_end'])==slot] for slot in exact]
    extra = len(found)-sum(map(len,chosen))
    ambiguous = bool(extra or any(len(g)>1 for g in chosen))
    stored = sum(bool(g) for g in chosen)
    status = 'INVALID_INTERVAL_STRUCTURE' if ambiguous else ('NO_EXACT_SLOTS','MISSING_HALF_HOUR','EXACT_SLOT_PAIR')[stored]
    base = dict(carbon_interval_status=status, expected_carbon_slots=2, stored_carbon_slots=stored,
                missing_carbon_slots=2-stored, unexpected_carbon_rows=extra,
                carbon_intersect_ids=[r['intensity_id'] for r in found],
                carbon_first_slot_ids=[r['intensity_id'] for r in chosen[0]],
                carbon_second_slot_ids=[r['intensity_id'] for r in chosen[1]])
    for metric in BASES:
        field = metric+'_value'
        exact_rows = [r for group in chosen for r in group]
        usable = [r for r in exact_rows if r[field] is not None] if not ambiguous else []
        eligible = len(usable)==2 and stored==2
        reasons = [status] if status!='EXACT_SLOT_PAIR' else []
        if any(r[field] is None for r in exact_rows):
            reasons.append(metric.upper()+'_STORED_NULL')
        base.update({metric+'_gco2_kwh':sum(r[field] for r in usable)/2 if eligible else None,
                     metric+'_basis':BASES[metric],metric+'_usable_slots':len(usable),
                     metric+'_stored_unusable_slots':stored-len(usable),
                     metric+'_usable_intensity_ids':[r['intensity_id'] for r in usable],
                     metric+'_eligible':eligible,metric+'_reasons':reasons})
    return base


def seconds(delta):
    return Decimal(delta // timedelta(microseconds=1))/1000000


def generation_hour(rows, fuels, h):
    found = intersects(rows,h)
    grouped = defaultdict(list)
    for r in found:
        grouped[fuels[r['fuel_id']]].append(r)
    fuel_records = []
    signatures = set()
    for code in FUELS:
        frows = sorted(grouped[code], key=lambda r:(r['period_start'],r['period_end']))
        bounds = [(max(h,r['period_start']), min(h+HOUR,r['period_end'])) for r in frows]
        cursor = h
        union = Decimal(0)
        overlap = False
        for a,b in bounds:
            overlap |= a<cursor
            if b>cursor:
                union += seconds(b-max(a,cursor))
                cursor = b
        summed = sum((seconds(b-a) for a,b in bounds), Decimal(0))
        nulls = sum(r['percentage'] is None for r in frows)
        complete = union==summed==3600 and not overlap and not nulls
        weight = sum((seconds(b-a)*r['percentage'] for r,(a,b) in zip(frows,bounds) if r['percentage'] is not None),Decimal(0))
        if bounds:
            signatures.add(tuple(bounds))
        fuel_records.append(dict(hour_utc=h,fuel_code=code,interval_count=len(frows),
                                 generation_ids=[r['generation_id'] for r in frows],
                                 clipped_segments=bounds,union_seconds=union,summed_seconds=summed,
                                 gap=union<3600,overlap=overlap,stored_nulls=nulls,
                                 nonstandard_interval=any((r['period_start'],r['period_end']) not in
                                     ((h,h+HALF),(h+HALF,h+HOUR)) for r in frows),
                                 eligible_fuel_hour=complete,
                                 weighted_percentage_seconds=weight if complete else None))
    unexpected = sorted(set(grouped)-set(FUELS))
    missing = [x['fuel_code'] for x in fuel_records if x['interval_count']==0]
    incomplete = [x['fuel_code'] for x in fuel_records if not x['eligible_fuel_hour']]
    complete = not (unexpected or incomplete)
    weights = {x['fuel_code']:x['weighted_percentage_seconds'] for x in fuel_records}
    total = sum(weights.values()) if complete else None
    for f in fuel_records:
        f['share_pct'] = f['weighted_percentage_seconds']/3600 if complete else None
    status = 'COMPLETE_MIX' if complete else ('NO_GENERATION_ROWS' if not found else 'INCOMPLETE_MIX')
    return dict(generation_status=status, generation_eligible=complete,
                generation_intersect_ids=[r['generation_id'] for r in found],
                wind_generation_ids=next(f['generation_ids'] for f in fuel_records if f['fuel_code']=='wind'),
                solar_generation_ids=next(f['generation_ids'] for f in fuel_records if f['fuel_code']=='solar'),
                wind_share_pct=weights['wind']/3600 if complete else None,
                solar_share_pct=weights['solar']/3600 if complete else None,
                generation_sum_pct=total/3600 if complete else None,
                generation_sum_warning=abs(total-360000)>3600 if complete else None,
                gen_expected_fuel_count=len(FUELS), gen_complete_fuel_count=len(FUELS)-len(incomplete),
                gen_unexpected_fuels=unexpected,gen_missing_fuels=missing,gen_incomplete_fuels=incomplete,
                gen_common_segments=None if missing else len(signatures)==1,
                gen_nonstandard_interval=any(f['nonstandard_interval'] for f in fuel_records)), fuel_records


def city_hour(index, city, h):
    w, s = index.get((city,h)), index.get((city,h+HOUR))
    row = dict(hour_utc=h,hour_end_utc=h+HOUR,city=city,
               wind_expected_valid_utc=h,wind_valid_at_utc=w['valid_at'] if w else None,
               wind_weather_id=w['weather_id'] if w else None,
               wind_stored_write_utc=w['last_collected_at'] if w else None,
               sunshine_expected_valid_utc=h+HOUR,sunshine_valid_at_utc=s['valid_at'] if s else None,
               sunshine_weather_id=s['weather_id'] if s else None,
               sunshine_stored_write_utc=s['last_collected_at'] if s else None,
               sunshine_outside_snapshot=h+HOUR>=END)
    for metric, field in WEATHER_COLUMNS.items():
        fact = s if metric=='sunshine' else w
        v = fact[field] if fact else None
        status = ('PRESENT_VALUE' if v is not None else 'STORED_NULL') if fact else (
            'H_PLUS_1_OUTSIDE_SNAPSHOT' if metric=='sunshine' and h+HOUR>=END else
            'MISSING_H_PLUS_1_ROW' if metric=='sunshine' else 'MISSING_H_ROW')
        row.update({metric:v,metric+'_status':status})
    return row


def pair(n, w, relation, independent, basis):
    h = n['hour_utc']
    weather_side = w is not None
    climate = independent if weather_side else None
    fuel = ('solar' if climate=='sunshine' else 'wind') if relation!='weather_carbon' else None
    carbon = basis in BASES
    if weather_side:
        x, xunit = w[climate], WEATHER_UNITS[climate]
        xstatus = w[climate+'_status']
        xpresent = w['sunshine_weather_id' if climate=='sunshine' else 'wind_weather_id'] is not None
    else:
        x, xunit = n['wind_share_pct'],'%'
        xstatus = n['generation_status']
        xpresent = bool(n['generation_intersect_ids'])
    if carbon:
        y, yunit = n[basis+'_gco2_kwh'], CARBON_UNIT
        ystatus = 'ELIGIBLE' if n[basis+'_eligible'] else '|'.join(n[basis+'_reasons'])
        ypresent = bool(n['carbon_intersect_ids'])
    else:
        y, yunit = n[fuel+'_share_pct'],'%'
        ystatus = n['generation_status']
        ypresent = bool(n['generation_intersect_ids'])
    city = w['city'] if weather_side else 'NATIONAL'
    eligible = x is not None and y is not None
    reasons = ([] if x is not None else ['X:'+xstatus]) + ([] if y is not None else ['Y:'+ystatus])
    return dict(pair_id='|'.join((relation,basis,independent,city,encode(h))),
                relation=relation,basis=BASES.get(basis,basis),metric=independent,city=city,
                hour_utc=h,hour_end_utc=h+HOUR,eligible=eligible,
                x_value=x,x_unit=xunit,y_value=y,y_unit=yunit,x_present=xpresent,y_present=ypresent,
                x_status=xstatus,y_status=ystatus,reason_codes=reasons,
                carbon_intensity_ids=n[basis+'_usable_intensity_ids'] if carbon else None,
                carbon_intersect_ids=n['carbon_intersect_ids'] if carbon else None,
                generation_fuel=fuel,generation_intersect_ids=n['generation_intersect_ids'] if fuel else None,
                generation_fixed_fuel_ids=n[fuel+'_generation_ids'] if fuel else None,
                weather_id=(w['sunshine_weather_id'] if climate=='sunshine' else w['wind_weather_id']) if weather_side else None,
                weather_valid_at_utc=(w['sunshine_valid_at_utc'] if climate=='sunshine' else w['wind_valid_at_utc']) if weather_side else None)


def percentage(n,d):
    return (Decimal(n)*100/d).quantize(Decimal('.000001'))


def spans(items):
    by_day = {d:[] for d in DAYS}
    for r in items:
        by_day[r['hour_utc'].date().isoformat()].append(r)
    yield from by_day.items()
    yield ALL, items


def describe(values):
    if not values:
        return dict(min=None,max=None,mean=None,span=None,distinct=0,zeroes=0)
    return dict(min=min(values),max=max(values),mean=(sum(values)/len(values)).quantize(Decimal('.000001')),
                span=max(values)-min(values),distinct=len(set(values)),zeroes=values.count(0))


def summarise_pairs(pairs):
    groups = defaultdict(list)
    for p in pairs:
        groups[(p['relation'],p['basis'],p['metric'],p['city'])].append(p)
    summaries, changes, rollup = [], [], []
    rollups = defaultdict(list)
    for (rel,basis,metric,city), rows in groups.items():
        for window, items in spans(rows):
            n = len(items)
            require(n==(72 if window==ALL else 24),'Pair denominator inconsistency')
            ok = [r for r in items if r['eligible']]
            counts = Counter((r['x_value'] is not None,r['y_value'] is not None) for r in items)
            change_counts = Counter()
            for a,b in zip(ok,ok[1:]):
                if b['hour_utc']-a['hour_utc']!=HOUR or a['hour_utc'].date()!=b['hour_utc'].date():
                    continue
                dx,dy = b['x_value']-a['x_value'],b['y_value']-a['y_value']
                sign = 'TIE_IN_EITHER' if dx==0 or dy==0 else ('SAME_DIRECTION' if dx*dy>0 else 'OPPOSITE_DIRECTION')
                change_counts[sign] += 1
                if window != ALL:
                    changes.append(dict(relation=rel,basis=basis,metric=metric,city=city,
                                        utc_day=a['hour_utc'].date().isoformat(),
                                        from_hour_utc=a['hour_utc'],to_hour_utc=b['hour_utc'],
                                        from_pair_id=a['pair_id'],to_pair_id=b['pair_id'],
                                        delta_x=dx,delta_y=dy,delta_status=sign))
            xs,ys = [p['x_value'] for p in ok],[p['y_value'] for p in ok]
            reasons = Counter(code for r in items for code in r['reason_codes'])
            summaries.append(dict(relation=rel,basis=basis,metric=metric,city=city,window=window,
                                  expected=n,paired=len(ok),unique_national_hours=len({r['hour_utc'] for r in ok}),
                                  missing_pairs=n-len(ok),coverage_pct=percentage(len(ok),n),
                                  x_present=sum(r['x_present'] for r in items),
                                  y_present=sum(r['y_present'] for r in items),
                                  x_usable=len(ok)+counts[True,False],y_usable=len(ok)+counts[False,True],
                                  x_only=counts[True,False],y_only=counts[False,True],neither=counts[False,False],
                                  reason_counts=reasons,x_unit=items[0]['x_unit'],y_unit=items[0]['y_unit'],
                                  **{'x_'+k:v for k,v in describe(xs).items()},
                                  **{'y_'+k:v for k,v in describe(ys).items()},
                                  consecutive_within_day=sum(change_counts.values()),
                                  same_direction=change_counts['SAME_DIRECTION'],
                                  opposite_direction=change_counts['OPPOSITE_DIRECTION'],
                                  tied=change_counts['TIE_IN_EITHER'],
                                  pearson_r=None,pearson_status='NO_ELIGIBLE_PAIRS' if not ok else
                                  'NOT_COMPUTABLE_INSUFFICIENT' if len(ok)<3 else
                                  'NOT_COMPUTABLE_CONSTANT' if len(set(xs))<2 or len(set(ys))<2 else
                                  'NOT_ESTIMATED_BY_DESIGN'))
            if city!='NATIONAL':
                rollups[(rel,basis,metric,window)].extend(ok)
    for (rel,basis,metric,window), items in rollups.items():
        n = 72 if window==ALL else 24
        hours = len({r['hour_utc'] for r in items})
        rollup.append(dict(relation=rel,basis=basis,metric=metric,window=window,
                           expected_city_hours=3*n,eligible_city_hours=len(items),
                           expected_national_hours=n,unique_national_hours=hours,
                           repeated_city_hour_appearances=len(items)-hours))
    return summaries,changes,rollup


def metric_coverage(national, city):
    coverage = []
    for window, rows in spans(national):
        for m, field in [('forecast','forecast_gco2_kwh'),('actual','actual_gco2_kwh'),
                         ('generation_wind','wind_share_pct'),('generation_solar','solar_share_pct')]:
            is_carbon = m in BASES
            stored = sum(x['stored_carbon_slots'] for x in rows) if is_carbon else None
            usable_slots = sum(x[m+'_usable_slots'] for x in rows) if is_carbon else None
            status = Counter(x['carbon_interval_status' if is_carbon else 'generation_status'] for x in rows)
            vals = [x[field] for x in rows if x[field] is not None]
            carrier = 'carbon_intersect_ids' if is_carbon else 'generation_intersect_ids'
            coverage.append(dict(metric=m,city='NATIONAL',window=window,unit=CARBON_UNIT if is_carbon else '%',
                                 expected_hours=len(rows),present_rows_hours=sum(bool(x[carrier]) for x in rows),
                                 usable_hours=len(vals),coverage_pct=percentage(len(vals),len(rows)),
                                 expected_slots=2*len(rows) if is_carbon else None,
                                 stored_slots=stored,usable_slots=usable_slots,status_counts=status,
                                 **describe(vals)))
    for label in CITIES:
        for window, rows in spans([r for r in city if r['city']==label]):
            for m in WEATHER_COLUMNS:
                vals = [r[m] for r in rows if r[m] is not None]
                slot = 'sunshine_weather_id' if m=='sunshine' else 'wind_weather_id'
                status = Counter(x[m+'_status'] for x in rows)
                stats = describe(vals)
                if m.startswith('direction'):
                    # No linear location or spread summary for circular degrees.
                    for k in ('min','max','mean','span'):
                        stats[k]=None
                coverage.append(dict(metric=m,city=label,window=window,unit=WEATHER_UNITS[m],
                                     expected_hours=len(rows),present_rows_hours=sum(x[slot] is not None for x in rows),
                                     usable_hours=len(vals),coverage_pct=percentage(len(vals),len(rows)),
                                     expected_slots=len(rows),stored_slots=sum(x[slot] is not None for x in rows),
                                     usable_slots=len(vals),status_counts=status,**stats))
    return coverage


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot',type=Path)
    parser.add_argument('frozen_source',type=Path)
    parser.add_argument('output',type=Path)
    a=parser.parse_args()
    t0=time.monotonic()
    mod=a.frozen_source.resolve()/'tools/academic_storage'
    manifest, typed, before, inventory, specs=inspect_snapshot(a.snapshot,mod)
    names,fuels,profile=inspect_domain(typed,specs)
    windex={(names[x['location_id']],x['valid_at']):x for x in typed['weather_hourly']}
    require(len(windex)==len(typed['weather_hourly']),'Unexpected city-hour fanout')
    national,city,fuel_grid,pairs=[],[],[],[]
    for day in DAYS:
        for h in [x for x in HOURS if x.date().isoformat()==day]:
            gen, fuel_records=generation_hour(typed['generation_mix'],fuels,h)
            n=dict(hour_utc=h,hour_end_utc=h+HOUR,**carbon_hour(typed['carbon_intensity'],h),**gen)
            national.append(n)
            fuel_grid.extend(fuel_records)
            for basis in BASES:
                pairs.append(pair(n,None,'carbon_generation','wind_share',basis))
            for label in CITIES:
                w=city_hour(windex,label,h)
                city.append(w)
                for metric in ('wind80','wind180','sunshine'):
                    for basis in BASES:
                        pairs.append(pair(n,w,'weather_carbon',metric,basis))
                    pairs.append(pair(n,w,'weather_generation',metric,'SOLAR_SHARE' if metric=='sunshine' else 'WIND_SHARE'))
    eligible=[p for p in pairs if p['eligible']]
    require(len({p['pair_id'] for p in pairs})==len(pairs)==2088,'Pair identity or cardinality mismatch')
    require(len(national)==72 and len(city)==216 and len(fuel_grid)==648,'Grid cardinality mismatch')
    summary,changes,rollup=summarise_pairs(pairs)
    tables={'input_inventory':inventory,'input_field_profile':profile,
            'national_hourly':national,'generation_hour_fuel':fuel_grid,'city_hourly':city,
            'pair_candidates':pairs,'eligible_pairs':eligible, 'pair_coverage':summary,
            'adjacent_changes':changes,'city_pair_rollup':rollup,'metric_coverage':metric_coverage(national,city)}
    after=files_with_hashes(a.snapshot,mod)
    require(before==after,'Original input bytes changed')
    a.output.mkdir(parents=True,exist_ok=False)
    for name,items in tables.items():
        fallback=list(pairs[0]) if name=='eligible_pairs' else [
            'relation','basis','metric','city','utc_day','from_hour_utc','to_hour_utc','from_pair_id',
            'to_pair_id','delta_x','delta_y','delta_status'] if name=='adjacent_changes' else None
        write_table(a.output/(name+'.csv'),items,fallback)
    result=dict(result='PASS',typed_rows={k:len(v) for k,v in typed.items()},
                logical_sha256=manifest['logical_sha256'],datasets_sha256=manifest['datasets_sha256'],
                input_sha256_before=before,input_sha256_after=after,
                env=dict(python=platform.python_version(),os=platform.system(),
                         macos=platform.mac_ver()[0],arch=platform.machine(),pyarrow=ARROW),
                counts={k:len(v) for k,v in tables.items()},script_sha256=sha(Path(__file__)),
                command=['python','-B',*sys.argv], elapsed_seconds=round(time.monotonic()-t0,6))
    # Runtime/command log is environmental; all CSV bytes are deterministic.
    (a.output.parent/'analysis_run.json').write_text(json.dumps(result,indent=2,sort_keys=True)+'\n')
    print(json.dumps({k:result[k] for k in ('result','typed_rows','logical_sha256','counts','env','elapsed_seconds')},indent=2))


if __name__=='__main__':
    main()
