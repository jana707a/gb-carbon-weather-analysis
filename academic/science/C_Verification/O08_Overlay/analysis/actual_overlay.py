"""Verify C2 and construct a separate, two-hour Actual overlay from retained files."""
from collections import defaultdict
from decimal import Decimal
from datetime import timedelta
from fractions import Fraction
import json
import re
import sys

import pyarrow
from pyarrow.parquet import ParquetFile

from common import (CITIES, FUELS, HALF, HOUR, csv_write, digest, ensure, json_read,
                    json_write, rows, stamp, utc)

START = utc('2026-12-03T11:00Z')
END = START + 2 * HOUR
HOURS = (START, START + HOUR)
PINS = {
    'verify.py': '9543b3ee30ef63f559d7f0a461d5cd92e4f579891441f815e0adf0e6d1117108',
    'model.py': '933ddc635bfbaa00d0b584b275d1d1ac4be2c12f304fb7a2574287f8322f281a',
    'parquet_store.py': 'a2a57bcbaab25e9b593e67ec1702ff8374e1b8676c8409d9bf5e0e52118b67c8',
}
LOGICAL = '35aea0ff34584cd0a32090023299c462f30578fb91d0f715482d1dbc2312440d'
MANIFEST = '18a40f1645f080bf9f40e35beca8e3a3522af31f5b1fc0ff114a0c89de1640f3'
REPORT = 'Day5_I03_Final_Acceptance_Review_v01.md'

def c2(base):
    path = base / 'supplement/Stage_C2_Supplemental_Actual_v01'
    report = base / 'supplement/I03' / REPORT
    read = lambda name: json_read(path / (name + '.json'))
    original, meta, capture, account, marker, intent, validation, numerical = (
        read(name) for name in ('ORIGINAL_J02_READBACK', 'RESPONSE_METADATA',
                                'CAPTURE_COMPLETE', 'REQUEST_ACCOUNTING', 'DISPATCH_STARTED',
                                'REQUEST_INTENT', 'VALIDATION', 'NUMERICAL_VERIFICATION'))
    body = path / 'RESPONSE.body'
    body_hash = digest(body)
    ensure(575 == body.stat().st_size == capture['body_bytes'] == account['body_bytes']
           == int(meta['response_headers']['content-length'][0]), 'C2 body length')
    ensure(body_hash == capture['body_sha256'] == account['body_sha256'], 'C2 body digest')
    ensure(meta['status'] == account['http_status'] == capture['status'] == 200
           and meta['attempt'] == marker['attempt'] == intent['charged_attempts'] == 1
           and account['automatic_retries'] == account['redirects_followed'] == 0
           and account['body_complete'] is True, 'C2 capture state')
    ensure(meta['url'] == account['url'] == marker['url'] == intent['url']
           and marker['request_utc'] == account['request_utc']
           and meta['retrieval_utc'] == account['retrieval_utc']
           and utc(marker['request_utc']) < utc(meta['retrieval_utc']) < utc(capture['completion_utc']),
           'C2 capture time or route')
    ensure(digest(report) == original['forecast_evidence_sha256'], 'I03 J02 report digest')
    report_text = report.read_text(encoding='utf-8-sig')
    text_line = next(line for line in report_text.splitlines() if 'accepted J02 SELECT' in line)
    match = re.search(r'forecasts of (\d+), (\d+), (\d+) and (\d+) .*? all collected at ([\d:.]+) UTC', text_line)
    ensure(match and '0/4 matched pairs' in text_line and '11:00 UTC cutoff' in text_line
           and '[11:00,13:00)' in text_line and 'strict pre-cutoff' in text_line, 'Retained J02 text')
    cutoff = utc(original['cutoff_exclusive'])
    selected = utc(original['original_forecast_selected_at_utc'])
    ensure(selected < cutoff == START == utc(original['window_start_inclusive_utc'])
           and utc(original['window_end_exclusive_utc']) == END
           and selected == utc(f'{START.date()}T{match[5]}Z')
           and original['original_eligible_pairs'] == 0 and original['original_denominator'] == 4,
           'Original J02 date/eligibility')
    historical = {utc(t): Decimal(v) for t, v in original['original_forecast_gco2_kwh'].items()}
    keys = [START + i * HALF for i in range(4)]
    ensure(sorted(historical) == keys and [int(historical[k]) for k in keys]
           == [int(v) for v in match.groups()[:4]], 'Original forecast witness')
    cohort, excluded = [], []
    raw = json_read(body)['data']
    for i, item in enumerate(raw):
        a, b = utc(item['from']), utc(item['to'])
        intensity = item['intensity']
        v = intensity['actual']
        ensure(b-a == HALF and type(v) in (int, Decimal) and Decimal(v).is_finite()
               and 0 <= v <= Decimal('9999999.99'), f'C2 typed interval {i}')
        common = dict(response_index=i, start_utc=a, end_utc=b, later_response_forecast=intensity['forecast'],
                      actual_gco2_kwh=Decimal(v), index_label=intensity['index'],
                      retrieval_utc=utc(meta['retrieval_utc']), response_body_sha256=body_hash)
        if b == START and a == START-HALF:
            excluded.append(dict(**common, eligibility='EXCLUDED_LEFT_TOUCH_EXACT_END_AT_START'))
            continue
        ensure(a in historical and a < END and b <= END, f'Unexpected returned interval {i}')
        error = historical[a] - v
        cohort.append(dict(**common, eligibility='ELIGIBLE', j02_earlier_forecast=historical[a],
                           forecast_selection_utc=selected, cutoff_exclusive_utc=cutoff,
                           error_forecast_minus_actual=error, absolute_error=abs(error)))
    ensure(len(raw) == validation['response_row_count'] == 5
           and len(excluded) == 1 == validation['boundary_touch_count']
           and excluded[0]['response_index'] == validation['boundary_touch_rows'][0]['response_index']
           and sorted(x['start_utc'] for x in cohort) == keys, 'C2 exact grid and excluded row')
    cohort.sort(key=lambda x: x['start_utc'])
    for new, old in zip(cohort, rows(path / 'PAIRED_INPUTS.tsv', '\t'), strict=True):
        ensure(new['response_index'] == int(old['response_index'])
               and new['start_utc'] == utc(old['start_utc']) and new['end_utc'] == utc(old['end_utc'])
               and all(new[a] == Decimal(old[b]) for a,b in {
                   'j02_earlier_forecast':'original_forecast', 'actual_gco2_kwh':'actual',
                   'error_forecast_minus_actual':'signed_error', 'absolute_error':'absolute_error'}.items()), 'C2 TSV differs')
    count = len(cohort)
    mae = sum(r['absolute_error'] for r in cohort) / count
    bias = sum(r['error_forecast_minus_actual'] for r in cohort) / count
    forecasts = [Fraction(r['j02_earlier_forecast']) for r in cohort]
    actuals = [Fraction(r['actual_gco2_kwh']) for r in cohort]
    ensure(Fraction(bias) == (sum(forecasts)-sum(actuals))/count
           and Fraction(mae) == sum(max(x,y)-min(x,y) for x,y in zip(forecasts,actuals))/count
           and mae == Decimal(numerical['mae_gco2_kwh']) and bias == Decimal(numerical['signed_bias_gco2_kwh']),
           'Independent C2 arithmetic')
    print('C2 PASS', count, mae, bias)
    return cohort, excluded, dict(c2_eligible=count, c2_expected=4, original_o09_eligible=0,
                                  signed_bias=bias, mae=mae, body_sha256=body_hash,
                                  i03_report_sha256=digest(report), retrieval_utc=meta['retrieval_utc'])

def verified_inputs(base):
    root = base / 'technical/operator-kit/day5-snapshot-v01'
    source = base / 'frozen/tools/academic_storage'
    ensure(pyarrow.__version__ == '22.0.0' and pyarrow.Codec.is_available('zstd'), 'PyArrow pin')
    ensure(digest(root/'manifest.json') == MANIFEST and all(digest(source/name)==sha for name,sha in PINS.items()),
           'Frozen read paths')
    sys.path.insert(0, str(source))
    from verify import verified_snapshot
    manifest, typed = verified_snapshot(root)
    ensure(manifest['logical_sha256'] == LOGICAL and len(manifest['files']) == 10
           and sum(map(len, typed.values())) == 369, 'Frozen snapshot logical identity')
    before = {entry['path']: digest(root/entry['path']) for entry in manifest['files']}
    ensure(before == {e['path']:e['sha256'] for e in manifest['files']}, 'Manifest byte identities')
    # The independent focused read uses the physical single-file reader, separate from the frozen loader.
    direct = {}
    for dataset in ('carbon_intensity', 'generation_mix', 'weather_hourly'):
        path = root / f'dataset={dataset}/utc_date=2026-12-03/part-000.parquet'
        direct[dataset] = ParquetFile(path).read().to_pylist()
    return root, typed, direct, before

def duration_fraction(span):
    return Fraction(span // timedelta(microseconds=1), 1_000_000)

def mix(hour, typed_gen, named_fuels):
    grouped = defaultdict(list)
    for row in typed_gen:
        if row['period_start'] < hour+HOUR and row['period_end'] > hour:
            grouped[named_fuels[row['fuel_id']]].append(row)
    hour_total = []
    for fuel in sorted(FUELS):
        items = sorted(grouped[fuel], key=lambda row: (row['period_start'], row['generation_id']))
        cursor = hour
        exact = True
        weighted = Fraction(0)
        bounds = []
        for row in items:
            left = max(hour, row['period_start'])
            right = min(hour + HOUR, row['period_end'])
            value = row['percentage']
            exact &= cursor == left and right > left and value is not None and 0 <= value <= 100
            cursor = right
            if value is not None:
                weighted += Fraction(value) * duration_fraction(right-left)
            bounds.append([row['generation_id'], stamp(left), stamp(right), str(value),
                           stamp(row['last_collected_at'])])
        exact &= cursor == hour+HOUR
        hour_total.append(dict(hour_utc=hour, fuel_code=fuel, fuel_complete=exact, clipped_inputs=bounds,
                               row_ids=[r['generation_id'] for r in items], exact_numerator=str(weighted),
                               exact_share=str(weighted/3600), share_pct=Decimal(weighted.numerator) /
                               (Decimal(weighted.denominator)*3600) if exact else None))
    full = set(grouped) == FUELS and all(r['fuel_complete'] for r in hour_total)
    for row in hour_total:
        row['complete_nine_fuel_mix'] = full
        if not full:
            row['share_pct'] = None
    return hour_total, full

def check_mix(hour, fuel_rows, direct, fuel_names, source_id):
    rows_at_h = [r for r in direct if r['source_id']==source_id and
                 r['period_start'] < hour + HOUR and r['period_end'] > hour]
    for f in fuel_rows:
        spans = { (max(hour,r['period_start']), min(hour+HOUR,r['period_end'])):r
                 for r in rows_at_h if fuel_names[r['fuel_id']] == f['fuel_code'] }
        ensure(set(spans) == {(hour,hour+HALF), (hour+HALF,hour+HOUR)}, 'Focused Generation input grain')
        half_rows = [spans[key] for key in sorted(spans)]
        ensure([r['generation_id'] for r in half_rows]==f['row_ids'] and
               (half_rows[0]['percentage']+half_rows[1]['percentage'])/2 == f['share_pct'], 'Independent equal halves')

def overlay(base, out):
    half_hours, excluded, checked_c2 = c2(base)
    root, typed, direct, before = verified_inputs(base)
    ids = {r['source_name']:r['source_id'] for r in typed['data_sources']}
    fuels = {r['fuel_id']:r['fuel_code'] for r in typed['fuel_types']}
    cities = {r['city']:r['location_id'] for r in typed['locations']}
    ensure(set(cities) == set(CITIES) and set(fuels.values()) == FUELS, 'Named dimensions')
    neso, om = ids['carbon_intensity'], ids['open_meteo']
    ref = base/'o08/data'
    ref_n = {utc(r['hour_utc']):r for r in rows(ref/'national_hourly.csv')}
    ref_g = {(utc(r['hour_utc']), r['fuel_code']):r for r in rows(ref/'generation_hour_fuel.csv')}
    ref_w = {(utc(r['hour_utc']),r['city']):r for r in rows(ref/'city_hourly.csv')}
    ref_cov = rows(ref/'pair_coverage.csv')
    actual_stored = sum(r['actual_value'] is not None for r in typed['carbon_intensity'])
    ensure(actual_stored == 0 and len(typed['carbon_intensity']) == 106, 'Frozen Actual cohort changed')
    v59_forecast_hours = sum(r['forecast_eligible']=='true' for r in ref_n.values())
    v59_generation_hours = sum(r['generation_eligible']=='true' for r in ref_n.values())
    ensure((len(ref_n),v59_forecast_hours,v59_generation_hours)==(72,53,5), 'V59 context')
    relevant = [r for r in ref_cov if r['relation']=='weather_carbon' and r['window']=='FULL_ENVELOPE']
    for r in relevant:
        expected = 0 if r['basis']=='NESO_ACTUAL_ESTIMATE' else (52 if r['metric']=='sunshine' else 53)
        ensure(int(r['paired'])==expected and int(r['expected'])==72, 'V59 preserved pair counts')
    ensure(len(relevant)==18,'V59 FULL coverage set')
    weather = {(r['location_id'],r['valid_at']):r for r in typed['weather_hourly'] if r['source_id']==om}
    gen = [r for r in typed['generation_mix'] if r['source_id']==neso]
    national, city_rows, fuel_details, pairs = [],[],[],[]
    for h in HOURS:
        actuals = [r for r in half_hours if h<=r['start_utc']<h+HOUR]
        actual = sum(r['actual_gco2_kwh'] for r in actuals)/2
        h_ids = [r['response_index'] for r in actuals]
        orig_forecast = sum(r['j02_earlier_forecast'] for r in actuals)/2
        late_fc = sum(r['later_response_forecast'] for r in actuals)/Decimal(2)
        carb = [r for r in typed['carbon_intensity'] if r['source_id']==neso and
                r['period_start']<h+HOUR and r['period_end']>h]
        carb.sort(key=lambda r:r['period_start'])
        ensure([(r['period_start'],r['period_end']) for r in carb]==[(h,h+HALF),(h+HALF,h+HOUR)]
               and all(r['forecast_value'] is not None and r['actual_value'] is None for r in carb),
               'Snapshot exact Carbon slots')
        for raw_c2, c in zip(actuals,carb,strict=True):
            raw_c2.update(snapshot_forecast_gco2_kwh=c['forecast_value'],
                          snapshot_actual_gco2_kwh=c['actual_value'],snapshot_intensity_id=c['intensity_id'],
                          snapshot_carbon_stored_write_utc=c['last_collected_at'])
        ensure(all(c in direct['carbon_intensity'] for c in carb), 'Direct Carbon row match')
        # Independent direct-provider interval weighting, without using the selected row values above.
        body_file = base / 'supplement/Stage_C2_Supplemental_Actual_v01/RESPONSE.body'
        two = [r for r in json_read(body_file)['data'] if h<=utc(r['from'])<h+HOUR]
        hourly_weighted = sum(Fraction(r['intensity']['actual']) *
                              duration_fraction(utc(r['to'])-utc(r['from'])) for r in two) / 3600
        ensure(len(two)==2 and Fraction(actual)==hourly_weighted, 'Independent hourly Actual weights')
        forecast = sum(c['forecast_value'] for c in carb)/2
        gr, full = mix(h,gen,fuels)
        check_mix(h,gr,direct['generation_mix'],fuels,neso)
        fuel_details.extend(gr)
        ensure(full and len(actuals)==2, 'Target hour eligibility')
        share = {r['fuel_code']:r for r in gr}
        mix_total = sum(r['share_pct'] for r in gr)
        for r in gr:
            check=ref_g[h,r['fuel_code']]
            ensure(Decimal(check['share_pct'])==r['share_pct'] and
                   [int(v) for v in json.loads(check['generation_ids'])]==r['row_ids']
                   and check['eligible_fuel_hour']=='true', 'V59 fuel row')
        n = ref_n[h]
        ensure(forecast==Decimal(n['forecast_gco2_kwh']) and n['actual_gco2_kwh']==r'\N'
               and n['generation_eligible']=='true' and mix_total==Decimal(n['generation_sum_pct'])
               and Decimal(n['wind_share_pct'])==share['wind']['share_pct']
               and Decimal(n['solar_share_pct'])==share['solar']['share_pct'], 'V59 national row')
        national.append(dict(hour_utc=h,end_exclusive_utc=h+HOUR,actual_basis='C2_LATER_NESO_ESTIMATE',
                             actual_gco2_kwh=actual,c2_indexes=h_ids,c2_body_sha256=checked_c2['body_sha256'],
                             c2_retrieval_utc=utc(checked_c2['retrieval_utc']),j02_earlier_forecast=orig_forecast,
                             snapshot_forecast=forecast,later_response_forecast_excluded=late_fc,
                             snapshot_carbon_ids=[r['intensity_id'] for r in carb],snapshot_actual_gco2_kwh=None,
                             complete_nine_fuel_mix=full,mix_total_pct=mix_total,sum_warning=abs(mix_total-100)>1,
                             wind_pct=share['wind']['share_pct'],wind_ids=share['wind']['row_ids'],
                             solar_pct=share['solar']['share_pct'],solar_ids=share['solar']['row_ids']))
        def pair(relation, city, metric, value, unit, trace, okay, reason):
            pp = dict(pair_id=f'{relation}|{city}|{metric}|{stamp(h)}',relation=relation,city=city,metric=metric,
                      hour_utc=h, end_exclusive_utc=h+HOUR,x=value,x_unit=unit,x_trace_ids=trace,
                      y=actual,y_unit='gCO2/kWh',y_basis='C2_LATER_NESO_ESTIMATE',c2_indexes=h_ids,
                      c2_body_sha256=checked_c2['body_sha256'],eligible=okay,eligibility_reason=reason)
            pairs.append(pp)
        for fuel in ('wind','solar'):
            pair('generation_actual','NATIONAL',fuel+'_share',share[fuel]['share_pct'],'%',share[fuel]['row_ids'],
                 full,'ELIGIBLE' if full else 'INCOMPLETE_MIX')
        for city in CITIES:
            location = cities[city]
            w, s = weather.get((location,h)), weather.get((location,h+HOUR))
            ensure(w in direct['weather_hourly'] and s in direct['weather_hourly'], 'Independent direct city rows')
            refrow=ref_w[h,city]
            values = (w['wind_speed_80m'],w['wind_speed_180m'],s['sunshine_duration_seconds'])
            ensure([Decimal(refrow[k]) for k in ('wind80','wind180','sunshine')]==list(values)
                   and int(refrow['wind_weather_id'])==w['weather_id'] and int(refrow['sunshine_weather_id'])==s['weather_id']
                   and utc(refrow['wind_stored_write_utc'])==w['last_collected_at']
                   and utc(refrow['sunshine_stored_write_utc'])==s['last_collected_at'], 'V59 city trace')
            city_rows.append(dict(hour_utc=h,city=city,location_id=location,weather_source_id=om,
                                  actual_gco2_kwh=actual,actual_basis='C2_LATER_NESO_ESTIMATE',
                                  wind80_kmh=values[0],wind180_kmh=values[1],sunshine_seconds=values[2],
                                  wind_h_valid_utc=w['valid_at'],wind_h_id=w['weather_id'],
                                  wind_h_stored_write_utc=w['last_collected_at'],
                                  sunshine_h_plus_one_valid_utc=s['valid_at'],sunshine_h_plus_one_id=s['weather_id'],
                                  sunshine_h_plus_one_stored_write_utc=s['last_collected_at'],c2_indexes=h_ids))
            for idx, (metric, val) in enumerate(zip(('wind80','wind180','sunshine'),values)):
                pair('weather_actual',city,metric,val,'km/h' if idx<2 else 's',
                     [w['weather_id'] if idx<2 else s['weather_id']],val is not None,
                     'ELIGIBLE' if val is not None else 'STORED_WEATHER_NULL')
    ensure({key:digest(root/key) for key in before}==before and digest(root/'manifest.json')==MANIFEST,
           'Snapshot changed during read')
    ensure(len(national)==2 and len(city_rows)==6 and len(pairs)==22
           and len({r['pair_id'] for r in pairs})==22, 'Output grids')
    eligible = [p for p in pairs if p['eligible']]
    groups=defaultdict(list)
    for p in pairs:
        groups[p['relation'],p['city'],p['metric']].append(p)
    coverage, changes = [],[]
    for (relation,city,metric), group in sorted(groups.items()):
        usable = sorted((p for p in group if p['eligible']),key=lambda p:p['hour_utc'])
        coverage.append(dict(relation=relation,city=city,metric=metric,candidate_hours=len(group),
                             eligible=len(usable),unique_gb_hours=len({p['hour_utc'] for p in usable}),
                             reference_calendar_hours=len(ref_n), reference_forecast_hours=v59_forecast_hours,
                             reference_complete_generation_hours=v59_generation_hours,
                             reason_counts={reason:sum(x['eligibility_reason']==reason for x in group)
                                            for reason in sorted({p['eligibility_reason'] for p in group})}))
        if len(usable)==2:
            a,b=usable
            dx,dy=b['x']-a['x'],b['y']-a['y']
            changes.append(dict(relation=relation,city=city,metric=metric,first_pair=a['pair_id'],
                                second_pair=b['pair_id'],x_before=a['x'],x_after=b['x'],x_change=dx,
                                x_delta_unit='percentage points' if a['x_unit']=='%' else a['x_unit'],
                                actual_before=a['y'],actual_after=b['y'],actual_change_gco2_kwh=dy,
                                direction='TIED_X' if dx==0 else 'SAME' if dx*dy>0 else 'OPPOSITE'))
    ensure(len(eligible)==22 and len(coverage)==len(changes)==11, 'Two-hour complete overlay')
    for table, items in [('c2_selected_half_hours',half_hours),('c2_excluded_boundary',excluded),
                         ('o08_national_hourly',national),('o08_city_hourly',city_rows),
                         ('o08_generation_fuel_hours',fuel_details),('o08_pair_candidates',pairs),
                         ('o08_eligible_pairs',eligible),('o08_coverage',coverage),('o08_transitions',changes)]:
        csv_write(out,table,items)
    json_write(out,'01_actual_overlay_check',dict(status='PASS',c2=checked_c2,parquet_digests_before_after=before,
                                               logical_sha256=LOGICAL,parquet_files=10,typed_rows=369,
                                               national_hours=2,city_hours=6,pair_rows=22,
                                               generation_fuel_hours=18,original_v59_actual_nonnull=actual_stored,
                                               crosscheck_v59_and_direct_typed='PASS',transition_groups=11,
                                               hourly_actual_from_c2=[str(r['actual_gco2_kwh']) for r in national],
                                               instruction_conflict=dict(hour=stamp(START), supplied='228.5',
                                                                         verified=str(national[0]['actual_gco2_kwh']),
                                                                         arithmetic='(230 + 226) / 2 = 228')))
