#!/usr/bin/env python3
"""Strip internal-only fields and mark the pack for public download."""
from __future__ import annotations
import argparse, hashlib, json, sys
from pathlib import Path

def sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

def make_public(pack: dict, manifest: dict) -> tuple[dict, dict]:
    strip_keys = {"cross_check", "rule_pack", "rule_pack_status"}
    pack = {k: v for k, v in pack.items() if k not in strip_keys}
    pack["allow_public_publish"] = True
    pack.pop("publish_locked_reason", None)
    pack["distribution"] = {
        "channel": "github_release",
        "manifest_url": "https://github.com/nguyenkhacvan/tft-vn-coach-meta-pack-dist/releases/latest/download/manifest.json",
        "pack_url": "https://github.com/nguyenkhacvan/tft-vn-coach-meta-pack-dist/releases/latest/download/full-pack.json",
    }
    manifest = {k: v for k, v in manifest.items() if k not in strip_keys}
    manifest["allow_public_publish"] = True
    manifest["components_sha256"] = {
        k: sha(pack[k]) for k in ("meta", "static", "shop_odds")
    }
    manifest["full_pack_sha256"] = sha(pack)
    manifest["pack_url"] = pack["distribution"]["pack_url"]
    return pack, manifest

def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pack", default="artifacts/meta-pack/full-pack.json")
    p.add_argument("--manifest", default="artifacts/meta-pack/manifest.json")
    p.add_argument("--out-dir", default="dist")
    a = p.parse_args(argv)
    pack, manifest = make_public(
        json.loads(Path(a.pack).read_text(encoding="utf-8")),
        json.loads(Path(a.manifest).read_text(encoding="utf-8")),
    )
    if any(k in pack or k in manifest for k in ("cross_check", "rule_pack")):
        print("PUBLIC PACK FAILED: forbidden cross_check or rule_pack present", file=sys.stderr)
        return 1
    out = Path(a.out_dir); out.mkdir(parents=True, exist_ok=True)
    (out / "full-pack.json").write_text(json.dumps(pack, ensure_ascii=False), encoding="utf-8")
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"OK public pack id={pack['pack_id']} sha256={manifest['full_pack_sha256']}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
