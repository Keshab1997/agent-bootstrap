# ai-teacher — Batch 5: Deepa's sources stay honest + Hub web search

Captain status 2026-12-01 ~16:20Z: items **6** and **7** are **shipped and live**
(`main` @ `50c0903`; `teacher-ai` v15 build `50c0903-20261201T1611Z`,
`admin-config` v12, migration `0026 hub_web_search`, record in
`docs/ADMIN_CONSOLE.md` §14). Item **5** (this file) is the Config-tab half of
item 7 plus the structured exam calendar: one worker, Dart only, no DB change.

Every worker pulls `main` first and must see `50c0903` or newer in
`git log --oneline -1`.

Paste **one** block per worker (the block is in the Captain's message). A, B and
D are idle this batch.

---

## Worker C — Config tab: structured exam calendar (with preview) + Hub live-search switch

Read first: `docs/ADMIN_CONSOLE.md` §12 (what the calendar text is for) and
§14 (what the Hub switch does, the header codes, the sources rule);
`lib/screens/admin/admin_home_screen.dart` `_ConfigTab` (l.~781–1160: the
controllers, `_save`, the "Real-time answers (Deepa)" section, the two
free-text calendar `_Field`s, the hint texts); `lib/models/remote_settings.dart`
(`realtimeSearchEnabled` / `boardCalendarBn/En` are the precedent for a new
field); `test/admin_config_tab_test.dart` (the harness every new test mirrors —
same fake service, same `TeacherScope`, same `pumpConfigTab` idiom).

### Interface (fixed — the backend is already live and reads exactly this)

1. **`RemoteAppSettings`** (`lib/models/remote_settings.dart`): add
   `final bool hubWebSearchEnabled;` — constructor default `true`;
   `fromJson`: `readBool('hub_web_search_enabled', true)`; `toJson`:
   `'hub_web_search_enabled': hubWebSearchEnabled`; `copyWith` gets the
   parameter. Nothing else in the model changes. `saveSettings` already pushes
   `toJson()` to `admin-config` (live v12 accepts the key) and `teacher-ai`
   (live v15) reads the column; the tab's `_save` just adds the field.
2. **Calendar line form** — the exact text stored in `board_calendar_bn` /
   `board_calendar_en`, one entry per line:
   `<name> — <date>` (space, em dash U+2014, space); `<name>` alone when the
   date is empty. No bullets, no blank lines, no header line, nothing else.
   Example (`board_calendar_bn`):
   ```
   মাধ্যমিক ২০২৭ — বাংলা: ১২ ফেব্রুয়ারি, সকাল ১০:৪৫
   মাধ্যমিক ২০২৭ — গণিত: ১৩ ফেব্রুয়ারি, সকাল ১০:৪৫
   ```
   **Parse on load** (so free text the owner pasted before this batch still
   opens): split on `\n`, trim, drop empty lines, strip one leading `- `, `• `,
   `* `, `– `; split at the first ` — ` (also accept ` – ` and ` - `); no
   separator → name = the whole line, date = `''`.
   **Serialise on save / preview**: rows with an empty name are skipped; the
   name and date are trimmed; lines joined with `\n`. Round trip of an
   already-well-formed text must reproduce it byte for byte.
3. **UI** (all inside `_ConfigTab`, `_CalendarEditor` as a private widget in the
   same file):
   - Keep the *Live news lookup* switch. New subtitle (two lines, 11.5 sp like
     the current one): 'For a doubt about dates, routines, results or news the
     teacher-ai function fetches Google News headlines (cached 12 h) — or, with
     Hub search on, Gemini's Google Search grounding — and Deepa cites them.
     Off = Deepa answers from memory and says when it cannot confirm a date.'
   - New `SwitchListTile` right under it: title **'Deepa-র লাইভ সার্চ (Hub)'**,
     subtitle 'Google Search grounding through the AI Key Hub (Gemini). Off =
     Google News headlines instead.' Bound to `_hubSearch` (from
     `settings.hubWebSearchEnabled`), saved as `hubWebSearchEnabled`.
   - Replace the two free-text calendar `_Field`s with `_SectionTitle('Exam
     calendar / routine')` and **two independent row lists** — *বাংলা* and
     *English* — because Deepa is shown one language, chosen by the student's
     question. Each list: the rows, then a text button '+ লাইন যোগ করুন' /
     '+ Add line'. Each row is a `Row` with two expanded `_Field`s — 'নাম' /
     'তারিখ' (English: 'Name' / 'Date') — and a delete icon (28 dp, no tooltip
     needed). Build rows with a `Column` + `for`, **not** `ListView` (Flutter
     3.50 asserts on shrink-wrap lists here; `ListTile` in a coloured
     `Container` needs `Material`).
   - **Preview** under the lists: label 'Deepa য়া দেখবে (বাংলা)' then the
     serialised Bangla text in a 11 sp mono box on `AppColors.inkSoft`-ish
     background (empty → '— খালি: Deepa ক্যালেন্ডার ব্যবহার করবে না —'); then
     'Deepa will see (English)' likewise. The preview updates on every
     keystroke.
   - Keep `_calendarBn` / `_calendarEn` `TextEditingController`s as the saved
     text; `_CalendarEditor` holds the row controllers, parses in `initState`
     and writes the serialised text back into the parent controller on each
     change, so `_save` stays as it is apart from the new field.
   - Drop the old 'Paste the published routine…' paragraph; keep the
     'Deepa picks up a save within about a minute.' hint where it is.
4. **No DB change, no Edge Function change, no service change.** If the
   interface above seems to need one, stop and report BLOCKED with the reason.

### Tests (write them in `test/admin_config_tab_test.dart`; do NOT run `flutter test`)

- `RemoteAppSettings`: `fromJson({})` → `hubWebSearchEnabled` true;
  `fromJson({'hub_web_search_enabled': false})` → false; `toJson()` carries the
  key; `copyWith(hubWebSearchEnabled: false)` keeps every other field.
- Parsing: a settings row whose `boardCalendarBn` is
  `'- মাধ্যমিক — ১২ ফেব্রুয়ারি\nইংরেজি'` opens with two rows — fields show
  `মাধ্যমিক` / `১২ ফেব্রুয়ারি` and `ইংরেজি` / `''`.
- Preview: with that row the preview contains `মাধ্যমিক — ১২ ফেব্রুয়ারি`; adding
  a line and typing updates it; an empty list shows the 'খালি' line.
- Save: the fake service's captured `RemoteAppSettings` has
  `boardCalendarBn` equal to the serialised text (no bullets, no blank lines)
  and `hubWebSearchEnabled` false after the Hub switch is tapped off.
- Use `find.textContaining` when a string appears twice (preview + field).

Check: `preflight` → `dart format lib test` (CI fails on an unformatted file)
→ write the tests above → push.

Commit: `feat(admin): structured exam calendar with Deepa preview + Hub live-search switch in the Config tab`

Report: `Worker C DONE <sha7>` or `Worker C BLOCKED <reason>`.
