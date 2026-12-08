/* The calibration and Monster Wizard screens (V1 React UI). Mounted once at the app root (App.tsx, "app-plugins"),
   in both phases. Each screen shows while the app reports it open on its channel ("calib", "monster"; pushed by
   msbot/ui/calibration_commands.py). They open with the commands calib.open / monster.open (from any screen's
   button); the app refuses them while farming or without a game picture, and keeps at most one of them open.
   A failure inside these screens never takes the rest of the app down: the error boundary shows a small panel with
   the emergency stop and a Close. */
import { Component, useEffect, useRef, type ErrorInfo, type ReactNode } from "react";
import { AlertTriangle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { EstopButton, F12_TEXT } from "@/components/controls";
import { send, toasts } from "@/bridge/client";
import { CalibrationScreen } from "./Calibration";
import { MonsterWizardScreen } from "./MonsterWizard";
import { useScreenState } from "./shared";
import type { CalibState, WizardState } from "./model";
import { useWizardOwnsCalib } from "@/screens/onboarding/owner";

/** "Saved" as a toast: the screen itself closes on a successful save. */
function useSavedNotice(s: { open: boolean; saved?: boolean; message?: { text: string } | null }, title: string) {
  const last = useRef<unknown>(null);
  useEffect(() => {
    if (!s.open && s.saved && last.current !== s) {
      last.current = s;
      toasts.add({ level: "success", title, text: s.message?.text ?? "" });
    }
  }, [s, title]);
}

function Screens() {
  const calib = useScreenState<CalibState>("calib");
  const wizard = useScreenState<WizardState>("monster");
  useSavedNotice(calib, "Calibration saved");
  useSavedNotice(wizard, "Monster saved");
  // the setup wizard shows its own calibration session in its steps (0.1.3 W2, gap 3): this panel yields meanwhile
  const wizardOwns = useWizardOwnsCalib();
  if (calib.open && !wizardOwns) return <CalibrationScreen s={calib} />;
  if (wizard.open) return <MonsterWizardScreen s={wizard} />;
  return null;
}

class Boundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch(e: Error, info: ErrorInfo) { console.error("calibration screens failed", e, info.componentStack); }
  close = () => {
    void send("calib.close"); void send("monster.close");                  // whichever is open (the other is refused)
    this.setState({ failed: false });
  };
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div role="alertdialog" aria-label="Screen failed" className="fixed inset-x-0 top-0 z-30 flex flex-wrap items-center gap-2 border-b border-danger/50 bg-card px-3 py-2 text-[13px]">
        <AlertTriangle className="size-4 shrink-0 text-danger" />
        <span className="min-w-0 flex-1">The calibration screen failed to show. Nothing was saved. {F12_TEXT}.</span>
        <EstopButton small />
        <Button size="sm" onClick={this.close}>Close</Button>
      </div>
    );
  }
}

export default function CalibrationScreens() {
  return <Boundary><Screens /></Boundary>;
}
