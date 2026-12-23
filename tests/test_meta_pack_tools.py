"""Unit tests for tools/meta_pack (spike T1). Offline, stdlib only."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "meta_pack"))

import build_full_pack
import collect_static
import probe_opgg_mcp as probe
import sample_check
import validate_pack


def sample_pack(**overrides):
    pack = {
        "schema_version": 1,
        "source": "opgg_mcp",
        "allow_public_publish": False,
        "patch": None,
        "decks": [{"id": "x", "units": [{"key": "DA_Ashe19", "isCore": True,
                                          "items": ["DA_InfinityEdge"]}]}],
    }
    pack.update(overrides)
    return pack


class ValidatePackTests(unittest.TestCase):
    def test_valid_pack_passes(self):
        self.assertEqual(validate_pack.validate(sample_pack()), [])

    def test_publish_must_stay_locked(self):
        errors = validate_pack.validate(sample_pack(allow_public_publish=True))
        self.assertTrue(any("allow_public_publish" in e for e in errors))

    def test_metatft_source_rejected(self):
        errors = validate_pack.validate(sample_pack(source="metatft"))
        self.assertTrue(any("opgg_mcp" in e for e in errors))

    def test_generated_rules_rejected(self):
        errors = validate_pack.validate(sample_pack(rules=[]))
        self.assertTrue(any("rules" in e for e in errors))


class ProbeParsingTests(unittest.TestCase):
    def test_parse_sse_body(self):
        raw = b'event: message\ndata: {"jsonrpc":"2.0","id":1,"result":{}}\n\n'
        self.assertEqual(probe.parse_body(raw)["id"], 1)

    def test_extract_decks_from_text_content(self):
        decks = [{"id": "a", "units": []}, {"id": "b", "units": []}]
        result = {"content": [{"type": "text", "text": json.dumps({"decks": decks})}]}
        self.assertEqual(probe.extract_decks(result), decks)

    def test_desired_fields_never_guessed(self):
        self.assertIsNone(probe.desired_fields_from_schema({"properties": {}}))
        schema = {"properties": {"desired_output_fields": {"examples": [["data.name"]]}}}
        self.assertEqual(probe.desired_fields_from_schema(schema), ["data.name"])

    def test_publish_lock_constant(self):
        self.assertIs(probe.ALLOW_PUBLIC_PUBLISH, False)


class FullPackTests(unittest.TestCase):
    def _static(self):
        payloads = {n: {"data": {f"{n}{i}": {"id": i} for i in range(c)}}
                    for n, c in [("champions",60),("traits",20),("items",40),("augments",40)]}
        payloads["unlockables"] = {"data": {
            f"champions{i}": {"requiredPlayerLevel": 7,
                              "requiresPostCombatUnlock": True,
                              "fieldInCombat": True,
                              "conditions": [{"name": f"champions{i}_Unlock",
                                              "description": '1 <img id="Icon.X"/> Giáp Lưới  cho Xạ Thủ.',
                                              "requiredValue": 1}]}
            for i in range(12)}}
        return collect_static.build_static("16.24.1", payloads)
    def _odds(self):
        return json.loads((Path(__file__).resolve().parents[1]/"data"/"shop_odds.json").read_text())
    def test_static_fail_closed_on_small_counts(self):
        with self.assertRaises(ValueError):
            collect_static.build_static("x", {n:{"data":{}} for n in collect_static.FILES})
    def test_full_pack_contains_no_rule_pack_and_validates(self):
        meta = sample_pack(decks=[{"id":str(i),"units":[]} for i in range(12)])
        pack, manifest = build_full_pack.build(meta, self._static(), self._odds())
        self.assertNotIn("rule_pack", pack)
        self.assertNotIn("rule_pack", manifest)
        self.assertNotIn("rule_pack", manifest["components_sha256"])
        self.assertEqual(validate_pack.validate(pack), [])
        self.assertEqual(validate_pack.validate_manifest(pack, manifest), [])
    def test_public_pack_strips_crosscheck_and_rejects_injected_rule_pack(self):
        import make_public_pack
        meta = sample_pack(decks=[{"id":str(i),"units":[]} for i in range(12)])
        pack, manifest = build_full_pack.build(meta, self._static(), self._odds())
        pub_pack, pub_man = make_public_pack.make_public(pack, manifest)
        self.assertEqual(sorted(pub_man["components_sha256"].keys()), ["meta", "shop_odds", "static"])
        self.assertEqual(validate_pack.validate(pub_pack, public=True), [])
        self.assertEqual(validate_pack.validate_manifest(pub_pack, pub_man, public=True), [])
        pub_pack["rule_pack"] = {"approved": True, "approved_by": "owner", "approved_at_utc": "2026-12-23T00:00:00Z"}
        self.assertTrue(any("rule_pack" in e for e in validate_pack.validate(pub_pack, public=True)))
    def test_bad_odds_and_tampered_manifest_rejected(self):
        meta = sample_pack(decks=[{"id":str(i),"units":[]} for i in range(12)])
        odds = self._odds(); odds["shop_odds_percent_by_level"]["7"]=[1,1,1,1,1]
        pack, manifest = build_full_pack.build(meta, self._static(), odds)
        self.assertTrue(any("odds" in e for e in validate_pack.validate(pack)))
        pack2, manifest2 = build_full_pack.build(meta, self._static(), self._odds())
        manifest2["full_pack_sha256"]="0"*64
        self.assertTrue(validate_pack.validate_manifest(pack2, manifest2))


    def test_patch_inference_and_segment_confidence(self):
        meta = sample_pack(decks=[{"id":str(i),"units":[],
            "stat":{"label":{"avgPlacement":4.0,"top4Rate":55.0,"compsCount":500}}}
            for i in range(12)])
        pack, manifest = build_full_pack.build(meta, self._static(), self._odds())
        self.assertEqual(pack["patch_inference"]["confidence"], "medium_inferred")
        self.assertIsNone(pack["rank_segment"]); self.assertIsNone(pack["region_segment"])
        self.assertEqual(pack["segment_confidence"], "low_unknown_segment")
        self.assertEqual(validate_pack.validate(pack), [])
        eb = pack["meta"]["decks"][0]["empirical_bayes"]
        self.assertAlmostEqual(eb["avg_place_eb"], (4.0*500+450)/600, places=4)
        self.assertEqual(eb["stats_visibility"], "eb_with_n")
        report = sample_check.check(pack)
        self.assertEqual(report["field_coverage"]["sample_size"], "12/12")
        pack["segment_confidence"] = "high"
        self.assertTrue(any("segment_confidence" in e for e in validate_pack.validate(pack)))

    def test_unlockables_cleaned_and_counted(self):
        static = self._static()
        self.assertEqual(static["counts"]["unlockables"], 12)
        desc = static["data"]["unlockables"]["champions0"]["conditions"][0]["description"]
        self.assertEqual(desc, "1 Giáp Lưới cho Xạ Thủ.")
        meta = sample_pack(decks=[{"id":str(i),"units":[]} for i in range(12)])
        pack, manifest = build_full_pack.build(meta, static, self._odds())
        self.assertEqual(manifest["unlockables_count"], 12)
        self.assertEqual(manifest["static_counts"]["unlockables"], 12)
        self.assertEqual(validate_pack.validate_manifest(pack, manifest), [])
        self.assertEqual(collect_static.clean_description('a <img id="Icon.Y"/>  b'), "a b")

    def test_unlockables_malformed_fails_closed(self):
        with self.assertRaises(ValueError):
            collect_static.normalize_unlockables({"X": {"conditions": []}})
        with self.assertRaises(ValueError):
            collect_static.normalize_unlockables(
                {"X": {"conditions": [{"name": "n", "description": "d"}]}})

    def test_validator_rejects_unknown_unlockable_key_and_bad_condition(self):
        meta = sample_pack(decks=[{"id":str(i),"units":[]} for i in range(12)])
        pack, _ = build_full_pack.build(meta, self._static(), self._odds())
        self.assertEqual(validate_pack.validate(pack), [])
        pack["static"]["data"]["unlockables"]["DA_NotAChampion19"] = \
            pack["static"]["data"]["unlockables"]["champions0"]
        pack["static"]["counts"]["unlockables"] += 1
        self.assertTrue(any("not in champions" in e for e in validate_pack.validate(pack)))
        pack2, _ = build_full_pack.build(meta, self._static(), self._odds())
        pack2["static"]["data"]["unlockables"]["champions0"]["conditions"] = []
        self.assertTrue(any("conditions" in e for e in validate_pack.validate(pack2)))
        pack2["static"]["data"]["unlockables"]["champions0"]["conditions"] = [
            {"name": "n", "description": "d", "requiredValue": 1}]
        pack2["static"]["data"]["unlockables"]["champions0"]["requiredPlayerLevel"] = -1
        self.assertTrue(any("requiredPlayerLevel" in e for e in validate_pack.validate(pack2)))

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"tools"/"meta_pack"/"collect_metatft_crosscheck.py").exists(),
                         "cross-check collector only in private repo")
    def test_metatft_crosscheck_internal_only(self):
        import importlib.util
        spec=importlib.util.spec_from_file_location("cc","tools/meta_pack/collect_metatft_crosscheck.py")
        cc=importlib.util.module_from_spec(spec); spec.loader.exec_module(cc)
        items=",".join('{"@type":"ListItem","position":%d,"name":"C%d","url":"https://metatft.cc/en/comps/x%d","description":"Tier S \u00b7 Avg 4.10 \u00b7 Top 4 57.0%% \u00b7 Win 14.0%% \u00b7 Pick 5.0%%"}'%(i,i,i) for i in range(1,13))
        html=('<script type="application/ld+json">{"@graph":['
          '{"@type":"Dataset","description":"stats, patch 19.2.","license":"https://metatft.cc/legal#terms",'
          '"measurementTechnique":"Based on 12,660 ranked matches on the VN2 server from the last 3 days",'
          '"temporalCoverage":"a/b","dateModified":"2026-12-21T04:41:43Z"},'
          '{"@type":"ItemList","name":"Best TFT comps - patch 19.2","itemListElement":['+items+']}]}</script>')
        cross=cc.parse(html)
        self.assertEqual((cross["patch"],cross["region_segment"],cross["sample_matches"],cross["comp_count"]),("19.2","VN2",12660,12))
        meta=sample_pack(decks=[{"id":str(i),"units":[]} for i in range(12)])
        pack,manifest=build_full_pack.build(meta,self._static(),self._odds(),cross)
        self.assertEqual(pack["cross_check"]["patch_agreement"],"match")
        self.assertIsNone(pack["rank_segment"])  # OP.GG segment not overwritten
        self.assertEqual(validate_pack.validate(pack),[])
        self.assertEqual(validate_pack.validate_manifest(pack,manifest),[])
        pack["cross_check"]["internal_only"]=False
        self.assertTrue(any("cross_check" in e for e in validate_pack.validate(pack)))

if __name__ == "__main__":
    unittest.main()
