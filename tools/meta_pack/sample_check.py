#!/usr/bin/env python3
"""Sample-check a full-pack: field coverage + deck ID match vs static.

Writes sample-check.json next to the pack and prints a one-line summary.
Never invents data: missing patch/rank/region are reported as null with
the pack's confidence labels. Exit 1 only on unreadable pack.
"""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path

def _ids(section: dict) -> set:
    out = set()
    for key, val in (section or {}).items():
        out.add(str(key))
        if isinstance(val, dict):
            for f in ("id", "apiName", "key"):
                if val.get(f):
                    out.add(str(val[f]))
    return out

def check(pack: dict) -> dict:
    decks = (pack.get("meta") or {}).get("decks") or []
    static = (pack.get("static") or {}).get("data") or {}
    champ_ids, item_ids, trait_ids = (_ids(static.get(k)) for k in
                                      ("champions", "items", "traits"))
    unlockables = static.get("unlockables") or {}
    decks_with_unlockable = 0
    cov = {"core_units": 0, "bis_items": 0, "avg_place": 0, "top4_rate": 0,
           "sample_size": 0, "traits": 0, "empirical_bayes": 0}
    unit_refs = unit_hit = item_refs = item_hit = 0
    for d in decks:
        units = d.get("units") or []
        if any(isinstance(u, dict) and u.get("isCore") for u in units):
            cov["core_units"] += 1
        if any(isinstance(u, dict) and u.get("items") for u in units):
            cov["bis_items"] += 1
        stat = ((d.get("stat") or {}).get("label") or {})
        if stat.get("avgPlacement") is not None: cov["avg_place"] += 1
        if stat.get("top4Rate") is not None: cov["top4_rate"] += 1
        if stat.get("compsCount") is not None: cov["sample_size"] += 1
        if d.get("traits"): cov["traits"] += 1
        if any(isinstance(u, dict) and (u.get("key") or u.get("apiName") or u.get("id")) in unlockables
               for u in units):
            decks_with_unlockable += 1
        if d.get("empirical_bayes"): cov["empirical_bayes"] += 1
        for u in units:
            if not isinstance(u, dict):
                continue
            key = u.get("key") or u.get("apiName") or u.get("id")
            if key:
                unit_refs += 1; unit_hit += str(key) in champ_ids
            for it in u.get("items") or []:
                name = it.get("key") or it.get("apiName") or it.get("id") if isinstance(it, dict) else it
                if name:
                    item_refs += 1; item_hit += str(name) in item_ids
    n = len(decks)
    return {
        "pack_id": pack.get("pack_id"), "deck_count": n,
        "patch": pack.get("patch"), "patch_inference": pack.get("patch_inference"),
        "rank_segment": pack.get("rank_segment"),
        "region_segment": pack.get("region_segment"),
        "segment_confidence": pack.get("segment_confidence"),
        "ddragon_version": pack.get("ddragon_version"),
        "static_counts": (pack.get("static") or {}).get("counts"),
        "field_coverage": {k: f"{v}/{n}" for k, v in cov.items()},
        "unit_id_match": f"{unit_hit}/{unit_refs}" if unit_refs else None,
        "item_id_match": f"{item_hit}/{item_refs}" if item_refs else None,
        "unlockables_count": len(unlockables),
        "decks_with_unlockable": f"{decks_with_unlockable}/{n}",
        "rule_pack_status": pack.get("rule_pack_status"),
        "allow_public_publish": pack.get("allow_public_publish"),
        "top_decks_sample": [
            {"name": d.get("name") or d.get("id"),
             "stat": ((d.get("stat") or {}).get("label")),
             "empirical_bayes": d.get("empirical_bayes")}
            for d in decks[:3]],
    }

def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("pack", nargs="?", default="artifacts/meta-pack/full-pack.json")
    a = p.parse_args(argv)
    try:
        pack = json.loads(Path(a.pack).read_text(encoding="utf-8"))
    except Exception as e:
        print(f"SAMPLE CHECK FAILED: {e}", file=sys.stderr); return 1
    report = check(pack)
    out = Path(a.pack).parent / "sample-check.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in
          ("pack_id", "deck_count", "patch", "segment_confidence",
           "static_counts", "field_coverage", "unit_id_match", "item_id_match",
           "unlockables_count", "decks_with_unlockable")},
          ensure_ascii=False))
    return 0

if __name__ == "__main__":
    sys.exit(main())
