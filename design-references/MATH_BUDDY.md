# MATH_BUDDY.md — archived design reference (spec, not an app)

Source: reference image handed over by Keshab on 2026-12-08 (6-screen board,
"Math Buddy — Learn · Practice · Grow", kids AI math-learning app).
Purpose: NOTHING is built from this file on its own. It is the archived spec
so that any future agent building the **real** Math Buddy app — or any app
with the same playful character-driven style — reproduces this look exactly.

Companion asset repo: `Keshab1997/math_buddy_demo` (reference pack:
generated character assets + this spec's pointer — not an application).

##1. Design tokens

### Color

| role | value |
|---|---|
| Primary violet (app bars, headers, active nav) | `#6D28D9`, gradient `#7C3AED → #4C1D95` |
| Light lavender page background | `#F5F3FF` / `#EDE9FE` |
| CTA gold (all primary buttons: Get Started, Play, Next Question, Start Game) | `#FFC93C`, text on gold = `#4C1D95` |
| Ink / headings | `#1E1B4B` (navy-indigo, never pure black) |
| Success / correct answer | `#22C55E`; correct pill bg `#DCFCE7` border `#86EFAC`, text `#166534` |
| Pastel grid tiles (2×3 home grid) | blue `#DBEAFE`, green `#DCFCE7`, orange `#FFEDD5`, purple `#EDE9FE`, teal `#CCFBF1`, pink `#FCE7F3` |
| Coin / star / badge gold | `#FBBF24` |
| Cards | white, radius `16–20`, soft shadow (elevation 2–4) |

### Shape & type

- Buttons: **full pill** radius, full-width on primary actions, label w700–800.
- Cards/tiles/chips: radius 16–24; chips pill; bottom nav white with rounded top corners.
- Display type: **rounded heavy** (logo look) — w800, tight letter-spacing,
  large numerals. At real-build time bundle one OFL rounded font (Fredoka or
  Baloo 2) as an asset; until then `FontWeight.w800` on the default family is
  the accepted fallback. Never fetch fonts at runtime.

### Character system (LOCKED — reuse this exact description for every asset)

- **Boy mascot**: `cheerful boy with round black glasses, messy dark brown
  hair, yellow hoodie over a blue shirt`
- **Robot tutor**: `white and navy robot with round glowing blue eyes, yellow
  accents, headphones`
- **Style suffix for ALL image generations**: `glossy 3D render, vibrant
  saturated colors, kids edtech mascot style, no text, no words, no letters`
- Consistency rule: the same locked descriptions go into every generation
  prompt (only scene/composition changes), so the character reads as the same
  person across splash, avatar and game.

### Asset list (generate at build time with `generate_image`, commit to `assets/`)

| file | composition |
|---|---|
| `assets/splash_hero.png` | boy mascot full-body on violet gradient with floating math symbols + leaves, empty space on top for logo (portrait) |
| `assets/robot_tutor.png` | robot at wooden desk in front of green chalkboard, waving one finger (square) |
| `assets/game_runner.png` | boy running/jumping across floating platforms, gold star coins, bright green world (landscape) |
| `assets/avatar_boy.png` | boy headshot on soft violet circle (square) |

##2. Screen specs (from the reference board)

1. **Splash / onboarding** — violet gradient, floating math symbols + corner
   leaves; logo "Math Buddy" (rounded display, graduation-cap motif) +
   tagline "Learn · Practice · Grow"; hero boy illustration; caption "Your AI
   Math Learning Partner"; gold pill **Get Started →**.
2. **Home** — header: boy avatar + "Hello, Keshab!" + "Keep going, you're
   awesome! ⭐" + bell with red badge. Violet progress card: trophy +
   "Your Learning Progress 72%" + gold progress bar + gold **Level 5**
   shield. 2×3 pastel tile grid: Learn Concepts · Math Games · Practice
   Questions · Take Quiz · Track Progress · Ask AI Tutor (icon + label).
   Daily Challenge yellow banner (gift icon, "Solve5 questions today!", gold
   **Play →** pill). "Recommended for You / See All →" + card (Geometry
   Basics, play button). Bottom nav: Home · Games · Progress · Profile
   (violet active).
3. **AI Tutor** — violet app bar "AI Tutor" + robot icon; classroom robot
   scene with speech bubble "Hi Keshab! Ask me anything about Math. 😊";
   three suggestion chips with send icons ("Explain quadratic equation",
   "Solve this problem", "Show me a trick for multiplication"); bottom input
   bar: mic FAB (violet), "Ask a math question…" field, send FAB.
4. **Practice** — white app bar: back + "Practice" + "1 /10"; white card:
   "What is the value of 7 ×6?"; four option pills in 2×2 (correct = green
   check state, others white with border); green feedback banner "Excellent!
   7 ×6 =36"; gold pill **Next Question →**.
5. **Math Runner** — violet app bar + coin counter "🪙120 +"; game scene
   (asset); title banner "Math Runner — Run, Solve, Win!"; question card
   "9 +4 =?"; bottom violet banner "Collect coins by solving math
   questions!" + gold **Start Game 🎮**. (Static mock in a demo; the real
   game comes from its own brief.)
6. **Achievements** — violet header "🏆 My Achievements"; white profile card
   (avatar, "Keshab Sarkar / Math Learner", violet "⭐ Level 5" pill); three
   stat cards:850 Points ·12 Badges ·15 Day Streak; "Badges Collection /
   See All" + four badges (Math Star, Quick Solver, Top Learner, Speed
   Learner); gold encouragement banner "You're doing great! …".

##3. How the real build wires the ecosystem

Start from `flutter-app-starter` (smart_core pre-wired). Mapping:

| screen | kits (via `smart_core` unless noted) |
|---|---|
| Practice | `smart_quiz_flashcard_kit` (MCQ engine) |
| Achievements / streaks | `smart_streaks_gamify_kit` |
| Math Runner coins/HUD | `smart_game_hud_kit` |
| AI Tutor (real AI later) | `smart_ai_chat_kit` (quota + cache) |
| Daily Challenge reminder | `smart_notify_kit` (Tier-2, direct dep) |
| First launch | `smart_onboarding_kit` |
| Score share cards | `smart_share_card` |
| Currency/number localization if needed | `bangla_kit` |

Process follows `DESIGN_WORKFLOW.md`: spec embedded verbatim into worker
briefs → parallel file-disjoint workers → screenshot checkpoints with
Keshab → CI gate. Reference images themselves are never committed; this
spec + the generated assets are what travel through git.
