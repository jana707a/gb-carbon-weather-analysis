# Day 5 architecture

```mermaid
flowchart TB
    subgraph SOURCES["Public source services"]
      NESO["NESO Carbon and Generation APIs"]
      OM["Open-Meteo forecast API"]
    end
    subgraph OPERATOR["Windows host"]
      CLOCK["Historical I03 fixed UTC schedule and guard"]
      DEMO["Separate supervised UTC demo profile, with its own rehearsal deployment"]
      VIEWER["Browser"]
      EXPORT["Bounded read-only export and typed reconciliation"]
    end
    subgraph WORKER["Collector container — stopped for reproduction"]
      C["Carbon task"]
      G["Generation task"]
      W["Weather task"]
      V["Nested JSON, UTC alignment, Pandera and semantic validation"]
      C -->|eligible continuation| G
      G -->|eligible continuation| W
      C --> V
      G --> V
      W --> V
      C -.->|failed prerequisite| SKIP["Record downstream skips"]
      G -.->|failed prerequisite| SKIP
    end
    subgraph SERVING["Docker serving stack"]
      subgraph PG["PostgreSQL 18.7 container — backend only, no published port"]
        subgraph PROJECT["Project database"]
          FACT["Facts and forecast snapshots"]
          Q["Restricted quarantine payloads"]
          OPS["Validated operational outcomes, attempts and policy"]
          L["Restricted receipts and column origins"]
          SAFE["Approved BI views and fact access"]
          FACT --> SAFE
          OPS -->|approved outcome and freshness projections| SAFE
        end
        APPDB["Separate persistent Metabase application database"]
      end
      BACK["Internal backend bridge"]
      subgraph MB["Metabase OSS v0.65.7 container"]
        BOARD["Dashboard: 18 cards and 3 filters"]
      end
      FRONT["Dedicated frontend bridge: loopback 5305 only"]
      BOARD --- FRONT
      BOARD --- BACK
      BACK -->|gbcw_day5_bi| SAFE
      BACK -->|gbcw_day5_mb_app| APPDB
    end
    CLOCK --> C
    DEMO -.->|separately approved isolated copy only| C
    NESO --> C
    NESO --> G
    OM --> W
    V -->|gbcw_day5_collector, accepted| FACT
    V -->|gbcw_day5_collector, rejected| Q
    SKIP --> OPS
    FACT -->|committed bindings| L
    FRONT --> VIEWER
    SAFE -->|restricted read| EXPORT
    EXPORT --> PARQUET["Derived Parquet: dataset and UTC date"]
```

The scheduled collector is separate from normal dashboard use. Quarantine payloads have no analytical serving path. Operational views project allowlisted execution, coverage and freshness state from separate metadata, rather than exposing private payloads. The accepted sequence is Carbon, Generation, then Weather, with a recorded skip for downstream tasks when a prerequisite fails. Generation can be NOT_DUE. Each dataset retains its own outcome. Reproduction installs saved serving state and keeps collection stopped. The separate [demo profile](../../../deploy/demo/README.md) reuses approved ingestion in an isolated deployment with a new cutover, dispatch limits and committed readback. The historical I03 controller and V07 slots remain historical.

The privileged bootstrap role is used for installation. The restricted collector writes through approved interfaces. The BI identity reads project facts and permitted serving views. The app identity persists Metabase state in its own database. Export uses bounded read-only access to committed fact data. Parquet is derived storage; dashboard queries use PostgreSQL. The academic comparator used a separate internal scratch bridge and disposable copies.

Generation applies a nine-fuel completeness gate before Fuel filtering. Wind aligns at H and sunshine uses H+1 for H. Carbon Actual means require three complete UTC hours. V07 separates due coverage, run outcomes and observation freshness. See [the ERD](ERD.md), [access policy](../../../deploy/day5/access.sql), [collector execution](../../../ingest_data.py), [dashboard SQL](../../../analytics/day5/v01/README.md), and [storage documentation](../../../tools/academic_storage/README.md).
