"""Copy selected private evidence byte-for-byte and index proof locators."""
from argparse import ArgumentParser
from pathlib import Path

from common import csv_write, digest, ensure, rows

PREFREEZE='reference/Jana_Report_Writing_PreFreeze_v03_Team_Sharing.zip'
HANDOFF='reference/Jana_Final_Technical_Handoff_20261209(1).zip'
SUPPLEMENT='reference/Jana_C2_I03_Supplemental_Evidence_v01.zip'
V59='reference/O08_Offline_Analysis_Review_V59.zip'
V58='reference/Final_Excellent_Gap_Review_V58.zip'
D14='historical/D14_JR1_Quality_Provenance_Jana_v01.zip'
HISTORY='historical/Jana_Day1_to_4_Remediation_Reference_Package_v01.zip'
ROOTS={'input':'','prefreeze':PREFREEZE,'technical':HANDOFF,'frozen':HANDOFF+'::source/Day5_Verified_Source.zip',
       'supplement':SUPPLEMENT,'o08':V59,'v58':V58,'d14':D14,'remediation':HISTORY}
C2='supplement/Stage_C2_Supplemental_Actual_v01/'
HIST='remediation/evidence/provenance/'

def assemble(base,out):
    evidence=out/'evidence'
    evidence.mkdir(exist_ok=True)
    table=[]
    def add(relative, locator, scope, classification='RETAINED_ARTIFACT', include=False, code_id=None):
        area,member=relative.split('/',1)
        prefix=ROOTS[area]
        p=base/relative
        copied=None
        if include:
            target=evidence/(code_id or p.name)
            target.write_bytes(p.read_bytes())
            ensure(digest(p)==digest(target), 'Extract copy identity')
            copied=target.relative_to(out).as_posix()
        table.append(dict(archive_path=(prefix+'::' if prefix else '')+member,locator=locator,
                          scope=scope,kind=classification,source_sha256=digest(p),source_bytes=p.stat().st_size,
                          delivered_member=copied,delivered_sha256=digest(out/copied) if copied else None))
    for r in rows(base/'input/INPUT_SOURCE_INDEX.csv'):
        add('input/'+r['archive_path'],'archive member and original source locator in supplied INPUT_SOURCE_INDEX.csv',r['source_locator'])
    for member,locator,scope,copy in [
        ('RESPONSE.body','data[0] excluded; data[1]–data[4] eligible','original 575-byte C2 capture',True),
        ('RESPONSE_METADATA.json','$, observed retrieval/status/content-length','original C2 response metadata',True),
        ('CAPTURE_COMPLETE.json','$, body_bytes/body_sha256','recorded completion',False),
        ('REQUEST_INTENT.json','$, GET and budget','route and exact request scope',False),
        ('DISPATCH_STARTED.json','$, request_utc/attempt','historical dispatch marker',False),
        ('REQUEST_ACCOUNTING.json','$, wire accounting and reported capture','one allowed/recorded comparison request',False),
        ('ORIGINAL_J02_READBACK.json','$, cutoff, forecasts, selection time and I03 digest','retained original J02 winning-value readback',True),
        ('VALIDATION.json','$.boundary_touch_rows, row counts','exact left-touch exclusion',False),
        ('PAIRED_INPUTS.tsv','rows 2–5, response_index 1–4','prior scoped comparison',False),
        ('NUMERICAL_VERIFICATION.json','$, MAE/bias sums','retained recomputation cross-check',False),
        ('SHA256SUMS.txt','12 exact member entries','original C2 manifest',False),
    ]:
        add(C2+member,locator,scope,include=copy)
    i='supplement/I03/'
    add('supplement/START_HERE.md','Contents and scope; Offline verification','supplement retained scope guarantees')
    add(i+'Day5_I03_Final_Acceptance_Review_v01.md','L7–63 and L79; E1–E4 and slot SHA table','original review and prior E3/selection assertions')
    add(i+'E1/status.log','timestamps; six acceptances and stop','original host status log independently anchored')
    add(i+'E1/runner.claimed.json','$.utc','recorded runner claim; consistency only')
    add(i+'E1_E2/state/attempts.jsonl','lines 1–58 and attempt arrays','original ledger anchored in report')
    for slot in range(1,7):
        add(i+f'E2/slot-{slot}.evidence.json','ledger/attempts/receipts/outcomes/coverage', 'original slot digest matched report')
        add(i+f'E1/slot-{slot}.host-dispatch.json','$.utc','host start consistency; supplemental manifest only')
        for suffix in ('claimed','accepted'):
            add(i+f'E1_E2/state/slot-{slot}.{suffix}.json','root UTC/slot or gate/slot','state consistency; supplemental manifest only')
    for pq in sorted((base/'technical/operator-kit/day5-snapshot-v01').rglob('*')):
        if pq.is_file():
            add(pq.relative_to(base).as_posix(),'manifest and exact source date/entity key','immutable typed evidence')
    for k in ('national_hourly','city_hourly','generation_hour_fuel','pair_coverage'):
        add('o08/data/'+k+'.csv','2026-12-03T11:00:00Z, 12:00:00Z or FULL_ENVELOPE as appropriate','prior V59 cross-check')
    for k in ('O08_Method_and_Results.md','verification_summary.json'):
        add('o08/'+k,'cohort, results and verification','prior V59 scope')
    for p in sorted((base/'supplement/E4_release_SQL_reference').rglob('*.sql')):
        add(p.relative_to(base).as_posix(),'entire file','E4 copy compared to frozen')
        add('frozen/'+p.relative_to(base/'supplement/E4_release_SQL_reference').as_posix(),'entire file','frozen counterpart')
    for k in ('Day3_Stored_generation.json','Day3_Stored_generation_mix_sample.csv',
              'generation_2026-11-23_1600_1700_UTC_raw.json','Request-Provenance.json'):
        add(HIST+k,'EV01/02/03/04; exact half-hour and validity grid','authenticated only to archive and retained digest scope',include=True)
    for k in ('Fuel-Comparison.csv','Reproducible_Case_Summary.md'):
        add(HIST+k,'case A and B','historical comparison context')
    add('remediation/regression/generation_2026-11-23_1400_1700_UTC_raw.json','data range; EV06, exact 16:00 same-key values','second later capture')
    add('remediation/evidence/I2_Historical_Generation_Handover_Extract.md','§B coverage and subsequent scoped smoke','retained corroboration; no rerun')
    rd='d14/J-R1_Quality_Provenance/'
    add(rd+'Evidence/verify_apis.baseline.txt','L21–35 and L42–46,73','EV26 configured request and parsed serialization',include=True)
    add(rd+'Evidence/Evidence_Inventory.csv','EV01–11, EV23–26','original record of evidence digest and scope')
    add(rd+'Data_Quality_and_Provenance_Report.md','case A–C and scope boundaries','historical diagnosis')
    for city in ('london','manchester','edinburgh'):
        add(f'd14/Additional_Historical_Evidence/weather_{city}_48h.json','$.latitude/longitude/hourly',
            'EV23–25 original archived parsed Weather payload',include=True)
    add('remediation/technical/schema.sql','L95–98','historical location seeds')
    add('remediation/technical/ingest_data.py','L716–729','historical seed read and request')
    add('prefreeze/source/verify_apis.py','request parameters and parsed write','byte-equivalent probe source')
    add('prefreeze/review/RT04/Stage_B_R2_NATIVE_QUARANTINE.json','$.scope and $.committed_quarantine',
        'retained bounded synthetic evidence, no raw private IDs copied')
    add('technical/evidence/FINAL_TECHNICAL_CLOSURE.md','L3–5','preserved integration disposition')
    add('technical/evidence/PUBLICATION_VERIFICATION.json','release identity','retained publication readback')
    add('v58/R3_Independent_Review.md','Cases A–C and Correction trace','prior boundaries')
    add('v58/O09_Independent_Review.md','Original/C2 and synthetic A14 scope','prior boundaries')
    add('v58/API_and_Licensing_Audit.md','dated terms and previous I03 evidence availability','retained official references, no fresh web check')
    add('prefreeze/team/Day5_Original_Goals_and_Milestone_Verification_v02.md','L46–47, O08 and O09','historical goal register')
    add('prefreeze/academic/Day5_Shared_Data_Contract_v01.md','L20–28','accepted grid/key/gate contract')
    add('v58/Master_Excellent_Gap_Register.csv','prior register; preserve all 291 rows','unchanged historical review')

    for path, locator in [
        ('tools/academic_storage/verify.py','verified_snapshot: manifest, typed values and logical hashes'),
        ('tools/academic_storage/model.py','SPECS, canonical digest and typed constraints'),
        ('tools/academic_storage/parquet_store.py','read_tables and manifest validation'),
        ('analytics/day5/v01/sql/jana/D5-J-V01_carbon.sql','L28–101, exact Carbon slots'),
        ('analytics/day5/v01/sql/jana/D5-J-V01_carbon_generation.sql','national Carbon/Generation completeness and projections'),
        ('analytics/day5/v01/sql/rital/D5-T-V03_wind.sql','wind at H separate heights'),
        ('analytics/day5/v01/sql/rital/D5-T-V04_sunshine.sql','L59–82, sunshine H+1 and zeros'),
        ('requirements.lock','Pandera version and B-R2 lock digest'),
        ('docs/release/day5-v01/SOURCES.md','L10–12 provider routes, meanings and notices'),
        ('docs/release/day5-v01/WEATHER_ATTRIBUTION.md','L14 adjacent attribution'),
    ]:
        add('frozen/'+path,locator,'frozen release applied rules and reference identity','FROZEN_SOURCE')
    code = [
        ('frozen/schema.sql',95,98),
        ('frozen/ingest_data.py',99,106),
        ('frozen/ingest_data.py',132,215),
        ('frozen/ingest_data.py',379,425),
        ('frozen/ingest_data.py',434,456),
        ('frozen/ingest_data.py',461,482),
        ('frozen/ingest_data.py',539,588),
        ('frozen/migrations/006_generation_weather_lineage.sql',278,302),
        ('frozen/migrations/006_generation_weather_lineage.sql',407,447),
        ('frozen/validation_schemas.py',26,85),
        ('frozen/validation_schemas.py',93,105),
        ('frozen/fetch_retry.py',12,16),
        ('frozen/fetch_retry.py',48,86),
        ('frozen/ingestion_metadata.py',124,129),
        ('frozen/ingestion_metadata.py',270,273),
        ('frozen/analytics/day5/v01/sql/reema/D5-R-V02_generation.sql',320,374),
        ('frozen/tools/academic_storage/WEATHER_PROVENANCE.md',1,29),
    ]
    intro='# Frozen correction and control excerpts\n\nSelected lines are copied exactly except the surrounding Markdown framing. Source SHA-256 covers the entire frozen file. This is static implementation evidence. No source file was run to exercise the behaviour below.\n'
    excerpts=[intro]
    for path,lo,hi in code:
        p=base/path
        text=p.read_text(encoding='utf-8-sig').splitlines()
        ensure(len(text)>=hi, f'Short source extract {path}')
        loc=f'L{lo}–{hi}'
        add(path,loc,'frozen static correction excerpt','FROZEN_SOURCE')
        body='\n'.join(text[lo-1:hi])
        from hashlib import sha256
        excerpt_hash=sha256((body+'\n').encode('utf-8')).hexdigest()
        excerpts.append(f'\n## `{path.removeprefix("frozen/")}` {loc}\n\nSource SHA-256 `{digest(p)}`. UTF-8 excerpt with trailing LF SHA-256 `{excerpt_hash}`.\n\n```text\n{body}\n```\n')
    (evidence/'FINAL_CORRECTION_EXCERPTS.md').write_text(''.join(excerpts),encoding='utf-8')
    for p in sorted((out/'data').glob('*.csv')):
        table.append(dict(archive_path=p.relative_to(out).as_posix(),locator='CSV keys in data/DATA_DICTIONARY.md',
                          scope='new deterministic review evidence',kind='DERIVED_OUTPUT',source_sha256=None,source_bytes=None,
                          delivered_member=p.relative_to(out).as_posix(),delivered_sha256=digest(p)))
    p=evidence/'FINAL_CORRECTION_EXCERPTS.md'
    table.append(dict(archive_path='evidence/FINAL_CORRECTION_EXCERPTS.md',locator='source-line ranges above each block',
                      scope='review metadata and selected archived code',kind='DERIVED_EXTRACT',source_sha256=None,source_bytes=None,
                      delivered_member='evidence/FINAL_CORRECTION_EXCERPTS.md',delivered_sha256=digest(p)))
    for missing, locator, limit in [
        ('I03 E3 historical PostgreSQL snapshot and 576 forecast candidate rows','I03 report L79 and E3; Joori retained approval item 3',
         'Selection tie and original protected receipt recomputation unavailable'),
        ('Day3 Generation original Collector response for 2026-11-23 16:00 UTC','D14 J-R1 evidence report Case B',
         'Exact original request/receipt linkage and discrepancy mechanism unavailable'),
        ('Day1 Weather original HTTP capture/model/issue-vintage evidence','D14 EV23–26 inventory; parsed files retained',
         'Coordinate comparison available; transport times and revision impact unavailable'),
        ('Historical I03 executed E4 SQL byte set','I03 report E4; seven supplied release-reference copies',
         'Release byte equality only'),
    ]:
        table.append(dict(archive_path=missing,locator=locator,scope=limit,kind='UNAVAILABLE',
                          source_sha256=None,source_bytes=None,delivered_member=None,delivered_sha256=None))
    csv_write(out,'Input_and_Evidence_Index',table)

if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('prepared',type=Path)
    parser.add_argument('existing_separate_review_directory',type=Path)
    args=parser.parse_args()
    ensure(not args.existing_separate_review_directory.resolve().is_relative_to(args.prepared.resolve()),
           'Keep the review directory separate from the prepared inputs')
    assemble(args.prepared,args.existing_separate_review_directory)
