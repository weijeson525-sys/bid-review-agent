import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "scripts"))
import partial_enum_guard as g  # noqa: E402
from partial_enum_guard import missing_enum, hard_protected  # noqa: E402


def test_enum_missing_blocks():
    clause = "自助借还设备维保须提供月度巡检记录、故障维修记录及备件更换清单。"
    ev = "我方承诺每月开展设备巡检，建立故障维修记录，并提交备件更换清单。"
    items, missing = missing_enum(clause, ev)
    assert items == ["月度巡检记录", "故障维修记录", "备件更换清单"]
    assert missing == ["月度巡检记录"]
    assert hard_protected({"evidence": ev, "reason": "细节不够充分"}, clause)


def test_enum_covered_passes():
    clause = "服务须包含需求调研、课程大纲编制及成果验收。"
    ev = "我方逐项实施需求调研、课程大纲编制及成果验收。"
    items, missing = missing_enum(clause, ev)
    assert missing == []


def test_shadow_default_off_noop():
    assert g.SHADOW_ENABLED is False
    items = [{"id": "x1", "grade": "P1", "route": "retain",
              "clause": "服务须包含需求调研、课程大纲编制及成果验收。",
              "evidence": "我方逐项实施需求调研、课程大纲编制及成果验收。",
              "reason": "细节不够充分"}]
    verdicts = {"x1": {"id": "x1", "label": "advisory",
                       "anchor": "逐项实施需求调研"}}
    out, stats = g.shadow_annotate(items, verdicts)
    assert out == items and stats["shadow_enabled"] is False
    # 开启也只标注影子字段, 不改处置
    out2, stats2 = g.shadow_annotate(items, verdicts, enabled=True)
    assert out2[0]["route"] == "retain"
    assert "shadow_would_demote" in out2[0] and stats2["shadow_enabled"]


if __name__ == "__main__":
    test_enum_missing_blocks()
    test_enum_covered_passes()
    test_shadow_default_off_noop()
    print("3 tests ok")
