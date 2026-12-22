#!/usr/bin/env python3
"""Collect TFT static data by patch from Data Dragon (no Riot API key).

Fetches versions.json, pins the newest version, then vi_VN
tft-champion/tft-trait/tft-item/tft-augments/tft-unlockable. Fail-closed: any fetch
error or implausible count aborts without writing a partial pack.
--from-dir reads local fixture JSONs (offline tests / manual snapshot).
"""
from __future__ import annotations
import argparse, hashlib, json, re, sys, urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = "https://ddragon.leagueoflegends.com"
FILES = {"champions": "tft-champion.json", "traits": "tft-trait.json",
         "items": "tft-item.json", "augments": "tft-augments.json",
         "unlockables": "tft-unlockable.json"}
MIN_COUNTS = {"champions": 50, "traits": 10, "items": 20, "augments": 20,
              "unlockables": 10}

def fetch_json(url: str, timeout: float = 30.0):
    req = urllib.request.Request(url, headers={"User-Agent": "tft-vn-coach-meta-pack/0.2"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        if r.status != 200:
            raise RuntimeError(f"HTTP {r.status} {url}")
        return json.loads(r.read().decode("utf-8"))

def normalize(raw: dict) -> dict:
    data = raw.get("data") if isinstance(raw, dict) else None
    if isinstance(data, dict):
        return data
    if isinstance(raw, dict):
        return raw
    raise ValueError("static payload has no data object")

def clean_description(text: str) -> str:
    """Drop <img .../> icon tags, collapse whitespace; keep wording as-is."""
    return re.sub(r"\s+", " ", re.sub(r"<img\b[^>]*/>", " ", text)).strip()

def normalize_unlockables(data: dict) -> dict:
    """Validate unlockable entries and clean condition descriptions.

    Keyed by champion ID; each entry keeps requiredPlayerLevel,
    requiresPostCombatUnlock, fieldInCombat and conditions[] verbatim
    except description icon tags. Malformed entries fail closed.
    """
    out = {}
    for champ_id, entry in data.items():
        if not isinstance(entry, dict):
            raise ValueError(f"unlockables[{champ_id}] must be an object")
        conds = entry.get("conditions")
        if not isinstance(conds, list) or not conds:
            raise ValueError(f"unlockables[{champ_id}].conditions must be non-empty")
        cleaned = []
        for c in conds:
            if not isinstance(c, dict) or not c.get("name") \
                    or not isinstance(c.get("description"), str) \
                    or "requiredValue" not in c:
                raise ValueError(f"unlockables[{champ_id}] condition malformed: {c!r}")
            cleaned.append({**c, "description": clean_description(c["description"])})
        out[champ_id] = {**entry, "conditions": cleaned}
    return out

def build_static(version: str, payloads: dict, locale: str = "vi_VN") -> dict:
    sections, counts, hashes = {}, {}, {}
    for name, raw in payloads.items():
        data = normalize(raw)
        if name == "unlockables":
            data = normalize_unlockables(data)
        if len(data) < MIN_COUNTS[name]:
            raise ValueError(f"{name} count {len(data)} < {MIN_COUNTS[name]} (fail-closed)")
        sections[name] = data
        counts[name] = len(data)
        hashes[name] = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return {"schema_version": 1, "source": "data_dragon", "ddragon_version": version,
            "locale": locale, "collected_at_utc": datetime.now(timezone.utc).isoformat(),
            "counts": counts, "section_sha256": hashes, "data": sections}

def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", default="artifacts/meta-pack/static.json")
    p.add_argument("--locale", default="vi_VN")
    p.add_argument("--version", default=None, help="pin Data Dragon version; default newest")
    p.add_argument("--from-dir", default=None, help="read fixture JSONs from dir (offline)")
    a = p.parse_args(argv)
    try:
        if a.from_dir:
            d = Path(a.from_dir)
            version = a.version or (d / "version.txt").read_text().strip()
            payloads = {n: json.loads((d / f).read_text(encoding="utf-8")) for n, f in FILES.items()}
        else:
            version = a.version or fetch_json(f"{BASE}/api/versions.json")[0]
            payloads = {n: fetch_json(f"{BASE}/cdn/{version}/data/{a.locale}/{f}") for n, f in FILES.items()}
        static = build_static(version, payloads, a.locale)
    except Exception as e:
        print(f"STATIC COLLECT FAILED (fail-closed, no pack written): {e}", file=sys.stderr)
        return 1
    out = Path(a.out); out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(static, ensure_ascii=False), encoding="utf-8")
    print(f"OK static version={version} counts={static['counts']} -> {out}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
