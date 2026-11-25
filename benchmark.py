"""Generate synthetic lookup fixtures or score a native CSV export."""

import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path

import pymupdf


TOPICS = (
    ("Alpine snowpack", "Basalt weathering", "Coastal upwelling", "Dune migration",
     "Estuary salinity", "Floodplain storage"),
    ("Glacial abrasion", "Hillslope erosion", "Island biogeography", "Junction flow",
     "Kettle lakes", "Lake turnover"),
    ("Mangrove roots", "Nutrient cycling", "Ocean currents", "Peat formation",
     "Quartz veins", "River terraces"),
    ("Salt marshes", "Tidal mixing", "Upland springs", "Valley fog",
     "Wetland soils", "Xylem transport"),
)


def generate(output):
    output.mkdir(parents=True, exist_ok=True)
    targets = []
    for volume, topics in enumerate(TOPICS, 1):
        alias = f"volume-{volume}"
        split = "held-out" if volume == 4 else "development"
        with pymupdf.open() as document, pymupdf.open() as artwork:
            for number, topic in enumerate(topics, 1):
                label = ("i", "ii", "1", "2", "1", "2")[number - 1]
                page = document.new_page()
                acronym = f"QTD{volume}{number}"
                image_term = f"Field marker {volume}{number}"
                art = artwork.new_page(width=360, height=65)
                art.insert_text((10, 40), image_term, fontsize=20)
                image = art.get_pixmap(matrix=pymupdf.Matrix(2, 2))
                if number == 6:
                    art.insert_text((10, 60), topic, fontsize=15)
                    image = art.get_pixmap(matrix=pymupdf.Matrix(2, 2))
                    page.insert_image(page.rect, pixmap=image)
                    for term in (topic, image_term):
                        targets.append(dict(term=term, volume=alias, page=number, split=split, kind="scan", printed=""))
                    continue
                page.insert_text((55, 35), "Synthetic Field Course", fontsize=10)
                page.insert_text((55, 145), topic, fontsize=22)
                page.insert_text((55, 180), f"{topic} is a topic in this synthetic field guide.", fontsize=11)
                page.insert_text((55, 200), f"The field catalog assigns code {acronym} to this record.", fontsize=11)
                page.insert_text((55, 220), f"See {topics[number % len(topics)]} for a related discussion.", fontsize=11)
                page.insert_text((280, 810), label, fontsize=10)
                if number == 4:
                    page.insert_text((280, 30), "99", fontsize=10)
                page.insert_image(pymupdf.Rect(55, 265, 415, 330), pixmap=image)
                for term, kind in ((topic, "native"), (acronym, "native"), (image_term, "mixed")):
                    targets.append(dict(term=term, volume=alias, page=number, split=split, kind=kind,
                                        printed="" if number == 4 else label))
            document.set_page_labels([dict(startpage=0, style="r"), dict(startpage=2, style="D"),
                                      dict(startpage=4, style="D")])
            document.save(output / f"{alias}.pdf")
    (output / "lookup-targets.json").write_text(json.dumps(targets, indent=2), encoding="utf-8")
    cues = [dict(query=target["term"], split=target["split"], kind=target["kind"],
                 pages=[dict(volume=target["volume"], physical_page=target["page"])]) for target in targets]
    (output / "lookup-cues.json").write_text(json.dumps(cues, indent=2), encoding="utf-8")


def score(targets_path, index_path):
    references = defaultdict(list)
    with index_path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            references[row["term"].casefold()].append(row)
    totals = defaultdict(lambda: [0, 0])
    targets = json.loads(targets_path.read_text(encoding="utf-8"))
    for target in targets:
        result = totals[target["split"], target["kind"]]
        result[1] += 1
        for row in references[target["term"].casefold()][:3]:
            if row["volume"] == target["volume"] and int(row["physical_page"]) == target["page"]:
                path = (targets_path.parent / f'{target["volume"]}.pdf').resolve()
                assert row["page_uri"] == f'{path.as_uri()}#page={target["page"]}', row
                if target["kind"] == "native":
                    assert row["printed_label"] == target["printed"], row
                result[0] += 1
                break
    for (split, kind), (matches, count) in sorted(totals.items()):
        print(f"{split:11} {kind:6} {matches}/{count} top-three")
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--score", type=Path)
    parser.add_argument("--require", choices=("native", "all"), help="fail if expected targets are missed")
    args = parser.parse_args()
    if args.require and not args.score:
        parser.error("--require needs --score")
    if args.score:
        totals = score(args.directory / "lookup-targets.json", args.score)
        if args.require:
            expected = [counts for (_, kind), counts in totals.items() if args.require == "all" or kind == "native"]
            if not expected or any(found != count for found, count in expected):
                raise SystemExit("Benchmark coverage requirement failed")
    else:
        generate(args.directory)
