# 🔖 পরেরবার কী করব — কম authorization, একই starter

**Repo:** https://github.com/Keshab1997/agent-bootstrap
**App:** `keshab-flutter-assistant` · **Account:** Keshab1997

## সবচেয়ে সহজ পথ

Captain-এর নতুন চ্যাটে [`CAPTAIN_START_PROMPT.md`](CAPTAIN_START_PROMPT.md) দিন,
তারপর কোন repo-তে কী কাজ চান বলুন। একই Captain workspace ব্যবহার চালিয়ে গেলে
সেভ করা login-টাই কাজে লাগবে।

এক লাইনে বুট (clone → pairing → status → pull → playbook একসাথে):

```text
bash <(curl -fsSL https://raw.githubusercontent.com/Keshab1997/agent-bootstrap/main/captain_up.sh)
```

শুধু একজন agent দিয়ে কাজ হলে [`AGENT_START_PROMPT.md`](AGENT_START_PROMPT.md) দিন।

একদম ছোট করে বললেও চলে:

```text
https://github.com/Keshab1997/agent-bootstrap clone করো /home/user/agent-bootstrap-এ।
python3 gh_app.py connect — ALREADY CONNECTED হলে কিছু চাইবে না; code দেখালেই
শুধু prominently আমাকে দেবে: "Open https://github.com/login/device and enter XXXX-XXXX"।
approve হলেই connect নিজে থেকে shared fleet session-এ join করে ("fleet: adopted ...")।
turn শেষ হলে একই code-এ python3 device_pair.py poll 60, তারপর connect একবার।
verify: python3 gh_app.py fleet status → linked + non-expiring দেখতে হবে।
secrets/ কখনো copy নয়; --force নয়; দ্বিতীয় session নয়।
```

## এখন কীভাবে কাজ করে

```text
সেভ করা token কাজ করছে? → সরাসরি কাজ
         ↓ না
সেভ করা refresh দিয়ে ঠিক হলো? → সরাসরি কাজ, browser লাগবে না
         ↓ না; credential সত্যিই নেই/বাতিল
আগের pending code এখনও বেঁচে আছে? → সেই code-ই resume
         ↓ না
তখনই নতুন code → একবার browser-এ অনুমোদন
```

Network error, GitHub-এর সাময়িক সমস্যা বা rate limit হলে **retry** করবে;
ওগুলোকে নতুন authorization লাগার প্রমাণ হিসেবে ধরবে না।

## Code দেখালে শুধু তখন

1. https://github.com/login/device খুলুন।
2. দেখানো `XXXX-XXXX` code দিন → **Continue**।
3. App-এর নাম `keshab-flutter-assistant` এবং permissions দেখে **Authorize** করুন।

Code প্রায় ১৫ মিনিট বৈধ। Agent এবার code দেখানোর **আগেই** সেটি সেভ করে।
আপনি approve করার আগে/পরে turn শেষ হলেও নতুন code দরকার নেই:

```bash
python3 /home/user/agent-bootstrap/device_pair.py poll 60
```

`TIMEOUT for this turn` মানে ৬০ সেকেন্ডের অপেক্ষা শেষ, code শেষ নয়। একই command
আবার চলবে। সত্যিই `EXPIRED` হলে `gh_app.py connect` নতুন code নিতে পারে।

## Workers: repo attach → Captain বলে দেয় → worker push করে → Captain CI চালায়

এটাই এখন **সাধারণ/ডিফল্ট** নিয়ম — আর কিছু মনে রাখতে হবে না:

1. **worker chat খোলার সময় target repo attach করে দিন** (Arena UI-তে)।
2. Captain-এর পাঠানো **এক message** paste করুন — সেটাতেই brief-এর path,
   `task.json` (allowed file + একটাই check) আর ঠিক কী command চালাতে হবে লেখা
   থাকে।
3. Worker শুধু তার `allowed` file edit করে, একটাই cheap check চালায়
   (`python3 tool/preflight.py` বা `task.json`-এর একটাই test), commit করে
   **নিজের `arena/*` branch** push করে, আর chat-এ `AGENT A PUSHED` block দেয়।
4. **Captain** GitHub থেকে branch এনে diff দেখে, `captain/ci_dispatch.py … --ref
   <branch> --logs` দিয়ে **CI চালায়**; লাল হলে log পড়ে ছোট ভুল নিজেই ঠিক করে
   `main`-এ land করে। সবুজ হলে সঙ্গে সঙ্গে পরের বড় কাজ দেয়।

Worker কখনো `main`-এ push করে না, PR খোলে না, CI চালায় না, build/full suite
চালায় না। এটাই একমাত্র পদ্ধতি — আলাদা করে কোনো tool বা pairing লাগে না।

```text
repo attach → Captain-এর এক message → worker নিজের arena/* branch push
      ↑                                          ↓
      └──── Captain: diff review + CI + red fix + main-এ land ────┘
```

বিস্তারিত: [Fast Lane](captain/FASTLANE.md) · [Worker starter](captain/WORKER_START_PROMPT.md) · [ধাপে ধাপে](captain/HOW_TO_START_BN.md)

## Authenticator-এর GitHub code দিলে কি হবে?

ওই ৬-digit code account login-এর **2FA**। Agent যে `XXXX-XXXX` device code
দেখায়, সেটি আলাদা app-access request। একটির জায়গায় অন্যটি ব্যবহার করা যায়
না; authenticator code API token-ও নয়। GitHub login পেজে 2FA চাইলে সেখানে
দেবেন—agent chat-এ code, authenticator seed বা recovery code পাঠাবেন না।

## পুরোনো clone থাকলে একবার update

নিজের local edit না থাকলে:

```bash
cd /home/user/agent-bootstrap
git pull --ff-only
python3 gh_app.py connect
```

Update আটকে গেলে local edit বা `secrets/` মুছবেন না। Agent-কে সমস্যাটা দেখুন বলুন।
নতুন clone সরাসরি নতুন code-টাই পাবে। PAT/private key/server সেটআপ লাগবে না।

## দরকারি command

```bash
python3 gh_app.py connect              # reuse → refresh → resume → দরকার হলে pair
python3 gh_app.py connect --show-only  # code সেভ/পুনর্ব্যবহার; poll না করে exit
python3 gh_app.py status               # check/refresh; নতুন code কখনো নেবে না
python3 gh_app.py fleet status         # শেয়ার করা multi-agent session (vault)
python3 gh_app.py fleet publish        # নিজের session vault-এ publish
python3 gh_app.py fleet adopt          # vault-এর session adopt
python3 device_pair.py status          # pending code-এর বাকি সময়, offline
python3 device_pair.py poll 60         # একই code resume
python3 selftest.py                    # fake token দিয়ে offline regression tests
python3 captain/task_spec.py task.json # brief-এর scope ঠিক আছে কি না যাচাই
```

`PAIRED` = কাজ করা যাবে। `UNCONFIRMED` = পরে retry, নতুন approval নয়।
`NOT PAIRED` = `connect` চালান; সেটি কী বলে দেখুন।

## কতদিন চলবে — সীমাটা পরিষ্কার

| জিনিস | আচরণ |
|---|---|
| Access token (নতুন) | **non-expiring** — একবার approve করলে আর কখনো এক্সপায়ার করে না |
| পুরোনো expiring session | ৮ ঘণ্টা; valid refresh থাকলে browser ছাড়াই নতুন token |
| একই workspace-এর পরের turn | সেভ করা session/pending code reuse হয় |
| একদম নতুন sandbox | প্রথমবার একটা approval — তারপর vault থেকে shared session, আর কখনো নয় |
| অন্য agent সেশন হারালে | vault + fallback key দিয়ে নিজে নিজেই recover; নতুন approval নয় |
| একই repo-attached worker chat-এর পরের batch | সেই chat ও branch-ই আবার ব্যবহার হয়; Captain শুধু নতুন assignment message দেয় |
| Revoked/expired সব credential | তখনই একবার approval লাগতে পারে |

**শুধু public repo দিয়ে সব নতুন workspace-কে গোপনে write access দেওয়া নিরাপদ নয়।**
তার জন্য আলাদা secure credential-delivery ব্যবস্থা লাগবে; এই repo তা বানায় না।
কোনো token কোথাও গোপনে রেখে শর্টকাট নেওয়ার চেষ্টা করবেন না।

## একাধিক agent — একবার কানেক্ট, কখনো ডিসকানেক্ট নয় (fleet vault)

**আগের সমস্যা:** refresh token একবারই চলে — ব্যবহার করলেই আগের access token-টাও
সাথে সাথে বাতিল হয়ে যায়। তাই দুই sandbox একই session শেয়ার/কপি করলে একজন
রিফ্রেশ করলেই অন্যজন ডিসকানেক্ট হয়ে যেত। উপরন্তু টোকেন ডিফল্টে ৮ ঘণ্টায়
এক্সপায়ার হতো, আর অনেক পুরোনো authorization জমে গেলে GitHub নিজেই কোনোটা
চুপচাপ বাতিল করে দিত।

**এখন কী হয়:**

1. App settings → Optional Features → **User-to-server token expiration →
   Opt-out** করা আছে (2026-11-29)। নতুন টোকেন আর **কখনো এক্সপায়ার করে না**;
   refresh/rotation-এর ঝামেলাই নেই।
2. সব agent একটাই শেয়ার করা session ব্যবহার করে, যেটা থাকে private vault repo-তে:
   `Keshab1997/agent-bootstrap-vault` → `session.json`।
   - `connect` নিজেই join করে — vault-এ session থাকলে adopt করে, খালি হলে নিজেরটা
     publish করে, মরা session হলে নিজের দিয়ে সারায়।
   - প্রতিটি sandbox নিজের device-flow টোকেনটা **fallback repair key** হিসেবে
     রেখে দেয় — তাই কারো টোকেন নষ্ট হলেও vault থেকে browser approval ছাড়াই
     ফিরে আসে।
3. নতুন sandbox-এ শুধু **প্রথমবার** একটা approval লাগে (private vault পড়তে token
   লাগে — এটা এড়ানোর উপায় নেই)। এরপর সেটা স্থায়ীভাবে কানেক্টেড; তার join অন্য
   কারো ক্ষতি করে না।
4. **`secrets/` কখনো দুই sandbox-এ কপি করবেন না** — একই rotating session-এর দুই
   কপিই agent-দের পরস্পরকে কিক করানোর একমাত্র কারণ।

```bash
python3 gh_app.py fleet status         # শেয়ার করা session-এর অবস্থা
python3 gh_app.py fleet publish        # নিজের session vault-এ publish
python3 gh_app.py fleet adopt          # vault-এর session adopt
```

## নিরাপত্তা ও Flutter

- `secrets/`, token, refresh token, private key বা vault password git/chat/worker
  brief-এ দেবেন না। এক agent-এর refresh token আরেকজনকে কপি করবেন না।
- `/home/user/agent-bootstrap` একই workspace-এ রাখুন; নতুন workspace নিজে থেকে
  পুরোনো workspace-এর credentials পায় না।
- Flutter/Dart কাজ হলে starter prompt-এর SDK ও cheap-check নিয়ম মানুন।
  Authorization ঠিক করতে Flutter install/build বা CI চালানোর দরকার নেই।
- Access বন্ধ করতে GitHub-এর App settings থেকে revoke/uninstall করুন;
  নতুন authorization না হওয়া পর্যন্ত আর access থাকবে না।
