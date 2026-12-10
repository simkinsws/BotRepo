# Publishing an update (owner's checklist)

Installed builds check the latest release of the GitHub repository `simkinsws/MapleStoryBot-Releases` (see
`msbot/update/github.py`). They download two assets from it, `update-manifest.json` and `MSFarmBot-<version>.zip`.
They install an update only when ALL of these hold:

- the manifest's signature verifies with a key built into the installed version (`msbot/update/keys.py`);
- the package's size and SHA-256 match the signed manifest;
- the user confirms the update in the app.

The host does not decide trust; the signature does. Everything below is done by hand, by the owner. No tool here
uploads, publishes, tags or pushes anything.

## Once: the signing key

1. Generate the key yourself, on your own PC. Use a path OUTSIDE every Git checkout, for example an encrypted USB
   drive:

   `.venv-ui\Scripts\python.exe -m release_build.release_key generate --out E:\keys\msfarmbot-update.key`

   - The private key is written only to that new file. It is never printed, and an existing file is never replaced.
   - The command prints the public key and the line for `keys.py`.
2. Custody:
   - The key file is NOT encrypted.
   - Keep it offline, keep a second copy in another safe place, and never put it in a repository, a release or a chat.
   - Never put it, or a copy, in ANY cloud-synced or backed-up folder: Google Drive, OneDrive, Dropbox, iCloud, the
     project's Drive backup set included, even a private one. The tool refuses Git checkouts (also through a junction
     or a link) but does NOT recognise synced folders: choosing the folder is your job.
   - Whoever holds this file can sign updates that every installed copy accepts.
   - If the key is lost, installed copies can no longer be updated automatically: they need the full installer.
3. Paste the printed line into `msbot/update/keys.py`, `TRUSTED_PUBLIC_KEYS = ("04...",)`, through a reviewed commit.
   - Only builds made AFTER this commit accept your updates. Earlier builds (empty key list) never update automatically.
   - To check a key file later: `.venv-ui\Scripts\python.exe -m release_build.release_key public --key <file>`.

## Every release

1. Set the new version in `msbot/version.py` (`MAJOR.MINOR.PATCH`).
   - It must be higher than every published version.
   - Never reuse a version number, not even for a fixed rebuild.
2. Build: `.venv-ui\Scripts\python.exe -m release_build.build` (`--distributable` for a customer release). This also
   copies `THIRD_PARTY_NOTICES.txt` and the `licenses\` folder into `release_build\out\dist\MSFarmBot-app`.
3. Write the release notes as plain text in a UTF-8 file, following "Release notes" below (at most 20,000 characters).
   Customers see them on the update card and in the confirmation before anything is downloaded.
4. Package and sign:

   `.venv-ui\Scripts\python.exe -m release_build.package_update --app-dir release_build\out\dist\MSFarmBot-app --out <new folder> --key E:\keys\msfarmbot-update.key --min-version <oldest version that may update directly> --notes-file notes.txt`

   - It refuses, and writes nothing, when:
     - any decision in `release_build\decisions.py` is still open (an update package is a public distribution), or
       the build folder is not a `--distributable` build of that version (an internal or portable
       NOT-FOR-DISTRIBUTION build is never packaged); this is checked before the key file is opened;
     - the key is not in `keys.py`;
     - the licence texts are missing or differ from `release_build\notices`;
     - an output file already exists;
     - the build folder breaks the package rules.
   - An installed version below `--min-version` is told to use the full installer instead.
   - A recorded decision is not checked for its scope. The 0.1.5 map data and game image decisions are recorded for
     RELEASE PREPARATION ONLY: the rights are not verified (owner, 2026-12-10). Once every gate is recorded, nothing in
     the code stops step 5. Only the owner's separate publication approval and the owner-held key stop it.
5. On GitHub, in `simkinsws/MapleStoryBot-Releases`, create a new release:
   - tag `v<version>`, for example `v1.0.1`;
   - mark it as the **latest** release, not a draft and not a pre-release (installed builds read
     `releases/latest/download/`);
   - attach EXACTLY the two files from the output folder, with their names unchanged:
     - `MSFarmBot-<version>.zip`;
     - `update-manifest.json`.
   - Optionally also attach the full installer for new customers.
6. Publish every release this way, including the first one (1.0.0). Installed copies then report "up to date"
   instead of a failed check.
7. Never edit or replace the assets of a published release; publish a new version instead. A changed package no
   longer matches its signed manifest, and installed copies refuse it.

## Release notes

The notes are signed with the manifest as plain text. From 0.1.4 (the formatted update card) the card shows them in
sections, with the version and the release date; the confirmation keeps them as plain text. Only these rules are
interpreted:

- The FIRST non-blank line may be `Release date: YYYY-MM-DD` (for example `Release date: 2026-12-15`). The card then
  shows "Released 15 December 2026" next to the version and leaves this line out of the notes. Any other form, or the
  line anywhere else, is shown as ordinary text.
- A line that is exactly one of these headings starts a section: `Important Notices`, `New Features`, `Improvements`,
  `Performance Improvements`, `Bug Fixes`. Any case; an optional `:` at the end.
  - The sections are shown in the order you write them, each with its heading and an icon. Put Important Notices
    first; the card frames them.
  - A heading without any content under it is not shown, so leave out the categories this version has nothing for.
- A line that starts with `- `, `* ` or `• ` is a list item. A following line that starts with a space or a tab
  continues the same item.
- A blank line separates paragraphs. Every other line is shown exactly as written.
- Text before the first heading is an introduction.
- Without any of the headings, the notes are shown as one plain block, as in earlier versions.

Nothing else is interpreted: no HTML, no Markdown (`**bold**`, `## heading`, `[text](address)` stay as typed), no
links. An address is shown as text and the app never opens it. Every character is shown as text, so a `<` or a tag
appears exactly as typed.

Backward compatibility: the manifest field and its limit are unchanged. Builds before 0.1.4 (0.1.2, 0.1.3) show the
whole notes as plain text in their confirmation, so every line above reads as written there. Those builds' page
counts the 20,000-character limit in UTF-16 units: keep notes that they may read within 20,000 UTF-16 units (an emoji
counts twice). Write only what the version really contains; never name unfinished work.

Example `notes.txt` (the layout only: every item is a placeholder; write the version's real changes and date):

```text
Release date: 2026-12-15
<One or two sentences about this version.>

Important Notices
- <Something every user must know before or after updating.>

New Features
- <A new feature, in one sentence.>
- <A longer item can continue
  on the next line, indented.>

Improvements
- <An improvement to something that already exists.>

Performance Improvements
- <Something that is now faster or uses less of the computer.>

Bug Fixes
- <A fixed problem, as the user saw it.>
```

The card also shows the download size, taken from the signed manifest (the package's exact byte count), for example
"231.4 MB (231,412,345 bytes)" (1 MB = 1,000,000 bytes).

## Versions 0.1.4 and 0.1.5 (owner decision, 2026-12-09)

- 0.1.4 is the internal baseline: perf1 (0.1.3) plus the Auto Update improvements only. It is installed MANUALLY with
  the full installer over 0.1.3; it is not delivered by Auto Update.
- 0.1.5 is the integrated version. It is delivered by Auto Update from 0.1.4: package it with `--min-version 0.1.4`,
  so an older installed version is told to use the full installer.
- The version format, the manifest and the version folders are unchanged.

## What customers get

- An installed copy checks once per session and shows a small notice: "Update available", with both versions, the
  download size and the release notes.
- During the update the notice shows the steps the updater reports: the download (with its percentage), the check,
  the install and the restart.
- Nothing is downloaded until the user confirms.
- Install is refused while farming. After the install the app restarts by itself.
- The new version counts as started only once it is READY: its window has loaded and shows its first screen with that
  screen's data (the sign-in screens and the map chooser: the app's state; the main screen: its first live snapshot
  too), and the page's readiness message has reached the app. Until then the previous version stays installed.
- If the new version crashes or closes with an error before it is ready, the launcher starts it again, at most three
  times in all; then it goes back to the previous version and says so in a message. A start that does not get ready
  for another reason (closed early, a hang, a shutdown, a power loss) counts as one of the three, however late MS Farm
  Bot is opened again: time alone never causes a rollback. The launcher watches each start for at most ten minutes,
  then only stops watching. Settings, profiles and calibration are kept either way, and the failed version is not
  offered again (a newer one will be).
- After a successful update the card confirms it once: "Updated to version X", with the version it replaced.
