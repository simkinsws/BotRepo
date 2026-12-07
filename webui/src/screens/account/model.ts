/* The account screens' page-side model: the "account" channel payload (msbot/account/commands.py) and small display
   helpers. Pure (no React, no bridge). The page never decides access: `entitled` and every time come from Python
   (server time, carried forward by Python); the page only shows them. No password is ever kept here. */

export type AccountStateName =
  | "signed_out" | "checking" | "offline" | "verify_email" | "no_trial" | "trial" | "expired" | "admin";

export interface AccountError { code: string; message: string }
export interface AccountTrial { remaining_s: number | null; expires_at: number }
export interface Account {
  state: AccountStateName; email: string | null; verified: boolean; role: "admin" | null; trial: AccountTrial | null;
  offline: boolean; busy: boolean; action: string | null; error: AccountError | null;
  resend_in_s: number; reset_in_s: number; entitled: boolean; reason: string;
}

const STATES: AccountStateName[] = ["signed_out", "checking", "offline", "verify_email", "no_trial", "trial", "expired", "admin"];
type Obj = Record<string, unknown>;
const isObj = (x: unknown): x is Obj => typeof x === "object" && x !== null && !Array.isArray(x);
const str = (x: unknown) => (typeof x === "string" ? x : null);
const secs = (x: unknown) => (typeof x === "number" && Number.isFinite(x) && x > 0 ? Math.ceil(x) : 0);

/** A payload that cannot be understood is dropped (null): never guessed into "allowed". */
export function normalizeAccount(raw: unknown): Account | null {
  if (!isObj(raw) || !STATES.includes(raw.state as AccountStateName)) return null;
  const t = raw.trial;
  const trial: AccountTrial | null = isObj(t) && typeof t.expires_at === "number"
    ? { remaining_s: typeof t.remaining_s === "number" && Number.isFinite(t.remaining_s) ? Math.max(0, t.remaining_s) : null,
        expires_at: t.expires_at }
    : null;
  const e = raw.error;
  return {
    state: raw.state as AccountStateName, email: str(raw.email), verified: raw.verified === true,
    role: raw.role === "admin" ? "admin" : null, trial, offline: raw.offline === true, busy: raw.busy === true,
    action: str(raw.action),
    error: isObj(e) && typeof e.message === "string" ? { code: str(e.code) ?? "", message: e.message } : null,
    resend_in_s: secs(raw.resend_in_s), reset_in_s: secs(raw.reset_in_s),
    entitled: raw.entitled === true, reason: str(raw.reason) ?? "",
  };
}

/** 3600 -> "60:00", 59 -> "0:59", 4000 -> "1:06:40" (the trial is 60 minutes; longer values only for safety). */
export function formatRemaining(s: number | null): string {
  if (s == null) return "-";
  const t = Math.max(0, Math.floor(s)), sec = String(t % 60).padStart(2, "0");
  if (t <= 3600) return `${Math.floor(t / 60)}:${sec}`;
  return `${Math.floor(t / 3600)}:${String(Math.floor((t % 3600) / 60)).padStart(2, "0")}:${sec}`;
}

/* The same checks as Python (msbot/account/commands.py), only to point at a typo before sending. */
export const EMAIL_MAX = 254;
export const PASSWORD_MAX = 128;
export const PASSWORD_MIN_NEW = 8;
export const validEmail = (v: string) => {
  const t = v.trim();
  return t.length <= EMAIL_MAX && /^[^@\s]{1,64}@[^@\s]+\.[^@\s.]+$/.test(t);
};

export const STATUS_TEXT: Record<AccountStateName, string> = {
  signed_out: "Signed out", checking: "Checking...", offline: "Can't reach the server", verify_email: "Email not verified",
  no_trial: "No trial started", trial: "Free trial", expired: "Trial ended", admin: "Administrator",
};

export const ACTION_TEXT: Record<string, string> = {
  login: "Signing in...", register: "Creating your account...", resend_verification: "Sending the email...",
  check_verified: "Checking...", forgot_password: "Sending the email...", start_trial: "Starting your trial...",
  sync: "Checking your account...",
};
