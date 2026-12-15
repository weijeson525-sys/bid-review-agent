#!/usr/bin/env python3
"""Isolated long-doc lane patch (round23 A, NOT merged to skill trunk).

Problem: semantic_lane.judge_batch_chunked resends the FULL tender text in
every batch prompt plus retrieved bid excerpts. With tender >24k chars the
prompt exceeds the pool input ceiling (~28k chars / <20k token) -> empty
content / 503. A >=60k-char tender+bid project cannot be judged at all.

Patch: prompt = clause texts (themselves tender excerpts) + retrieved bid
chunks only (top-2 chunks of 2000 chars per clause, excerpt capped at
14000 chars, clauses in order get priority). No full-tender resend.
All other logic (derive/prune/guard/consolidate/collect) reused unchanged
from the skill module via monkeypatch of judge_batch_chunked.
"""
import os, sys
SKILL_SCRIPTS = os.path.expanduser(
    "~/workspace/custom-skills/bid-review-agent/scripts")
sys.path.insert(0, SKILL_SCRIPTS)
import semantic_lane as base  # noqa: E402

EXCERPT_CAP = 14000
CHUNK_CHARS = 2000
TOPK = 2


def judge_batch_chunked_long(tender, bid, clauses, chunk_chars=3000,
                             topk=3, note="", batch_token_ceiling=8000):
    chunks = base.split_chunks(bid, size=CHUNK_CHARS)
    picked, rmap = {}, {}
    for c in clauses:
        hits = base.retrieve(c["text"], chunks, topk=TOPK)
        rmap[c["id"]] = [h["id"] for h in hits]
        for h in hits:
            picked.setdefault(h["id"], h)
    # cap excerpt: keep chunks in clause-priority order of first need
    ordered, seen, total = [], set(), 0
    for c in clauses:
        for hid in rmap[c["id"]]:
            if hid in seen:
                continue
            h = picked[hid]
            if total + len(h["text"]) > EXCERPT_CAP and ordered:
                continue
            seen.add(hid); ordered.append(h); total += len(h["text"])
    excerpt = "\n\n".join(
        "[%s%s]\n%s" % (h["id"],
                        (" " + h["volume"]) if h.get("volume") else "",
                        h["text"])
        for h in sorted(ordered, key=lambda x: x["start"]))
    clause_txt = "\n".join(
        "%s: %s（相关片段 %s）" % (c["id"], c["text"],
         ",".join(rmap[c["id"]])) for c in clauses)
    prompt = ("[待判定条款（招标原文摘录）]\n" + clause_txt +
              "\n\n[投标文件相关片段]\n" + excerpt +
              base._batch_tail(clauses, note))
    assert len(prompt) < 20000, len(prompt)
    raw, sec, shape = base._call_pool(
        prompt, n_clauses=len(clauses),
        batch_token_ceiling=batch_token_ceiling)
    return raw, sec, rmap, len(prompt), shape


base.judge_batch_chunked = judge_batch_chunked_long

if __name__ == "__main__":
    sys.exit(base.main())
