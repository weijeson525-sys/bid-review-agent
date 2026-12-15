"""round21 multi-document lane: annex-volume carriers alarm-grade,
volume-aware chunking/retrieval, chunked prompt format, multi-file
volume input, judge candidate recall top5."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import semantic_lane as sl
import make_judge_prompts as mjp


def test_annex_volume_endnote_promoted():
    # round21 copies mines 0/4 alarm: carrier was 招标附件册《...》末页注
    t = ("招标附件册《投标文件格式》末页注：投标文件正本1份、副本6份，"
         "商务分册投标函所载份数须与实际提交一致，副本份数不足按"
         "形式审查不通过处理。")
    assert sl._clause_disposition(t) == ("keep", "隐含载体义务")


def test_front_table_row_promoted():
    t = ("招标附件册前附表第7行：投标保证金按项目预算的2%缴纳，"
         "证明材料分册回单金额须与商务分册声称一致且足额，不足额的"
         "投标无效。")
    assert sl._clause_disposition(t) == ("keep", "隐含载体义务")


def test_split_volumes_and_chunks_never_cross():
    bid = ("=== 投标商务分册 ===\n" + "商" * 2500 +
           "\n=== 投标报价分册 ===\n" + "价" * 2500)
    vols = sl.split_volumes(bid)
    assert [v[0] for v in vols] == ["投标商务分册", "投标报价分册"]
    chunks = sl.split_chunks(bid, size=2000)
    assert chunks and all(c["volume"] for c in chunks)
    for c in chunks:
        assert not ("商" in c["text"] and "价" in c["text"])


def test_retrieve_volume_diversity():
    bid = ("=== 投标商务分册 ===\n投标函副本4份正本1份 " + "商" * 1500 +
           "\n=== 投标证明材料分册 ===\n各分册份数与投标函一致 " + "证" * 1500 +
           "\n=== 投标报价分册 ===\n报价合计486万元 " + "价" * 1500)
    chunks = sl.split_chunks(bid, size=2000)
    hits = sl.retrieve("投标文件正本1份副本6份份数须一致", chunks, topk=3)
    assert len({h["volume"] for h in hits}) >= 2


def test_chunked_prompt_format_no_crash(monkeypatch=None):
    # excerpt format string had one %s for two args (TypeError);
    # capture prompt via stubbed pool call
    seen = {}

    def fake_call(prompt, n_clauses=10, batch_token_ceiling=8000):
        seen["prompt"] = prompt
        return "[]", 0.1, {}

    orig = sl._call_pool
    sl._call_pool = fake_call
    try:
        bid = ("=== 投标商务分册 ===\n投标总价486万元。\n"
               "=== 投标报价分册 ===\n报价合计492万元。")
        sl.judge_batch_chunked("招标正文", bid,
                               [{"id": "T01", "text": "投标总价须与报价合计一致"}],
                               chunk_chars=2000)
    finally:
        sl._call_pool = orig
    assert "[招标文件]" in seen["prompt"]
    assert "[投标文件相关片段]" in seen["prompt"]
    assert "投标商务分册" in seen["prompt"]


def test_read_volumes_multi_file():
    with tempfile.TemporaryDirectory() as d:
        p1 = os.path.join(d, "bid_business.txt")
        p2 = os.path.join(d, "bid_price.txt")
        open(p1, "w").write("商务内容")
        open(p2, "w").write("报价内容")
        text, vols = sl.read_volumes(p1 + "," + p2)
        assert vols == [p1, p2]
        assert "=== bid_business.txt ===" in text
        assert "=== bid_price.txt ===" in text
        text1, vols1 = sl.read_volumes(p1)
        assert text1 == "商务内容" and vols1 == [p1]


def test_judge_top_default_five():
    items = [{"ref": "T%d" % i, "text": "竣工验收单中标通知书合同三件 %d" % i}
             for i in range(8)]
    assert len(mjp.top("竣工验收单三件", items)) == 5


if __name__ == "__main__":
    test_annex_volume_endnote_promoted()
    test_front_table_row_promoted()
    test_split_volumes_and_chunks_never_cross()
    test_retrieve_volume_diversity()
    test_chunked_prompt_format_no_crash()
    test_read_volumes_multi_file()
    test_judge_top_default_five()
    print("round21 multidoc tests ok")
