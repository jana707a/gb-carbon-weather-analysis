"""Render the review-only requirement and decision crosswalk with source digests."""
from argparse import ArgumentParser
from pathlib import Path

from common import csv_write, digest
from assemble_evidence import ROOTS

def produce(base,out):
    ref='input/reference/'
    orig=ref+'Original_Course_Project_Requirements.txt'
    prop=ref+'Project_Definition_and_Data_Sources_v01.md'
    report=ref+'V06_Original_Blackboard_Report_Rubric.pdf'
    pres=ref+'V06_Original_Blackboard_Presentation_Rubric.pdf'
    oral=ref+'كلام-زياده-من-الدكتور-قال-شفهي-عن-المشروع-والتقرير-والعرض-مهم.txt'
    goals='prefreeze/team/Day5_Original_Goals_and_Milestone_Verification_v02.md'
    o8='O08_Actual_Supplement_Method_and_Results.md'
    r3='R3_Three_Anomalies_Evidence_Dossier.md'
    o9='O09_C2_Verification.md'
    use='I03_API_Usage_Verification.md'
    def line(f,n):
        return (base/f).read_text(encoding='utf-8-sig').splitlines()[n-1]
    data=[]
    def add(key, source, locator, exact, before, evidence, recommended, limit):
        area,member=source.split('/',1)
        prefix=ROOTS[area]
        data.append(dict(requirement=key,original_artifact=(prefix+'::' if prefix else '')+member,
                         locator=locator, exact_requirement=exact, input_sha256=digest(base/source),
                         historical_status=before,new_evidence='; '.join(evidence),
                         evidence_sha256='; '.join(digest(out/f) for f in evidence),
                         scoped_recommendation=recommended,unresolved_limit=limit,review_decision='PENDING'))
    add('O08 proposal',prop,'§1 L27, original proposal reproduced',
        'We want to present these data in an easy-to-understand way and explore whether changes in weather are associated with changes in electricity generation and carbon intensity.',
        'O08 PARTIAL in earlier goal register; V59 scoped Forecast work complete',
        [o8,'data/o08_transitions.csv'],'Recognise direct scoped Forecast and Actual descriptive work; retain PARTIAL for broader coverage',
        'Two Actual hours, one shared national change. Original objective is exploratory and adds no formal correlation prerequisite.')
    add('O08 historical scope',goals,'L46',line(goals,46),'PARTIAL historical',
        [o8,'data/o08_coverage.csv'],'Record supplemental cohort alongside unchanged V59',
        'Two of five complete Generation hours. No independent national observations arise from city repeats.')
    add('O09 proposal',prop,'§1 L35, original proposal reproduced',
        'We will also compare available forecast values with observed data for the period supported by the data source.',
        'Original 0/4 UNMET; C2 retains descriptive role',[o9,'data/c2_selected_half_hours.csv'],
        'Recognise C2 as separate scoped comparison against later NESO metered-generation estimates',
        'Original 0/4 stays UNMET. No all-candidate selection recreation or general accuracy evidence.')
    add('O09 original key',goals,'L47',line(goals,47),'UNMET, method implemented',[o9],
        'Preserve Original O09, C2 and synthetic A14 as separate evidence',
        '576 candidates and independent historical E3 DB export unavailable.')
    add('Step 1 provenance',orig,'L5, original written Steps','Moreover, if your team selects a live public API or stream (such as a WebSocket feed, Server-Sent Events stream, or REST endpoint), you must containerize your producer/collector service and document the source\'s data generation mechanics, update frequency, rate limits, and data provenance issues.',
        'Prior scoped source and licence accounting',[r3,use],
        'Add verified source and operational records to later academic documentation',
        'Provider-wide and all-period use, project release licence and assessed delivery remain separate.')
    add('Step 3 fair-use',orig,'L9, original written Steps',line(orig,9),
        'I03 accepted in retained operational scope; V58 full ledger was missing',[use,'data/i03_rolling_windows.csv'],
        'Use time-basis-labelled I03 counts alongside retained terms','No shared application/IP counter or provider usage history.')
    add('Step 4',orig,'L11, original written Steps',line(orig,11),'Historical implementation and validation scopes preserved',
        [r3,o8,'evidence/FINAL_CORRECTION_EXCERPTS.md'],'Use exact UTC grain, rule, missingness and enforcement evidence',
        'Offline O08 is a bounded analytical transformation. Prior pipeline and operational evidence continue to apply.')
    add('Step 5',orig,'L17, original written BI branch',line(orig,17),'Existing serving cards retained; AC04 PARTIAL with F01',
        [o8],'Use verified table for later analytical explanation','Supplement does not re-evaluate live serving, filters, interactivity or cache.')
    add('Step 6',orig,'L19, original written Steps',line(orig,19),'Report intentionally deferred',
        [r3,use,'Input_and_Evidence_Index.csv'],'Retain source pointers and calculations for later report formats',
        'Report, ERD/design integration, code appendix and source-access verification remain in delivery work.')
    add('Instructor report clarifier',ref+'تقرير.txt','L8, written appendix clarification',line(ref+'تقرير.txt',8),
        'Complete appendix later',[r3,'evidence/FINAL_CORRECTION_EXCERPTS.md'],
        'Retain these extracts and full frozen source pointers',
        'Written requirement for complete code and reproducible repository remains. Apply the oral clarification during report integration.')
    add('Instructor quality clarification',oral,'First segment L11, supplied instructor transcription',line(oral,11),
        'Prior R3 review and fixture kept',[r3,o9],'Show actual NULL/missing distinctions and typed rejection as scoped evidence',
        'Current analysis adds no live demonstration.')
    add('Instructor presentation clarification',ref+'برزنتيشن.txt','L1, supplied detailed written requirement',line(ref+'برزنتيشن.txt',1),
        'Assessed presentation and live demo remain pending',[o8,use],'Use concise tables in later preparation only',
        'Team-wide presentation, live demo and Q&A remain separate.')
    add('R2',report,'p. 1 Excellent, Data Transformation',
        'Implements ETL/ELT pipelines combining Python analytical SQL; cleanly handles nested JSON unpacking, multi-source enrichment joins, upsert deduplication, and window aggregations.',
        'Prior R2 accepted execution scopes preserved',[o8,r3],'Add reproducible cross-source joins, timing and weighted sums',
        'Offline work is a supplement to production ETL, idempotence and historical execution proofs.')
    add('R3',report,'p. 2 Excellent, Data Quality, Provenance Analysis & Validation Methods',
        'Diagnoses at least 3 real source provenance/quality anomalies; enforces automated schemas.',
        'A and B retained; C originally assessor-dependent and now provisionally supported by Joori',
        [r3,'data/r3_c_spatial_provenance.csv'],'Propose Case C as one historical project-side spatial provenance issue; cite B-R2 separately',
        'No Open-Meteo fault, historical backfill or third upstream fault claim. Final classification pending.')
    add('R4',report,'pp. 2–3 Excellent, Serving Layer Execution',
        'Automates retries and task dependencies; captures full job, and dataset/column; delivers a high-impact serving application.',
        'Prior I03 and serving decisions kept within original scopes',[use,'evidence/FINAL_CORRECTION_EXCERPTS.md'],
        'Use reconciled attempts and receipt summaries with frozen implementation evidence',
        'Protected full receipts, exact historical SQL bytes and separate live-serving evidence differ in scope.')
    add('R6',report,'p. 4 Excellent, engineering report',
        'Constructs an engineering report with clear architectural diagrams, justified design trade-offs, and complete citations.',
        'Report and appendix work deferred',[r3,o8,'Input_and_Evidence_Index.csv'],
        'Use exact, traceable reference evidence in eventual report review',
        'Report and architecture diagrams have not been drafted for this task.')
    add('P4',pres,'p. 2 Excellent, serving',
        'Demonstrates a responsive, domain-rich serving layer that translates data into actionable engineering insights with validation.',
        'Historical dashboard scope and AC04/F01 preserved',[o8,'data/o08_national_hourly.csv'],
        'Validated evidence for interpreting results in later serving presentation',
        'Evidence neither measures dashboard responsiveness nor substitutes live demo.')
    add('P5',pres,'p. 3 Excellent, Goal Establishment, Task Planning & Objective Verification',
        "presents the team's engineering roadmap, risk mitigation log (e.g., how upstream API throttling or Docker integration blockers were resolved), and quantitative verification that 100% of established goals were met.",
        'O08 PARTIAL and Original O09 UNMET unchanged; prior project ledger preserved',[o8,o9,use],
        'Quantify the exact scoped results and blockers using original goal wording',
        'No 100% goal or grade claim, and no road map or assessed presentation approval.')
    add('Contribution and assessor access',orig,'L21, all-member presentation/ready for questions',line(orig,21),
        'J11/v03 review and assessor access remain pending',['Contribution_Activity_Record.md'],
        'Record only this actual activity for later contribution confirmation',
        'V58 291-row register, Rital ten-group figures, assessor access, signatures and V60 remain separate.')
    csv_write(out,'Decision_and_Rubric_Crosswalk',data)

if __name__=='__main__':
    args=ArgumentParser(description=__doc__)
    args.add_argument('prepared',type=Path)
    args.add_argument('review_directory',type=Path)
    a=args.parse_args()
    produce(a.prepared,a.review_directory)
