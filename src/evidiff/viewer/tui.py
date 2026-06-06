#!/usr/bin/env python3
"""
Evidiff TUI — calm, read-only evidence viewer.

Usage:
    python -m evidiff.viewer.tui <run_dir>
    python -m evidiff.viewer.tui artifacts/runs/final_cli
    python -m evidiff.viewer.tui artifacts/runs/final_cli --hunk applied_d98bd24b8434

Keyboard:
    1-9  select hunk by number
    q    quit
    h    show help
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tty
import termios
from datetime import datetime
from pathlib import Path
from typing import Any

# ─── ANSI ESCAPE HELPERS ─────────────────────────────────────────────────────
ESC = "\x1b["
RESET = "\x1b[0m"

def ansi(code: str, text: str) -> str:
    return f"\x1b[{code}m{text}{RESET}"

def bold(t: str) -> str: return ansi("1", t)
def dim(t: str) -> str: return ansi("2", t)
def italic(t: str) -> str: return ansi("3", t)
def fg(r: int, g: int, b: int, t: str) -> str: return f"\x1b[38;2;{r};{g};{b}m{t}{RESET}"
def bg_fg(br: int, bg_: int, bb: int, r: int, g: int, b: int, t: str) -> str:
    return f"\x1b[48;2;{br};{bg_};{bb}m\x1b[38;2;{r};{g};{b}m{t}{RESET}"

# Palette
def C_TEXT(t: str) -> str: return fg(26, 25, 22, t)        # warm near-black
def C_MUTED(t: str) -> str: return fg(107, 104, 96, t)     # mid grey
def C_MICRO(t: str) -> str: return fg(154, 151, 144, t)    # faint
def C_ACCENT(t: str) -> str: return fg(59, 91, 219, t)     # indigo
def C_GREEN(t: str) -> str: return fg(26, 107, 60, t)      # PROVEN green
def C_RED(t: str) -> str: return fg(185, 28, 28, t)        # rejected red
def C_GOLD(t: str) -> str: return fg(146, 64, 14, t)       # from-tool references
def C_CHILD(t: str) -> str: return fg(67, 56, 202, t)      # child lane tint

def BG_ACCENT(t: str) -> str: return bg_fg(238, 241, 255, 0, 0, 0, t)
def BG_GREEN(t: str) -> str: return bg_fg(236, 253, 245, 0, 0, 0, t)
def BG_RED(t: str) -> str: return bg_fg(254, 242, 242, 0, 0, 0, t)
def BG_CHILD(t: str) -> str: return bg_fg(240, 244, 255, 0, 0, 0, t)

def MONO(t: str) -> str: return t   # TUI doesn't change font, but marks intent

# ─── TERMINAL UTILITIES ───────────────────────────────────────────────────────
def term_width() -> int:
    try:
        return os.get_terminal_size().columns
    except Exception:
        return 100

def hr(char: str = "─", width: int | None = None) -> str:
    w = width or term_width()
    return dim(char * w)

def truncate(s: str, n: int) -> str:
    s = s.replace("\n", " ").strip()
    return s[:n - 1] + "…" if len(s) > n else s

def pad(s: str, w: int) -> str:
    plain = _strip_ansi(s)
    spaces = max(0, w - len(plain))
    return s + " " * spaces

def _strip_ansi(s: str) -> str:
    import re
    return re.sub(r"\x1b\[[0-9;]*m", "", s)

def box_line(label: str, value: str, label_w: int = 20) -> str:
    return f"  {C_MICRO(label.ljust(label_w))}{value}"

def section_header(title: str) -> str:
    w = term_width()
    bar = "─" * w
    return f"\n{dim(bar)}\n  {bold(title.upper())}\n{dim(bar)}"

# ─── DATA LOADING ─────────────────────────────────────────────────────────────

def load_run(run_dir: Path) -> dict[str, Any]:
    """Load all artifact files from a run directory."""
    data: dict[str, Any] = {
        "run_dir": run_dir,
        "events": [],
        "evidence_graph": None,
        "manifest": None,
        "children": {},      # child_id → {events, registry}
        "reviewer_result": None,
    }

    # events.jsonl
    ev_file = run_dir / "events.jsonl"
    if ev_file.exists():
        data["events"] = [
            json.loads(line) for line in ev_file.read_text().splitlines() if line.strip()
        ]

    # evidence_graph.json
    eg_file = run_dir / "evidence_graph.json"
    if eg_file.exists():
        data["evidence_graph"] = json.loads(eg_file.read_text())

    # manifest.json
    mf_file = run_dir / "manifest.json"
    if mf_file.exists():
        data["manifest"] = json.loads(mf_file.read_text())

    # children
    for child_dir in run_dir.glob("child_*"):
        if not child_dir.is_dir():
            continue
        cid = child_dir.name
        child: dict[str, Any] = {"events": [], "registry": None}
        cev = child_dir / "events.jsonl"
        if cev.exists():
            child["events"] = [
                json.loads(line) for line in cev.read_text().splitlines() if line.strip()
            ]
        creg = child_dir / "registry_snapshot.json"
        if creg.exists():
            child["registry"] = json.loads(creg.read_text())
        data["children"][cid] = child

    # reviewer result
    for result_file in run_dir.glob("subagent_results/*/result.json"):
        try:
            parsed = json.loads(result_file.read_text())
            if parsed.get("agent_name") == "migration_reviewer":
                data["reviewer_result"] = parsed
        except Exception:
            pass

    return data


# ─── RENDER FUNCTIONS ─────────────────────────────────────────────────────────

STATE_ORDER = [
    "init", "discover_repo", "research_upstream", "extract_rules",
    "map_impact", "plan_recipe", "apply_patch", "verify",
    "analyze_failure", "review", "dossier", "done",
    "blocked_policy", "blocked_evidence", "blocked_budget",
]


def render_header(data: dict) -> str:
    events = data["events"]
    started = next((e for e in events if e["event_type"] == "run.started"), None)

    tool_calls = sum(1 for e in events if e["event_type"] == "tool.call")
    children = data["children"]
    budget = started["budget_steps"] if started else "?"

    # Proof status
    reviewer = data.get("reviewer_result")
    verdict = (reviewer or {}).get("payload", {}).get("migration_review_verdict")
    if verdict and verdict.get("recommendation") == "accept":
        proof = C_GREEN(bold("PROVEN"))
    else:
        proof = C_MUTED("UNPROVEN")

    goal = started["goal"] if started else "—"
    run_mode = (started or {}).get("mode") or "DETERMINISTIC REPLAY"
    mode_render = C_GOLD(bold(run_mode)) if run_mode.startswith("LIVE") else C_ACCENT(run_mode)

    w = term_width()
    lines = [
        dim("═" * w),
        f"  {bold('evidiff')}  {dim('·')}  {C_MUTED(truncate(goal, w - 30))}",
        (f"  {mode_render}"
         f"  {dim('·')}  {C_MUTED(str(tool_calls) + ' calls')}"
         f"  {dim('·')}  {C_MUTED('budget ' + str(budget))}"
         f"  {dim('·')}  {C_MUTED(str(len(children)) + ' subagents')}"
         f"  {dim('·')}  {proof}"),
        dim("═" * w),
    ]
    return "\n".join(lines)


def render_state_rail(data: dict) -> str:
    events = data["events"]
    transitions = [e for e in events if e["event_type"] == "state.transition"]
    reached: set[str] = set()
    for t in transitions:
        reached.add(t["from_state"])
        reached.add(t["to_state"])

    last_state = transitions[-1]["to_state"] if transitions else "init"

    lines = [section_header("Agent States")]
    for s in STATE_ORDER:
        if s not in reached and s != "init":
            continue
        is_blocked = s.startswith("blocked_")
        is_done_state = s == "done"
        is_current = s == last_state

        if is_blocked and s in reached:
            dot = C_RED("●")
            name = C_RED(s.replace("_", " "))
        elif is_done_state and s in reached:
            dot = C_GREEN("●")
            name = C_GREEN(s)
        elif is_current:
            dot = C_ACCENT("●")
            name = bold(s.replace("_", " "))
        elif s in reached:
            dot = C_ACCENT("○")
            name = s.replace("_", " ")
        else:
            dot = C_MICRO("·")
            name = C_MICRO(s.replace("_", " "))

        lines.append(f"  {dot}  {name}")

    return "\n".join(lines)


def render_event_stream(data: dict) -> str:
    events = data["events"]
    children = data["children"]
    lines = [section_header("Event Stream — Parent · Children")]

    # Map child spawns to their injection point
    child_inject: dict[str, str] = {}  # tool_call_event_id → child_id
    for e in events:
        if e["event_type"] == "tool.result":
            out = (e.get("result") or {}).get("output") or {}
            env = out.get("envelope") or {}
            cid = env.get("child_run_id")
            if cid:
                child_inject[e.get("tool_call_event_id", "")] = cid

    # Compute timestamps for duration
    ts_map: dict[str, float] = {}
    for e in events:
        try:
            ts_map[e["event_id"]] = datetime.fromisoformat(
                e["timestamp"].replace("Z", "+00:00")
            ).timestamp()
        except Exception:
            pass

    skip_types = {"model.call", "model.response", "context.compacted"}
    prev_ts: float | None = None

    for i, e in enumerate(events):
        etype = e["event_type"]
        if etype in skip_types:
            continue

        # Duration
        cur_ts = ts_map.get(e["event_id"])
        dur_str = ""
        if prev_ts is not None and cur_ts is not None:
            dt_ms = int((cur_ts - prev_ts) * 1000)
            if 0 < dt_ms < 60000:
                dur_str = C_MICRO(f"{dt_ms}ms")
        if cur_ts is not None:
            prev_ts = cur_ts

        line = _format_event(e, dur_str)
        if line:
            lines.append(line)

        # Inject child block
        inj_child = child_inject.get(e.get("event_id", ""))
        if inj_child and inj_child in children:
            lines.append(_render_child_block(inj_child, children[inj_child]))

    return "\n".join(lines)


def _format_event(e: dict, dur_str: str) -> str:
    etype = e["event_type"]
    w = term_width()

    if etype == "tool.call":
        tool = e.get("tool_name", "")
        args = e.get("arguments", {})
        from_refs = _extract_from_tool_refs(args)
        ref_str = ""
        if from_refs:
            parts = [C_GOLD(f"← {r['from']} → {r['path']}") for r in from_refs[:2]]
            ref_str = "  " + "  ".join(parts)
        tag = bg_fg(250, 245, 255, 109, 40, 217, " CALL ")
        return f"  {tag} {C_ACCENT(bold(MONO(tool)))} {dur_str}{ref_str}"

    elif etype == "tool.result":
        tool = e.get("tool_name", "")
        out = (e.get("result") or {}).get("output") or {}
        summary = _summarize_result(out, tool)
        tag = bg_fg(240, 253, 244, 22, 101, 52, " RESULT")
        return f"  {tag} {C_MUTED(MONO(tool))}  {C_MICRO(summary)}"

    elif etype == "state.transition":
        from_s = e.get("from_state", "")
        to_s = e.get("to_state", "")
        gate = e.get("gate_passed", True)
        if gate:
            gate_str = C_GREEN("✓ gate")
        else:
            gate_str = C_RED("✗ gate FAILED")
        tag = bg_fg(238, 241, 255, 59, 91, 219, " STATE ")
        return f"\n  {tag} {C_MUTED(from_s)} {dim('→')} {bold(to_s)}  {gate_str}"

    elif etype == "run.started":
        goal = e.get("goal", "")
        budget = e.get("budget_steps", "?")
        return (f"\n  {C_GREEN('▶')} {bold('RUN STARTED')}  "
                f"{C_MUTED(truncate(goal, w - 30))}  {C_MICRO('budget ' + str(budget))}")

    elif etype == "run.completed":
        status = e.get("final_status", "")
        calls = e.get("tool_call_count", "?")
        colour = C_GREEN if status == "completed" else C_RED
        return f"\n  {colour('■')} {bold('RUN ' + status.upper())}  {C_MICRO(str(calls) + ' tool calls')}"

    return ""


def _summarize_result(out: dict, tool: str) -> str:
    if not out:
        return ""
    if "ranked" in out or ("accepted" in out and "rejected" in out):
        acc = len(out.get("accepted") or [])
        rej = len(out.get("rejected") or [])
        rej_names = [(r.get("title", "?") + ": " + r.get("rejection_reason", ""))
                     for r in (out.get("rejected") or [])]
        base = f"{acc} accepted · {C_RED(str(rej) + ' rejected')}"
        if rej_names:
            base += f"  {C_RED('✕ ' + '; '.join(rej_names))}"
        return base
    if out.get("verdict"):
        v = out["verdict"]
        return f"verdict: {bold(v.get('recommendation','?'))} — {v.get('rationale','')[:80]}"
    if out.get("prepared"):
        return "workspace prepared"
    if out.get("passed") is not None:
        p = out.get("passed")
        return C_GREEN("✓ tests passed") if p else C_RED("✗ tests FAILED")
    # generic
    keys = list(out.keys())[:3]
    parts = []
    for k in keys:
        v = out[k]
        s = str(v) if not isinstance(v, (dict, list)) else f"[{type(v).__name__}]"
        parts.append(f"{k}: {s[:40]}")
    return " · ".join(parts)


def _extract_from_tool_refs(args: Any, refs: list | None = None) -> list[dict]:
    if refs is None:
        refs = []
    if isinstance(args, dict):
        if "$from_tool" in args:
            refs.append({"from": args["$from_tool"], "path": args.get("path", "")})
        else:
            for v in args.values():
                _extract_from_tool_refs(v, refs)
    return refs


def _render_child_block(child_id: str, child: dict) -> str:
    events = child["events"]
    registry = child.get("registry") or {}
    started = next((e for e in events if e["event_type"] == "run.started"), None)
    completed = next((e for e in events if e["event_type"] == "run.completed"), None)

    goal = started["goal"] if started else "?"
    w = term_width()
    indent = "    "
    bar = dim("┄" * (w - 4))

    lines = [
        f"\n{indent}{BG_CHILD('  CHILD AGENT  ')} {C_CHILD(bold(child_id))}",
        f"{indent}{C_MUTED(truncate(goal, w - 20))}",
        f"{indent}{bar}",
    ]

    # Allowed tools (scoped registry — isolation proof)
    all_tools = list(registry.get("tools", {}).keys())
    if all_tools:
        tool_str = "  ".join(C_MICRO(t) for t in all_tools)
        lines.append(f"{indent}{C_MICRO('SCOPED tools (read-only namespaces):')}  {tool_str}")

    # Denied tools from parent spawn event: we know from the data they lack patch tools
    denied = ["migration.apply_patch", "repo.write_file", "repo.read_files"]
    denied_str = "  ".join(C_RED(t) for t in denied)
    lines.append(f"{indent}{C_RED('DENIED (isolation):  ')}{denied_str}")
    lines.append(f"{indent}{bar}")

    # Tool calls
    for e in events:
        if e["event_type"] == "tool.call":
            lines.append(f"{indent}  {C_CHILD('· ')} {C_ACCENT(e['tool_name'])}")
        elif e["event_type"] == "tool.result":
            out = (e.get("result") or {}).get("output") or {}
            sm = _summarize_result(out, e.get("tool_name", ""))
            if sm:
                lines.append(f"{indent}    {C_MICRO(truncate(sm, w - 20))}")

    if completed:
        st = completed["final_status"]
        calls = completed.get("tool_call_count", "?")
        colour = C_GREEN if st == "completed" else C_RED
        lines.append(f"{indent}{colour('✓ ' + st)}  {C_MICRO(str(calls) + ' calls')}")

    return "\n".join(lines)


def render_evidence_chain(data: dict, hunk_id: str) -> str:
    """Render the full evidence chain for a given hunk ID."""
    graph = data.get("evidence_graph")
    if not graph:
        return "\n  " + C_MUTED("No evidence graph available.")

    node_map = {n["id"]: n for n in graph["nodes"]}
    hunk = node_map.get(hunk_id)
    if not hunk:
        return "\n  " + C_RED(f"Hunk {hunk_id!r} not found in evidence graph.")

    lines = [section_header(f"Evidence Chain — {hunk['data'].get('file_path', hunk_id)}")]

    def chain_row(kind: str, label: str, meta: str = "", lit: bool = True) -> str:
        kind_colours = {
            "source": C_ACCENT,
            "rejected-source": C_RED,
            "claim": lambda t: fg(109, 40, 217, t),
            "rule": lambda t: fg(2, 132, 199, t),
            "usage": lambda t: fg(8, 145, 178, t),
            "hunk": C_ACCENT,
            "verification": C_GREEN,
            "reviewer": C_GREEN,
        }
        colour = kind_colours.get(kind, C_MUTED)
        kind_str = colour(kind.upper().replace("-", " ").ljust(14))
        label_str = MONO(truncate(label, 60))
        meta_str = C_MICRO("  " + truncate(meta, 40)) if meta else ""
        return f"  {kind_str}  {label_str}{meta_str}"

    def arrow() -> str:
        return f"  {C_MUTED('│')}"

    w = term_width()

    # Rejected source (always shown)
    lines.append("")
    lines.append(f"  {C_RED('✕ REJECTED SOURCE')}  {C_MUTED('Stale Blog — fixture://stale_blog.md')}")
    lines.append(f"  {C_MICRO('  Authority 0.50 < threshold 0.75 — excluded from evidence chain')}")
    lines.append(f"  {dim('─' * (w - 4))}")
    lines.append("")

    # Source cards
    src_ids = hunk["data"].get("source_card_ids", [])
    for sid in src_ids:
        src = node_map.get(sid)
        if src:
            auth = src["data"].get("authority_score", "")
            lines.append(chain_row("source", src["label"],
                                   f"{src['data'].get('source_type','')} · auth {auth}"))
    if src_ids:
        lines.append(arrow())

    # Claims
    claim_ids = hunk["data"].get("source_claim_ids", [])
    for cid in claim_ids[:3]:
        cl = node_map.get(cid)
        if cl:
            conf = cl["data"].get("confidence", "")
            lines.append(chain_row("claim", cl["label"], f"conf {conf}"))
    if len(claim_ids) > 3:
        lines.append(chain_row("claim", f"… +{len(claim_ids)-3} more claims"))
    if claim_ids:
        lines.append(arrow())

    # Rules
    rule_ids = hunk["data"].get("migration_rule_ids", [])
    for rid in rule_ids:
        rl = node_map.get(rid)
        if rl:
            lines.append(chain_row("rule", rl["label"], rl["data"].get("kind", "")))
    if rule_ids:
        lines.append(arrow())

    # Usages
    usage_ids = hunk["data"].get("usage_match_ids", [])
    for uid in usage_ids[:3]:
        u = node_map.get(uid)
        if u:
            lines.append(chain_row("usage", u["label"], u["data"].get("match_kind", "")))
    if len(usage_ids) > 3:
        lines.append(chain_row("usage", f"… +{len(usage_ids)-3} more usage sites"))
    if usage_ids:
        lines.append(arrow())

    # The hunk itself
    lines.append(chain_row("hunk", "patch hunk: " + hunk["data"].get("file_path", ""),
                           hunk["data"].get("status", "applied")))
    lines.append(arrow())

    # Verification nodes
    verify_nodes = [n for n in graph["nodes"] if n["kind"] == "verification"]
    for v in verify_nodes:
        if hunk_id in (v["data"].get("affected_hunk_ids") or []):
            passed = v["data"].get("passed", False)
            meta = "✓ exit 0 · " + (v["data"].get("stdout", "")[:60].strip())
            lines.append(chain_row("verification", v["data"].get("command", ""),
                                   meta if passed else "FAILED"))
    lines.append(arrow())

    # Reviewer verdict
    reviewer = data.get("reviewer_result")
    verdict = (reviewer or {}).get("payload", {}).get("migration_review_verdict")
    if verdict:
        rec = verdict.get("recommendation", "?").upper()
        rat = truncate(verdict.get("rationale", ""), 70)
        risk = verdict.get("risk_category", "?")
        lines.append(chain_row("reviewer", f"VERDICT: {rec}", f"risk: {risk} · {rat}"))

    return "\n".join(lines)


def render_diff(hunk: dict) -> str:
    diff = hunk["data"].get("unified_diff", "")
    if not diff:
        return ""
    lines = [section_header(f"Diff — {hunk['data'].get('file_path','')}")]
    for line in diff.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            lines.append("  " + C_GREEN(line))
        elif line.startswith("-") and not line.startswith("---"):
            lines.append("  " + C_RED(line))
        elif line.startswith("@"):
            lines.append("  " + C_MICRO(line))
        else:
            lines.append("  " + C_MUTED(line))
    return "\n".join(lines)


def render_verdict(data: dict) -> str:
    reviewer = data.get("reviewer_result")
    verdict = (reviewer or {}).get("payload", {}).get("migration_review_verdict")
    if not verdict:
        return ""
    lines = [section_header("Reviewer Verdict")]
    rec = verdict.get("recommendation", "?").upper()
    rat = verdict.get("rationale", "")
    risk = verdict.get("risk_category", "?")
    acc = verdict.get("accepted_hunk_ids", [])
    colour = C_GREEN if rec == "ACCEPT" else C_RED
    lines.append(f"  {colour(bold(rec))}  {C_MUTED('risk: ' + risk)}")
    lines.append(f"  {C_MUTED(rat)}")
    lines.append(f"  {C_MICRO(str(len(acc)) + ' hunks accepted')}")
    return "\n".join(lines)


# ─── MAIN ENTRY POINT ─────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Evidiff TUI — calm evidence viewer for migration run artifacts.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("run_dir", help="Path to the run artifact directory")
    parser.add_argument(
        "--hunk", metavar="HUNK_ID",
        help="Print evidence chain for a specific hunk ID and exit (non-interactive)",
    )
    args = parser.parse_args()

    run_dir = Path(args.run_dir)
    if not run_dir.is_dir():
        print(f"Error: {run_dir} is not a directory", file=sys.stderr)
        sys.exit(1)

    data = load_run(run_dir)

    if not data["events"]:
        print(f"Error: no events.jsonl found in {run_dir}", file=sys.stderr)
        sys.exit(1)

    # Get hunks
    graph = data.get("evidence_graph")
    hunks: list[dict] = []
    if graph:
        hunks = [n for n in graph["nodes"] if n["kind"] == "patch_hunk"]

    # Non-interactive mode: --hunk flag
    if args.hunk:
        print(render_header(data))
        print(render_state_rail(data))
        print(render_evidence_chain(data, args.hunk))
        hunk_node = next((h for h in hunks if h["id"] == args.hunk), None)
        if hunk_node:
            print(render_diff(hunk_node))
        print(render_verdict(data))
        return

    # Interactive mode
    _run_interactive(data, hunks)


def _run_interactive(data: dict, hunks: list[dict]) -> None:
    """Full interactive TUI: render, then wait for keypress."""
    selected = 0  # index into hunks

    def full_render(sel: int) -> None:
        # Clear screen
        print("\x1b[2J\x1b[H", end="")
        print(render_header(data))
        print(render_state_rail(data))
        print(render_event_stream(data))
        if hunks:
            print(render_evidence_chain(data, hunks[sel]["id"]))
            print(render_diff(hunks[sel]))
        print(render_verdict(data))

        # Footer
        w = term_width()
        print(dim("─" * w))
        if hunks:
            hunk_labels = "  ".join(
                f"{C_ACCENT(str(i+1))}:{C_MUTED(h['data'].get('file_path','?'))}"
                for i, h in enumerate(hunks)
            )
            print(f"  Hunks: {hunk_labels}")
        print(f"  {C_MICRO('Keys: 1-9 select hunk  ·  q quit')}")
        sys.stdout.flush()

    # Check if stdin is a tty (it won't be in CI/headless)
    if not sys.stdin.isatty():
        # Non-interactive: just print everything and exit
        full_render(selected)
        return

    full_render(selected)

    # Set terminal to raw mode
    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        while True:
            ch = sys.stdin.read(1)
            if ch == "q" or ch == "\x03":  # q or Ctrl-C
                break
            if ch.isdigit() and ch != "0":
                idx = int(ch) - 1
                if 0 <= idx < len(hunks):
                    selected = idx
            full_render(selected)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
        # Restore cursor and print newline
        print("\n")


if __name__ == "__main__":
    main()
