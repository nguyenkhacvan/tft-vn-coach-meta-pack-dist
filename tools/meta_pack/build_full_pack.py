#!/usr/bin/env python3
"""Build full pack (schema 2): meta decks + static + odds + approved rules.

Locks: allow_public_publish=false always; no MetaTFT/Riot; rule pack is
embedded ONLY when data/approved_rule_pack.json has approved=true with
approver+timestamp, otherwise rule_pack=null and status is recorded.
Writes full-pack.json + manifest.json (per-component SHA-256, pack_id,
rollback pointer fields for the app's active/last_known_good slots).
"""
from __future__ import annotations
import argparse, hashlib, json, sys
from datetime import datetime, timezone
from pathlib import Path

def sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

def _eb(deck: dict) -> dict | None:
    """Empirical-Bayes shrinkage: avg prior 4.5 n0=100; top4 Beta(50,50).
    Returns None when sample size missing (hide stats, editorial only)."""
    stat = ((deck.get("stat") or {}).get("label") or {}) if isinstance(deck, dict) else {}
    n = stat.get("compsCount")
    avg, top4 = stat.get("avgPlacement"), stat.get("top4Rate")
    if not isinstance(n, (int, float)) or n <= 0:
        return None
    out = {"sample_size_n": n}
    if isinstance(avg, (int, float)):
        out["avg_place_eb"] = round((avg * n + 4.5 * 100) / (n + 100), 4)
    if isinstance(top4, (int, float)):
        rate = top4 / 100.0 if top4 > 1 else top4
        out["top4_rate_eb"] = round((rate * n + 50) / (n + 100), 4)
    out["stats_visibility"] = "hide" if n < 30 else ("eb_with_warning" if n < 200 else "eb_with_n")
    return out

def _cross_check(meta: dict, odds: dict, cross: dict | None) -> dict:
    """MetaTFT VN2 internal cross-check; never replaces OP.GG primary,
    never overwrites OP.GG rank/region (stays null/low confidence)."""
    if not cross:
        return {"status": "not_collected", "primary_source": "opgg_mcp",
                "internal_only": True, "allow_public_publish": False}
    inferred = meta.get("patch") or odds.get("patch")
    return {**cross,
            "patch_agreement": ("match" if cross.get("patch") and cross["patch"] == inferred
                                else "mismatch_or_unknown"),
            "opgg_rank_segment": meta.get("rank_segment"),
            "opgg_region_segment": meta.get("region_segment"),
            "note": "VN2/all-rank segment is MetaTFT scope only; OP.GG segment "
                    "remains unknown, do not present OP.GG stats as VN2/rank stats."}

def build(meta: dict, static: dict, odds: dict, rule: dict, cross: dict | None = None) -> tuple[dict, dict]:
    if meta.get("allow_public_publish") is not False:
        raise ValueError("meta pack publish must be locked")
    if meta.get("source") != "opgg_mcp":
        raise ValueError("meta source must be opgg_mcp")
    approved = rule.get("approved") is True and rule.get("approved_by") and rule.get("approved_at_utc")
    now = datetime.now(timezone.utc).isoformat()
    pack = {
        "schema_version": 2, "source": "opgg_mcp+data_dragon",
        "allow_public_publish": False,
        "publish_locked_reason": "cache/redistribution rights not yet verified",
        "generated_at_utc": now, "min_app_version": "1.6.8",
        "patch": meta.get("patch") or odds.get("patch"),
        "patch_inference": {
            "patch_from_opgg": meta.get("patch"),
            "inferred_patch": None if meta.get("patch") else odds.get("patch"),
            "basis": None if meta.get("patch") else
                     "curated shop_odds patch + ddragon_version + probe time; "
                     "OP.GG MCP returns no patch field",
            "ddragon_version": static.get("ddragon_version"),
            "probe_generated_at_utc": meta.get("generated_at_utc"),
            "confidence": "reported" if meta.get("patch") else "medium_inferred",
        },
        "rank_segment": meta.get("rank_segment"),
        "region_segment": meta.get("region_segment"),
        "segment_confidence": meta.get("segment_confidence", "low_unknown_segment"),
        "set_id": odds.get("set_id"),
        "ddragon_version": static.get("ddragon_version"),
        "meta": {"decks": [{**d, "empirical_bayes": _eb(d)} if isinstance(d, dict) else d
                           for d in meta.get("decks", [])],
                 "stats_mode": meta.get("stats_mode"),
                 "rank_segment": meta.get("rank_segment"),
                 "region_segment": meta.get("region_segment"),
                 "segment_confidence": meta.get("segment_confidence", "low_unknown_segment"),
                 "generated_at_utc": meta.get("generated_at_utc")},
        "static": static, "shop_odds": odds,
        "rule_pack": rule if approved else None,
        "rule_pack_status": "approved" if approved else rule.get("status", "awaiting_approval"),
        "cross_check": _cross_check(meta, odds, cross),
        "rollback": {"strategy": "app keeps active + last_known_good + bundled; "
                     "on any verify failure keep last_known_good, never partial-swap"},
    }
    pack["pack_id"] = f"{now[:10]}-{sha({k: pack[k] for k in ('meta','static','shop_odds','rule_pack')})[:12]}"
    manifest = {"pack_id": pack["pack_id"], "generated_at_utc": now,
                "schema_version": 2, "allow_public_publish": False,
                "patch": pack["patch"], "patch_inference": pack["patch_inference"],
                "rank_segment": pack["rank_segment"], "region_segment": pack["region_segment"],
                "segment_confidence": pack["segment_confidence"],
                "ddragon_version": pack["ddragon_version"],
                "components_sha256": {k: sha(pack[k]) for k in ("meta", "static", "shop_odds", "rule_pack", "cross_check")},
                "deck_count": len(pack["meta"]["decks"]),
                "static_counts": static.get("counts"),
                "unlockables_count": (static.get("counts") or {}).get("unlockables"),
                "rule_pack_status": pack["rule_pack_status"],
                "cross_check": {k: pack["cross_check"].get(k) for k in
                                ("source","status","patch","patch_agreement","region_segment",
                                 "rank_segment","sample_matches","comp_count","internal_only")}}
    manifest["full_pack_sha256"] = sha(pack)
    return pack, manifest

def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--meta", default="artifacts/meta-pack/meta-pack.json")
    p.add_argument("--static", default="artifacts/meta-pack/static.json")
    p.add_argument("--odds", default="data/shop_odds.json")
    p.add_argument("--rules", default="data/approved_rule_pack.json")
    p.add_argument("--crosscheck", default="artifacts/meta-pack/metatft-crosscheck.json")
    p.add_argument("--out-dir", default="artifacts/meta-pack")
    a = p.parse_args(argv)
    try:
        cross = (json.loads(Path(a.crosscheck).read_text(encoding="utf-8"))
                 if Path(a.crosscheck).exists() else None)
        pack, manifest = build(*(json.loads(Path(x).read_text(encoding="utf-8"))
                                 for x in (a.meta, a.static, a.odds, a.rules)), cross)
    except Exception as e:
        print(f"BUILD FAILED (fail-closed): {e}", file=sys.stderr); return 1
    out = Path(a.out_dir); out.mkdir(parents=True, exist_ok=True)
    (out / "full-pack.json").write_text(json.dumps(pack, ensure_ascii=False), encoding="utf-8")
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"OK full-pack id={pack['pack_id']} decks={manifest['deck_count']} "
          f"static={manifest['static_counts']} rules={pack['rule_pack_status']}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
