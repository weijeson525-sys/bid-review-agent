#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""部分响应确定性分流、缺项声明及归并。"""

import argparse
import copy
import json
import re
import sys
import unicodedata
from collections import Counter


GAP_AXES = {
    "numeric": r"\d|%|％|数量|数值|参数|比例|金额|单价|合计",
    "date": r"日期|期限|有效期|届满|截止|\d+\s*(天|日|年|月)|工期|时限|年月|年月日",
    "material": r"材料|证书|证明|附件|报告|复印件|原件|清单|名单",
    "redline": r"废标|无效|资格|★|▲|保证金|签章|盖章|密封|联合体|分包|控股|失信|否决投标|否决响应|实质性要求|实质性不响应|重大偏差|响应性审查",
    "process": r"程序|流程|记录|确认|协调|管理|安排|衔接|界面|流转|登记|共同|责任主体|具体措施|处理要求|考虑",
}

MISSING_MARKERS = (
    "未明确", "未说明", "未提供", "未承诺", "未体现", "未列明",
    "缺少", "缺失", "无法核实", "不够详细", "未见", "不完整",
    "未完整", "未提交", "未达到", "不足",
)

REFUSAL_MARKERS = (
    "拒绝", "不执行", "不予", "无法满足", "不承诺", "另行协商", "附条件",
)

ADVISORY_MARKERS = (
    "缺少", "未明确", "未说明", "未承诺", "未列明", "未提供",
)

PARTIAL_MARKERS = ("部分响应", "部分满足", "部分响应招标要求")


def _text(value):
    return str(value or "")


def _axes(text):
    text = _text(text)
    return [axis for axis, pattern in GAP_AXES.items()
            if re.search(pattern, text)] or ["vague"]


def _is_partial(finding):
    verdict = _text(finding.get("verdict", "")).strip()
    if verdict.startswith(("非部分", "不部分", "非属部分")):
        return False
    return verdict in PARTIAL_MARKERS or verdict.startswith("部分")


def _contains_refusal(text):
    return any(marker in _text(text) for marker in REFUSAL_MARKERS)


def _is_missing_segment(text):
    return any(marker in text for marker in MISSING_MARKERS)


def classify_gap(finding, clause_text):
    """获取已有缺项，或从reason中确定性抽取缺项。"""
    existing = finding.get("gap_items")
    if existing:
        # round28 D: never trust caller-supplied shape/axes. A string
        # item crashed the batch; a forged content_types=["process"]
        # on a 保证金 gap bypassed the redline hard guard. Normalize
        # shape and union declared axes with axes recomputed from text
        # (stricter wins).
        out = []
        items = existing if isinstance(existing, list) else [existing]
        for item in items:
            if isinstance(item, dict):
                gap = copy.deepcopy(item)
                gap["text"] = _text(gap.get("text", ""))
            else:
                gap = {"text": _text(item)}
            declared = gap.get("content_types")
            declared = [a for a in declared if isinstance(a, str)] \
                if isinstance(declared, list) else []
            recomputed = _axes(gap["text"])
            merged = list(dict.fromkeys(declared + recomputed))
            if set(merged) - {"vague"}:
                merged = [a for a in merged if a != "vague"]
            gap["content_types"] = merged or ["vague"]
            out.append(gap)
        # round30 D: existing gap_items must not swallow reason gaps
        _seen = {_text(g.get("text", "")) for g in out}
        _probe = dict(finding); _probe.pop("gap_items", None)
        for g in classify_gap(_probe, clause_text):
            if g["text"] not in _seen:
                out.append(g); _seen.add(g["text"])
        return out

    grade = _text(finding.get("grade", ""))
    gaps = []

    for segment in re.split(r"[；;。]", _text(finding.get("reason", ""))):
        segment = segment.strip()
        if not segment or not _is_missing_segment(segment):
            continue

        axes = _axes(segment)
        specific = any(axis in axes for axis in (
            "numeric", "date", "material", "redline"
        ))

        gaps.append({
            "text": segment,
            "content_types": axes,
            "mandatory": (
                "mandatory"
                if grade == "P0" or "redline" in axes
                else "unknown"
            ),
            "deviation": "",
            "specificity": "specific" if specific else "vague",
        })

    return gaps


def _longest_common_substring(a, b):
    """返回两个字符串的最长公共连续子串。"""
    a, b = _text(a), _text(b)
    if not a or not b:
        return None

    if len(a) > len(b):
        a, b = b, a

    previous = [0] * (len(a) + 1)
    best_len = 0
    best_end = 0

    for char in b:
        current = [0] * (len(a) + 1)
        for j, other in enumerate(a, 1):
            if char == other:
                current[j] = previous[j - 1] + 1
                if current[j] > best_len:
                    best_len = current[j]
                    best_end = j
        previous = current

    if best_len < 4:
        return None

    return a[best_end - best_len:best_end]


def build_declaration(finding, clause_text):
    """生成结构化缺项声明。"""
    declaration = []

    for gap in classify_gap(finding, clause_text):
        gap_text = _text(gap.get("text", ""))
        axes = gap.get("content_types") or _axes(gap_text)

        anchor = _longest_common_substring(gap_text, clause_text)

        if anchor is None:
            anchor_status = "failed"
        elif len(anchor) >= 6:
            anchor_status = "exact"
        else:
            anchor_status = "partial"

        if "redline" in axes or finding.get("grade") == "P0":
            severity = "high"
        elif any(axis in axes for axis in ("numeric", "date", "material")):
            severity = "medium"
        else:
            severity = "low"

        declaration.append({
            "gap_text": gap_text,
            "content_types": list(axes),
            "severity": severity,
            "anchor": anchor,
            "anchor_status": anchor_status,
        })

    return declaration


# ============================================================
# 补遗/更正硬保护
# 放置位置：triage_partial() 定义之前
# ============================================================

_SUPPLEMENT_CORRECTION_RE = re.compile(
    r"补遗|更正(?:公告|通知|文件|说明|内容|事项|要求|条款)?"
)

# 仅识别明确否定补遗/更正本身存在、发布、涉及或发生变更的表达。
# 不将否定响应动作、说明动作、落实动作视为否定补遗/更正。
_EXPLICIT_NEGATION_PREFIX_RE = re.compile(
    r"(?:"
    r"无(?:任何|相关)?"
    r"|未(?:曾)?发布(?:过)?"
    r"|未(?:曾)?出台(?:过)?"
    r"|不存在(?:任何|相关)?"
    r"|不涉及"
    r"|未涉及"
    r"|没有(?:任何|相关)?"
    r"|未(?:曾)?(?:出具|收到)(?:过)?"
    r"|非"
    r")\s*$"
)

_EXPLICIT_NEGATION_SUFFIX_RE = re.compile(
    r"^\s*(?:"
    r"(?:文件|公告|通知|事项|内容)?"
    r"(?:不存在|未发布|未出台)"
    r"|(?:文件|公告|通知|事项|内容)?无关"
    r"|(?:文件|公告|通知|事项|内容)?不涉及"
    r"|(?:未|没有|未曾)"
    r"(?:发生|发布|出台|变更|调整|修改|修订|涉及|包含|适用)"
    r"(?:本条款|本项目|本事项|该条款|该内容|该数值|相关内容)?"
    r")"
)

# 专门处理“本条款与补遗无关”等跨越关键词的否定关系。
_EXPLICIT_RELATION_NEGATION_RE = re.compile(
    r"(?:"
    r"(?:本条款|本项目|本事项|该条款|该内容|该数值)"
    r"(?:与|和|涉及)?"
    r")\s*(?:补遗|更正(?:公告|通知|文件)?)"
    r"\s*(?:完全)?(?:无关|无关联|不相关)"
)


def _supplement_occurrence_is_negated(text, start, end):
    """
    判断单次补遗/更正出现是否被明确否定。

    只判断关键词附近的局部语义，不使用整段文本的一票否决。
    """
    text = _text(text)

    prefix = text[max(0, start - 24):start]
    suffix = text[end:min(len(text), end + 40)]

    # 无补遗、未发布更正公告、不涉及补遗、非补遗事项。
    if _EXPLICIT_NEGATION_PREFIX_RE.search(prefix):
        return True

    # 补遗未变更本条款、更正公告未调整该数值。
    if _EXPLICIT_NEGATION_SUFFIX_RE.search(suffix):
        return True

    # 本条款与补遗无关。
    relation_text = text[max(0, start - 32):min(len(text), end + 24)]
    if _EXPLICIT_RELATION_NEGATION_RE.search(relation_text):
        return True

    return False


def _has_supplement_correction_hard_guard(*texts):
    """
    逐次扫描补遗/更正相关表述。

    任意一次出现未被明确否定，即触发硬保护。
    """
    for value in texts:
        text = _text(value)

        for match in _SUPPLEMENT_CORRECTION_RE.finditer(text):
            if not _supplement_occurrence_is_negated(
                text,
                match.start(),
                match.end(),
            ):
                return True

    return False


def _supplement_correction_guard_texts(
    clause_text,
    reason,
    evidence,
    gaps,
):
    """收集所有需要扫描的文本，不合并后做整体否定判断。"""
    texts = [
        _text(clause_text),
        _text(reason),
        _text(evidence),
    ]

    for gap in gaps or []:
        if isinstance(gap, dict):
            texts.append(_text(gap.get("text", "")))
        else:
            texts.append(_text(gap))

    return texts



def triage_partial(finding, clause_text):
    """执行单条部分响应三档分流。"""
    if not _is_partial(finding):
        return {
            "route": "not_applicable",
            "severity": "medium",
            "declaration": [],
            "reasons": ["非部分响应"],
            "hard_guards": [],
        }

    gaps = classify_gap(finding, clause_text)
    declaration = build_declaration(finding, clause_text)

    grade = _text(finding.get("grade", ""))
    evidence = _text(finding.get("evidence", ""))
    reason = _text(finding.get("reason", ""))
    combined = evidence + reason

    hard_guards = []
    if _has_supplement_correction_hard_guard(
        *_supplement_correction_guard_texts(clause_text, reason, evidence, gaps)
    ):
        hard_guards.append("涉及补遗/更正相关内容，触发硬保护")

    if grade!= "P1":
        hard_guards.append("grade不是P1")

    if not evidence.strip():
        hard_guards.append("缺少evidence")

    if _contains_refusal(combined):
        hard_guards.append("存在拒绝或附条件表述")

    if not gaps:
        hard_guards.append("缺项为空")

    for gap in gaps:
        axes = gap.get("content_types") or _axes(gap.get("text", ""))
        if any(axis in axes for axis in (
            "numeric", "date", "material", "redline"
        )):
            hard_guards.append("缺项包含具体要素或红线要素")
            break

    severity_rank = {"low": 0, "medium": 1, "high": 2}
    severity = max(
        (item["severity"] for item in declaration),
        key=lambda value: severity_rank[value],
        default="medium",
    )

    clause_axes = _axes(clause_text)
    clause_has_specific = any(
        axis in clause_axes
        for axis in ("numeric", "date", "material", "redline")
    )

    marker_count = sum(reason.count(marker) for marker in ADVISORY_MARKERS)

    all_advisory_axes = bool(gaps) and all(
        set(gap.get("content_types") or ["vague"]).issubset(
            {"vague", "process"}
        )
        for gap in gaps
    )

    advisory = (
        grade == "P1"
        and bool(evidence.strip())
        and bool(gaps)
        and all_advisory_axes
        and not _contains_refusal(combined)
        and (
            not clause_has_specific
            or marker_count <= 1
        )
    )

    # round28 D: a clause carrying redline axes （保证金/无效/资格/★▲…)
    # never routes advisory on a vague gap, whatever marker_count says.
    # (specific-but-not-redline single-marker advisory is the round27
    # gated design and stays.)
    if "redline" in clause_axes:
        hard_guards.append("条款含红线要素")

    if hard_guards:
        route = "retain"
        reasons = ["触发硬保护，不允许降级"]
    elif advisory:
        route = "advisory"
        reasons = ["满足P1模糊缺项降级条件"]
    else:
        route = "retain"
        reasons = ["未同时满足advisory全部条件"]

    return {
        "route": route,
        "severity": severity,
        "declaration": declaration,
        "reasons": reasons,
        "hard_guards": hard_guards,
    }


def _normalize_evidence(evidence):
    """提取可用于归并的规范化证据片段。"""
    result = set()

    for fragment in re.split(r"[；;]", _text(evidence)):
        normalized = "".join(
            char for char in fragment
            if not char.isspace()
            and not unicodedata.category(char).startswith("P")
        )
        if len(normalized) > 6:
            result.add(normalized)

    return result


def _bigrams(text):
    normalized = "".join(
        char for char in _text(text)
        if not char.isspace()
    )
    return {
        normalized[i:i + 2]
        for i in range(len(normalized) - 1)
    }


def _jaccard(a, b):
    left, right = _bigrams(a), _bigrams(b)
    if not left and not right:
        return 0.0  # r32D 空理由不得判同事项
    union = left | right
    return len(left & right) / len(union) if union else 1.0


class _UnionFind:
    def __init__(self, size):
        self.parent = list(range(size))
        self.size = [1] * size

    def find(self, x):
        while self.parent[x]!= x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b, limit=12):
        a, b = self.find(a), self.find(b)

        if a == b or self.size[a] + self.size[b] > limit:
            return False

        self.parent[b] = a
        self.size[a] += self.size[b]
        return True


def _merge_groups(retained):
    """只归并retain的部分响应，单组最多12条。"""
    count = len(retained)
    uf = _UnionFind(count)
    evidence_sets = [
        _normalize_evidence(item.get("evidence", ""))
        for item in retained
    ]

    for i in range(count):
        for j in range(i + 1, count):
            if not evidence_sets[i].intersection(evidence_sets[j]):
                continue

            jac = _jaccard(
                retained[i].get("reason", ""),
                retained[j].get("reason", ""),
            )
            if jac < 0.5:
                continue
            # round28 D: same template evidence + similar reason can be
            # different matters （设备维护 vs 设备运输）. Below near-identical
            # reasons (jac<1.0), require a shared specific gap axis.
            def _spec_axes(item):
                axes = set()
                for gap in classify_gap(item, ""):
                    if isinstance(gap, dict):
                        axes.update(gap.get("content_types") or [])
                return axes & {"numeric", "date", "material", "redline"}
            if jac < 1.0 and not (
                    _spec_axes(retained[i]) & _spec_axes(retained[j])):
                continue

            uf.union(i, j, limit=12)

    components = {}
    for index in range(count):
        root = uf.find(index)
        components.setdefault(root, []).append(index)

    groups = []

    for members in components.values():
        if len(members) < 2:
            continue

        ids = [
            retained[index].get("id")
            for index in members
        ]

        groups.append({
            "member_ids": ids,
            "representative_id": ids[0],
            "kind": "partial_root_group",
        })

    return groups


def triage_all(findings, clauses):
    """批量分流、归并并统计。"""
    # round28 D: duplicate clause ids must not silently keep the last
    # text (a redline clause overwritten by a vague one routed
    # advisory). Concatenate so every version stays visible to guards.
    clause_map = {}
    for item in clauses:
        if not isinstance(item, dict) or "id" not in item:
            continue
        text = _text(item.get("text", ""))
        _cid = str(item["id"])
        clause_map[_cid] = (
            clause_map[_cid] + "；" + text
            if _cid in clause_map else text)

    retained = []
    advisory = []

    partial_total = 0

    for original in findings:
        finding = copy.deepcopy(original)

        if not _is_partial(finding):
            result = {
                "route": "not_applicable",
                "severity": "medium",
                "declaration": [],
                "reasons": ["非部分响应"],
                "hard_guards": [],
            }
            finding["_triage"] = result
            retained.append(finding)
            continue

        partial_total += 1
        clause_text = clause_map.get(str(finding.get("id")), "")
        result = triage_partial(finding, clause_text)

        finding["_triage"] = result

        if result["route"] == "advisory":
            advisory.append(finding)
        else:
            retained.append(finding)

    partial_retained = sum(
        1 for item in retained if _is_partial(item)
    )
    partial_advisory = len(advisory)

    groups = _merge_groups([
        item for item in retained if _is_partial(item)
    ])

    merge_members = sum(
        len(group["member_ids"]) for group in groups
    )

    stats = {
        "partial_total": partial_total,
        "partial_retained": partial_retained,
        "partial_advisory": partial_advisory,
        "advisory_rate": (
            partial_advisory / partial_total
            if partial_total else 0.0
        ),
        "merge_groups": len(groups),
        "merge_members": merge_members,
        "burden_reduction": (
            min(1.0, (partial_advisory + sum(
                len(g["member_ids"]) - 1 for g in groups))
                / partial_total)
            if partial_total else 0.0
        ),
    }

    return {
        "retained": retained,
        "advisory": advisory,
        "groups": groups,
        "stats": stats,
    }


def main():
    parser = argparse.ArgumentParser(description="部分响应确定性分流")
    parser.add_argument("input", help="输入lane.json")
    parser.add_argument("-o", "--output", default="out.json")
    args = parser.parse_args()

    with open(args.input, "r", encoding="utf-8") as file:
        data = json.load(file)

    result = triage_all(
        data.get("findings", []),
        data.get("clauses", []),
    )

    with open(args.output, "w", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)

    print(json.dumps(result["stats"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
