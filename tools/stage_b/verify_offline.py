"""Read-only Stage B source and retained-catalog checks."""

import argparse
import hashlib
import json
import re
from pathlib import Path


def check(condition, description):
    if not condition:
        raise ValueError(description)


def same_files(base, target, paths):
    for relative in paths:
        check((base / relative).read_bytes() == (target / relative).read_bytes(),
              f"protected source differs: {relative}")


def generator(base, target):
    path = "analytics/day5/v01/configure-metabase.ps1"
    original = (base / path).read_bytes()
    edited = (target / path).read_bytes()
    begin = b"# The question descriptions carry attribution"
    match = re.search(re.escape(begin) + rb".*?(?=\$baselineCount=\$cards.Count)", edited, re.S)
    check(match is not None and edited.count(begin) == 1, "expected one credit block")
    check(edited[:match.start()] + edited[match.end():] == original, "generator changed outside source credit")
    text = original.decode("utf-8")
    definitions = re.findall(r"(?m)^\s*@\{key='(V\d\d)';title='([^']+)';file='([^']+)'", text)
    affected = [title for key, title, _ in definitions
                if key in {"V03", "V04", "V05", "V06"} or (key, title) == ("V07", "Requested-window coverage")]
    check(len(definitions) == 18 and len(affected) == 9, "unexpected source credit selection")
    filters = re.findall(r"(?m)^\s*@\{id='(d5[a-z]+01)';name=", text)
    check(filters == ["d5date01", "d5city01", "d5fuel01"], "filter inventory mismatch")
    return {"saved_definitions": len(definitions), "filter_ids": filters, "credit_only": affected}


def schema(base, target, retained):
    files = ("schema.sql", *sorted(str(path.relative_to(base)).replace("\\", "/")
                                   for path in base.glob("migrations/00[1-6]_*.sql")),
             "deploy/day5/v07-serving-proposed.sql")
    same_files(base, target, files)
    check(len(files) == 8, "unexpected schema, migrations or serving inventory")
    operators = re.compile(r"(?m)--[^\n]*")
    sql = "\n".join(operators.sub("", (target / name).read_text(encoding="utf-8")) for name in files)
    table_count = len(re.findall(r"\bCREATE TABLE\s+[a-z_.]+", sql, flags=re.I))
    fk_count = len(re.findall(r"\bREFERENCES\s+(?:public|ingestion_meta|carbon_private|"
                              r"dataset_lineage_private)\.[a-z_]+\s*\(|"
                              r"\bREFERENCES\s+(?:data_sources|locations|fuel_types|carbon_intensity)\s*\(",
                              sql, flags=re.I))
    views = sorted(re.findall(r"\bCREATE\s+(?:OR REPLACE\s+)?VIEW\s+(ingestion_meta\.[a-z][a-z_0-9]*)", sql, flags=re.I))
    documented = (target / "docs/release/day5-v01/ERD.md").read_text(encoding="utf-8")
    fence = chr(96) * 3
    diagrams = re.findall(fence + r"mermaid\s*\n(.*?)" + fence, documented, re.S)
    diagram = "\n".join(diagrams)
    entities = re.findall(r"(?m)^  [A-Z_]+\s+\{", diagram)
    edges = re.findall(r"(?m)^  [A-Z_]+\s+[|o}{]{2}--[|o}{]{2}\s+[A-Z_]+\s+:", diagram)
    retained_counts = len(retained["PhysicalEntities"]), len(retained["PhysicalEdges"])
    check((table_count, fk_count) == retained_counts == (len(entities), len(edges)) == (21, 28),
          f"physical schema/ERD inventory disagrees: source {table_count}/{fk_count}, "
          f"retained {retained_counts}, docs {len(entities)}/{len(edges)}")
    check(len(views) == 6 and all(name.split(".")[1] in documented for name in views),
          "six schema views must appear in the ERD")
    return {"tables": table_count, "physical_fks": fk_count, "views": views}


def docs(root):
    paths = [
        "README.md", "docs/release/day5-v01/ARCHITECTURE.md", "docs/release/day5-v01/ERD.md",
        "docs/release/day5-v01/REPRODUCTION.md", "docs/release/day5-v01/SOURCES.md",
        "deploy/demo/README.md", "tools/stage_b/README.md",
    ]
    links = 0
    for name in paths:
        path = root / name
        content = path.read_text(encoding="utf-8")
        check(not re.search(r"(?i)[a-z]:[/\\]users[/\\]|appdata[/\\]|x-metabase-session", content),
              f"private host or authentication reference: {name}")
        for ref in re.findall(r"\]\(([^ )]+)\)", content):
            if ref.startswith(("https://", "#")):
                continue
            resolved = (path.parent / ref.split("#")[0]).resolve()
            check(resolved.is_relative_to(root) and resolved.exists(), f"invalid relative link: {name}: {ref}")
            links += 1
    architecture = (root / "docs/release/day5-v01/ARCHITECTURE.md").read_text(encoding="utf-8")
    check("Q --> SAFE" not in architecture and "OPS -->|" in architecture, "misleading quarantine arrow")
    return {"affected_documents": len(paths), "checked_relative_links": links}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("target", type=Path)
    parser.add_argument("canonical", type=Path)
    parser.add_argument("retained_erd", type=Path)
    args = parser.parse_args()
    target = args.target.resolve()
    protected = [
        "Dockerfile", "requirements.lock", "ingest_data.py", "run_hourly.py",
        "validation_schemas.py", "ingestion_metadata.py", "fetch_retry.py",
        "deploy/day5/collect-control.ps1", "deploy/day5/collect-window.py", "deploy/day5/collect-readback.sql",
        "deploy/day5/access.sql", "compose.day5.yaml",
    ]
    protected.extend(str(path.relative_to(args.canonical)) for pattern in (
        "analytics/day5/v01/sql/**/*.sql", "analytics/day5/v01/serving/*.sql", "tools/academic_storage/*"
    ) for path in args.canonical.glob(pattern) if path.is_file())
    same_files(args.canonical, target, protected)
    count = 0
    for directory in ("deploy/demo", "tools/stage_b"):
        for path in (target / directory).glob("*.py"):
            compile(path.read_bytes(), str(path.relative_to(target)), "exec")
            count += 1
    erd = args.retained_erd.read_bytes()
    check(hashlib.sha256((args.canonical / "docs/release/day5-v01/ERD.md").read_bytes()).hexdigest() ==
          json.loads(erd)["FrozenERDSha256"], "retained catalog evidence references a different frozen ERD")
    print(json.dumps({
        "protected_files_checked": len(protected), "python_modules_parsed": count,
        "dashboard": generator(args.canonical, target), "schema": schema(args.canonical, target, json.loads(erd)),
        "documentation": docs(target),
    }, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
