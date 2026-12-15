# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Provenance capture at the structural-proposal/configuration merge boundary."""

import json
from pathlib import Path

from open_formal_cdc.config import parse_config
from open_formal_cdc.flow import structural
from open_formal_cdc.structural import to_config
from open_formal_cdc.structural.analysis import StructCrossing, Structure

DATA = Path(__file__).parent / "data"


def _config(tmp_path, top, extra=None):
    raw = {"design": {"top": top, "files": ["dummy.sv"]},
           "clocks": [{"name": "a", "port": "clk_a"}, {"name": "b", "port": "clk_b"}],
           "inputs": [{"port": "go", "clock": "a"}, {"port": "din", "clock": "a"}],
           "options": {"provenance": True}}
    if extra:
        raw.update(extra)
    return parse_config(raw, tmp_path / "ofcdc.yaml")


def _netlist(tmp_path, name):
    frontend = tmp_path / "base" / "frontend"
    frontend.mkdir(parents=True)
    (frontend / "netlist.json").write_bytes((DATA / f"{name}.json").read_bytes())


def _capture(tmp_path):
    return json.loads((tmp_path / "_provenance" / "base.json").read_text())


def test_shared_monitor_records_all_crossing_links(tmp_path):
    cfg = _config(tmp_path, "handshake_mux")
    _netlist(tmp_path, "handshake_mux")
    structural(cfg, tmp_path, cfg.variants)
    data = _capture(tmp_path)
    check = next(c for c in data["selected"]["checks"] if c["name"] == "hs_u_tx_req")
    assert check["origin"] == "automatic"
    assert set(check["crossings"]) == {"u_tx.req->u_req_sync.s1", "u_rx.ack->u_ack_sync.s1",
                                       "u_tx.data->u_rx.data_out"}
    shared = [e for e in data["proposals"]["checks"]
              if e["name"] == "hs_u_tx_req" and e["requested_name"] == "hs_u_tx_req"]
    assert len(shared) == 3 and sum(e["deduplicated"] for e in shared) == 2


def test_explicit_crossing_suppresses_proposal_but_not_name_prefix(tmp_path):
    cfg = _config(tmp_path, "gray_sync", {
        "crossings": [{"name": "manual", "from": {"signal": "u_tx.ptr", "clock": "a"},
                       "to": {"signal": "u_sync.s1", "clock": "b"}, "scheme": "ndff_bus"}],
        "options": {"provenance": True, "meta_checks": True}})
    _netlist(tmp_path, "gray_sync")
    structural(cfg, tmp_path, cfg.variants)
    data = _capture(tmp_path)
    manual = next(x for x in data["selected"]["crossings"] if x["crossing"]["name"] == "manual")
    assert manual["origin"] == "explicit_yaml" and manual["crossing"]["checks"] == []
    suppressed = next(x for x in data["proposals"]["crossings"] if "suppressed" in x)
    assert "same endpoints" in suppressed["suppressed"]
    gray = next(c for c in data["selected"]["checks"] if c["name"] == "gray_u_tx_ptr")
    meta = next(c for c in data["selected"]["checks"] if c["name"] == "meta_u_tx_ptr")
    assert gray["origin"] == "automatic" and gray["crossings"] == []
    assert meta["origin"] == "automatic_option"
    assert any(a["kind"] == "unlinked_automatic_check" and a["check"] == "gray_u_tx_ptr"
               for a in data["ambiguities"])


def test_name_collision_is_exported():
    crossings = []
    for name, src, dst in (("x1", "a.b", "d1"), ("x2", "a/b", "d2")):
        crossings.append(StructCrossing(name=name, src=src, src_domain="a", dst=dst, dst_domain="b",
                                        src_clock="a", dst_clock="b", scheme="ndff_bus", src_kind="ff"))
    events = []
    _, checks, _ = to_config(Structure({}, crossings, [], [], {}), {"a", "b"}, events=events)
    assert [c.name for c in checks] == ["gray_a_b", "gray_a_b_2"]
    assert events[0]["name_collision"] is False
    assert events[1]["name_collision"] is True and events[1]["renamed"] is True
