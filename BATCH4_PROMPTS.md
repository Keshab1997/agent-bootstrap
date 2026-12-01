# ai-teacher — Batch 4: Play-purchase grant fix + owner's view of Deepa (D backend + C admin UI)

Captain prerequisite: **landed** — `main` @ `35535d6` contains the Dart interface
(`AdminAiRequest` model, `AdminConsoleService.recentAiRequests()`, Server tab now
expects migration `0025 admin_recent_ai_requests`). Every worker pulls `main`
first and must see `35535d6` or newer in `git log --oneline -1`.

Why this batch exists (2026-12-01): this Supabase project gives `service_role`
**no default table privileges**. Only tables with an explicit grant work from
the Edge Functions. Found live: `ai_search_cache`/`app_config` (fixed by 0023)
and **`subscriptions`** — `verify-purchase/service.ts` reads it first thing and
answers `verification_storage_unavailable` for **every Play purchase**, so a
student who pays never gets Pro. Also: the owner has no way to see whether
Deepa's grounding works for students (no logs), and a calendar save takes up to
5 minutes to reach Deepa with nothing in the UI saying so.

Goal when done: (1) Play verification reaches Google Play instead of dying on
its first DB read; (2) the Config tab says a save reaches Deepa within ~a minute
and it actually does (TTL 60 s); (3) the Config tab lists the last 20 Deepa
answers — student, time, grounded ✓ + sources, latency, failed — straight from
`teacher_ai_requests`; (4) a pglite test fails whenever an Edge Function touches
a table the service role cannot read.

Paste **one** block per worker (blocks are in the Captain's message). A and B are
idle this batch. D and C own disjoint files and run in parallel.

---

## Worker D — Backend: 0024 grant, 0025 RPC, settings TTL, grant regression test

Read first: `supabase/migrations/0021_admin_server_info.sql` (gating idiom:
`if not public.is_admin() then raise exception 'not_admin' using errcode = '42501'; end if;`,
then `revoke all on function … from public, anon; grant execute on function … to authenticated;`),
`supabase/migrations/0023_service_role_grants.sql` (the precedent + reason),
`supabase/functions/verify-purchase/service.ts` l.28/36/57 (why 0024 exists),
`tool/test_realtime_grounding.mjs` (how a pglite test applies every migration and
prints `ok N/N`), `supabase/migrations/0017_teacher_ai_gate.sql` (the
`teacher_ai_requests` columns), `0020_admin_console_v2.sql` (how `profiles` is
joined and `display_name` read — check the key column name, do not guess).

### D1. `supabase/migrations/0024_subscriptions_service_grant.sql`

```sql
-- 0024: verify-purchase reads and updates `subscriptions` with the service role.
--
-- This project gives service_role no default table privileges (see 0023), so
-- service.ts failed on its very first lookup and every Play purchase answered
-- `verification_storage_unavailable` before Google Play was even asked;
-- teacher-ai's Play re-verify (authenticate → subscriptions) was skipped too.
-- Rows are still only ever inserted through `apply_verified_play` (security
-- definer); nothing here reaches anon or authenticated.

grant select, update on public.subscriptions to service_role;
```

### D2. `supabase/migrations/0025_admin_recent_ai_requests.sql`

`create or replace function public.admin_recent_ai_requests(p_limit integer default 20)`
`returns table(user_id uuid, display_name text, created_at timestamptz, action text, status text, grounded boolean, sources integer, provider text, latency_ms integer)`
`language plpgsql security definer set search_path = public`.

Body (adapt the `profiles` join key to what 0020 uses):

```sql
if not public.is_admin() then
  raise exception 'not_admin' using errcode = '42501';
end if;
return query
select r.user_id,
       coalesce(p.display_name, ''),
       r.created_at,
       r.action,
       r.status,
       (r.response->>'grounded')::boolean,
       case when coalesce(r.response->>'sources', '') ~ '^[0-9]+$'
            then (r.response->>'sources')::int end,
       coalesce(r.response->>'provider', ''),
       case when coalesce(r.response->>'latency_ms', '') ~ '^[0-9]+$'
            then (r.response->>'latency_ms')::int end
from public.teacher_ai_requests r
left join public.profiles p on p.<key> = r.user_id
where r.status <> 'reserved'
order by r.created_at desc
limit greatest(1, least(coalesce(p_limit, 20), 50));
```

Then the same `revoke`/`grant execute` pair 0021 uses. **Column names above are
the Dart contract** (`AdminAiRequest.fromJson` reads `user_id`, `display_name`,
`created_at`, `action`, `status`, `grounded`, `sources`, `provider`,
`latency_ms`) — do not rename them.

### D3. `supabase/functions/teacher-ai/index.ts`

`const SETTINGS_TTL_MS = 60 * 1000;` (was 5 min) and extend the comment: the
Config tab promises "within about a minute"; the read is one row by primary key,
so a minute costs nothing. Nothing else in that file changes.

### D4. `tool/test_service_role_grants.mjs` (new, pglite, ≤ 170 lines)

Mirror `tool/test_realtime_grounding.mjs` for setup (same `PGLITE_MODULE` env
var, apply every `supabase/migrations/*.sql` in order, same admin/non-admin
session idiom as `tool/test_admin_console_v2.mjs`). Print `ok N/N`, exit 1 on
any failure. Cases:

1. After all migrations: `has_table_privilege('service_role', 'public.subscriptions', 'select')`
   and `'update'` are true; `ai_search_cache`, `app_config`, `teacher_ai_requests`
   are true for select/insert/update.
2. **Regression scan** — read every `supabase/functions/**/*.ts` that contains the
   string `SUPABASE_SERVICE_ROLE_KEY` (skip `*_test.ts`, skip `build/`), collect
   every table name in `.from('<name>')` / `.from("<name>")`, and assert
   `has_table_privilege('service_role', 'public.'+name, 'select')` for each.
   This is the test that would have caught 0023 and 0024 before production did.
3. Seed two `teacher_ai_requests` rows for one user (`status 'succeeded'` with
   `response '{"grounded":true,"sources":6,"provider":"google","latency_ms":6100}'`
   and a newer `status 'reserved'` row) plus a `profiles` row with a display name.
   - as a non-admin session: `select * from admin_recent_ai_requests()` → SQLSTATE 42501;
   - as the admin: exactly one row (the reserved one is excluded), `grounded` true,
     `sources` 6, `latency_ms` 6100, `display_name` = the seeded name;
   - `p_limit` 0 → still 1 row (never 0); `null` → default.

### Check (exact)

```bash
export PATH=/var/tmp/flutter/bin:$PATH PUB_CACHE=/var/tmp/pub-cache   # only for preflight, see WORKER_PROMPT §2
python3 tool/preflight.py
export PATH=$HOME/.deno/bin:$PATH DENO_DIR=/var/tmp/deno_cache
deno --version >/dev/null 2>&1 || curl -fsSL https://deno.land/install.sh | sh -s -- -y
cd supabase/functions/teacher-ai && deno fmt --single-quote index.ts && deno check index.ts && deno test grounding_test.ts   # 25 passed, 0 failed
cd ../../.. && npm install --prefix /var/tmp/admin-v2 --silent @electric-sql/pglite@0.6.1
PGLITE_MODULE=file:///var/tmp/admin-v2/node_modules/@electric-sql/pglite/dist/index.js \
  node tool/test_service_role_grants.mjs && \
PGLITE_MODULE=file:///var/tmp/admin-v2/node_modules/@electric-sql/pglite/dist/index.js \
  node tool/test_realtime_grounding.mjs && \
PGLITE_MODULE=file:///var/tmp/admin-v2/node_modules/@electric-sql/pglite/dist/index.js \
  node tool/test_admin_console_v2.mjs
```

`deno fmt --single-quote` first, then check — CI's format step is strict.

### Owned files (edit ONLY these)

- `supabase/migrations/0024_subscriptions_service_grant.sql` (new)
- `supabase/migrations/0025_admin_recent_ai_requests.sql` (new)
- `supabase/functions/teacher-ai/index.ts`
- `tool/test_service_role_grants.mjs` (new)

Not yours: `docs/**` (Captain writes §12 after both workers land),
`admin-config/**`, `verify-purchase/**`, anything under `lib/` or `test/`.

### Commit

`fix(db): 0024 subscriptions grant for service_role (Play verification reached Google Play never), 0025 admin_recent_ai_requests RPC; teacher-ai settings TTL 60 s; service_role grant regression test`

Report: `Worker D DONE — Keshab1997/ai-teacher` + full sha + files.

---

## Worker C — Admin console: Deepa answers list + save-propagation hint (Config tab)

Read first: `lib/screens/admin/admin_home_screen.dart` `_ConfigTab`
(l.~781–1110) and the promo tab right below it (l.~1196–1220) for the lazy
`_console ??= TeacherScope.of(context).admin.console()` +
`_listFuture ??= _console!.promoCodes()` pattern; `test/admin_overview_test.dart`
for how a tab is pumped with a fake console; `lib/screens/admin/admin_console_widgets.dart`
for the existing student chip / badge widgets (reuse, do not duplicate).

### Interface (already on `main` @ `35535d6` — do NOT edit these files)

```dart
// lib/services/admin_console_service.dart
class AdminAiRequest {
  final String userId, displayName, action, status, provider;
  final DateTime createdAt;          // UTC
  final bool? grounded;              // null = answer carried no real-time context
  final int? sources;                // news items used, when grounded
  final int? latencyMs;
  String get studentId;              // '3F9C1E2A'
  String get label;                  // name, or 'Student 3F9C1E2A'
  bool get isDoubt;
}
Future<List<AdminAiRequest>> AdminConsoleService.recentAiRequests({int limit = 20});
// newest first; throws AdminConsoleException.unavailable before migration 0025.
// AdminDemoConsole answers from sample data (lib/services/admin_demo_data.dart).
```

### C1. Save-propagation hint

Under the existing save status line in `_ConfigTab`: one small, muted line —
`Deepa picks up a save within about a minute.` (Worker D is changing the
server TTL from 5 min to 60 s in parallel; the sentence is true once both land.)

### C2. "Recent Deepa answers" section (below the calendar fields)

- Header row: title `Recent Deepa answers` + an icon `Refresh` button.
- Loads `_console!.recentAiRequests()` lazily the first time the tab builds with
  a console (same pattern as the promo tab); demo mode shows the demo rows.
- Each row (max 20, `Column` — **no** `ListView(shrinkWrap: true)` inside the
  scrolling tab): time in local time (`HH:mm`, `d MMM HH:mm` when not today),
  student chip (label + `studentId`, existing widget), action (`doubt`/`scan`/`inspect`),
  status `failed` in the error colour, then the grounding cell:
  `grounded == true` → `✓ grounded · N sources` (positive colour);
  `grounded == null` → `plain` (muted); `latencyMs` → `· 6.1 s`.
- Loading: a 16 px `CircularProgressIndicator` inside a 24 px box.
- Error: one muted line — `Recent answers need migration 0025 (admin_recent_ai_requests).`
  — no exception, the rest of the tab stays usable. Empty list: `No answers yet.`
- Flutter 3.50 asserts to respect: no `ListTile` directly inside a coloured
  `Container` (wrap in `Material`); no `FractionallySizedBox` in a bare `Row`.

### C3. Docs — `docs/ADMIN_CONSOLE.md` §4 only

One sentence under the Config tab description saying the tab lists the last 20
Deepa answers (student, grounded/sources, latency) and that a save reaches Deepa
within about a minute. Do not touch §12.

### C4. Tests — `test/admin_config_tab_test.dart` (new)

Mirror `test/admin_overview_test.dart`'s harness. Cases:
1. three rows render: grounded (`✓ grounded · 6 sources`), plain, failed — and the
   student label falls back to `Student XXXXXXXX` for an empty name;
2. `recentAiRequests` throwing `AdminConsoleException.unavailable` → the
   migration hint line, `tester.takeException()` is null;
3. the save-propagation hint text is present (use `textContaining`);
4. `AdminDemoConsole(latency: Duration.zero)` renders rows without network.
Use `find.textContaining` (never `find.text`) — labels repeat across tabs.

### Check (exact)

```bash
python3 tool/preflight.py
flutter test --fail-fast test/admin_config_tab_test.dart
```

### Owned files (edit ONLY these)

- `lib/screens/admin/admin_home_screen.dart`
- `lib/screens/admin/admin_console_widgets.dart` (only if a small new badge widget is needed)
- `test/admin_config_tab_test.dart` (new)
- `test/admin_overview_test.dart` (only if your change breaks it)
- `docs/ADMIN_CONSOLE.md` — §4 sentence only

Not yours: `lib/services/**`, `test/admin_audit_test.dart`,
`test/admin_demo_mode_test.dart`, `test/admin_ai_requests_test.dart`,
`supabase/**`, `tool/**`.

### Commit

`feat(admin): Config tab — Recent Deepa answers (student, grounded/sources, latency) + save-propagation hint`

Report: `Worker C DONE — Keshab1997/ai-teacher` + full sha + files.

---

## Captain after the batch

1. Review both commits; `deno fmt --check`, `deno test` (25/25), pglite
   `test_service_role_grants.mjs` + `test_realtime_grounding.mjs` + `test_admin_console_v2.mjs`,
   `flutter analyze`; one CI dispatch.
2. Live (owner approved "kore deo ja ja kora dorkar", 2026-12-01):
   `create_migration` ×2 — names `subscriptions_service_grant`, `admin_recent_ai_requests`
   (confirm via `supabase_migrations.schema_migrations`, the call returns `version: null`).
   Verify `has_table_privilege('service_role','public.subscriptions','select')` = true;
   call the RPC with `set_config('request.jwt.claims', …, true)` for the owner's
   uuid (never print the email) → rows; a call without it → 42501.
3. `python3 tool/bundle_teacher_ai.py` → `deno check build/teacher-ai-bundle.ts` →
   `update_edge_function teacher-ai` (read live `verify_jwt` first — it is **false**, keep it) →
   `curl -D - OPTIONS` must show the new `x-teacher-ai-build`.
4. `docs/ADMIN_CONSOLE.md` §12 Batch-4 record; ask Keshab: open the Config tab
   (should now show "Recent Deepa answers"), do a Play test purchase if the app
   is in Play testing, and delete `runtime-probe (delete me)` from the dashboard.
