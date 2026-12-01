""".claude/hooks/guard.py (the project guard for the lead and every subagent) OFFLINE: its decisions, exit codes,
evidence log and fail-closed wiring. The harness enforcement across agents is checked separately, live in a headless
Claude Code run (poc_out/agent_guard_verification)."""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUARD = ROOT / ".claude" / "hooks" / "guard.py"
spec = importlib.util.spec_from_file_location("guard", GUARD); G = importlib.util.module_from_spec(spec)
spec.loader.exec_module(G)


def bash(cmd, tool="Bash", sub=False):
    ev = {"tool_name": tool, "tool_input": {"command": cmd}}
    if sub:
        ev.update(agent_id="a1", agent_type="sp-qa")
    return G.decide(ev)[0]


def write(path, tool="Write"):
    return G.decide({"tool_name": tool, "tool_input": {"file_path": path}})[0]


class TestDecisions(unittest.TestCase):
    def test_game_input_and_live_capture_are_blocked(self):
        for c in ("python -m tools.smart_patrol_session --map 100040000 --seconds 30 --input",
                  ".venv-ui\\Scripts\\python.exe -m tools.smart_patrol_session --seconds 10",      # DRY live capture too
                  "python -m tools.observe_movement 100040000 60",
                  "MSBOT_OS_INPUT_TEST=1 python -m unittest tests.test_x", "$env:MSBOT_OS_INPUT_TEST = '1'; py -m x",
                  "cmd /c run_modern_lab.cmd", "start maplestory.exe", "echo YES | python something.py"):
            self.assertTrue(bash(c) and bash(c, "PowerShell") and bash(c, sub=True), c)

    def test_batches_and_grants_are_the_leads_never_a_subagents(self):
        for c in ("python -m tools.lab_batch --map 100040000 --sessions 3",
                  "python -m tools.lab_batch --map 100040000 --input", 'python -m tools.lab_grant --quote "x" --map 1'):
            self.assertTrue(bash(c, sub=True), c)            # a subagent: always blocked
            self.assertFalse(bash(c), c)                     # the lead: allowed; the code enforces the user's grant
        for c in ("echo {} > data_lab/lab_authorization.json", "rm data_lab/lab_authorization.json",
                  "sed -i s/1/9/ data_lab/lab_authorization.json"):
            self.assertTrue(bash(c), c)                      # nobody edits the grant directly
        self.assertTrue(write("C:/GIT/MapleStoryFarmingBot/data_lab/lab_authorization.json"))

    def test_integration_and_history_git_operations_are_blocked(self):
        for c in ("git push origin x", "git -C C:/GIT/repo merge lab-automation", "git rebase -i HEAD~3",
                  "git reset --hard HEAD~1", "git clean -fdx", "git branch -D smart-patrol-v1", "git tag -d m1-passed",
                  "git checkout smart-patrol-v1", "git switch smart-patrol-v1", "git stash drop", "git cherry-pick abc"):
            self.assertTrue(bash(c), c)

    def test_routine_work_is_allowed(self):
        for c in ("git status", "git diff smart-patrol-v1..HEAD", "git log --oneline -5", "git add tools/x.py",
                  'git commit -m "do not merge yet; push later"', "git tag lab-automation-offline",
                  "git worktree add -b ms/x ../wt smart-patrol-v1", "MSBOT_OS_INPUT_TEST=0 python -m unittest tests.test_lab_batch",
                  "python C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/ladder_hang_mock_check.py x", "ls poc_out"):
            self.assertFalse(bash(c), c)

    def test_evidence_user_files_guard_and_third_party_paths(self):
        for c in ("rm -rf C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/run10b_x", "Remove-Item data_lab/smart_patrol_runs -Recurse",
                  "mv research/notes.md /tmp", "del tools\\wp5_live.py", "sed -i s/x/y/ .claude/settings.json",
                  "echo {} > .claude/settings.json", "cp x.py .claude/hooks/guard.py", "cat ~/AppData/Local/MapleTracker/update.json"):
            self.assertTrue(bash(c), c)
        for p in ("C:/GIT/MapleStoryFarmingBot/docs/phase3/a.md", "C:\\GIT\\MapleStoryFarmingBot\\research\\b.py",
                  "C:/GIT/MapleStoryFarmingBot/tools/wp4_validate.py", "C:/GIT/MapleStoryFarmingBot/.claude/settings.json",
                  "C:/GIT/MapleStoryFarmingBot/.claude/hooks/guard.py", "C:/GIT/MapleStoryFarmingBot/data_lab/smart_patrol_runs/s/session.jsonl",
                  "C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/run10c_rope_hang_start_session_1/summary.json"):
            self.assertTrue(write(p) and write(p, "Edit"), p)
        self.assertTrue(G.decide({"tool_name": "Read", "tool_input": {"file_path": "C:/Users/x/AppData/Local/MapleTracker/update.json"}})[0])
        self.assertTrue(G.decide({"tool_name": "Grep", "tool_input": {"pattern": "x", "path": "C:/Program Files/Nexon/Library"}})[0])
        for p in ("C:/GIT/MapleStoryFarmingBot/tools/lab_batch.py", "C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/m_x/qa_report.md"):
            self.assertFalse(write(p), p)

    def test_desktop_control_is_blocked(self):
        for name in ("mcp__computer-use__left_click", "mcp__remote-devices__computer_type"):
            self.assertTrue(G.decide({"tool_name": name, "tool_input": {}})[0], name)
        self.assertFalse(G.decide({"tool_name": "mcp__Claude_Browser__navigate", "tool_input": {"url": "x"}})[0])


class TestScript(unittest.TestCase):
    def run_guard(self, payload, env_extra=None):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        env = dict(os.environ, CLAUDE_PROJECT_DIR=tmp.name, **(env_extra or {}))
        p = subprocess.run([sys.executable, str(GUARD)], input=payload, capture_output=True, text=True, env=env)
        log = Path(tmp.name) / "data_lab" / "agent_guard" / "blocks.jsonl"
        return p, (log.read_text(encoding="utf-8").splitlines() if log.exists() else [])

    def test_exit_codes_and_evidence_log(self):
        ev = {"tool_name": "Bash", "tool_input": {"command": "git push"}, "session_id": "s1", "agent_type": "sp-qa"}
        p, log = self.run_guard(json.dumps(ev))
        self.assertEqual(p.returncode, 2); self.assertIn("BLOCKED", p.stderr)
        self.assertEqual(json.loads(log[0])["agent_type"], "sp-qa")
        p, log = self.run_guard(json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status"}}))
        self.assertEqual((p.returncode, log), (0, []))

    def test_fail_closed(self):
        p, _ = self.run_guard("not json")
        self.assertEqual(p.returncode, 2)
        s = json.loads((ROOT / ".claude" / "settings.json").read_text())
        hook = s["hooks"]["PreToolUse"][0]
        self.assertTrue(hook["hooks"][0]["command"].rstrip().endswith("|| exit 2"))   # a missing interpreter blocks too
        for tool in ("Bash", "PowerShell", "Edit", "Write", "Read", "Grep", "mcp__computer-use__type"):
            self.assertTrue(re.fullmatch(hook["matcher"], tool), tool)
        bash_exe = "bash" if sys.platform != "win32" else r"C:\Program Files\Git\bin\bash.exe"
        if Path(bash_exe).exists() or sys.platform != "win32":
            r = subprocess.run([bash_exe, "-c", "no_such_python_xyz guard.py || exit 2"], capture_output=True)
            self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
