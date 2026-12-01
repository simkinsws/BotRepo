"""Project guard (Claude Code PreToolUse hook) for the lead session AND every subagent. Full computer access is not
authorization: this blocks what only the user may do (AGENTS.md, D69, D38). Stdlib only. Exit 2 = blocked (the reason
goes back to the agent); any internal error also blocks (settings.json: onFailure 'block' and `... || exit 2`).
Every block is appended to data_lab/agent_guard/blocks.jsonl (evidence; data_lab is not in Git).

It is a guardrail against mistakes and unapproved actions, matched on the command text: a deliberately obfuscated
command can slip past it. The code gates do not depend on it (input only from the operator's interactive terminal or
a lab batch session; agent batches only under the user's grant; the lab client in front at every key-down)."""
import json
import os
import re
import sys
import time

AUTH = "needs the user's explicit authorization (AGENTS.md)"
# an interpreter TOKEN (py, python, python3.14, ...\python.exe; not the 'py' of a '.py' file name), then its arguments
# Interpreter rules are checked per command SEGMENT (see segments()): inside one segment the arguments may span
# anything, including the quoted body of python -c or a heredoc.
PY = r"(?i)(?:^|[\s(\"'])(?:[^\s;&|\"']*[/\\])?py(?:thon[\w.]*)?(?=[\s\"']|$)[\s\S]*?"


def segments(cmd):
    """the command split at UNQUOTED '&&', '||', '|', ';', '&' and newlines. Quotes keep `python -c "a; b | c"` in one
    segment (review round 3, I1: a quoted '|' must not end the interpreter's command), while `unittest ... && git add
    tools/X.py` (N3) and PowerShell's `...; git add ...` become separate segments. With a heredoc (<<) newlines stay
    inside: the body belongs to its interpreter."""
    out, cur, q, i, heredoc = [], [], None, 0, "<<" in cmd
    while i < len(cmd):
        c = cmd[i]
        if q:
            cur.append(c)
            if c == "\\" and q == '"' and i + 1 < len(cmd):
                cur.append(cmd[i + 1]); i += 2; continue
            if c == q:
                q = None
            i += 1; continue
        if c in "'\"":
            q = c; cur.append(c); i += 1; continue
        if cmd.startswith(("&&", "||"), i):
            out.append("".join(cur)); cur = []; i += 2; continue
        if c in "|;&" or (c == "\n" and not heredoc):
            out.append("".join(cur)); cur = []; i += 1; continue
        cur.append(c); i += 1
    out.append("".join(cur))
    return [s for s in out if s.strip()]


def runs(*mods):
    """ANY mention of tools/<mod> on an interpreter's line: -m tools.X, a path to X.py, `from tools.X import ...`,
    `from tools import X`, import_module, also after ';' inside python -c (re-review 2026-12-01). tests.test_X does
    not count (the name must not follow a word character)."""
    m = "|".join(mods)
    return PY + rf"(?:(?<![\w])tools[./\\]+(?:{m})\b|(?<![\w.])(?:{m})\b)"


GIT = r"(?i)\bgit(?:\.exe)?(?:\s+(?:-[cC]\s+\S+|--?[\w.-]+(?:=\S+)?))*\s+"   # git + global options, then the subcommand
GUARDED = (r"(?:\.claude[/\\](?:settings[^\s'\"]*\.json|hooks)|lab_authorization\.json|lab_grants\.log|"
           r"lab_operator_batch\.json)")
CANONICAL_GRANT = re.compile(r"^python -m tools\.lab_grant(?: [^\n;&|<>`$#]*)?$")  # what settings.json 'ask' matches
GRANT_SHOW = re.compile(r"^python -m tools\.lab_grant --show$")
CANONICAL_INTEGRATION = re.compile(r"^git (?:merge|rebase|cherry-pick)(?: [^\n;&|<>`$#]*)?$")   # settings.json 'ask'
CANONICAL_VIDEO_MARK = re.compile(r"^python -m tools\.lab_video --mark [\w.-]+ (?:approved|failure|unreviewed)$")
INTEGRATE = r"(merge|rebase|cherry-pick)(?![\w-])"                    # not merge-base / merge-tree / merge-file (N5)

SUBAGENT_SEGMENT_RULES = [   # per segment; the lead may run these, only on the user's approval; subagents never
    (runs("lab_batch", "lab_grant"), "lab batches and lab grants are the lead's, under the user's approval"),
    (runs("lab_video") + r"[\s\S]*--mark", "marking videos (which allows their deletion) is the lead's, on approval"),
]
SUBAGENT_ONLY_RULES = [   # whole command; the lead may run these, only on the user's approval; subagents never
    (GIT + INTEGRATE, "integration is the lead's, only after the user's approval"),
    (GIT + r"(checkout|switch)\b[^\n|;&]*\bsmart-patrol-v1\b", "switching to the working branch is the lead's"),
]
SEGMENT_RULES = [   # per segment, everyone: single live sessions / observations are operator-only
    (runs("smart_patrol_session", "observe_movement", "observe_top_entry"),
     "single live game sessions and observations are started only by the operator"),
]
COMMAND_RULES = [
    (r"(?i)MSBOT_OS_INPUT_TEST\s*=\s*['\"]?1|SetEnvironmentVariable", "real OS input tests are disabled"),
    # the variables the code gates read are not to be changed by an agent
    (r"(?i)\b(CLAUDECODE|MSBOT_LAB(?:_BATCH)?)\s*=|\bunset\b[^\n;&|]*\b(CLAUDECODE|MSBOT_LAB)|\benv\s+(-u|--unset|-i)\b|"
     r"env:(CLAUDECODE|MSBOT_LAB)|os\.environ\b[^\n]*\b(CLAUDECODE|MSBOT_LAB)|putenv",
     "changing the environment the safety gates read " + AUTH),
    (r"(?i)(?:(?:^|[;&|(]\s*)(?:&\s*)?['\"]?(?:[^\s;&|'\"]*[/\\])?|"                # run as the command itself, or
     r"\b(?:start|start-process|saps|cmd(?:\.exe)?\s+/c|invoke-item|ii)\s+[^\n;&|]*)"   # via a launcher
     r"(?:(?:maplestory|heavenms-localhost-window)\.exe|run_modern_lab)",
     "starting a game client or the lab launcher is the user's action (Classic stays disconnected, read-only)"),
    (r"(?i)[/\\]\s*MapleStory(?:\\ | )Classic(?:[/\\'\";\s]|$)|[/\\]Nexon(?:[/\\'\";\s]|$)",   # as a PATH, not prose
     "the Classic installation is disconnected, read-only and off limits"),
    # the grant files and the video manifest are written only by their tools (canonical, user-approved commands)
    (r"(?i)lab_authorization|lab_operator_batch|lab_grants\.log|lab_videos[/\\]+(?:manifest|retention)",
     "the lab grant files and the video manifest are written only by tools/lab_grant.py / tools/lab_video.py"),
    (r"(?im)\b(echo|printf|Write-Output)\b[^|\n]*\bYES\b[^|\n]*\||<<<\s*['\"]?YES\b|<<-?\s*['\"]?\w+['\"]?[^\n]*\n\s*YES\s*$",
     "piping a confirmation into a tool"),
    # Git: remote publication and history destruction are the user's
    (GIT + r"(push|clean|filter-branch|update-ref|stash\s+(drop|clear))\b", "this Git operation " + AUTH),
    (GIT + r"reset\b[^\n|;&]*--hard\b", "git reset --hard " + AUTH),
    (GIT + r"branch\b[^\n|;&]*\s(-D|-d|--delete|-f|--force|-m|-M)\b", "deleting / moving branches " + AUTH),
    (GIT + r"tag\b[^\n|;&]*\s(-d|--delete|-f|--force)\b", "deleting / moving tags " + AUTH),
    # evidence, the guard itself, the grant and the user's own files
    (r"(?i)\b(rm|rmdir|del|erase|rd|Remove-Item|ri|mv|move|Move-Item|Clear-Content)\b[^\n]*"
     r"(poc_out|smart_patrol_runs|lab_batches|lab_videos|rb8_sessions|agent_guard|lab_authorization|lab_grants|"
     r"lab_operator_batch|docs[/\\]phase3|"
     r"research[/\\]|sprite_to_template|wp4_validate|wp5_live)",
     "deleting or moving recordings, grants or the user's untracked files " + AUTH),
    (r"(?i)(\bsed\b[^\n]*\s-i|\btee\b|\bcp\b|\bcopy\b|\bmv\b|\bmove\b|\brm\b|\bdel\b|Remove-Item|Set-Content|Out-File|"
     r"Add-Content|\bopen\()[^\n]*" + GUARDED, "the guard, its settings and the lab grant change only with the user"),
    (r"(?i)>\s*['\"]?[^\s'\"]*" + GUARDED, "the guard, its settings and the lab grant change only with the user"),
    (r"(?i)MapleTracker", "the MapleTracker folder is off limits"),
]
PATH_RULES = [
    (r"(?i)[/\\]MapleTracker([/\\]|$)", "the MapleTracker folder is off limits"),
    (r"(?i)[/\\](Nexon|MapleStory Classic)([/\\]|$)", "the Classic installation is read-only and off limits"),
]
WRITE_PATH_RULES = [
    (r"(?i)([/\\]|^)(docs[/\\]phase3|research)([/\\]|$)|([/\\]|^)tools[/\\](sprite_to_template|wp4_validate|wp5_live)\.py$",
     "the user's untracked files are not to be modified"),
    (r"(?i)(smart_patrol_runs|lab_batches|lab_videos|rb8_sessions|agent_guard)[/\\]|"
     r"poc_out[/\\][^/\\]*(session|movement|top_entry)[^/\\]*[/\\]", "recorded evidence is never modified"),
    (r"(?i)([/\\]|^)\.claude[/\\](settings[^/\\]*\.json|hooks[/\\])|lab_authorization\.json$|lab_grants\.log$|"
     r"lab_operator_batch\.json$", "the guard, its settings and the lab grant change only with the user"),
]
BLOCKED_TOOLS = [
    (re.compile(r"(?i)^mcp__.*(computer|remote-devices)"), "desktop control (computer use) is not available to agents"),
    (re.compile(r"(?i)^mcp__terminal__(run_in_terminal|open_terminal_tab|stop_terminal_tab)$"),
     "typing into the user's terminal is the user's action"),
]


def decide(event):
    """(blocked, reason) for one PreToolUse event."""
    name = event.get("tool_name") or ""
    ti = event.get("tool_input") or {}
    for rx, why in BLOCKED_TOOLS:
        if rx.search(name):
            return True, why
    cmd = ti.get("command") if isinstance(ti.get("command"), str) else None
    sub = bool(event.get("agent_id") or event.get("agent_type"))      # a subagent's tool call (not the lead's)
    if cmd is not None:
        segs = segments(cmd)
        in_seg = lambda rx: any(re.search(rx, s) for s in segs)                       # noqa: E731
        for rx, why in (SUBAGENT_SEGMENT_RULES if sub else []) + SEGMENT_RULES:
            if in_seg(rx):
                return True, why
        for rx, why in (SUBAGENT_ONLY_RULES if sub else []) + COMMAND_RULES:
            if re.search(rx, cmd):
                return True, why
        if (not sub and in_seg(runs("lab_grant")) and not GRANT_SHOW.match(cmd.strip())
                and (name != "Bash" or not CANONICAL_GRANT.match(cmd.strip()))):
            return True, ("write a lab grant only as `python -m tools.lab_grant ...` in Bash, alone: settings.json "
                          "then asks the USER to approve it")
        if (not sub and re.search(GIT + INTEGRATE, cmd)
                and (name != "Bash" or not CANONICAL_INTEGRATION.match(cmd.strip()))):
            return True, ("integrate only as plain `git merge|rebase|cherry-pick ...` in Bash, alone: settings.json "
                          "then asks the USER to approve it")
        if (not sub and in_seg(runs("lab_video") + r"[\s\S]*--mark")
                and (name != "Bash" or not CANONICAL_VIDEO_MARK.match(cmd.strip()))):
            return True, ("mark videos only as `python -m tools.lab_video --mark <milestone> <status>` in Bash, alone: "
                          "settings.json then asks the USER to approve it")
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
