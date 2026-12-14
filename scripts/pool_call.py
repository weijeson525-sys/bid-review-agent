#!/usr/bin/env python3
"""号池长生成调用 + 文本工具协议 (v1.10.0).

Why this shape: calling an OpenAI-compatible pool router from a remote VM
through a CONNECT/tailnet relay drops idle connections after ~30s, which
kills any long generation (measured 2026-12-14: relay idle cutoff ~30.4s;
the same request issued ON the router host against loopback ran 300.8s /
22859 chars to completion, non-streaming). So the caller script is shipped
over SSH stdin and executed on the router host itself; the API key is read
there, in-process, from a local key file and never leaves that host (never
printed, never written to disk, never returned).

Configuration is environment-only (no host/IP/key-path in this file, so the
skill can live in a public repo):
  POOL_SSH_CMD    ssh wrapper command, e.g. "/path/to/ssh-wrapper.sh"
                  (invoked as: $POOL_SSH_CMD 'sudo python3 -' < runner)
  POOL_KEY_FILE   key file path ON THE ROUTER HOST: JSON list of
                  {"name": ..., "api_key": ...} entries
  POOL_KEY_NAME   which entry to use
  POOL_ROUTER_URL chat-completions URL as seen FROM the router host
                  (default http://127.0.0.1:3000/v1/chat/completions)
  POOL_MODEL      model name (default gpt-latest)

Text tool protocol (borrowed mechanism): instead of native `tools`
parameters (which some bridge layers silently drop), the model is told to
emit either
  <tool_calls>[{"name": "...", "arguments": {...}}]</tool_calls>
or
  <final_answer>...</final_answer>
The harness parses, executes whitelisted LOCAL deterministic tools, feeds
results back, and loops. Numbers are always computed by tools, never by
the model.

429/503 from the pool = hard stop (PoolRateLimit), no retry storm.
Other failures retry a bounded number of times with variant tweaks.

CLI:
  pool_call.py ask --prompt-file P [--system-file S] [--max-tokens N]
  pool_call.py tool-demo      # one calc round-trip, prints timing
Library:
  from pool_call import chat, chat_with_tools, PoolRateLimit
"""
import argparse
import ast
import base64
import json
import os
import re
import subprocess
import sys
import time

# Runner executed on the router host. Payload arrives base64-embedded;
# the key is read here and used here only.
_RUNNER = r'''
import base64, json, re, sys, time, urllib.request, urllib.error
P = json.loads(base64.b64decode("__PAYLOAD__").decode("utf-8"))
key = None
with open(P["key_file"], encoding="utf-8") as f:
    for e in json.load(f):
        if e.get("name") == P["key_name"]:
            key = e.get("api_key"); break
if not key:
    print(json.dumps({"status": 0, "error": "key entry not found"})); sys.exit(0)
body = json.dumps({"model": P["model"], "messages": P["messages"],
                   "max_tokens": P["max_tokens"]}).encode("utf-8")
req = urllib.request.Request(P["url"], data=body, method="POST", headers={
    "Content-Type": "application/json",
    "Authorization": "Bearer " + key})
t0 = time.time()
try:
    with urllib.request.urlopen(req, timeout=P["timeout"]) as r:
        d = json.loads(r.read().decode("utf-8", "replace"))
    msg = (d.get("choices") or [{}])[0].get("message") or {}
    print(json.dumps({"status": 200, "sec": round(time.time() - t0, 1),
                      "content": msg.get("content") or "",
                      "finish_reason": (d.get("choices") or [{}])[0].get("finish_reason"),
                      "usage": d.get("usage")}, ensure_ascii=False))
except urllib.error.HTTPError as e:
    err = e.read().decode("utf-8", "replace")[:500]
    err = re.sub(r"(?i)(bearer\s+|api[_-]?key[\"']?\s*[:=]\s*[\"']?)[^\s\"']+",
                 r"\1<redacted>", err)
    print(json.dumps({"status": e.code, "sec": round(time.time() - t0, 1),
                      "error": err}, ensure_ascii=False))
except Exception as e:
    print(json.dumps({"status": 0, "sec": round(time.time() - t0, 1),
                      "error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
'''


class PoolRateLimit(RuntimeError):
    """429/503 from the pool: stop immediately, do not retry."""


class PoolError(RuntimeError):
    pass


def _cfg():
    cfg = {
        "ssh_cmd": os.environ.get("POOL_SSH_CMD", ""),
        "key_file": os.environ.get("POOL_KEY_FILE", ""),
        "key_name": os.environ.get("POOL_KEY_NAME", ""),
        "url": os.environ.get(
            "POOL_ROUTER_URL", "http://127.0.0.1:3000/v1/chat/completions"),
        "model": os.environ.get("POOL_MODEL", "gpt-latest"),
    }
    missing = [k for k in ("ssh_cmd", "key_file", "key_name") if not cfg[k]]
    if missing:
        raise PoolError(
            "缺少环境变量配置: " + ", ".join(
                "POOL_" + m.upper() for m in missing)
            + "（见 pool_call.py 文件头说明；密钥路径/主机不写进代码）")
    return cfg


def chat(messages, max_tokens=8000, timeout=900, retries=2, model=None):
    """One long generation via hub-local execution. Returns dict with
    content/sec/usage/finish_reason. timeout must cover the whole
    generation (>=600 for long outputs; no ~30s relay cutoff this way)."""
    if timeout < 600:
        raise PoolError("timeout 须 >=600s：长生成会被短超时误杀")
    cfg = _cfg()
    payload = {"key_file": cfg["key_file"], "key_name": cfg["key_name"],
               "url": cfg["url"], "model": model or cfg["model"],
               "messages": messages, "max_tokens": max_tokens,
               "timeout": timeout}
    script = _RUNNER.replace(
        "__PAYLOAD__",
        base64.b64encode(json.dumps(payload, ensure_ascii=False)
                         .encode("utf-8")).decode())
    last = None
    for attempt in range(retries + 1):
        t0 = time.time()
        try:
            r = subprocess.run([cfg["ssh_cmd"], "sudo python3 -"],
                               input=script, capture_output=True, text=True,
                               timeout=timeout + 120)
        except subprocess.TimeoutExpired:
            last = f"ssh/生成超时 >{timeout + 120}s"
            continue
        lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
        if not lines:
            last = f"hub无输出 rc={r.returncode} stderr={r.stderr[-300:]}"
            continue
        try:
            res = json.loads(lines[-1])
        except json.JSONDecodeError:
            last = f"hub输出非JSON: {lines[-1][:200]}"
            continue
        res["wall_sec"] = round(time.time() - t0, 1)
        if res.get("status") in (429, 503):
            raise PoolRateLimit(
                f"号池 {res['status']} 立停（不重试）: {res.get('error', '')[:200]}")
        if res.get("status") == 200 and res.get("content"):
            if res.get("finish_reason") == "length":
                # Truncated generation is not a complete answer.
                raise PoolError("号池回答被截断（finish_reason=length），"
                                "判不完整，不当成功；加大 max_tokens 重跑")
            return res
        last = f"status={res.get('status')} err={res.get('error', '')[:200]}"
        time.sleep(5 * (attempt + 1))
    raise PoolError(f"号池调用失败（重试{retries}次后）: {last}")


# ---- text tool protocol -------------------------------------------------

TOOL_PROTOCOL = """本对话接有本地确定性工具，机制如下：你输出工具请求标签后，系统会在本地执行并把结果作为下一条消息发回给你，然后你再继续。这就是调用工具的方式——不要声称自己无法调用工具，也不要在没有工具结果时给出数字结论。规则（严格遵守）：
- 需要工具时，只输出：<tool_calls>[{"name": "工具名", "arguments": {...}}]</tool_calls>，不要输出其他文字。可以一次请求多个工具。第一步通常先请求工具。
- 数字计算、金额核对、原文检索必须用工具，不许自己心算或凭记忆引用原文。
- 拿到工具结果后继续；全部完成后只输出：<final_answer>最终答复</final_answer>。
可用工具：
{tool_list}"""


def _parse_tool_reply(text):
    m = re.search(r"<tool_calls>(.*?)</tool_calls>", text, re.S)
    if m:
        raw = m.group(1).strip().strip("`")
        if raw.startswith("json"):
            raw = raw[4:].strip()
        return "tools", json.loads(raw)
    m = re.search(r"<final_answer>(.*?)</final_answer>", text, re.S)
    if m:
        return "final", m.group(1).strip()
    return "bare", text.strip()


def chat_with_tools(messages, tools, max_rounds=6, max_tokens=8000,
                    timeout=900):
    """tools: {name: (description, fn(arguments_dict) -> str)}.
    Only whitelisted names execute; unknown names get an error result
    fed back instead of running anything."""
    tool_list = "\n".join(f"- {n}: {d}" for n, (d, _) in tools.items())
    msgs = list(messages)
    proto = TOOL_PROTOCOL.replace("{tool_list}", tool_list)
    if msgs and msgs[0].get("role") == "system":
        msgs[0] = {"role": "system",
                   "content": msgs[0]["content"] + "\n\n" + proto}
    else:
        msgs.insert(0, {"role": "system", "content": proto})
    trace = []
    for rnd in range(1, max_rounds + 1):
        res = chat(msgs, max_tokens=max_tokens, timeout=timeout)
        try:
            kind, val = _parse_tool_reply(res["content"])
        except (json.JSONDecodeError, ValueError):
            kind, val = "bare", res["content"].strip()
        trace.append({"round": rnd, "sec": res.get("sec"), "kind": kind})
        if kind == "final":
            return {"answer": val, "trace": trace}
        if kind == "bare":
            # Model ignored protocol: one corrective nudge, then accept.
            if rnd == max_rounds:
                return {"answer": val, "trace": trace,
                        "warning": "模型未按工具协议输出，原样返回"}
            msgs.append({"role": "assistant", "content": res["content"]})
            msgs.append({"role": "user", "content":
                         "请按协议输出：需要工具用<tool_calls>，"
                         "完成用<final_answer>包裹最终答复。"})
            continue
        results = []
        for call in val if isinstance(val, list) else [val]:
            name = call.get("name", "")
            args = call.get("arguments") or {}
            if name not in tools:
                out = f"错误：工具 {name} 不在白名单，未执行"
            else:
                try:
                    out = str(tools[name][1](args))
                except Exception as e:  # tool errors go back to the model
                    out = f"工具执行错误：{type(e).__name__}: {e}"
            results.append({"name": name, "arguments": args, "result": out})
            trace[-1].setdefault("calls", []).append(
                {"name": name, "arguments": args, "result": out[:200]})
        msgs.append({"role": "assistant", "content": res["content"]})
        msgs.append({"role": "user", "content":
                     "工具结果：\n" + json.dumps(results, ensure_ascii=False)})
    raise PoolError(f"工具协议超过 {max_rounds} 轮未出 final_answer")


# ---- built-in deterministic tools ----------------------------------------

def tool_calc(args):
    """Safe arithmetic via AST whitelist. args: {"expr": "100*20000"}"""
    expr = str(args.get("expr", ""))
    tree = ast.parse(expr, mode="eval")
    ops = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b,
           ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b,
           ast.Mod: lambda a, b: a % b, ast.Pow: lambda a, b: a ** b,
           ast.USub: lambda a: -a, ast.UAdd: lambda a: +a}

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in ops:
            if isinstance(n.op, ast.Pow):
                base, exp = ev(n.left), ev(n.right)
                if abs(exp) > 1000 or (abs(base) > 1 and
                                       abs(exp) * len(str(abs(base))) > 10000):
                    raise ValueError("幂运算规模超限，拒绝（防 9**9**9 卡死）")
                return base ** exp
            return ops[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in ops:
            return ops[type(n.op)](ev(n.operand))
        raise ValueError(f"不允许的表达式节点: {type(n).__name__}")

    return f"{expr} = {ev(tree)}"


def tool_check_amount_upper(args):
    """Chinese uppercase amount -> number. args: {"upper": "陆佰伍拾万元整"}"""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from check_amounts import parse_upper
    upper = str(args.get("upper", ""))
    return f"{upper} = {parse_upper(upper):,.2f} 元"


def make_search_tool(corpus, label="原文"):
    """Verbatim search in a fixed corpus. args: {"keyword": "..."}"""
    def _search(args):
        kw = str(args.get("keyword", ""))
        if not kw:
            return "错误：keyword 为空"
        hits = []
        for i, line in enumerate(corpus.splitlines(), 1):
            if kw in line:
                hits.append(f"L{i}: {line.strip()[:160]}")
        return "\n".join(hits[:20]) if hits else f"{label}中未找到「{kw}」"
    return _search


BUILTIN_TOOLS = {
    "calc": ('算术复算，arguments={"expr": "100*20000"}', tool_calc),
    "check_amount_upper": (
        '大写金额转数字，arguments={"upper": "陆佰伍拾万元整"}',
        tool_check_amount_upper),
}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("ask")
    a.add_argument("--prompt-file", required=True)
    a.add_argument("--system-file")
    a.add_argument("--max-tokens", type=int, default=8000)
    a.add_argument("--timeout", type=int, default=900)
    sub.add_parser("tool-demo")
    args = ap.parse_args()
    try:
        if args.cmd == "ask":
            msgs = []
            if args.system_file:
                msgs.append({"role": "system", "content":
                             open(args.system_file, encoding="utf-8").read()})
            msgs.append({"role": "user", "content":
                         open(args.prompt_file, encoding="utf-8").read()})
            res = chat(msgs, max_tokens=args.max_tokens, timeout=args.timeout)
            print(res["content"])
            print(f"\n[pool] sec={res.get('sec')} wall={res.get('wall_sec')} "
                  f"finish={res.get('finish_reason')} usage={res.get('usage')}",
                  file=sys.stderr)
            return 0
        # tool-demo: amount check that requires both tools
        t0 = time.time()
        out = chat_with_tools(
            [{"role": "system", "content": "你是审标助手，数字必须用工具复算。"},
             {"role": "user", "content":
              "投标函写：投标总价人民币陆佰伍拾万元整（¥6,500,000.00）。"
              "报价表：展柜制作100套×20,000元，表内合价写1,900,000元。"
              "请核对：(1)大写与小写是否一致；(2)展柜合价是否正确，差多少。"}],
            BUILTIN_TOOLS)
        print(out["answer"])
        print(f"\n[tool-demo] rounds={len(out['trace'])} "
              f"total_sec={round(time.time() - t0, 1)} "
              f"trace={json.dumps(out['trace'], ensure_ascii=False)}",
              file=sys.stderr)
        return 0
    except PoolRateLimit as e:
        print(f"RATE_LIMIT_STOP: {e}", file=sys.stderr)
        return 3
    except PoolError as e:
        print(f"POOL_ERROR: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
