"""Check Mermaid entities and physical relationships against retained M42 evidence."""

import argparse
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

PINS = {
    "catalog-readback.json": "66b572a1f19d33a124dcb60a09f07705550cfe6fe347716ca795f41efb047ab7",
    "catalog-details.json": "2c0823e1cff8631b1ac1ebdaa4d774ba2989fc7991c94029a8a4a546450ac036",
}
EXPECTED_VIEWS = {
    "ingestion_meta.run_lineage", "ingestion_meta.dataset_freshness", "ingestion_meta.carbon_operation_audit",
    "ingestion_meta.carbon_field_freshness", "ingestion_meta.serving_input_origins",
    "ingestion_meta.day5_v07_cycle_status",
}
PREFIXES = {"ingestion_meta": "META_", "carbon_private": "CARBON_", "dataset_lineage_private": "DATASET_", "public": ""}
TYPES = {"timestamptz": "timestamp with time zone"}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def columns(text):
    return tuple(name.strip() for name in text.split(","))


def alias(relation):
    schema, table = relation.split(".")
    return PREFIXES[schema] + table.upper()


def cardinality(source, source_columns, relations, unique, policy_singleton):
    required = all(relations[source][name]["required"] for name in source_columns)
    at_most_one = any(set(key) <= set(source_columns) for key in unique[source])
    at_most_one |= source == "carbon_private.policy" and policy_singleton
    return ("||" if required else "o|"), ("o|" if at_most_one else "o{")


def verify(document, catalog, details):
    all_relations = set(row["name"] for row in catalog["relations"])
    tables = {row["name"]: row for row in catalog["relations"] if row["kind"] == "r"}
    column_meta = {name: {column["name"]: column for column in table["columns"]} for name, table in tables.items()}
    views = {row["name"] for row in catalog["relations"] if row["kind"] == "v"}
    check(len(all_relations) == 27 and views == EXPECTED_VIEWS, "retained view identities differ")
    for view in views:
        check(view.split(".")[1] in document, f"view description missing: {view}")

    primary, unique, fk_columns = {}, defaultdict(list), defaultdict(set)
    fk_map = {}
    singleton = False
    for constraint in details["keys"]:
        kind, name, definition = (constraint[k] for k in ("kind", "name", "definition"))
        cols = tuple(constraint["columns"] or ())
        if kind in ("p", "u"):
            check(set(cols) <= column_meta[name].keys(), f"catalog key columns missing: {name}")
            unique[name].append(cols)
            if kind == "p":
                primary[name] = cols
                check(definition == tables[name]["primary_key"], f"inconsistent retained PK: {name}")
        elif kind == "f":
            parsed = re.fullmatch(r"FOREIGN KEY \(([^)]+)\) REFERENCES ([a-z_.]+)\(([^)]+)\)(?: .*)?", definition)
            check(parsed is not None, f"unexpected FK definition: {name}")
            own, target, other = parsed.groups()
            if "." not in target:
                target = "public." + target
            check(cols == columns(own), f"retained FK child list differs: {name}.{own}")
            other = columns(other)
            check(set(cols) <= column_meta[name].keys() and set(other) <= column_meta[target].keys(),
                  f"retained FK columns missing: {name}->{target}")
            relation = f"{name}({','.join(cols)})->{target}({','.join(other)})"
            check(relation not in fk_map, f"duplicate FK: {relation}")
            fk_map[relation] = (name, cols, target, other)
            fk_columns[name].update(cols)
        elif name == "carbon_private.policy" and definition == "CHECK (singleton)":
            singleton = True
    check(singleton and primary.get("carbon_private.policy") == ("singleton",), "singleton policy constraint missing")
    check(set(fk_map) == set(catalog["fks"]) and len(fk_map) == 28, "retained physical FK inventories differ")
    check(primary.keys() == tables.keys() and len(tables) == 21, "retained table or PK inventory differs")

    # Check explicit ordered mappings as well as the compact Mermaid edge.
    tick = re.escape(chr(96))
    reference = r"([a-z_.]+\([a-z_,]+\))"
    table_links = re.findall(r"(?m)^\| " + tick + reference + tick + r" \| " + tick + reference + tick + r" \|$", document)
    mappings = [child + "->" + parent for child, parent in table_links]
    check(len(mappings) == 28 and set(mappings) == fk_map.keys(), "ERD ordered FK mapping table differs")
    mapped_edges = []
    for name, cols, target, other in fk_map.values():
        check(any(set(other) == set(key) for key in unique[target]), f"FK target is not keyed: {target}.{other}")
        first, last = cardinality(name, cols, column_meta, unique, singleton)
        mapped_edges.append((alias(target), first, last, alias(name)))

    fence = chr(96) * 3
    blocks = re.findall(fence + r"mermaid\s*\n(.*?)" + fence, document, re.S)
    diagram = "\n".join(blocks)
    edges = re.findall(r"(?m)^  ([A-Z_]+) ([|o}{]{2})--([|o}{]{2}) ([A-Z_]+) :", diagram)
    check(sorted(edges) == sorted(mapped_edges), "ERD foreign-key optionality or cardinality differs")
    seen = set()
    attributes = 0
    for name, block in re.findall(r"(?m)^  ([A-Z_]+) \{\n((?:    .*\n)+)  \}", diagram):
        matches = [canonical for canonical in tables if alias(canonical) == name]
        check(len(matches) == 1 and name not in seen, f"invalid or duplicated ERD entity: {name}")
        canonical = matches[0]
        seen.add(name)
        annotated = []
        primary_marked = []
        for line in block.splitlines():
            match = re.fullmatch(r'    (\w+) (\w+)(?: ([A-Z, ]+))?(?: "([^"]+)")?', line)
            check(match is not None, f"cannot parse ERD attribute: {name} {line!r}")
            datatype, column, markers, note = match.groups()
            note = note or ""
            marks = set(re.findall(r"\b(?:PK|FK|UK)\b", markers or ""))
            check(column not in annotated and column in column_meta[canonical], f"bad ERD column: {name}.{column}")
            annotated.append(column)
            if "PK" in marks:
                primary_marked.append(column)
            check(("FK" in marks) == (column in fk_columns[canonical]), f"ERD FK flag differs: {name}.{column}")
            check(("UK" in marks) == ((column,) in unique[canonical] and (column,) != primary[canonical]),
                  f"ERD single-column UK flag differs: {name}.{column}")
            digital = re.match(r"^([0-9]+,[0-9]+)", note)
            normalized = f"numeric({digital[1]})" if datatype == "numeric" and digital else TYPES.get(datatype, datatype)
            actual = column_meta[canonical][column]
            check(normalized == actual["type"], f"ERD type differs: {name}.{column} expected {actual['type']} got {normalized}")
            check(("nullable" in note) == (not actual["required"]), f"ERD nullability differs: {name}.{column}")
            attributes += 1
        check(tuple(primary_marked) == primary[canonical], f"ERD PK columns/order differ: {name}")
    check(seen == {alias(name) for name in tables}, "ERD physical entity inventory differs")
    return {"tables": len(tables), "physical_fks": len(edges), "views": sorted(views),
            "diagram_attributes": attributes, "verified_fk_mappings": sorted(fk_map)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("erd", type=Path)
    parser.add_argument("catalog_directory", type=Path)
    args = parser.parse_args()
    evidence = {}
    for name, digest in PINS.items():
        data = (args.catalog_directory / name).read_bytes()
        check(hashlib.sha256(data).hexdigest() == digest, f"retained catalog evidence changed: {name}")
        evidence[name] = json.loads(data)
    document = args.erd.read_text(encoding="utf-8")
    result = verify(document, evidence["catalog-readback.json"], evidence["catalog-details.json"])
    # Demonstrate that identity checks detect materially different diagrams even
    # when aggregate counts remain identical.
    mutations = (("BIGINT identity", "bigint intensity_id PK", "smallint intensity_id PK"),
                 ("FK cardinality", "LOCATIONS o|--o{ META_FETCH_ATTEMPTS", "LOCATIONS ||--o{ META_FETCH_ATTEMPTS"),
                 ("optional field", "uuid active_cycle FK \"nullable\"", "uuid active_cycle FK"),
                 ("composite order", "mapping_versions(dataset,version)", "mapping_versions(version,dataset)"))
    for label, old, new in mutations:
        check(old in document, f"negative ERD fixture anchor missing: {label}")
        try:
            verify(document.replace(old, new, 1), evidence["catalog-readback.json"], evidence["catalog-details.json"])
        except ValueError:
            continue
        raise ValueError(f"ERD negative test failed: {label}")
    result["negative_tests"] = len(mutations)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
