"""round18: 预计算spec算术真错 + 严提示纪律在提示内。"""
import importlib.util, pathlib, random, sys
SC = pathlib.Path(__file__).resolve().parent.parent / "scripts"
def load(name):
    spec = importlib.util.spec_from_file_location(name, SC / f"{name}.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod
mm = load("make_mine_prompts"); gate = load("check_mine_arithmetic")
for idx, (sid, theme, obj, zone) in enumerate(mm.THEMES):
    mines = mm.specs_for(random.Random(1800 + idx), obj, zone)
    assert len(mines) == 15, sid
    assert len({m["check"]["type"] for m in mines}) == 12, sid
    for m in mines:
        bad, correct_vars, detail, _ = gate.recompute(m["check"])
        assert bad, (sid, m["id"], detail)
        assert gate.present(correct_vars, m["correct"]), (sid, m["id"])
for kw in ("逐字复制", "禁止「修正」", "13%", "漏mines整份作废", "两组不同团队"):
    assert kw in mm.TMPL, kw
print("test_make_mine_prompts OK 8 samples x15 mines, 12 types, all truly wrong")
