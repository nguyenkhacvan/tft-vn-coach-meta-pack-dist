#!/usr/bin/env python3
"""Validate meta-pack (schema 1) or full-pack (schema 2). Fails closed.

Locks: allow_public_publish exactly false; meta source opgg_mcp (no
MetaTFT automation, no Riot API); no generated/unapproved rules; odds
rows sum to 100; static counts plausible; manifest hashes must match.
"""
from __future__ import annotations
import argparse, hashlib, json, sys
from pathlib import Path

FORBIDDEN_KEYS = {"rules", "rule_pack", "generated_rules"}

def _sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

def validate(pack: dict, public: bool = False) -> list[str]:
    e: list[str] = []
    if pack.get("allow_public_publish") is not public:
        e.append(f"allow_public_publish must be {public}")
    if public and "cross_check" in pack:
        e.append("public pack must not contain cross_check")
    if pack.get("schema_version") == 1:
        if pack.get("source") != "opgg_mcp":
            e.append(f"source must be opgg_mcp, got {pack.get('source')!r}")
        bad = FORBIDDEN_KEYS & set(pack)
        if bad:
            e.append(f"generated rules are forbidden in pack: {sorted(bad)}")
        decks = pack.get("decks")
        if not isinstance(decks, list) or not decks:
            e.append("decks must be a non-empty list")
        return e
    if pack.get("schema_version") != 2:
        return e + ["schema_version must be 1 or 2"]
    if pack.get("source") != "opgg_mcp+data_dragon":
        e.append(f"source must be opgg_mcp+data_dragon, got {pack.get('source')!r}")
    decks = (pack.get("meta") or {}).get("decks")
    if not isinstance(decks, list) or len(decks) < 10:
        e.append("meta.decks must list >=10 decks (fail-closed)")
    counts = (pack.get("static") or {}).get("counts") or {}
    for k, minimum in {"champions": 50, "traits": 10, "items": 20, "augments": 20,
                       "unlockables": 10}.items():
        if not isinstance(counts.get(k), int) or counts[k] < minimum:
            e.append(f"static.counts.{k} implausible: {counts.get(k)!r}")
    static_data = (pack.get("static") or {}).get("data") or {}
    unlockables = static_data.get("unlockables")
    champions = static_data.get("champions") or {}
    if not isinstance(unlockables, dict) or not unlockables:
        e.append("static.data.unlockables must be a non-empty dict")
    else:
        if counts.get("unlockables") != len(unlockables):
            e.append("static.counts.unlockables must equal len(unlockables)")
        unknown = sorted(set(unlockables) - set(champions))
        if unknown:
            e.append(f"unlockables keys not in champions: {unknown}")
        for champ_id, entry in unlockables.items():
            if not isinstance(entry, dict):
                e.append(f"unlockables[{champ_id}] must be an object"); continue
            lvl = entry.get("requiredPlayerLevel")
            if not isinstance(lvl, int) or isinstance(lvl, bool) or lvl < 0:
                e.append(f"unlockables[{champ_id}].requiredPlayerLevel must be int >= 0")
            conds = entry.get("conditions")
            if not isinstance(conds, list) or not conds:
                e.append(f"unlockables[{champ_id}].conditions must be non-empty"); continue
            for c in conds:
                if not isinstance(c, dict) or not c.get("name") \
                        or not isinstance(c.get("description"), str) or not c["description"] \
                        or "requiredValue" not in c:
                    e.append(f"unlockables[{champ_id}] condition needs name/description/requiredValue")
    odds = (pack.get("shop_odds") or {}).get("shop_odds_percent_by_level") or {}
    for lvl in range(1, 12):
        row = odds.get(str(lvl))
        if not isinstance(row, list) or len(row) != 5 or sum(row) != 100:
            e.append(f"shop odds level {lvl} must be 5 values summing to 100")
    if "rule_pack" in pack:
        e.append("pack must not contain rule_pack (rules live in app repo data/rule_pack.json)")
    if not pack.get("pack_id") or not pack.get("ddragon_version"):
        e.append("pack_id and ddragon_version required")
    pi = pack.get("patch_inference") or {}
    if pi.get("patch_from_opgg") is None and pi.get("confidence") != "medium_inferred":
        e.append("inferred patch must be labelled medium_inferred (transparent)")
    if (pack.get("rank_segment") is None or pack.get("region_segment") is None) \
            and pack.get("segment_confidence") != "low_unknown_segment":
        e.append("null rank/region must downgrade segment_confidence")
    cc = pack.get("cross_check")
    if cc is not None:
        if cc.get("internal_only") is not True or cc.get("allow_public_publish") is not False:
            e.append("cross_check must be internal_only with publish locked")
        if cc.get("status") == "ok":
            if cc.get("source") != "metatft_cc" or cc.get("primary_source") != "opgg_mcp":
                e.append("cross_check source must be metatft_cc secondary to opgg_mcp")
            if not cc.get("terms_url") or cc.get("do_not_redistribute") is not True:
                e.append("cross_check must record terms_url + do_not_redistribute")
            if (cc.get("comp_count") or 0) < 10 or not cc.get("region_segment"):
                e.append("cross_check ok but comp_count/region implausible")
    return e

def validate_manifest(pack: dict, manifest: dict, public: bool = False) -> list[str]:
    e = []
    if manifest.get("allow_public_publish") is not public:
        e.append(f"manifest allow_public_publish must be {public}")
    if public and "cross_check" in manifest:
        e.append("public manifest must not contain cross_check")
    if "rule_pack" in manifest:
        e.append("manifest must not contain rule_pack")
    if manifest.get("pack_id") != pack.get("pack_id"):
        e.append("manifest pack_id mismatch")
    if manifest.get("full_pack_sha256") != _sha(pack):
        e.append("manifest full_pack_sha256 mismatch")
    unlockables = (((pack.get("static") or {}).get("data") or {}).get("unlockables") or {})
    if manifest.get("unlockables_count") != len(unlockables):
        e.append("manifest unlockables_count mismatch")
    comps = manifest.get("components_sha256") or {}
    if "rule_pack" in comps:
        e.append("manifest components_sha256 must not contain rule_pack")
    for req_k in ("meta", "static", "shop_odds"):
        if req_k not in comps:
            e.append(f"manifest missing component hash: {req_k}")
    for k, digest in comps.items():
        if digest != _sha(pack.get(k)):
            e.append(f"manifest component hash mismatch: {k}")
    return e

def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("pack", nargs="?", default="artifacts/meta-pack/meta-pack.json")
    p.add_argument("--manifest", default=None)
    p.add_argument("--public", action="store_true")
    p.add_argument("--write-manifest", action="store_true", help="write MANIFEST.sha256 next to pack")
    a = p.parse_args(argv)
    path = Path(a.pack)
    pack = json.loads(path.read_text(encoding="utf-8"))
    errors = validate(pack, public=a.public)
    if a.manifest:
        errors += validate_manifest(pack, json.loads(Path(a.manifest).read_text(encoding="utf-8")), public=a.public)
    if errors:
        for err in errors:
            print(f"INVALID: {err}", file=sys.stderr)
        return 1
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    n = len(pack.get("decks") or (pack.get("meta") or {}).get("decks") or [])
    print(f"OK {path} schema={pack['schema_version']} decks={n} sha256={digest} allow_public_publish={a.public}")
    if a.write_manifest:
        m = path.parent / "MANIFEST.sha256"
        m.write_text(f"{digest}  {path.name}\n", encoding="utf-8")
        print(f"wrote {m}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
