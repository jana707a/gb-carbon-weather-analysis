"""Second O08 calculation, using direct Parquet reads, key enumeration and a sweep."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
from itertools import product
from pathlib import Path
import json

from pyarrow.parquet import ParquetFile

ONE_HOUR = timedelta(hours=1)
HALF_HOUR = timedelta(minutes=30)
NULL = r'\N'
CITY_NAMES = ('London', 'Manchester', 'Edinburgh')
FUELS = frozenset('biomass coal imports gas nuclear other hydro solar wind'.split())
FIELDS = {'wind80':'wind_speed_80m','wind180':'wind_speed_180m','sunshine':'sunshine_duration_seconds'}
BASIS = {'forecast_value':'LATEST_STORED_FORECAST','actual_value':'NESO_ACTUAL_ESTIMATE'}


def check(ok, desc):
    if not ok:
        raise ValueError(desc)


def utc(t):
    return datetime.fromisoformat(t)


def iso(h):
    return h.isoformat().replace('+00:00','Z')


def dec(txt):
    return None if txt==NULL else Fraction(Decimal(txt))


def csv_rows(f):
    with f.open(newline='') as stream:
        return list(csv.DictReader(stream))


def matched_data(snapshot):
    tables = defaultdict(list)
    for path in sorted(snapshot.glob('dataset=*/**/*.parquet')):
        tables[path.relative_to(snapshot).parts[0].split('=')[1]].extend(ParquetFile(path).read().to_pylist())
    return tables


def carbon_values(rows, ids, hour):
    found = [r for r in rows if r['source_id']==ids['carbon_intensity'] and
             max(hour,r['period_start']) < min(hour+ONE_HOUR,r['period_end'])]
    valid = sorted((r['period_start'],r['period_end']) for r in found)==[
        (hour,hour+HALF_HOUR),(hour+HALF_HOUR,hour+ONE_HOUR)]
    values = {basis:sum(Fraction(r[k]) for r in found)/2 if valid and
              all(r[k] is not None for r in found) else None for k,basis in BASIS.items()}
    return values,found


def generation_values(rows, ids, fuel_names, hour):
    # Evaluate cell multiplicity on the union of every clipped endpoint, including the hour edges.
    end = hour+ONE_HOUR
    groups=defaultdict(list)
    for r in rows:
        if r['source_id']==ids['carbon_intensity'] and max(hour,r['period_start']) < min(end,r['period_end']):
            groups[fuel_names[r['fuel_id']]].append(r)
    if groups.keys()!=FUELS:
        return {}
    results={}
    for fuel,recs in groups.items():
        bounds=sorted({hour,end}|{max(hour,r['period_start']) for r in recs}|{min(end,r['period_end']) for r in recs})
        integral=Fraction(0)
        for left,right in zip(bounds,bounds[1:]):
            active=[r['percentage'] for r in recs if r['period_start']<=left and r['period_end']>=right]
            if len(active)!=1 or active[0] is None:
                return {}
            integral += Fraction(active[0]) * ((right-left)//timedelta(microseconds=1))
        results[fuel] = integral/3_600_000_000
    return results


def pair_key(row):
    return tuple(row[k] for k in ('relation','basis','metric','city','hour_utc'))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('snapshot',type=Path); p.add_argument('tables',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    t=matched_data(a.snapshot)
    ids={r['source_name']:r['source_id'] for r in t['data_sources']}
    locs={r['city']:r['location_id'] for r in t['locations']}
    fuel_names={r['fuel_id']:r['fuel_code'] for r in t['fuel_types']}
    start=datetime(2026,12,3,tzinfo=timezone.utc)
    national={}; expected={}; weather={}; carbon_records={}; generation_records={}
    pairs=csv_rows(a.tables/'pair_candidates.csv')
    for tick in range(72):
        h=start+tick*ONE_HOUR
        ci,carbon_records[h]=carbon_values(t['carbon_intensity'],ids,h)
        gen=generation_values(t['generation_mix'],ids,fuel_names,h)
        generation_records[h]=gen
        national[iso(h)]=(ci,gen)
        for basis,cv in ci.items():
            expected[('carbon_generation',basis,'wind_share','NATIONAL',iso(h))]=(gen.get('wind'),cv)
        for city,metric in product(CITY_NAMES,FIELDS):
            valid_at=h+ONE_HOUR if metric=='sunshine' else h
            matches=[r for r in t['weather_hourly'] if r['source_id']==ids['open_meteo'] and
                     r['location_id']==locs[city] and r['valid_at']==valid_at]
            check(len(matches)<=1,'Weather key fanout')
            w=matches[0] if matches else None
            v=w[FIELDS[metric]] if w else None
            wx=Fraction(v) if v is not None else None
            weather[city,metric,iso(h)]=(wx,w)
            for basis,cv in ci.items():
                expected[('weather_carbon',basis,metric,city,iso(h))]=(wx,cv)
            fuel='solar' if metric=='sunshine' else 'wind'
            expected[('weather_generation',fuel.upper()+'_SHARE',metric,city,iso(h))]=(wx,gen.get(fuel))
    observed={pair_key(r):r for r in pairs}
    check(len(observed)==len(pairs)==len(expected)==2088 and observed.keys()==expected.keys(),'Pair keys')
    for key,(x,y) in expected.items():
        row=observed[key]
        check((x,y)==(dec(row['x_value']),dec(row['y_value'])),f'Pair values: {key}')
        check((x is not None and y is not None)==(row['eligible']=='true'),f'Pair eligibility: {key}')
        if row['city']!='NATIONAL':
            _,w=weather[row['city'],row['metric'],row['hour_utc']]
            check((w is None and row['weather_id']==NULL) or
                  (w is not None and row['weather_id']==str(w['weather_id']) and
                   row['weather_valid_at_utc']==iso(w['valid_at'])),f'Weather lineage: {key}')
        h=utc(row['hour_utc'])
        if row['carbon_intersect_ids']!=NULL:
            check(sorted(json.loads(row['carbon_intersect_ids']))==
                  sorted(x['intensity_id'] for x in carbon_records[h]),f'Carbon intersect IDs: {key}')
        if row['generation_intersect_ids']!=NULL:
            fuel=row['generation_fuel']
            hit=[z for z in t['generation_mix'] if max(h,z['period_start'])<min(h+ONE_HOUR,z['period_end'])]
            check(sorted(json.loads(row['generation_intersect_ids']))==sorted(z['generation_id'] for z in hit)
                  and sorted(json.loads(row['generation_fixed_fuel_ids']))==
                  sorted(z['generation_id'] for z in hit if fuel_names[z['fuel_id']]==fuel),f'Generation IDs: {key}')
    selected=csv_rows(a.tables/'eligible_pairs.csv')
    subset={k:r for k,r in observed.items() if None not in expected[k]}
    check({pair_key(r):r for r in selected}==subset and len(selected)==len(subset),'Exact eligible projection')
    for f in csv_rows(a.tables/'generation_hour_fuel.csv'):
        raw=national[f['hour_utc']][1]
        check(dec(f['share_pct'])==raw.get(f['fuel_code']),'Fuel grid shares')
    for r in csv_rows(a.tables/'national_hourly.csv'):
        cc,gen=national[r['hour_utc']]
        check(dec(r['forecast_gco2_kwh'])==cc['LATEST_STORED_FORECAST'] and
              dec(r['actual_gco2_kwh'])==cc['NESO_ACTUAL_ESTIMATE'] and
              dec(r['wind_share_pct'])==gen.get('wind') and dec(r['solar_share_pct'])==gen.get('solar') and
              dec(r['generation_sum_pct'])==(sum(gen.values()) if gen else None),'National grid')
        check((r['generation_sum_warning']=='true')==(bool(gen) and abs(sum(gen.values())-100)>1)
              and (r['generation_sum_warning']==NULL)==(not gen),'Generation sum warning')
    count=Counter()
    group_rows=defaultdict(list)
    for k,(x,y) in expected.items():
        for window in (k[4][:10],'FULL_ENVELOPE'):
            label=(*k[:4],window)
            count[label,x is not None,y is not None]+=1
            if None not in (x,y):
                group_rows[label].append((k[4],x,y))
    summaries=csv_rows(a.tables/'pair_coverage.csv')
    check(len(summaries)==116,'Summary count')
    transitions=set()
    for r in summaries:
        k=tuple(r[x] for x in ('relation','basis','metric','city','window'))
        n, xo, yo, z = (count[k,*xy] for xy in ((True,True),(True,False),(False,True),(False,False)))
        check([int(r[x]) for x in ('paired','x_only','y_only','neither','expected','missing_pairs')]==
              [n,xo,yo,z,n+xo+yo+z,xo+yo+z],f'Summary counts {k}')
        check(Decimal(r['coverage_pct'])==(Decimal(n)*100/(n+xo+yo+z)).quantize(Decimal('.000001')),'Coverage %')
        samples=sorted(group_rows[k])
        diff=Counter()
        for (h0,x0,y0),(h1,x1,y1) in zip(samples,samples[1:]):
            if h0[:10]!=h1[:10] or utc(h1)-utc(h0)!=ONE_HOUR:
                continue
            direction = 'tied' if x0==x1 or y0==y1 else ('same_direction' if (x1>x0)==(y1>y0) else 'opposite_direction')
            diff[direction]+=1
            if r['window']!='FULL_ENVELOPE':
                transitions.add((*k[:4],h0,h1,x1-x0,y1-y0))
        check([int(r[x]) for x in ('same_direction','opposite_direction','tied','consecutive_within_day')]==
              [diff['same_direction'],diff['opposite_direction'],diff['tied'],sum(diff.values())],'Transition counts')
        for j,side in ((1,'x'),(2,'y')):
            vs=[z[j] for z in samples]
            if vs:
                avg=sum(vs)/len(vs)
                check(dec(r[side+'_min'])==min(vs) and dec(r[side+'_max'])==max(vs) and
                      int(r[side+'_zeroes'])==vs.count(0) and
                      int(r[side+'_distinct'])==len(set(vs)) and
                      abs(dec(r[side+'_mean'])-avg)<=Fraction(1,2000000),'Pair summary stats')
            else:
                check(r[side+'_mean']==NULL,'Empty pair stats')
    tr=csv_rows(a.tables/'adjacent_changes.csv')
    check(len(tr)==len(transitions) and
          {tuple(r[k] for k in ('relation','basis','metric','city','from_hour_utc','to_hour_utc'))+
           (dec(r['delta_x']),dec(r['delta_y'])) for r in tr}==transitions,'Transition ledger')
    demand=utc('2026-12-03T10:00:00Z')
    wind=[r for r in t['generation_mix'] if fuel_names[r['fuel_id']]=='wind' and
          demand<=r['period_start']<demand+ONE_HOUR]
    check(generation_records[demand]['wind']==Fraction(1255,100),'10 UTC expected Wind readback')
    keys=[('2026-12-03T07:00:00Z','London'),('2026-12-03T10:00:00Z','Manchester'),
          ('2026-12-03T23:00:00Z','London'),('2026-12-05T12:00:00Z','London')]
    def serial(obj):
        if isinstance(obj,datetime):return iso(obj)
        if isinstance(obj,Decimal):return str(obj)
        raise TypeError(type(obj).__name__)
    # Record only the minimal inputs for the narrated hand checks.
    case_rows=[]
    for tstamp,city in keys:
        h=utc(tstamp)
        case_rows.append(dict(hour_utc=tstamp,city=city,carbon_rows=carbon_records[h],
                              wind_row=weather[city,'wind80',tstamp][1],
                              sunshine_row=weather[city,'sunshine',tstamp][1]))
    result=dict(result='PASS', method='Direct ParquetFile read; exact Carbon interval list; Generation endpoint sweep with Fraction; keywise Weather read; count and stats by composite key',
                typed_row_counts={k:len(v) for k,v in t.items()},
                pair_candidates_checked=len(expected), eligible_keys_and_values_checked=len(selected),
                summary_groups_checked=len(summaries), unique_adjacent_changes_checked=len(transitions),
                national_hours_checked=len(national), generation_fuel_rows_checked=648,
                complete_generation_hours=[iso(h) for h,g in generation_records.items() if g],
                case_wind_raw_rows=wind,case_wind_weighted_pct='12.55', hand_check_examples=case_rows)
    a.output.write_text(json.dumps(result,indent=2,default=serial)+'\n')
    print('PASS: independent exact matches',len(expected),len(selected),len(summaries),len(transitions))


if __name__=='__main__':main()
