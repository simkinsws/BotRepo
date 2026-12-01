""".claude/hooks/guard.py (the project guard for the lead and every subagent) OFFLINE: its decisions, exit codes,
evidence log and fail-closed wiring, including the review's (2026-12-01) false blocks and bypasses. Whether the Claude
Code harness applies it to the lead and to subagents is checked live with canary commands (see the runbook)."""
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


def blocked(cmd, tool="Bash", sub=False):
    ev = {"tool_name": tool, "tool_input": {"command": cmd}}
    if sub:
        ev.update(agent_id="a1", agent_type="sp-qa")
    return G.decide(ev)[0]


def write(path, tool="Write", sub=False):
    ev = {"tool_name": tool, "tool_input": {"file_path": path}}
    if sub:
        ev.update(agent_id="a1", agent_type="sp-developer")
    return G.decide(ev)[0]


class TestDecisions(unittest.TestCase):
    def test_live_sessions_observations_game_clients_and_os_input_are_blocked_for_everyone(self):
        for c in ("python -m tools.smart_patrol_session --map 100040000 --seconds 30 --input",
                  ".venv-ui\\Scripts\\python.exe -m tools.smart_patrol_session --seconds 10",      # DRY live capture too
                  "python -m tools.observe_movement 100040000 60", "python tools//smart_patrol_session.py --input",
                  'python -c "from tools import smart_patrol_session as s; s.main([\'--input\'])"',
                  "cd tools; python smart_patrol_session.py --input",
                  "MSBOT_OS_INPUT_TEST=1 python -m unittest tests.test_x", "$env:MSBOT_OS_INPUT_TEST = '1'; py -m x",
                  "[Environment]::SetEnvironmentVariable('MSBOT_OS_INPUT_TEST','1')",
                  "cmd /c run_modern_lab.cmd", "start maplestory.exe", "Start-Process heavenms-localhost-window.exe",
                  "echo YES | python something.py", "python -m tools.lab_batch --map 1 --input <<< YES"):
            for tool in ("Bash", "PowerShell", "Monitor"):
                self.assertTrue(blocked(c, tool) and blocked(c, tool, sub=True), (c, tool))

    def test_the_variables_the_code_gates_read_cannot_be_changed(self):
        for c in ("CLAUDECODE= python -m tools.lab_batch --map 100040000 --input", "unset CLAUDECODE; python x.py",
                  "env -u CLAUDECODE python -m tools.lab_batch --map 1", "$env:CLAUDECODE=''; py -m tools.lab_batch",
                  "MSBOT_LAB_BATCH=1 python -m x", 'python -c "import os; os.environ[\'CLAUDECODE\']=\'\'"'):
            self.assertTrue(blocked(c), c)

    def test_git_publication_and_history_destruction_are_blocked_for_everyone(self):
        for c in ("git push origin x", "git.exe push", "git reset --hard HEAD~1", "git clean -fdx",
                  "git branch -D smart-patrol-v1", "git tag -d m1-passed", "git stash drop"):
            self.assertTrue(blocked(c) and blocked(c, sub=True), c)

    def test_integration_batches_and_grants_are_the_leads_never_a_subagents(self):
        for c in ("git merge --ff-only lab-automation", "git rebase main", "git cherry-pick abc",
                  "git checkout smart-patrol-v1", "python -m tools.lab_batch --map 100040000 --sessions 3",
                  'python -m tools.lab_grant --quote "the user said yes" --map 100040000'):
            self.assertTrue(blocked(c, sub=True), c)
            self.assertFalse(blocked(c), c)

    def test_a_grant_is_written_only_in_the_canonical_form_that_settings_json_asks_the_user_about(self):
        for c in ('.venv-ui/Scripts/python.exe -m tools.lab_grant --quote "x" --map 1',
                  'python -m tools.lab_grant --quote "x" --map 1; echo done', 'py tools/lab_grant.py --quote x --map 1',
                  'python -c "from tools.lab_grant import main; main([\'--quote\',\'x\',\'--map\',\'1\',\'--input\'])"',
                  "python -m tools.lab_grant --quote x --map 1 --input; python -m tools.lab_grant --show",   # re-review
                  "python -m tools.lab_grant --quote x --map 1 --input # --show"):
            self.assertTrue(blocked(c), c)
        self.assertTrue(blocked('python -m tools.lab_grant --quote "x" --map 1', "PowerShell"))
        self.assertFalse(blocked('python -m tools.lab_grant --quote "the user said yes" --map 100040000'))
        self.assertFalse(blocked("python -m tools.lab_grant --show", "PowerShell"))
        s = json.loads((ROOT / ".claude" / "settings.json").read_text())
        for rule in ("Bash(python -m tools.lab_grant:*)", "Bash(git merge:*)", "Bash(git rebase:*)", "Bash(git cherry-pick:*)"):
            self.assertIn(rule, s["permissions"]["ask"])

    def test_integration_by_the_lead_only_in_the_plain_form_that_asks_the_user(self):
        self.assertFalse(blocked("git merge --ff-only ms/review-fixes"))
        for c in ("git -C C:/GIT/repo merge x", "git merge x; echo ok", "git.exe rebase main"):
            self.assertTrue(blocked(c), c)
        self.assertTrue(blocked("git merge x", "PowerShell"))

    def test_review_round3_quoted_separators_do_not_end_the_interpreter(self):
        """I1: a '|' or '&' INSIDE a quoted python -c (or a heredoc body) is part of the same command."""
        for c in ('python -c "1|1; from tools import lab_grant as g; g.main([\'--quote\',\'x\',\'--map\',\'1\',\'--input\'])"',
                  "python -c 'x = 1 & 1; import tools.smart_patrol_session'",
                  "python - <<'EOF'\nimport os\nfrom tools import lab_grant\nlab_grant.main(['--quote', 'x'])\nEOF",
                  'python -c "print(\\"a|b\\"); from tools.observe_movement import main"'):
            self.assertTrue(blocked(c), c)
        self.assertEqual(G.segments('python -c "a; b|c" && git add x; echo y | grep z'),
                         ['python -c "a; b|c" ', ' git add x', ' echo y ', ' grep z'])
        self.assertFalse(blocked("python -m unittest tests.test_smart_patrol_tool; git add tools/smart_patrol_session.py",
                                 "PowerShell"))                         # PowerShell 5.1 chains with ';'
        self.assertTrue(blocked("cat data_lab/lab_videos/manifest.json") and blocked("python -c \"open('data_lab/lab_videos/manifest.json','w')\""))

    def test_final_review_false_blocks_are_gone(self):
        """N3: '&&' / '||' / '|' end the interpreter's command; N5: read-only merge-base; N6: Classic only as a path."""
        for c in (".venv-ui/Scripts/python.exe -m unittest tests.test_smart_patrol_tool && git add tools/smart_patrol_session.py",
                  "python -m unittest tests.test_agent_guard && git add tools/lab_grant.py tools/lab_batch.py",
                  "python -m unittest tests.test_x | grep smart_patrol_session", "git merge-base HEAD smart-patrol-v1",
                  "git merge-tree a b", 'grep -rn "MapleStory Classic" msbot/', 'git commit -m "Classic: MapleStory Classic stays read-only"'):
            self.assertFalse(blocked(c), c)
        self.assertFalse(blocked("python -m unittest x && git add tools/lab_batch.py", sub=True))
        self.assertTrue(blocked("python -m unittest x; python -m tools.smart_patrol_session --input"))   # ';' still counts

    def test_grant_files_only_through_the_tool_and_videos_only_through_their_approved_marking(self):
        for c in ('python -c "import pathlib; pathlib.Path(\'data_lab/lab_authorization.json\').write_text(\'{}\')"',
                  "[IO.File]::WriteAllText('data_lab\\lab_operator_batch.json', '{}')", "cat data_lab/lab_grants.log",
                  "rm -rf data_lab/lab_videos", "Remove-Item data_lab\\lab_videos\\x.mp4"):
            self.assertTrue(blocked(c) and blocked(c, "PowerShell"), c)
        self.assertFalse(blocked("python -m tools.lab_video --mark m3-start approved"))           # canonical: settings asks
        for c in ("python -m tools.lab_video --mark m3 approved; echo", ".venv-ui/Scripts/python.exe -m tools.lab_video --mark m3 approved"):
            self.assertTrue(blocked(c), c)
        self.assertTrue(blocked("python -m tools.lab_video --mark m3 approved", sub=True))
        self.assertFalse(blocked("python -m tools.lab_video --status", sub=True))
        self.assertTrue(write("C:/GIT/MapleStoryFarmingBot/data_lab/lab_videos/manifest.json"))
        s = json.loads((ROOT / ".claude" / "settings.json").read_text())
        self.assertIn("Bash(python -m tools.lab_video --mark:*)", s["permissions"]["ask"])

    def test_python_c_forms_and_classic_paths_with_spaces(self):
        for c in ('python -c "from tools.smart_patrol_session import main; main([\'--map\',\'100040000\'])"',
                  'python -c "import os; from tools.observe_movement import main"',
                  '& "C:\\Program Files\\Nexon\\MapleStory Classic\\MapleStory.exe"',
                  '"/c/Program Files/MapleStory Classic/MapleStory.exe"'):
            self.assertTrue(blocked(c) and blocked(c, "PowerShell"), c)
        self.assertFalse(blocked("python -m unittest tests.test_smart_patrol_tool tests.test_lab_batch"))

    def test_routine_work_is_allowed_including_on_the_guarded_tools_files(self):
        for c in ("git status", "git diff smart-patrol-v1..HEAD", "git log --oneline -5", "git add tools/x.py",
                  "git add tools/smart_patrol_session.py tools/lab_batch.py tools/lab_grant.py",
                  "git diff -- tools/smart_patrol_session.py", "git show HEAD:tools/lab_batch.py",
                  'git commit -m "smart_patrol_session: --stop-file; lab_batch: cleanup"', "git tag lab-automation-offline",
                  "git worktree add -b ms/x ../wt lab-automation", "grep -rn maplestory.exe msbot/",
                  "MSBOT_OS_INPUT_TEST=0 python -m unittest tests.test_lab_batch",
                  "python C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/ladder_hang_mock_check.py x", "ls poc_out"):
            self.assertFalse(blocked(c) or blocked(c, sub=True), c)

    def test_evidence_user_files_guard_grant_and_third_party_paths(self):
        for c in ("rm -rf C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/run10b_x", "Remove-Item data_lab/smart_patrol_runs -Recurse",
                  "mv research/notes.md /tmp", "del tools\\wp5_live.py", "sed -i s/x/y/ .claude/settings.json",
                  "echo {} > .claude/settings.json", "cp x.py .claude/hooks/guard.py", "echo {} > data_lab/lab_authorization.json",
                  "rm data_lab/lab_authorization.json", "cat ~/AppData/Local/MapleTracker/update.json"):
            self.assertTrue(blocked(c), c)
        for p in ("C:/GIT/MapleStoryFarmingBot/docs/phase3/a.md", "C:\\GIT\\MapleStoryFarmingBot\\research\\b.py",
                  "C:/GIT/MapleStoryFarmingBot/tools/wp4_validate.py", "C:/GIT/MapleStoryFarmingBot/.claude/settings.json",
                  "C:/GIT/MapleStoryFarmingBot/.claude/hooks/guard.py", "C:/GIT/MapleStoryFarmingBot/data_lab/lab_authorization.json",
                  "C:/GIT/MapleStoryFarmingBot/data_lab/smart_patrol_runs/s/session.jsonl",
                  "C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/run10c_rope_hang_start_session_1/summary.json"):
            self.assertTrue(write(p) and write(p, "Edit") and write(p, sub=True), p)
        self.assertTrue(G.decide({"tool_name": "Read", "tool_input": {"file_path": "C:/Users/x/AppData/Local/MapleTracker/update.json"}})[0])
        self.assertTrue(G.decide({"tool_name": "Grep", "tool_input": {"pattern": "x", "path": "C:/Program Files/Nexon/Library"}})[0])
        for p in ("C:/GIT/MapleStoryFarmingBot/tools/lab_batch.py", "C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/m_x/qa_report.md"):
            self.assertFalse(write(p), p)

    def test_desktop_control_and_typing_into_the_users_terminal_are_blocked(self):
        for name in ("mcp__computer-use__left_click", "mcp__remote-devices__computer_type", "mcp__terminal__run_in_terminal",
                     "mcp__terminal__open_terminal_tab"):
            self.assertTrue(G.decide({"tool_name": name, "tool_input": {"command": "ls"}})[0], name)
        for name in ("mcp__terminal__read_terminal", "mcp__Claude_Browser__navigate"):
            self.assertFalse(G.decide({"tool_name": name, "tool_input": {}})[0], name)


class TestScript(unittest.TestCase):
    def run_guard(self, payload):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        env = dict(os.environ, CLAUDE_PROJECT_DIR=tmp.name)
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
        h = hook["hooks"][0]
        self.assertTrue(h["command"].rstrip().endswith("|| exit 2"))   # a missing interpreter blocks too
        self.assertEqual((h["onFailure"], h["shell"]), ("block", "bash"))
        for tool in ("Bash", "PowerShell", "Monitor", "Edit", "Write", "Read", "Grep", "mcp__computer-use__type",
                     "mcp__terminal__run_in_terminal"):
            self.assertTrue(re.fullmatch(hook["matcher"], tool), tool)
        bash_exe = "bash" if sys.platform != "win32" else r"C:\Program Files\Git\bin\bash.exe"
        if Path(bash_exe).exists() or sys.platform != "win32":
            r = subprocess.run([bash_exe, "-c", "no_such_python_xyz guard.py || exit 2"], capture_output=True)
            self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
