# J-R7 | Storage and Ingestion Performance

Great Britain Carbon Intensity and Weather Data Analysis

Documentation-only repository edition of the J-R7 v01 handoff accepted by Joori on 1 December 2026. This subset does not replace the original private handoff, change operational code, or authorize new measurements.

- [Technical report (editable Markdown)](01_Final_Technical_Report.md)
- [Contribution record](04_Contribution_Record.md)
- [Presentation summary](05_Presentation_Summary.md)
- `figures/`: original three charts, in PNG and vector PDF.
- `derived_data/`: response sizes, storage bookends, and aggregate B01 and SELECT statistics. All values are derived from the accepted handoff; no new measurements were performed.

The bounded live collection, single synthetic B01 transaction and synthetic A14 SELECT series are distinct workloads. They support descriptive observations and fixture correctness, not superiority, scalability or long-run stability. Academic comparison adequacy remains open for central review. Additional measurements remain deferred. The eight academic checkpoints, historical reconciliation, recovery review and final integration acceptance remain separately tracked; this repository edition does not close them.

Private evidence, operational control records, detailed evidence indices, per-attempt fingerprints and the original full ZIP are not published here. The original accepted package is preserved for authorized team review and the final course report and presentation.

Proposed repository location: `docs/jr7/`. Authorized branch: `jana/jr7-final-deliverable`. Review the documentation-only PR with Joori before merge.
