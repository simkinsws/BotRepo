# firebase - account and free trial: rules and the local emulator

The program's account and one-time 60-minute free trial (V1, 2026-12-07) use the user's Firebase project
`maplestorybot-5226d` (Spark plan): Firebase Authentication (email / password) and one Firestore database. The program
talks to Firebase only through `msbot/account/` (REST, Python standard library). The page never holds a token.

| File | What |
|---|---|
| `firestore.rules` | The Firestore security rules. NOT published yet: publishing needs the user's approval (below). |
| `firebase.json` | The rules file and the emulator ports (Auth 9099, Firestore 8085, no emulator UI). |
| `.firebaserc` | Default project `demo-msbot`, so a CLI command without `--project` can never reach the real project. |
| `package.json`, `package-lock.json` | `firebase-tools` (15.38.1, exact) as a LOCAL devDependency, only for the emulator tests. Not shipped. |

## What the rules allow
- Everything is denied by default. No collection is publicly readable or writable.
- `trials/{email}`: the one-time trial is keyed by the VERIFIED email address in lower case (the ID token's `email`,
  never typed input), not by the account's UID. Deleting the account and registering the same address again finds the
  same trial: no reset. Only a signed-in user whose token carries that verified address may read it (single-document
  reads; listing is denied) or create it, with exactly one field `startedAt` equal to the server's request time. Never
  updated or deleted. No production trial data exists yet, so nothing is migrated from the earlier `trials/{uid}`.
- `roles/{uid}`: only its own user may read it. No client may write it. The Firebase Console bypasses the rules, so the
  administrator role is assigned there.

## Emulator tests (no login, no real project)
Java 21 or newer is needed. The first start downloads the official Firestore emulator JAR to
`%USERPROFILE%\.cache\firebase\emulators`.

```powershell
cd firebase; npm ci; cd ..                        # once: firebase-tools into firebase/node_modules (no global install)
$env:MSBOT_OS_INPUT_TEST = '0'
firebase\node_modules\.bin\firebase emulators:exec --non-interactive --config firebase/firebase.json `
  --only auth,firestore --project demo-msbot ".venv-ui\Scripts\python.exe -m unittest -v tests.test_account_emulator"
.\.venv-ui\Scripts\python.exe -m unittest tests.test_account     # the offline tests (no emulator)
```
`emulators:exec` sets `FIREBASE_AUTH_EMULATOR_HOST`, `FIRESTORE_EMULATOR_HOST` and `GCLOUD_PROJECT` for the test
process. Without them the emulator tests are skipped. Only a `demo-` project on loopback hosts is ever contacted.

To try the app against the emulators in development, start them (`npm run emulators` in this folder) and set
`MSBOT_ACCOUNT_EMULATOR` to `127.0.0.1:9099,127.0.0.1:8085` for that run. A release build ignores this variable and
always uses the real project. The development login is kept apart, in `account-emulator/`.

Never run `firebase login`, `firebase deploy` or any command with `--project maplestorybot-5226d` without the user's
explicit approval.

## Firebase Console steps (the user)
Console: https://console.firebase.google.com/project/maplestorybot-5226d

1. **Publish the rules (after approval).** Firestore Database > Rules: replace the text with `firestore.rules` from this
   folder > Publish. Until then the production database denies everything: signing in works, but the account check
   fails with "permission denied", so the bot cannot be opened.
2. **Assign the administrator role.**
   1. Authentication > Users: copy the account's User UID.
   2. Firestore Database > Data > Start collection (or open `roles`): collection ID `roles`, document ID = that UID,
      field `role`, type string, value `admin` > Save.
   3. Remove the role: delete that document. The program sees the change at its next check (at most 5 minutes; or
      sign out and in).
   4. Any other value than exactly `admin` is no role.
3. **Authentication settings.**
   - Sign-in method: Email/Password on. Email link sign-in is not needed.
   - Settings > User actions: keep "Enable create (sign-up)" ticked and UNTICK "Enable delete". The program never
     deletes accounts; with delete enabled, a user could delete their account and register again. The trial is keyed
     by the verified email, so that alone does not reset it, but disabling delete removes the path entirely.
   - Settings > User actions: keep "Email enumeration protection" on.
   - Settings > Password policy (optional): require at least 8 characters. The program asks for 8 already.
4. **Email templates and sender.**
   - Project settings > General: set the public-facing name, e.g. "MS Farm Bot", and the support email. The emails
     show them.
   - Authentication > Templates: "Email address verification" and "Password reset". Set the sender name. The sender
     address stays `noreply@maplestorybot-5226d.firebaseapp.com`: a custom domain needs DNS records.
   - Keep the default action URL (`https://maplestorybot-5226d.firebaseapp.com/__/auth/action`). It verifies the
     address or resets the password in the browser.
5. **API key restrictions (recommended).**
   - Google Cloud console > APIs & Services > Credentials > the "Browser key (auto created by Firebase)".
   - API restrictions: Identity Toolkit API and Token Service API. The program's Firestore calls use the signed-in
     user's token, not the key.
   - An application restriction is not possible for a desktop program: referrer and IP restrictions do not fit. The key
     is public by design; the rules and Authentication protect the data.
6. **Spark quotas that matter.** Check the current values on the Firebase "Authentication limits" and "Firestore
   pricing / quotas" pages. These values are from memory and NOT verified:
   - Firestore: about 50,000 document reads, 20,000 writes and 20,000 deletes per day for the project. Each account
     check reads 2 documents: once per 5 minutes while the program runs, once per minute while checks fail. A trial
     start is 1 write.
   - Authentication emails: limited per day on Spark (verification, password reset). Firebase answers
     `TOO_MANY_ATTEMPTS_TRY_LATER` or a quota error. The program then shows the message and waits 5 minutes before the
     next verification email.
   - New accounts per IP address are limited per hour.
