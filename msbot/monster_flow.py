"""Monster Wizard steps without any UI toolkit (V1 React migration, 2026-12-07).

This is the logic of the Monster Wizard dialog ('fight to calibrate'), moved out of it unchanged:
  1. take a picture, box ONE monster near your character, type its name;
  2. record ~45 s while YOU fight that monster type (the bot sends no input);
  3. the recording is analysed (msbot.calib.fight) in a background thread;
  4. the user checks screenshots from the part of the recording that was NOT used to choose: are the boxes on the
     monster? yes / show another; optionally a second / third pose;
  5. result: saved only when the checks pass (quality, feet), otherwise the reasons and the fallbacks.

Two views use this ONE flow: the Qt dialog (msbot.ui.monster_wizard.MonsterWizard, also the base of the modern one)
and the React screen (msbot.ui.calibration_commands). The view calls tick() every SAMPLE_S while the flow is open; it
samples the recording and finishes the analysis. Nothing here touches farming, movement or attack logic, and nothing
is saved here: save() only builds the result profile, which the caller saves through the existing save path.

A question (replace an existing monster?) goes through the replaceable confirm(title, text) callback, asked before
anything changes; a view that cannot answer at once raises msbot.calibration_flow.Question from it and runs save()
again with the answer."""
import threading
import time
from dataclasses import replace

import numpy as np

from .calib.fight import Calibrator, make_sample, mirrored_template
from .calibration_flow import _unanswered_confirm
from .config import NAME_RE, MonsterConfig, monster_key

RECORD_S = 45.0
SAMPLE_S = 0.2
STEPS = ("select", "record", "analyse", "review", "result")          # step index = the dialog's page index
SHOTS_REVIEW, SHOTS_RESULT = 12, 6


def grid(tiles, cols=3):
    """The screenshots as one picture (rows of `cols`), or None without any."""
    if not tiles:
        return None
    rows = [np.hstack(tiles[i:i + cols] + [np.full_like(tiles[0], 40)] * (cols - len(tiles[i:i + cols])))
            for i in range(0, len(tiles), cols)]
    return np.vstack(rows)


class MonsterWizardFlow:
    def __init__(self, profile, latest, clock=time.monotonic):
        """latest(): newest capture result with .image (BGR) and .obs (Observation), or None."""
        self.profile, self.latest, self.clock = profile, latest, clock
        self.result_profile = None
        self.box = None; self.frame = None; self.frame_obs = None
        self.name = ""
        self.samples = []; self.rec_t0 = None; self.last_fid = None
        self.cal = None; self.props = []; self.k = 0; self.chosen = []; self.adding = False
        self.thread = None; self.prog = (0.0, ""); self.error = None
        self.current = None; self.ok = False
        self.step = 0
        self.sel_info = ""
        self.rec_value, self.rec_info = 0, "Not recording."
        self.an_value, self.an_info = 0, ""
        self.review = None        # {title, text, question, yes, no, image}: the suggestion on show (step 4)
        self.result = None        # {ok, text, image}: the result on show (step 5)
        self.confirm = _unanswered_confirm

    # ------------------------------------------------------------------ step 1
    def take_picture(self):
        """A frozen picture to box the monster on. Returns a warning text when there is none, else None."""
        r = self.latest()
        if r is None or r.image is None:
            return "No picture from the game yet - press START in the main window first."
        if r.obs is None or r.obs.player is None:
            return "Your character is not recognised right now - stand still in the open and try again."
        self.frame, self.frame_obs, self.box = r.image.copy(), r.obs, None
        self.sel_info = "Now drag a box around one whole monster near your character."
        return None

    def set_box(self, x1, y1, x2, y2):
        """The dragged box (frame pixels); kept only when it is a plausible monster near the character."""
        if self.frame_obs is None:
            return
        p = self.frame_obs.player
        if x2 - x1 < 12 or y2 - y1 < 12:
            self.sel_info = "That box is too small - drag around the WHOLE monster."; return
        if abs((x1 + x2) / 2 - p.x) > 300:
            self.sel_info = "Pick a monster closer to your character."; return
        if p.box[0] - 4 <= (x1 + x2) / 2 <= p.box[2] + 4 and y1 <= p.feet_y and y2 >= p.box[1]:
            self.sel_info = "That box is on your character - box a monster."; return
        self.box = (x1, y1, x2, y2)
        self.sel_info = f"Monster box set ({x2 - x1}x{y2 - y1} px)."

    def can_continue(self):
        return self.box is not None and bool(NAME_RE.match(self.name.strip()))

    def next(self):
        """Step 1 -> step 2 (needs a monster box and a valid name)."""
        if self.step != 0 or not self.can_continue():
            return False
        self.step = 1
        return True

    def back(self):
        """Step 2 -> step 1, only while not recording."""
        if self.step != 1 or self.rec_t0 is not None:
            return False
        self.step = 0
        return True

    # ------------------------------------------------------------------ step 2
    def start_recording(self):
        self.samples = []; self.rec_t0 = self.clock(); self.last_fid = None
        first = make_sample(self.clock(), self.frame, self.frame_obs.player) if self.frame is not None else None
        if first is not None:
            self.samples.append(first)                      # the boxed picture is the first (undamaged) sample

    def record_tick(self):
        """One sampling step while recording."""
        if self.rec_t0 is None:
            return
        r = self.latest()
        if r is not None and r.obs is not None and r.obs.frame_id != self.last_fid and r.obs.player is not None:
            self.last_fid = r.obs.frame_id
            s = make_sample(r.obs.t, r.image, r.obs.player)
            if s is not None:
                self.samples.append(s)
        el = self.clock() - self.rec_t0
        hits = sum(len(s.bars) for s in self.samples)
        self.rec_value = min(int(RECORD_S), int(el))
        self.rec_info = (f"Recording: {el:.0f} / {RECORD_S:.0f} s - {len(self.samples)} pictures, "
                         f"{hits} monster HP bars seen" + ("" if hits else " (hit the monsters!)"))
        if el >= RECORD_S:
            self.stop_recording()

    def stop_recording(self):
        self.rec_t0 = None
        self.analyse()

    # ------------------------------------------------------------------ step 3
    def analyse(self, wait=False):
        self.step = 2
        self.cal = Calibrator(self.samples, user_box=self.box, progress=lambda f, m: setattr(self, "prog", (f, m)))
        ok, why = self.cal.enough()
        if not ok:
            self._show_result(False, [why], None); return

        def run():
            try:
                self.props = self.cal.rank()
            except Exception as e:                        # never leave the wizard hanging
                self.error = f"{type(e).__name__}: {e}"
        self.thread = threading.Thread(target=run, daemon=True); self.thread.start()
        if wait:
            self.thread.join(); self.tick()

    def tick(self):
        """Every SAMPLE_S while open: samples the recording, follows the analysis. True when something changed."""
        changed = False
        if self.rec_t0 is not None:
            self.record_tick(); changed = True
        if self.thread is not None:
            f, m = self.prog
            self.an_value, self.an_info = int(f * 100), m
            changed = True
            if not self.thread.is_alive():
                self.thread = None
                if self.error:
                    self._show_result(False, [f"analysis failed: {self.error}"], None)
                elif not self.props:
                    self._show_result(False, ["no usable picture of the monster was found"], None)
                else:
                    self.k = 0; self.chosen = []; self.adding = False; self._show_proposal()
        return changed

    # ------------------------------------------------------------------ step 4
    def _show_proposal(self):
        if self.adding:
            p = self.cal.next_pose(self.chosen)
            if p is None:
                self._finish(); return
        else:
            if self.k >= len(self.props):
                self._show_result(False, ["you rejected every suggestion"], None); return
            p = self.props[self.k]
        self.current = p
        v = self.cal.validate(self.chosen + [p])
        shots = self.cal.screenshots(self.chosen + [p], v, n=SHOTS_REVIEW)
        und = "not enough fresh monsters to tell" if v["undamaged"] is None else f"{v['undamaged']:.0%}"
        self.review = {
            "title": "Step 4 of 4 - Check the suggestion" if not self.adding else
                     "Optional - add another pose of the same monster",
            "text": f"Checked on the last part of your recording (not used for choosing): found "
                    f"<b>{v['damaged']:.0%}</b> of the monsters you hit and <b>{und}</b> of fresh ones; about "
                    f"{v['per_sample']:.1f} boxes per picture.",
            "question": f"Do the <b>red boxes sit on a {self.name.strip()}</b> in the pictures above?",
            "yes": "Yes - add it" if self.adding else "Yes - the boxes are on the monster",
            "no": "No - finish without it" if self.adding else "No - show another suggestion",
            "image": grid(shots)}
        self.step = 3

    def approve(self):
        self.chosen.append(self.current)
        if len(self.chosen) >= 3:
            self._finish(); return
        self.adding = True; self._show_proposal()

    def reject_proposal(self):
        """'No' on a suggestion: the next one, or (while adding poses) the result."""
        if self.adding:
            self._finish(); return
        self.k += 1; self._show_proposal()

    def _finish(self):
        v = self.cal.validate(self.chosen)
        ok, problems = self.cal.verdict(self.chosen, v)
        self._show_result(ok, problems, v)

    # ------------------------------------------------------------------ step 5
    def _show_result(self, ok, problems, v):
        self.ok = ok
        name = self.name.strip()
        if v is not None:
            und = "-" if v["undamaged"] is None else f"{v['undamaged']:.0%} of {v['undamaged_n']}"
            head = (f"<b>{name}</b>: {len(self.chosen)} picture(s). On the check part of the recording: found "
                    f"{v['damaged']:.0%} of {v['damaged_n']} hit monsters, {und} fresh ones; {v['per_sample']:.1f} "
                    f"boxes per picture; feet within {v['feet_p90'] if v['feet_p90'] is not None else '?'} px.")
        else:
            head = f"<b>{name}</b>: no result."
        if ok:
            text = head + "<br><br>All checks passed. Press <b>Save this monster</b>."
        else:
            text = (head + "<br><br><b>Not saved</b> - " + "; ".join(problems) +
                    ".<br>Try <b>Record again</b> (fight longer, close to your character, hit fresh "
                    "monsters), or use <b>Calibrate - Monster QUICK SETUP</b> instead.")
        image = grid(self.cal.screenshots(self.chosen, v, n=SHOTS_RESULT)) if (v and self.chosen) else None
        self.result = {"ok": ok, "text": text, "image": image}
        self.step = 4

    def save(self):
        """Build the result profile (the monster and its poses as one group, right = mirrored left). True when built;
        False when there is nothing to save or the user declined replacing an existing monster."""
        if not self.ok or not self.chosen:
            return False
        name = self.name.strip(); p = self.profile
        old = [m for m in p.monsters if m.name == name or m.group == name or m.name.startswith(name + "_pose")]
        if old and not self.confirm("Replace monster?", f"'{name}' already exists. Replace it with the new pictures?"):
            return False
        for m in old:
            p = p.without_template(monster_key(m.name, "left")).without_template(monster_key(m.name, "right"))
        mons = tuple(m for m in p.monsters if m not in old)
        for k, c in enumerate(self.chosen):
            entry = name if k == 0 else f"{name}_pose{k + 1}"
            mons += (MonsterConfig(entry, threshold=c.threshold, feet_offset=int(c.feet), group=name),)
            p = p.with_template(monster_key(entry, "left"), c.template).with_template(monster_key(entry, "right"),
                                                                                     mirrored_template(c.template))
        self.result_profile = replace(p, monsters=mons)
        return True

    def restart(self):
        """'Record again': back to step 2 with the same picture, box and name."""
        self.samples = []; self.chosen = []; self.props = []; self.cal = None
        self.rec_value, self.rec_info = 0, "Not recording."
        self.step = 1
