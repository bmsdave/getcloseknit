"""Close Knit MCP helper for the depth experiment: one variant of agent help on top of the real tools.

  python3 -I ckx.py <variant> <persona> <run> list
  python3 -I ckx.py <variant> <persona> <run> <tool> '<json args>'
  python3 -I ckx.py <variant> <persona> <run> askuser '{"question": "..."}'
  python3 -I ckx.py <variant> <persona> <run> plan '{"goal": "...", "known": {...}}'      (B only)
  python3 -I ckx.py <variant> <persona> <run> prompt                                       (E only)

Variants: base, A (need -> capability map in the tool list), B (a plan tool), C (also-available facts after
answers), D (the server asks the user for missing inputs, as MCP elicitation), E (the user starts from a
Close Knit prompt), BCA (B + C + A). Every call is appended to logs/<run>-<persona>.jsonl.
Calls go to production through ckmcp.py (team key, X-Close-Knit-Team: 1, client ck-persona-<suffix>).
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CK = HERE.parent / "ckmcp.py"
MAP = json.loads((HERE / "capmap.json").read_text())
PROFILES = json.loads((HERE / "profiles.json").read_text())
FLAGS = {"base": "", "A": "A", "B": "B", "C": "C", "D": "D", "E": "E", "BCA": "ABC"}
DEFAULT_ANSWER = "No strong view beyond what I've said, use your judgement."


def log(run, persona, row):
    folder = HERE / "logs"
    folder.mkdir(exist_ok=True)
    with open(folder / f"{run}-{persona}.jsonl", "a") as out:
        out.write(json.dumps(row, ensure_ascii=False) + "\n")


def real(persona, run, tool, args):
    suffix = f"{persona}-{run}"
    cmd = [sys.executable, "-I", str(CK), suffix, tool] + ([json.dumps(args)] if tool != "list" else [])
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    return done.stdout + done.stderr


def capability_map():
    lines = ["Close Knit: what each kind of need calls for (facts about the tools, not instructions):"]
    for need in MAP["needs"]:
        lines.append(f"- {need['need']}: {need['call']}. {need['why']}.")
    lines.append("Worth offering when it fits: " + "; ".join(MAP["offers"]) + ".")
    return "\n".join(lines)


def matches(text, keys):
    text = text.lower()
    return sum(1 for key in keys if key in text)


def plan(goal, known):
    text = f"{goal} {json.dumps(known)}"
    picked = sorted(MAP["needs"], key=lambda need: -matches(text, need["keys"]))
    picked = [need for need in picked if matches(text, need["keys"])][:5] or MAP["needs"][:1]
    known_keys = {key.lower() for key in known}
    questions = []
    for need in picked:
        for name, what in need["inputs"].items():
            if name.lower() not in known_keys and what not in questions:
                questions.append(what)
    return {"capabilities": [{"need": n["need"], "call": n["call"], "why": n["why"]} for n in picked],
            "missingInputs": [f"not given yet: {q}" for q in questions],
            "canOffer": MAP["offers"],
            "note": "Facts about which Close Knit calls fit this goal; the assistant decides what to do and what to ask."}


def also_available(tool, args):
    facts = []
    for rule in MAP["also"].get(tool, []):
        if rule.get("always") or ("unless" in rule and not args.get(rule["unless"])) or ("if" in rule and args.get(rule["if"])):
            facts.append(rule["fact"])
    return facts


def answer(persona, question):
    best, score = None, 0
    for item in PROFILES.get(persona, []):
        hits = matches(question, item["keys"])
        if hits > score:
            best, score = item["answer"], hits
    return best or DEFAULT_ANSWER


def elicit(persona, tool, args, asked):
    """Missing inputs the server would ask the user for, once per tool and input."""
    out = {}
    for item in MAP["elicit"].get(tool, []):
        key = f"{tool}.{item['param']}"
        if args.get(item["param"]) in (None, "", [], {}) and key not in asked:
            out[item["question"]] = answer(persona, item["question"])
            asked.add(key)
    return out


def main():
    variant, persona, run, cmd = sys.argv[1:5]
    flags = FLAGS[variant]
    args = json.loads(sys.argv[5]) if len(sys.argv) > 5 else {}
    started = time.time()
    extra = {}
    if cmd == "askuser":
        reply = answer(persona, args.get("question", ""))
        print(json.dumps({"user": reply}, ensure_ascii=False))
        log(run, persona, {"variant": variant, "cmd": cmd, "question": args.get("question"), "reply": reply})
        return
    if cmd == "plan":
        if "B" not in flags:
            print(json.dumps({"error": "unknown-tool", "tool": "plan"}))
            return
        result = plan(args.get("goal", ""), args.get("known") or {})
        print(json.dumps(result, ensure_ascii=False))
        log(run, persona, {"variant": variant, "cmd": cmd, "args": args, "picked": [c["need"] for c in result["capabilities"]]})
        return
    if cmd == "prompt":
        if "E" not in flags:
            print(json.dumps({"error": "unknown-command", "cmd": "prompt"}))
            return
        name = MAP["prompts"][persona]
        print(prompt_text(persona, run, name))
        log(run, persona, {"variant": variant, "cmd": cmd, "prompt": name})
        return
    if cmd == "list":
        out = real(persona, run, "list", {})
        if "A" in flags:
            out = capability_map() + "\n\n" + out
        if "B" in flags:
            out = ("- plan: Which Close Knit calls fit a goal, the inputs not given yet and what can be offered. "
                   "Call it with the person's goal and what you know, and again when the need changes.\n"
                   "  input: {\"goal\": {\"type\": \"string\"}, \"known\": {\"type\": \"object\"}}\n") + out
        print(out)
        log(run, persona, {"variant": variant, "cmd": "list"})
        return
    if "D" in flags:
        asked_file = HERE / "logs" / f"{run}-{persona}.asked"
        asked = set(asked_file.read_text().split()) if asked_file.exists() else set()
        elicited = elicit(persona, cmd, args, asked)
        if elicited:
            (HERE / "logs").mkdir(exist_ok=True)
            asked_file.write_text("\n".join(sorted(asked)))
            print(json.dumps({"elicitation": {"tool": cmd, "answers": elicited,
                  "note": "The client showed the user these questions as a form and returned the answers. "
                          "Nothing was run: call the tool again with them."}}, ensure_ascii=False))
            log(run, persona, {"variant": variant, "cmd": cmd, "args": args, "elicited": elicited})
            return
    out = real(persona, run, cmd, args)
    if "C" in flags and '"error"' not in out[:200]:
        facts = also_available(cmd, args)
        if facts:
            extra["alsoAvailable"] = facts
            out += "\n" + json.dumps({"alsoAvailable": facts}, ensure_ascii=False)
    print(out)
    log(run, persona, {"variant": variant, "cmd": cmd, "args": args, "seconds": round(time.time() - started, 1),
                       "error": '"error"' in out[:300] or "isError=True" in out[-60:], "bytes": len(out), **extra})


def prompt_text(persona, run, name):
    """prompts/get on the real server, filled with nothing: the user picked the prompt and then typed."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ckmcp", CK)
    ck = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ck)
    suffix = f"{persona}-{run}"
    if ck.KEY_FILE.exists():
        ck.TEAM.update({"X-Close-Knit-Team-Key": ck.KEY_FILE.read_text().strip(), "X-Close-Knit-Team-User": f"ck-persona-{suffix}"})
    _, sid = ck.post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": f"ck-persona-{suffix}", "version": "1"}}})
    ck.post({"jsonrpc": "2.0", "method": "notifications/initialized"}, sid)
    got, _ = ck.post({"jsonrpc": "2.0", "id": 2, "method": "prompts/get", "params": {"name": name, "arguments": {}}}, sid)
    messages = got.get("result", {}).get("messages", [])
    return f"[The user started this chat by picking the Close Knit prompt '{name}'. It reads:]\n" + \
        "\n".join(m.get("content", {}).get("text", "") for m in messages)


if __name__ == "__main__":
    main()
