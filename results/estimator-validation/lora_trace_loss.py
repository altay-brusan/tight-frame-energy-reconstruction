"""Trace-driven packet loss on LoRaWAN: the decode-free estimate under the
losses a public LoRaWAN gateway campaign recorded.

Source of the losses: data/loed (fetched by data/loed/fetch.py), the LoED
data set of nine LoRaWAN gateways in central London (Bhatia et al., DATA '20,
Zenodo 4121430). A row is one uplink that one gateway received, with the
device address, the CRC status and the frame counter the device increments
with every uplink.

A link is one device address heard by one gateway. Its loss sequence is read
from the frame counter, under three assumptions the data article does not
state and this script therefore makes explicit:

  1. Only uplink data frames with a valid CRC count as received.
  2. Within a run of receptions whose counter rises by at most MAX_GAP from
     one reception to the next, every counter value that is absent was
     transmitted and lost on that link. A repeated value is one
     transmission. A counter that falls, or jumps by more than MAX_GAP,
     ends the run, which separates counter resets, device outages and
     addresses shared by several devices from losses. The first and the last
     eight counter values of a run are discarded, because a run begins and
     ends on a reception by construction.
  3. Eight consecutive counter values of a run are the eight packets of one
     block, in counter order. The campaign sent ordinary single uplinks and
     not frame payloads, minutes apart, so the trace supplies the loss
     pattern and its correlation at that time scale and nothing else.

A loss in this sense is a loss on the link whatever its cause. It includes an
uplink sent on a channel or at a time the gateway was not receiving, which
is one reason the loss rates are high and differ between the slots of a
block; the script does not separate that from a radio loss.

Runs shorter than MIN_RUN transmissions and links with fewer than MIN_BLOCKS
blocks are dropped, and so is a block with no survivor, as in every other
campaign. The evaluation is that of trace_driven_loss.py, whose evaluate()
is imported: the 255 survivor patterns weighted by their measured frequency,
with the packets in index order and in a per-block random order, pooled over
the links, on the nine signal pools of the main validation. The level bias in
index order is also given link by link.

    py -3 lora_trace_loss.py [directory holding the daily CSV files]

Output: results/lora_trace_loss.json
"""
from __future__ import annotations

import glob
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import trace_driven_loss as tdl                                # noqa: E402

RAW = HERE.parent.parent / "data" / "loed" / "raw"
P = tdl.P
MAX_GAP = 64            # counter steps; a larger jump ends the run
MIN_RUN = 64            # transmissions in a run
MIN_BLOCKS = 100        # blocks with a survivor for a link to be reported
UPLINK = {"010", "100"}                # unconfirmed and confirmed data up


def read_receptions(raw: Path) -> pd.DataFrame:
    """Valid uplink receptions, in time order within each link. The daily
    files are named dd_mm_yyyy.csv and are taken in date order; ISO time
    stamps sort as text, so no time stamp is parsed."""
    files = sorted(glob.glob(str(raw / "*.csv")),
                   key=lambda f: tuple(reversed(Path(f).stem.split("_"))))
    assert files, "run data/loed/fetch.py first"
    parts = []
    for f in files:
        d = pd.read_csv(f, usecols=["time", "device_address", "gateway", "crc_status", "mtype", "fcnt"],
                        dtype=str, on_bad_lines="skip")
        d = d.dropna()
        d = d[(d["crc_status"] == "1") & d["mtype"].str.zfill(3).isin(UPLINK) & d["fcnt"].str.fullmatch(r"\d+")]
        d = d.sort_values("time", kind="stable")
        parts.append(pd.DataFrame({"link": (d["gateway"] + "/" + d["device_address"]).astype("category"),
                                   "fcnt": d["fcnt"].astype(np.int64)}))
    d = pd.concat(parts, ignore_index=True)
    d["link"] = d["link"].astype("category")
    return d


def link_blocks(fcnt: np.ndarray) -> np.ndarray:
    """Blocks of eight consecutive counter values, True where received."""
    step = np.diff(fcnt)
    cuts = np.where((step < 0) | (step > MAX_GAP))[0] + 1
    blocks = []
    for run in np.split(fcnt, cuts):
        span = int(run[-1] - run[0] + 1)
        if span < MIN_RUN:
            continue
        got = np.zeros(span, dtype=bool)
        got[run - run[0]] = True
        # A run starts and ends on a reception by construction, so its first
        # and last P counter values are left out of the blocks.
        got = got[P:span - P]
        whole = len(got) // P * P
        blocks.append(got[:whole].reshape(-1, P))
    return np.vstack(blocks) if blocks else np.zeros((0, P), dtype=bool)


def main():
    raw = Path(sys.argv[1]) if len(sys.argv) > 1 else RAW
    rec = read_receptions(raw)
    print(f"receptions kept: {len(rec)}, links heard {rec['link'].nunique()}", flush=True)
    links, emp = {}, {}
    code = rec["link"].cat.codes.to_numpy()
    names = rec["link"].cat.categories
    order = np.argsort(code, kind="stable")
    fc = rec["fcnt"].to_numpy()[order]
    starts = np.flatnonzero(np.diff(code[order], prepend=-1))
    for a, b in zip(starts, np.append(starts[1:], len(order))):
        if b - a < MIN_RUN // 2:
            continue
        key = str(names[code[order[a]]])
        B = link_blocks(fc[a:b])
        B = B[B.any(axis=1)]
        if len(B) < MIN_BLOCKS:
            continue
        lost = ~B
        after_loss = lost[:, 1:][lost[:, :-1]]
        after_rx = lost[:, 1:][~lost[:, :-1]]
        links[key] = {"blocks": int(len(B)), "loss_rate": float(lost.mean()),
                      "slot_survival": B.mean(axis=0).tolist(),
                      "p_loss_after_loss": float(after_loss.mean()) if after_loss.size else None,
                      "p_loss_after_receive": float(after_rx.mean()) if after_rx.size else None,
                      "count_distribution": np.bincount(B.sum(axis=1), minlength=P + 1).tolist()}
        emp[key] = np.bincount(tdl.pattern_index(B), minlength=2 ** P).astype(float)
    assert links, "no link passed the selection"
    emp_all = sum(emp.values())
    blocks_all = int(emp_all.sum())
    K = tdl.K
    loss_all = float(1 - (emp_all * K).sum() / (P * blocks_all))
    lossy = {k: v for k, v in emp.items() if 0.05 <= links[k]["loss_rate"]}
    after = [(v["p_loss_after_loss"], v["p_loss_after_receive"]) for v in links.values()
             if v["p_loss_after_loss"] is not None and v["p_loss_after_receive"] is not None]
    res = {"selection": {"max_counter_gap": MAX_GAP, "min_run_transmissions": MIN_RUN,
                         "min_blocks_per_link": MIN_BLOCKS, "uplink_mtypes": sorted(UPLINK),
                         "block_slots": "eight consecutive frame-counter values, counter order"},
           "receptions_kept": int(len(rec)),
           "links_reported": len(links),
           "links_with_loss_rate_at_least_0.05": len(lossy),
           "gateways_with_a_link": len({k.split("/")[0] for k in links}),
           "blocks_with_a_survivor": blocks_all,
           "pooled_loss_rate": loss_all,
           "link_loss_rate_min": min(v["loss_rate"] for v in links.values()),
           "link_loss_rate_median": float(np.median([v["loss_rate"] for v in links.values()])),
           "link_loss_rate_max": max(v["loss_rate"] for v in links.values()),
           "links_where_loss_follows_loss_more_often": int(sum(a > b for a, b in after)),
           "links_with_both_conditionals": len(after),
           "pooled_count_distribution": [float(emp_all[K == k].sum()) for k in range(P + 1)],
           "links": links, "families": {}}
    print(f"links {len(links)} ({len(lossy)} with loss >= 5%), blocks {blocks_all}, pooled loss {loss_all:.3f}, "
          f"link loss {res['link_loss_rate_min']:.3f}..{res['link_loss_rate_max']:.3f}, "
          f"loss follows loss on {res['links_where_loss_follows_loss_more_often']}/{len(after)} links", flush=True)
    for src, fam in tdl.FAMILIES:
        X = tdl.pool(src, fam)
        E = np.sum(X ** 2, axis=0)
        Y = tdl.F.T @ X
        T = np.array([np.sum(Y[p] ** 2, axis=0) for p in tdl.PK])
        ratios = np.ones((2 ** P, X.shape[1]))
        for i in range(1, 2 ** P):
            S = np.where(tdl.MASKS[i])[0]
            ratios[i] = (tdl.n / (tdl.g * len(S))) * T[S].sum(axis=0) / E
        pooled = tdl.evaluate(ratios, E, emp_all)
        # Level bias of one link: the energy-weighted mean ratio of each
        # pattern, weighted by that link's pattern frequencies.
        rbar = (ratios * E).sum(axis=1) / E.sum()
        level = np.array([abs(float(v[1:] @ rbar[1:] / v[1:].sum()) - 1) for v in lossy.values()])
        fr = {"empirical_pooled": pooled,
              "level_bias_index_order_per_lossy_link": {
                  "worst": float(level.max()), "median": float(np.median(level)),
                  "p90": float(np.quantile(level, 0.9)),
                  "share_of_links_above_0.01": float(np.mean(level > 0.01))}}
        res["families"][f"{src}_{fam}"] = fr
        w = fr["level_bias_index_order_per_lossy_link"]
        print(f"{fam:11s} pooled: level {pooled['level_bias_index_order']:+.4f} block {pooled['worst_block_bias_index_order']:.3f} "
              f"gap {pooled['worst_gap_to_law_index_order']:.3f} perm {pooled['worst_block_bias_random_order']:.1e} | "
              f"lossy links level: worst {w['worst']:.4f} p90 {w['p90']:.4f} median {w['median']:.4f}", flush=True)
    (HERE / "results" / "lora_trace_loss.json").write_text(json.dumps(res, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
