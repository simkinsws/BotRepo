/* The account screens (V1 account and free trial): Login, Register, Verify Email, Forgot Password, Start Free Trial,
   Trial Expired, plus AccountPanel for the main UI. Everything comes from the "account" channel (pushed by
   msbot/account/commands.py); the page only shows it and sends account.* commands. Access is decided in Python
   (`entitled`), and the trial time is the SERVER's (Python pushes remaining_s every second); nothing here keeps a
   token. Password fields are cleared as soon as a form is sent and are never stored.

   Wiring (App.tsx, by the shell): the default export AccountScreens is the whole window in the app phase "account";
   AccountPanel goes into the main UI (e.g. the sidebar or Settings). */
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { AlertTriangle, ArrowLeft, CircleUser, Hourglass, KeyRound, Loader2, LogIn, LogOut, MailCheck, RefreshCw,
         ShieldCheck, Swords, Timer, UserPlus, WifiOff } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { confirmLocal, send, subscribe } from "@/bridge/client";
import { useApp } from "@/bridge/hooks";
import type { Reply } from "@/bridge/types";
import { PRODUCT_NAME } from "@/lib/brand";
import { cn } from "@/lib/utils";
import { ACTION_TEXT, EMAIL_MAX, PASSWORD_MAX, PASSWORD_MIN_NEW, STATUS_TEXT, formatRemaining, normalizeAccount,
         validEmail, type Account } from "./model";

/** The account state as Python pushes it (null until the first push). Asks for the full state once on mount: a push
    made before the page loaded is not seen. */
export function useAccount(): Account | null {
  const [a, setA] = useState<Account | null>(null);
  useEffect(() => subscribe("account", (p) => setA(normalizeAccount(p)), { replay: true }), []);
  useEffect(() => { void send("account.state"); }, []);
  return a;
}

const input = "h-9 w-full rounded-md border border-border bg-card-2 px-2.5 text-[13.5px] outline-none focus:border-primary/60 disabled:opacity-60";

function Field({ label, type = "text", value, onChange, autoFocus, maxLength, disabled, hint }: {
  label: string; type?: "text" | "email" | "password"; value: string; onChange: (v: string) => void; autoFocus?: boolean;
  maxLength: number; disabled?: boolean; hint?: string;
}) {
  return (
    <label className="flex flex-col gap-1 text-[13px]">
      <span className="text-muted">{label}</span>
      <input className={input} type={type} value={value} maxLength={maxLength} autoFocus={autoFocus} disabled={disabled}
        autoComplete="off" spellCheck={false} autoCapitalize="off" onChange={(e) => onChange(e.target.value)} />
      {hint && <span className="text-[11.5px] text-faint">{hint}</span>}
    </label>
  );
}

function Problem({ text }: { text: string | null | undefined }) {
  if (!text) return null;
  return (
    <div role="alert" className="flex items-start gap-2 rounded-lg border border-danger/50 bg-danger/10 px-3 py-2 text-[13px]">
      <AlertTriangle className="mt-0.5 size-4 shrink-0 text-danger" /><span className="min-w-0">{text}</span>
    </div>
  );
}

function Note({ children, tone = "info" }: { children: ReactNode; tone?: "info" | "ok" | "warn" }) {
  return (
    <div className={cn("rounded-lg border px-3 py-2 text-[13px]",
      tone === "ok" ? "border-success/40 bg-success/8" : tone === "warn" ? "border-warning/50 bg-warning/10" : "border-border bg-card-2")}>
      {children}
    </div>
  );
}

function Busy({ a }: { a: Account }) {
  if (!a.busy) return null;
  return <div className="flex items-center gap-2 text-[13px] text-muted"><Loader2 className="size-4 animate-spin" />
    {ACTION_TEXT[a.action ?? ""] ?? "Working..."}</div>;
}

/* The account phase's window: the product header and one centred card (the map chooser's style). */
function Frame({ title, subtitle, icon: I, children }: { title: string; subtitle?: ReactNode; icon: typeof LogIn; children: ReactNode }) {
  const app = useApp();
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center gap-3 border-b border-border bg-sidebar px-4 py-3">
        <div className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-primary text-white"><Swords className="size-5" /></div>
        <div className="min-w-0 flex-1">
          <div className="text-[17px] font-bold leading-tight tracking-tight">{PRODUCT_NAME}</div>
          <div className="text-[12.5px] text-muted">Your account</div>
        </div>
        {app?.version && <div className="text-right text-[11.5px] text-faint">Version {app.version}</div>}
      </div>
      <div className="flex min-h-0 flex-1 justify-center overflow-y-auto p-4">
        <Card className="my-auto w-full max-w-[440px] p-5">
          <div className="flex items-center gap-2.5">
            <I className="size-5 shrink-0 text-primary" />
            <h1 className="text-[19px] font-bold leading-tight tracking-tight">{title}</h1>
          </div>
          {subtitle && <div className="mt-1.5 text-[13px] text-muted">{subtitle}</div>}
          <div className="mt-4 flex flex-col gap-3">{children}</div>
        </Card>
      </div>
    </div>
  );
}

const refused = (r: Reply) => (r.ok ? null : r.detail || "refused by the app");

/* ------------------------------------------------------------------ signed out: login / register / forgot */
type View = "login" | "register" | "forgot";

function Login({ a, go }: { a: Account; go: (v: View) => void }) {
  const [email, setEmail] = useState(a.email ?? "");
  const [pw, setPw] = useState("");
  const [local, setLocal] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (a.busy) return;
    if (!validEmail(email)) { setLocal("Enter a valid email address."); return; }
    if (!pw) { setLocal("Enter your password."); return; }
    const sent = send("account.login", { email: email.trim(), password: pw });
    setPw(""); setLocal(null);                                       // never kept after sending
    setLocal(refused(await sent));
  };
  return (
    <Frame title="Sign in" icon={LogIn} subtitle={`Sign in to use ${PRODUCT_NAME}.`}>
      <form className="flex flex-col gap-3" onSubmit={submit} autoComplete="off" noValidate>
        <Field label="Email" type="email" value={email} onChange={setEmail} maxLength={EMAIL_MAX} autoFocus disabled={a.busy} />
        <Field label="Password" type="password" value={pw} onChange={setPw} maxLength={PASSWORD_MAX} disabled={a.busy} />
        <Problem text={local ?? a.error?.message} />
        <Busy a={a} />
        <Button type="submit" variant="primary" disabled={a.busy}><LogIn />Sign in</Button>
      </form>
      <div className="flex flex-wrap justify-between gap-2 text-[13px]">
        <Button variant="ghost" size="sm" onClick={() => go("forgot")}><KeyRound />Forgot password?</Button>
        <Button variant="ghost" size="sm" onClick={() => go("register")}><UserPlus />Create an account</Button>
      </div>
    </Frame>
  );
}

function Register({ a, go }: { a: Account; go: (v: View) => void }) {
  const [email, setEmail] = useState("");
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [local, setLocal] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (a.busy) return;
    if (!validEmail(email)) { setLocal("Enter a valid email address."); return; }
    if (pw.length < PASSWORD_MIN_NEW || !pw.trim()) { setLocal(`Choose a password of at least ${PASSWORD_MIN_NEW} characters.`); return; }
    if (pw !== pw2) { setLocal("The two passwords are not the same."); setPw2(""); return; }
    const sent = send("account.register", { email: email.trim(), password: pw });
    setPw(""); setPw2(""); setLocal(null);                           // never kept after sending
    setLocal(refused(await sent));
  };
  return (
    <Frame title="Create an account" icon={UserPlus}
      subtitle="We send you an email to confirm the address. Then you can start your free 60-minute trial.">
      <form className="flex flex-col gap-3" onSubmit={submit} autoComplete="off" noValidate>
        <Field label="Email" type="email" value={email} onChange={setEmail} maxLength={EMAIL_MAX} autoFocus disabled={a.busy} />
        <Field label="Password" type="password" value={pw} onChange={setPw} maxLength={PASSWORD_MAX} disabled={a.busy}
          hint={`At least ${PASSWORD_MIN_NEW} characters.`} />
        <Field label="Password again" type="password" value={pw2} onChange={setPw2} maxLength={PASSWORD_MAX} disabled={a.busy} />
        <Problem text={local ?? a.error?.message} />
        <Busy a={a} />
        <Button type="submit" variant="primary" disabled={a.busy}><UserPlus />Create account</Button>
      </form>
      <Button variant="ghost" size="sm" className="self-start" onClick={() => go("login")}><ArrowLeft />I have an account - sign in</Button>
    </Frame>
  );
}

function Forgot({ a, go }: { a: Account; go: (v: View) => void }) {
  const [email, setEmail] = useState(a.email ?? "");
  const [local, setLocal] = useState<string | null>(null);
  const wait = a.reset_in_s;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (a.busy || wait > 0) return;
    if (!validEmail(email)) { setLocal("Enter a valid email address."); return; }
    setLocal(refused(await send("account.forgot_password", { email: email.trim() })));
  };
  return (
    <Frame title="Reset your password" icon={KeyRound} subtitle="We email you a link to choose a new password.">
      <form className="flex flex-col gap-3" onSubmit={submit} autoComplete="off" noValidate>
        <Field label="Email" type="email" value={email} onChange={setEmail} maxLength={EMAIL_MAX} autoFocus disabled={a.busy} />
        <Problem text={local ?? a.error?.message} />
        {wait > 0 && !a.busy && !a.error && (
          <Note tone="ok">If an account exists for this address, a reset link is on its way. Check the inbox and the spam
            folder. You can send another email in {wait} s.</Note>)}
        <Busy a={a} />
        <Button type="submit" variant="primary" disabled={a.busy || wait > 0}><MailCheck />{wait > 0 ? `Send again in ${wait} s` : "Send reset link"}</Button>
      </form>
      <Button variant="ghost" size="sm" className="self-start" onClick={() => go("login")}><ArrowLeft />Back to sign in</Button>
    </Frame>
  );
}

/* ------------------------------------------------------------------ signed in */
const logout = () => void send("account.logout");

function SignOutLink({ label = "Sign out" }: { label?: string }) {
  return <Button variant="ghost" size="sm" className="self-start" onClick={logout}><LogOut />{label}</Button>;
}

function VerifyEmail({ a }: { a: Account }) {
  const [local, setLocal] = useState<string | null>(null);
  const wait = a.resend_in_s;
  return (
    <Frame title="Confirm your email" icon={MailCheck}
      subtitle={<>We sent a link to <b className="text-foreground">{a.email ?? "your email address"}</b>. Open it, then come back here.</>}>
      <Note>Not there? Check the spam folder. The link comes from the {PRODUCT_NAME} account service (Firebase).</Note>
      <Problem text={local ?? a.error?.message} />
      <Busy a={a} />
      <Button variant="primary" disabled={a.busy} onClick={async () => setLocal(refused(await send("account.check_verified")))}>
        <RefreshCw />I have verified</Button>
      <Button disabled={a.busy || wait > 0} onClick={async () => setLocal(refused(await send("account.resend_verification")))}>
        <MailCheck />{wait > 0 ? `Resend email (in ${wait} s)` : "Resend email"}</Button>
      <SignOutLink label="Use another account" />
    </Frame>
  );
}

function StartTrial({ a }: { a: Account }) {
  const [local, setLocal] = useState<string | null>(null);
  const start = async () => {
    if (a.busy) return;
    const ok = await confirmLocal({
      title: "Start the free trial now?",
      text: "Your one-time 60-minute trial starts now. The server counts the time: it keeps running while the bot or "
        + "the PC is off, and it cannot be paused, restarted or reset.",
      confirm: "Start my trial", cancel: "Not now" });
    if (ok) setLocal(refused(await send("account.start_trial")));
  };
  return (
    <Frame title="Start your free trial" icon={Timer} subtitle={<>Signed in as <b className="text-foreground">{a.email}</b>.</>}>
      <ul className="flex list-disc flex-col gap-1.5 pl-5 text-[13px]">
        <li><b>60 minutes</b>, starting the moment you press the button below.</li>
        <li>The time is counted by the server: it keeps running while the bot or the PC is off. It cannot be paused.</li>
        <li><b>One trial per account.</b> It cannot be restarted or reset.</li>
      </ul>
      <Problem text={local ?? a.error?.message} />
      {a.offline && <Note tone="warn">The account server cannot be reached right now.</Note>}
      <Busy a={a} />
      <Button variant="primary" size="lg" disabled={a.busy} onClick={start}><Timer />Start my 60-minute trial</Button>
      <SignOutLink />
    </Frame>
  );
}

function TrialExpired({ a }: { a: Account }) {
  const [local, setLocal] = useState<string | null>(null);
  return (
    <Frame title="Your free trial has ended" icon={Hourglass}
      subtitle={<>The 60-minute free trial of <b className="text-foreground">{a.email}</b> is used up.</>}>
      <Note>The trial is one-time per account and cannot be restarted.</Note>
      <Problem text={local ?? a.error?.message} />
      <Busy a={a} />
      <Button disabled={a.busy} onClick={async () => setLocal(refused(await send("account.sync")))}><RefreshCw />Check again</Button>
      <SignOutLink />
    </Frame>
  );
}

function Offline({ a }: { a: Account }) {
  const [local, setLocal] = useState<string | null>(null);
  return (
    <Frame title="Can't reach the account server" icon={WifiOff}
      subtitle="The bot needs one successful check with the account server before it can start.">
      <Problem text={local ?? a.error?.message ?? (a.reason ? `Not allowed yet: ${a.reason}.` : null)} />
      <Busy a={a} />
      <Button variant="primary" disabled={a.busy} onClick={async () => setLocal(refused(await send("account.sync")))}><RefreshCw />Try again</Button>
      <SignOutLink />
    </Frame>
  );
}

function Waiting({ text }: { text: string }) {
  return (
    <Frame title="Your account" icon={CircleUser}>
      <div className="flex items-center gap-2 text-[13.5px] text-muted"><Loader2 className="size-4 animate-spin" />{text}</div>
    </Frame>
  );
}

/** The whole window in the app phase "account". */
export default function AccountScreens() {
  const a = useAccount();
  const [view, setView] = useState<View>("login");
  if (!a) return <Waiting text="Loading your account..." />;
  switch (a.state) {
    case "signed_out":
      return view === "register" ? <Register a={a} go={setView} /> : view === "forgot" ? <Forgot a={a} go={setView} /> : <Login a={a} go={setView} />;
    case "checking": return <Waiting text={ACTION_TEXT.sync} />;
    case "offline": return <Offline a={a} />;
    case "verify_email": return <VerifyEmail a={a} />;
    case "no_trial": return <StartTrial a={a} />;
    case "expired": return <TrialExpired a={a} />;
    case "trial": case "admin":
      return a.entitled ? <Waiting text="Your account is ready - opening the bot..." /> : <Offline a={a} />;
  }
}

/* ------------------------------------------------------------------ the main UI's account panel */
const TONE: Record<Account["state"], "ok" | "info" | "warn" | "bad"> = {
  signed_out: "bad", checking: "info", offline: "warn", verify_email: "warn", no_trial: "warn", trial: "ok", expired: "bad", admin: "ok",
};

/** Email, account status, the trial time left (server time) and Log out. */
export function AccountPanel({ className }: { className?: string }) {
  const a = useAccount();
  if (!a) return null;
  const out = async () => {
    if (await confirmLocal({ title: "Log out", text: `Log out of ${PRODUCT_NAME} on this PC? If the bot is farming, it stops.`, confirm: "Log out" }))
      logout();
  };
  return (
    <Card className={cn("flex flex-col gap-2 p-3 text-[13px]", className)}>
      <div className="flex min-w-0 items-center gap-2">
        <CircleUser className="size-[18px] shrink-0 text-primary" />
        <span className="min-w-0 flex-1 truncate font-semibold" title={a.email ?? undefined}>{a.email ?? "Not signed in"}</span>
        <Badge tone={a.offline ? "warn" : TONE[a.state]}>{STATUS_TEXT[a.state]}</Badge>
      </div>
      {a.role === "admin" ? (
        <div className="flex items-center gap-1.5 text-muted"><ShieldCheck className="size-4 text-success" />Administrator - no time limit</div>
      ) : a.trial ? (
        <div className="flex items-center gap-1.5"><Timer className="size-4 text-muted" />
          <span className="text-muted">Trial time left</span>
          <b className={cn("tabular-nums", a.state === "expired" && "text-danger")}>{formatRemaining(a.trial.remaining_s)}</b></div>
      ) : null}
      {a.offline && <div className="text-[12px] text-warning">Can't reach the account server - retrying. No new session starts until it answers.</div>}
      {a.state !== "signed_out" && <Button size="sm" className="self-start" onClick={out}><LogOut />Log out</Button>}
    </Card>
  );
}
