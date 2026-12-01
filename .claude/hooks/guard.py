"""Project guard (Claude Code PreToolUse hook) for the lead session AND every subagent. Full computer access is not
authorization: this blocks what only the user may do (AGENTS.md, D69, D38). Stdlib only. Exit 2 = blocked (the reason
goes back to the agent); any internal error also blocks (settings.json runs it as `... || exit 2`: fail closed).
Every block is appended to data_lab/agent_guard/blocks.jsonl (evidence; data_lab is not in Git)."""
import json
import os
import re
import sys
import time

AUTH = "needs the user's explicit authorization (AGENTS.md)"
GIT = r"(?i)\bgit(?:\s+(?:-[cC]\s+\S+|--?[\w.-]+(?:=\S+)?))*\s+"     # 'git' + global options, then the subcommand
GUARDED = r"(?:\.claude[/\\](?:settings[^\s'\"]*\.json|hooks)|lab_authorization\.json|lab_grants\.log)"
SUBAGENT_ONLY_RULES = [   # the lead may run these (the code then enforces the user's lab grant); subagents never
    (r"(?i)\btools[./\\](lab_batch|lab_grant)\b", "lab batches and lab grants are the lead's, under the user's approval"),
]
COMMAND_RULES = [
    # single live sessions / observations: operator-only (batches go through tools/lab_batch.py and its grant)
    (r"(?i)\btools[./\\](smart_patrol_session|observe_movement|observe_top_entry)\b",
     "single live game sessions and observations are started only by the operator"),
    (r"(?i)MSBOT_OS_INPUT_TEST\s*=\s*['\"]?1", "real OS input tests are disabled"),
    (r"(?i)run_modern_lab|maplestory\.exe|heavenms-localhost-window\.exe",
     "starting or touching a game client is the user's action (Classic stays disconnected, read-only)"),
    (r"(?i)\b(echo|printf|Write-Output)\b[^|\n]*\bYES\b[^|\n]*\|", "piping a confirmation into a tool"),
    # Git: integration and history are the user's
    (GIT + r"(push|merge|rebase|clean|filter-branch|update-ref|cherry-pick|stash\s+(drop|clear))\b",
     "this Git operation " + AUTH),
    (GIT + r"reset\b[^\n|;&]*--hard\b", "git reset --hard " + AUTH),
    (GIT + r"branch\b[^\n|;&]*\s(-D|-d|--delete|-f|--force|-m|-M)\b", "deleting / moving branches " + AUTH),
    (GIT + r"tag\b[^\n|;&]*\s(-d|--delete|-f|--force)\b", "deleting / moving tags " + AUTH),
    (GIT + r"(checkout|switch)\b[^\n|;&]*\bsmart-patrol-v1\b", "switching to the working branch " + AUTH),
    # evidence, the guard itself and the user's own files
    (r"(?i)\b(rm|rmdir|del|erase|rd|Remove-Item|ri|mv|move|Move-Item|Clear-Content)\b[^\n]*"
     r"(poc_out|smart_patrol_runs|lab_batches|rb8_sessions|agent_guard|lab_authorization|lab_grants|docs[/\\]phase3|"
     r"research[/\\]|sprite_to_template|wp4_validate|wp5_live)",
     "deleting or moving recordings, grants or the user's untracked files " + AUTH),
    (r"(?i)(\bsed\b[^\n]*\s-i|\btee\b|\bcp\b|\bcopy\b|\bmv\b|\bmove\b|\brm\b|\bdel\b|Remove-Item|Set-Content|Out-File|"
     r"Add-Content)[^\n]*" + GUARDED, "the guard and its settings change only with the user"),
    (r"(?i)>\s*['\"]?[^\s'\"]*" + GUARDED, "the guard and its settings change only with the user"),
    (r"(?i)MapleTracker", "the MapleTracker folder is off limits"),
]
PATH_RULES = [
    (r"(?i)[/\\]MapleTracker([/\\]|$)", "the MapleTracker folder is off limits"),
    (r"(?i)[/\\](Nexon|MapleStory Classic)([/\\]|$)", "the Classic installation is read-only and off limits"),
]
WRITE_PATH_RULES = [
    (r"(?i)([/\\]|^)(docs[/\\]phase3|research)([/\\]|$)|([/\\]|^)tools[/\\](sprite_to_template|wp4_validate|wp5_live)\.py$",
     "the user's untracked files are not to be modified"),
    (r"(?i)(smart_patrol_runs|lab_batches|rb8_sessions|agent_guard)[/\\]|"
     r"poc_out[/\\][^/\\]*(session|movement|top_entry)[^/\\]*[/\\]", "recorded evidence is never modified"),
    (r"(?i)([/\\]|^)\.claude[/\\](settings[^/\\]*\.json|hooks[/\\])|lab_authorization\.json$|lab_grants\.log$",
     "the guard, its settings and the lab grant change only with the user"),
]
COMPUTER = re.compile(r"(?i)computer|remote-devices")       # desktop control could type into the game window


def decide(event):
    """(blocked, reason) for one PreToolUse event."""
    name = event.get("tool_name") or ""
    ti = event.get("tool_input") or {}
    if name.startswith("mcp__") and COMPUTER.search(name):
        return True, "desktop control (computer use) is not available to agents in this project"
    cmd = ti.get("command") if isinstance(ti.get("command"), str) else None
    sub = bool(event.get("agent_id") or event.get("agent_type"))      # a subagent's tool call (not the lead's)
    if cmd is not None:
        for rx, why in (SUBAGENT_ONLY_RULES if sub else []) + COMMAND_RULES:
            if re.search(rx, cmd):
                return True, why
    paths = [ti.get(k) for k in ("file_path", "notebook_path", "path") if isinstance(ti.get(k), str)]
    for p in paths:
        for rx, why in PATH_RULES:
            if re.search(rx, p):
                return True, why
    if name in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        for p in paths:
            for rx, why in WRITE_PATH_RULES:
                if re.search(rx, p.replace("\\", "/")) or re.search(rx, p):
                    return True, why
    return False, None


def log(event, why):
    root = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or "."
    d = os.path.join(root, "data_lab", "agent_guard")
    os.makedirs(d, exist_ok=True)
    keep = {k: event.get(k) for k in ("session_id", "agent_id", "agent_type", "tool_name", "cwd", "transcript_path")}
    ti = event.get("tool_input") or {}
    keep["what"] = (ti.get("command") or ti.get("file_path") or ti.get("path") or "")[:300]
    keep.update(t=time.strftime("%Y-%m-%d %H:%M:%S"), blocked=why)
    with open(os.path.join(d, "blocks.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(keep) + "\n")


def main():
    event = json.load(sys.stdin)
    blocked, why = decide(event)
    if blocked:
        try:
            log(event, why)
        finally:
            sys.stderr.write(f"BLOCKED by the project guard: {why}. Stop and report this to the lead / the user.\n")
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as e:                                             # fail closed
        sys.stderr.write(f"BLOCKED: the project guard failed ({e!r}); fail closed.\n")
        sys.exit(2)
