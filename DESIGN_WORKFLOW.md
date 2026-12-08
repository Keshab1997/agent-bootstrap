# DESIGN_WORKFLOW.md — building apps from Keshab's design references

Read this before designing or building ANY new app for Keshab1997. It is the
standing agreement on how design works in this workspace. Skill packs and
kit READMEs are methods; this file is the intent.

## The two rules

1. **No universal look.** All apps must NOT look the same. The shared
   presets in `smart_design_kit` (`azure`, `leaf`, `noir`, `pop`) are
   optional foundations for speed — never force them on an app that has its
   own design direction, and never treat "every app uses a preset" as the
   goal.
2. **A new app follows ITS reference.** When Keshab hands over a design
   reference for a new app (a screenshot, a Pinterest/Dribbble URL, or a
   file path in the workspace), that app is built to match **that
   reference** — bespoke, not preset-branded.

## How Keshab provides a reference

Any of these, to the Captain chat:

- the image pasted directly, or
- a pin/page URL (Pinterest, Dribbble, anywhere — download and study it), or
- a file saved in the workspace with its path.

He may give several screens of the same product; treat them as one system.

## The process (Captain-owned)

1. **View the reference** and extract an exact, written spec: hex palette
   (light AND dark if both are shown), radii, type weights/sizes/spacing,
   button and card patterns, navigation structure, illustration/photo
   treatment. The spec — not the image — is what goes into briefs (workers
   may not be able to see images; embed the spec verbatim in every relevant
   brief so parallel workers stay consistent).
2. **Never commit reference images** into public repos. Keep them in the
   workspace; in docs, link the source for attribution only.
3. **Plan the app**: screen list, data flow, and which `smart_core` kits
   cover which screens (see `Keshab1997/smart_kits_lab` —
   `VERSION_CATALOG.md`, `KIT_INDEX.md`, `docs/MIGRATION.md`).
4. **Start from `Keshab1997/flutter-app-starter`** via
   `tool/setup_new_app.py` — it is pre-wired with the `smart_core`
   umbrella (one dependency, one import). New apps are born migrated.
5. **Brief workers** file-disjoint (max 3 + Captain), spec embedded,
   exactly as the standard Captain flow describes.
6. **Screenshot checkpoints**: show Keshab rendered screens mid-build and
   get an explicit OK before polishing. He decides taste; agents decide
   everything else.
7. **Gate as usual**: one cheap local check per worker, CI dispatched once
   by the Captain, red fixed by the Captain.

## Presets vs bespoke — when to use which

- No reference given → pick or propose a preset from `smart_design_kit`;
  it exists to make "no design input" still look intentional.
- Reference given → the reference wins over every preset. The kit's tokens
  (`SmartPalette`, `SmartShape`, `SmartType`) may still be used as
  *machinery* to implement the reference quickly, but final colors, type
  and layout follow the reference.
- Want to preview how something looks before committing? Demo it in
  `smart_kits_lab/lab_app`.

## Reference archives — write it down, don't just look at it

When Keshab hands over a reference, the agent's job is not only to build —
it is to **archive the knowledge** so any future agent, any future app,
reproduces the same quality:

1. Extract the full spec (tokens, type, shapes, screen-by-screen layout,
   component patterns) as done in the worked example
   [`design-references/MATH_BUDDY.md`](design-references/MATH_BUDDY.md).
2. Save it as `design-references/<NAME>.md` in this repo — one file per
   reference Keshab provides. Specs, not images.
3. If he says "don't build yet", the archive IS the deliverable: spec +
   locked asset prompts, ready for the day the real app is commissioned.

## Character illustrations & visual assets (any app, any agent)

Playful apps live or die by their mascot work. The repeatable pipeline:

1. **Lock the character description** from the reference — one fixed phrase
   per character (hair, glasses, outfit, body) plus one fixed style suffix
   (`glossy 3D render, …, no text, no words, no letters`). See
   `design-references/MATH_BUDDY.md` for the canonical example.
2. **Generate every asset with `generate_image`** using that same locked
   description in each prompt — only the scene/composition changes. This is
   what keeps the mascot identical across splash, avatar and game screens.
3. **Never put text in generated images** — logos and labels are Flutter
   widgets; images are illustration only.
4. **Commit assets to the app repo** (`assets/*.png`, pubspec `flutter:
   assets:`) so the look travels with the code; wire with `Image.asset`.
5. Show Keshab the generated assets in a screenshot checkpoint before the
   screens are polished — taste calls are his.

## Adding a shared preset (only if Keshab asks to reuse a look)

Same flow as the original four: he supplies a reference → Captain extracts
the spec → worker builds it as a new `SmartPreset` with tests → demo in
`lab_app` → after he approves, re-export from `smart_core` so every app can
opt in with one line. A preset is opt-in convenience, never a requirement.
