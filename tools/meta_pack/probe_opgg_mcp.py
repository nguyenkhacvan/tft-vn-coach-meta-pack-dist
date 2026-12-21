#!/usr/bin/env python3
"""Probe OP.GG MCP tft_list_meta_decks (spike T1). Stdlib only, Python 3.12.

Safety locks: no MetaTFT, no Riot API, no rule generation, no publishing.
Writes probe-report.json (metadata + field inventory, no raw payload dump)
and, when decks are present, meta-pack.json with allow_public_publish=false.
Missing fields stay null; nothing is invented.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ENDPOINT = "https://mcp-api.op.gg/mcp"
TOOL = "tft_list_meta_decks"
ALLOW_PUBLIC_PUBLISH = False


def parse_body(raw: bytes) -> dict:
    text = raw.decode("utf-8", "replace").strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # Streamable HTTP may answer as SSE: take the last data: line.
    data_lines = [ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:")]
    for line in reversed(data_lines):
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            continue
    return {"_unparsed": text[:2000]}


class McpClient:
    def __init__(self, endpoint: str = ENDPOINT, timeout: float = 30.0):
        self.endpoint = endpoint
        self.timeout = timeout
        self.session_id: str | None = None
        self._id = 0

    def _post(self, payload: dict) -> tuple[int, dict, bytes, float]:
        body = json.dumps(payload).encode()
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        req = urllib.request.Request(self.endpoint, data=body, headers=headers, method="POST")
        start = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
                sid = resp.headers.get("Mcp-Session-Id")
                if sid:
                    self.session_id = sid
                return resp.status, parse_body(raw), raw, (time.monotonic() - start) * 1000
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            return exc.code, parse_body(raw), raw, (time.monotonic() - start) * 1000

    def call(self, method: str, params: dict | None = None) -> tuple[int, dict, bytes, float]:
        self._id += 1
        return self._post(
            {"jsonrpc": "2.0", "id": self._id, "method": method, "params": params or {}}
        )

    def notify(self, method: str) -> None:
        self._post({"jsonrpc": "2.0", "method": method})


def field_inventory(obj, prefix: str = "", depth: int = 0, out: set | None = None) -> set:
    out = out if out is not None else set()
    if depth > 6:
        return out
    if isinstance(obj, dict):
        for key, value in obj.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            out.add(path)
            field_inventory(value, path, depth + 1, out)
    elif isinstance(obj, list) and obj:
        field_inventory(obj[0], f"{prefix}[]", depth + 1, out)
    return out


def extract_decks(result: dict) -> list:
    """Best-effort deck list extraction; returns [] when shape is unknown."""
    candidates = [result]
    content = result.get("content") if isinstance(result, dict) else None
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                try:
                    candidates.append(json.loads(item["text"]))
                except json.JSONDecodeError:
                    pass
            elif isinstance(item, dict):
                candidates.append(item)
    if isinstance(result, dict) and isinstance(result.get("structuredContent"), dict):
        candidates.append(result["structuredContent"])
    for cand in candidates:
        decks = _find_deck_list(cand, depth=0)
        if decks:
            return decks
    return []


def _find_deck_list(obj, depth: int) -> list:
    if depth > 5:
        return []
    if isinstance(obj, list) and obj and all(isinstance(x, dict) for x in obj):
        keys = set().union(*(x.keys() for x in obj[:5]))
        if keys & {"deck", "decks", "champions", "units", "core_units", "name", "tier"}:
            return obj
    if isinstance(obj, dict):
        for key in ("decks", "meta_decks", "data", "items", "results"):
            if key in obj:
                found = _find_deck_list(obj[key], depth + 1)
                if found:
                    return found
        for value in obj.values():
            found = _find_deck_list(value, depth + 1)
            if found:
                return found
    return []


def desired_fields_from_schema(schema: dict) -> list[str] | None:
    """Only use fields the schema itself advertises; never guess names."""
    props = schema.get("properties", {}) if isinstance(schema, dict) else {}
    spec = props.get("desired_output_fields")
    if not isinstance(spec, dict):
        return None
    for key in ("examples", "example", "default"):
        value = spec.get(key)
        if isinstance(value, list) and value and all(isinstance(v, str) for v in value):
            return value
        if isinstance(value, list) and value and isinstance(value[0], list):
            return value[0]
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", default="artifacts/meta-pack")
    parser.add_argument("--endpoint", default=ENDPOINT)
    parser.add_argument("--schema-only", action="store_true",
                        help="initialize + tools/list only, do not call the tool")
    args = parser.parse_args(argv)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc)
    report: dict = {
        "spike": "T1-opgg-mcp",
        "tool": TOOL,
        "endpoint": args.endpoint,
        "started_at_utc": started.isoformat(),
        "allow_public_publish": ALLOW_PUBLIC_PUBLISH,
        "sources_excluded": ["metatft", "riot_api"],
        "steps": {},
        "verdict": "UNRESOLVED",
    }
    client = McpClient(args.endpoint)

    status, init, _raw, ms = client.call("initialize", {
        "protocolVersion": "2025-03-26",
        "capabilities": {},
        "clientInfo": {"name": "tft-vn-coach-spike-t1", "version": "0.1.0"},
    })
    report["steps"]["initialize"] = {"http_status": status, "ms": round(ms, 1)}
    if status != 200:
        report["error"] = f"initialize HTTP {status}"
        _write(out_dir / "probe-report.json", report)
        return 1
    client.notify("notifications/initialized")

    status, listing, _raw, ms = client.call("tools/list")
    report["steps"]["tools_list"] = {"http_status": status, "ms": round(ms, 1)}
    tools = listing.get("result", {}).get("tools", []) if isinstance(listing, dict) else []
    tool = next((t for t in tools if t.get("name") == TOOL), None)
    report["tool_found"] = tool is not None
    if tool is None:
        report["available_tft_tools"] = sorted(
            t.get("name", "") for t in tools if str(t.get("name", "")).startswith("tft_")
        )
        _write(out_dir / "probe-report.json", report)
        return 1

    schema = tool.get("inputSchema", {})
    report["input_schema"] = schema
    report["input_schema_sha256"] = hashlib.sha256(
        json.dumps(schema, sort_keys=True).encode()
    ).hexdigest()
    if args.schema_only:
        report["verdict"] = "SCHEMA_ONLY"
        _write(out_dir / "probe-report.json", report)
        print(json.dumps({"tool_found": True, "input_schema": schema}, ensure_ascii=False))
        return 0

    call_args: dict = {"lang": "en_US", "client_app": "tft-vn-coach-spike/0.1"}
    fields = desired_fields_from_schema(schema)
    required = schema.get("required", []) if isinstance(schema, dict) else []
    if fields:
        call_args["desired_output_fields"] = fields
    report["call_arguments_keys"] = sorted(call_args)
    report["required_fields"] = required

    status, payload, raw, ms = client.call(
        "tools/call", {"name": TOOL, "arguments": call_args}
    )
    report["steps"]["tools_call"] = {"http_status": status, "ms": round(ms, 1)}
    report["payload_bytes"] = len(raw)
    report["payload_sha256"] = hashlib.sha256(raw).hexdigest()
    result = payload.get("result", {}) if isinstance(payload, dict) else {}
    if isinstance(payload, dict) and payload.get("error"):
        report["rpc_error"] = payload["error"]
    report["is_error"] = bool(result.get("isError")) if isinstance(result, dict) else None
    decks = extract_decks(result) if isinstance(result, dict) else []
    inventory = field_inventory(result)
    if decks:
        inventory |= field_inventory(decks[0], prefix="deck")
    report["field_inventory"] = sorted(inventory)[:500]
    report["deck_count"] = len(decks)
    presence = {}
    inventory_text = " ".join(report["field_inventory"]).lower()
    for label, needles in {
        "core_units": ["iscore", "core_units"],
        "bis_items": ["units[].items", "bis"],
        "patch": ["patch", "version"],
        "sample_size": ["sample", "game_count", "games", "match_count", "compscount"],
        "rank_segment": ["rank_segment", "league", "elo"],
        "region_segment": ["region"],
        "avg_place": ["avg_place", "average_place", "avg_rank", "avgplacement"],
        "top4_rate": ["top4", "top_4"],
    }.items():
        presence[label] = any(n in inventory_text for n in needles)
    report["field_presence"] = presence

    pack = {
        "schema_version": 1,
        "source": "opgg_mcp",
        "tool": TOOL,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "allow_public_publish": ALLOW_PUBLIC_PUBLISH,
        "publish_locked_reason": "cache/redistribution rights not yet verified (spike T1)",
        "patch": None,
        "patch_source": None,
        "rank_segment": None,
        "region_segment": None,
        "segment_confidence": "low_unknown_segment",
        "confidence_note": "OP.GG MCP does not return patch/rank/region; "
                           "segment unknown, downgrade meta confidence, "
                           "never present avg/top4 as VN/rank-specific",
        "stats_mode": "editorial_only" if not decks else "opgg_mcp_unverified",
        "decks": decks,
        "probe": {
            "http_status": status,
            "payload_sha256": report["payload_sha256"],
            "field_presence": presence,
        },
    }
    _write(out_dir / "meta-pack.json", pack)
    report["verdict"] = (
        "PASS_SINGLE_PROBE" if status == 200 and decks and not report["is_error"]
        else "UNRESOLVED"
    )
    _write(out_dir / "probe-report.json", report)
    print(json.dumps({k: report[k] for k in
                      ("verdict", "deck_count", "field_presence")}, ensure_ascii=False))
    return 0 if status == 200 else 1


def _write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
