# Guitar Practice Tracker — Full AI Rebuild Prompt

Use this prompt to ask another AI to build this entire application from scratch.

---

## THE PROMPT

Build me a **Guitar Practice Tracker** — a Progressive Web App (PWA) that runs entirely in the browser, deployable for free on Netlify (static hosting), with data stored as a JSON file in a GitHub repository. The app has no framework — pure HTML, CSS, and vanilla JavaScript in a single `index.html` file.

---

## REPOSITORY STRUCTURE

```
guitar-practice/
├── index.html                  ← entire app (single file)
├── manifest.json               ← PWA manifest
├── sw.js                       ← service worker (offline support)
├── netlify.toml                ← Netlify config
├── data/
│   └── sessions.json           ← practice database (starts as [])
└── netlify/
    └── functions/
        └── save-session.js     ← Netlify serverless function (Node.js)
```

---

## DATA ARCHITECTURE

### sessions.json
A flat JSON array of session objects. Every practice session is one row:
```json
[
  {
    "id": "uuid-v4",
    "date": "2026-03-29",
    "start": "2026-03-29T14:32:00.000Z",
    "durationSec": 643,
    "test": true
  }
]
```
- `test: true` marks sessions created in test mode (never synced to GitHub)
- Goals are stored as a special entry with `"id": "__goals__"` containing `sessions`, `minutes`, `seconds` fields

### netlify/functions/save-session.js
A Netlify serverless function acting as a secure proxy between the browser and GitHub API. It holds the GitHub Personal Access Token in an environment variable so it never appears in client code.

It accepts POST requests with a JSON body containing an `action` field:
- `action: "save"` — appends or updates a session object
- `action: "delete"` — removes a session by id
- `action: "update_goals"` — upserts the `__goals__` entry

It reads the current `sessions.json` from GitHub using the Contents API, modifies it, then commits it back. The endpoint is `/.netlify/functions/save-session`.

Environment variables required in Netlify dashboard:
- `GITHUB_TOKEN` — fine-grained PAT with Contents: read+write on the repo
- `GITHUB_REPO` — e.g. `username/guitar-practice`

### Reading data (no auth required)
Sessions are read directly from the public GitHub raw URL:
```
https://raw.githubusercontent.com/{GITHUB_REPO}/main/data/sessions.json
```

---

## APP STATE (JavaScript globals)

```javascript
let sessions   = [];                          // all session objects (filtered: no __goals__)
let goals      = { sessions:5, minutes:10, seconds:0 }; // daily goal config
let cfg        = { netlify:'', repo:'' };     // stored in localStorage as 'gp_cfg'
let testMode   = false;
let testSpeed  = 60;                          // multiplier: real seconds × speed = virtual seconds
let nickname   = '';                          // stored in localStorage as 'gp_nickname'
let reminder   = { enabled:false, intervalMin:5 };  // stored as 'gp_reminder'
let chartWindow = 7;                          // current analytics window: 7, 30, or 365

// Timer state
let timerInterval   = null;
let timerStart      = null;   // Date.now() when timer started
let timerRunning    = false;
let timerVirtualSec = 0;      // elapsed virtual seconds (real × testSpeed in test mode)
let lastReminderAt  = 0;      // virtual seconds when last reminder fired

// Audio
let audioCtx = null;          // Web Audio API context (lazy init)
```

---

## DESIGN SYSTEM

### Fonts
- Display/titles: `Fraunces` (Google Fonts) — italic, weight 300 and 700
- Body/UI: `DM Mono` (Google Fonts) — monospace, weight 300/400/500

### Color tokens (CSS variables)

**Night mode (default):**
```css
--bg: #0d0d0f;       /* page background */
--bg2: #141417;      /* card background */
--bg3: #1c1c21;      /* input/slot background */
--border: rgba(255,255,255,0.07);
--border2: rgba(255,255,255,0.13);
--text: #e8e6e0;
--muted: #6b6a66;
--muted2: #9a9892;
--accent: #c8b97a;   /* gold — active states, timer running */
--green: #5a9e6f;    /* goal met */
--green-dim: rgba(90,158,111,0.15);
--red: #c45c5c;      /* stop button, delete */
--red-dim: rgba(196,92,92,0.12);
--amber: #c8913a;    /* partial/warning */
--amber-dim: rgba(200,145,58,0.12);
--test: #7a6fc8;     /* purple — test mode accent */
--test-dim: rgba(122,111,200,0.15);
```

**Day mode** (applied via `body.day-mode`):
```css
--bg: #f5f3ee;   --bg2: #eceae4;  --bg3: #e2e0d8;
--border: rgba(0,0,0,0.07);  --border2: rgba(0,0,0,0.13);
--text: #1a1a18; --muted: #8a8880; --muted2: #6a6866;
--accent: #8a6f2e; --green: #2e7a4a; --green-dim: rgba(46,122,74,0.12);
--red: #a03030;  --red-dim: rgba(160,48,48,0.10);
--amber: #a06820; --amber-dim: rgba(160,104,32,0.12);
--test: #5a4fb0; --test-dim: rgba(90,79,176,0.12);
```

---

## SCREENS & NAVIGATION

The app has **4 main screens** plus a **5th nav button for theme toggle**. Navigation is a fixed bottom bar (`<nav>`). Active tab highlighted in `--accent`. The nav renders in `order: 2` and main content in `order: 1` so the nav stays at the bottom on all screen heights.

Screen IDs: `screen-timer`, `screen-history`, `screen-analytics`, `screen-settings`

Nav buttons (in order): Timer, Log, Stats, Settings, Day/Night toggle

---

## SCREEN 1 — TIMER

### Layout (top to bottom):
1. **Greeting title** — `Hi [Nickname]` in Fraunces italic if nickname set, otherwise `Practice`
2. **Greeting subtitle** — `Let's play some guitar` (hidden if no nickname)
3. **Date navigator bar** — always visible, contains:
   - Label "Date"
   - `<input type="date" id="view-date">` — drives the slots display below
   - "Today" button — jumps date back to today
   - "+ Full day" inject button — **only visible in test mode**
4. **Read-only badge** — small text like "viewing saturday — read only" when viewing a non-today date in normal mode
5. **Timer display** — large monospace `00:00` (MM:SS), turns `--accent` color when running, turns `--test` color in test mode
6. **Speed badge** — shows `60× speed` text in `--test` color, only visible in test mode
7. **Status text** — `ready to play` / `in session` / `test session running`
8. **Timer button** — 80×80px circular button:
   - Start state: gold border, play triangle icon in `--accent`
   - Stop state: red border, square stop icon in `--red`
   - Running: animated pulse ring around it
   - In test mode start state: purple border and icon
   - **Locked state** (viewing non-today date in normal mode): greyed out, cursor not-allowed, no pulse, `onclick` shows toast "Switch to today to start a session"
9. **Session slots card** — shows sessions for the currently viewed date:
   - Grid of N slots (N = goal sessions count, or actual count if more)
   - Each slot shows duration (e.g. `3m`) and `done` or `short` label
   - Done slots = green, partial slots = amber, empty slots = grey
   - Goal progress bar at bottom (green fill, 0–100%)
   - Card label shows: `[DateLabel] — goal: N × Xm Ys`

### Timer lock logic:
```javascript
const shouldLock = !isViewingToday() && !timerRunning && !testMode;
```
In test mode, the button is always active regardless of which date is viewed.

### Date helper functions needed:
```javascript
function todayStr()       // returns 'YYYY-MM-DD' for today (local)
function dateStr(d)       // returns 'YYYY-MM-DD' for a Date object (local)
function viewDateStr()    // returns value of #view-date input
function isViewingToday() // viewDateStr() === todayStr()
function onViewDateChange() // called on date input change → rerenders timer screen
function jumpToToday()    // sets date to today → rerenders
```

---

## METRONOME

A card on the Practice screen, below the session slots. Independent of test mode and the practice timer unless "Sync" is on.

**Controls**
- Start/Stop button in the card header. Row of beat dots that flash in time (beat 1 largest and green, group starts medium, others small; dots shrink when the numerator is above 12).
- Tempo: a large typed number input (20-400, integer, select-on-focus, Enter confirms, bad input reverts) flanked by exactly two buttons, "-5" and "+5". Caption "BPM · <note> notes". Below it a slider (30-240) bound to the same value. Tempo changes apply from the next beat while running.
- Time signature n/d: numerator is a number input (1-32) with -/+ steppers; denominator is a pill row (2, 4, 8, 16); preset pills 4/4, 3/4, 2/4, 5/4, 6/8, 7/8, 9/8, 12/8. A hint line reads "N clicks per bar, each click is a <half|quarter|eighth|16th> note · grouped 3+3 (auto)". Any combination is allowed (e.g. 15/16).
- Semantics: one click per beat, n clicks per bar, each click is a 1/d note; BPM = clicks per minute.
- Accent grouping: text field ("auto" placeholder). Accepts e.g. "2+2+3"; must sum to the numerator, otherwise red border and a toast "Grouping must add up to N, e.g. ...", old value kept. Empty = auto. Changing the signature clears the custom grouping.
- Auto grouping: denominators 2 and 4 have no sub-groups (downbeat only). Denominators 8 and 16 group in 3s: n%3==0 gives all 3s, n%3==2 gives 3s then a 2, n%3==1 gives 3s then 2+2 (7/8 = 3+2+2, 15/16 = 3+3+3+3+3, 5/8 = 3+2).
- Volume slider (5-100), Tap tempo button (average of the last 6 taps, reset after a 2s gap), toggle "Accents", toggle "Sync with practice timer" (starts/stops with the session timer).

**Sound** (Web Audio, triangle oscillator, ~60 ms click)
- Three accent levels: beat 1 = G6 1568 Hz (peak gain 0.9), group start = E6 1318.5 Hz (0.75), other = C6 1046.5 Hz (0.6); all scaled by volume/100. With Accents off every click uses the "other" sound.
- Scheduler: setInterval 25 ms, schedules clicks on the audio clock 0.12 s ahead (1.5 s ahead when document.hidden, because background timers are throttled). Always resume the AudioContext on the first user gesture. Visual flash is delayed to match the audible click.

**Persistence:** localStorage `gp_metro` = {bpm, beats (numerator), denom, group, accent, sync, volume}. Older saves without `denom` default to 4. Invalid values are clamped or reset on load.

**CSS note:** the metronome pills share the `.wpill` class with the chart-window pills, so the chart handler must be scoped to `.window-pills .wpill`.

## STRUMMING

A second card under the metronome. It reuses the metronome engine, tempo, volume and time signature. The metronome's own Start button plays plain clicks; the Strumming card's Start button plays the strum pattern (starting one stops the other).

**Pattern model.** One bar = a row of 1-32 "cells" (default 8). Each cell is Down, Up or Rest, and Down/Up can be an accent (bold arrow). Stored in PLAY order as a string like `D - D U - U D U` (`!` after a token = accent, e.g. `D!`). Timing: a bar lasts `numerator` metronome clicks, so one cell lasts (60 / bpm) * numerator / cells seconds. In 4/4 with 8 cells each cell is an eighth note; BPM is quarter notes per minute.

**Editor.** Row of cells drawn as SVG arrows (down arrow, up arrow, small dot for rest; accent = much thicker stroke and brighter). Beat cells (where cell*numerator % cells == 0) get a darker background and a beat number label under them, off-beats show "&" when there are exactly 2 cells per beat. A "tap a cell to paint it with" brush row: Down, Up, Rest, Bold (toggle accent, arrows only). Cells-per-bar stepper and number input (padding with rests / truncating). A hint line says how many cells per beat (amber warning if not a whole number). Presets: Folk (D - D U - U D U), Down-up 8ths, Quarter downs, Pop (D - D U D U D U), Accent 1 (D! - D U - U D U).

**Time signature drives the strum.**
- When the numerator changes (from the metronome card's selector or presets), the strum keeps the same number of cells per beat: 4/4 with 8 cells becomes 3/4 with 6, 2/4 with 4, or 5/4 with 10.
- The new pattern is the old one cut short or repeated. The pattern last used at each length is remembered in `gp_strum.byLen`, so going back (3/4 to 4/4) restores it exactly.
- Changing only the denominator leaves the cells alone.
- A sheet import sets the time signature without this adjustment (it supplies its own pattern) and clears the remembered lengths.

**Chord list display.** With 8 or fewer chords they show as pills. With more, a single "N chords ▾ show / ▴ hide" toggle reveals them; the state is saved as `gp_strum.chordsOpen`. Only the pills follow the right-to-left setting, not the toggle text. The list is hidden entirely while a loaded sheet is being followed.

**Chords.** Text field, e.g. `G D Em Em`, one chord per bar, looping. Chords show as pills under the lane, the current bar's pill is highlighted, and a large "current chord + bar x / n" readout is shown while playing. No chords set means the strum plays as a muted noise "chk".

**Right-to-left option.** One toggle (default on). It draws the cell row and chord strip right to left, like a Persian sheet, and makes sheet import read the strip right to left. Stored cells are always in play order.

**Visual follow-along.** The current cell lights up (accent colour fill) in time with the sound, plus the beat dot in the metronome card and the chord pill.

**Strum sound** (Web Audio, no samples, Karplus-Strong plucked strings).
- **Chord to notes:** use real guitar fingerings, standard tuning E2 A2 D3 G3 B3 E4. A table of open shapes (C x32010, D xx0232, E 022100, Em 022000, G 320003, A x02220, Am x02210, F 133211, Bm x24432, F#m 244222, Bb x13331 and their 7 / m7 / maj7 / sus / 5 variants) covers common chords.
- **Other chords:** major, m, 7, m7, maj7 and 5 chords use a movable barre shape, either the E shape on the 6th string or the A shape on the 5th, whichever has the lower fret. Anything else (dim, aug, 6, 9…) gets an interval-built 6-note voicing. Slash bass is ignored.
- **String sound:** each string is a Karplus-Strong buffer. Smoothed noise of one period (sampleRate / f) is fed back through a two-tap average with decay 0.9985 (low), 0.9975 (mid) or 0.996 (high), runs 2.4 s, is normalised and cached per MIDI note.
- **Strum:** down strokes play every fretted string low to high, 11 ms apart; up strokes play the top 4, high to low, 8 ms apart. All strings go through one lowpass: 3600 Hz on a down, 4200 Hz on an up, 5200 Hz on an accent. Gain per string is about 0.55 × volume / sqrt(strings). Accent is about 1.6x louder; up strokes are 0.78x.
- **Damping:** a new strum damps the strings still ringing (setTargetAtTime to silence over about 30 ms), like the strumming hand does. Rest cells let them ring.
- **Pick noise:** a quiet band-passed noise burst adds the pick scratch. With no chords set the noise alone is played as a muted "chk".

**Beat click toggle.** When on, a quiet metronome tick (50 percent of its normal level, same accent pitches as the metronome) plays on every cell that falls exactly on a beat.

**Sheet import (PDF or image), fully automatic.**
- Button "Import PDF / image" (accepts application/pdf and image/*). PDFs are rendered in the browser with pdf.js 3.11.174 from cdnjs, loaded only when needed. Load BOTH `pdf.min.js` and `pdf.worker.min.js` as normal script tags: when `window.pdfjsWorker` exists, pdf.js runs the worker code on the page and never creates a Web Worker or blob: URL. This is required because previews and locked-down viewers block workers and blob scripts ("Setting up fake worker failed"). Pass `verbosity: 0` to getDocument.
- Up to 12 pages, each rendered to a JPEG about 2200 px wide (images are downscaled to at most 2200 px). Pages are kept as JPEG data: URLs, never blob: URLs, which locked-down viewers block. They are stored in IndexedDB (`gp_sheet_db`, store `kv`, key `pages`); older saves with Blobs are converted on load; the bar list is stored under key `bars`.
- After rendering, the app analyses every page (about 1 second for 3 pages):
  - **Strum pattern strip:** a row of equal cells where every other cell is lightly shaded (grey 226-248, low colour spread). Find shaded blobs of similar size on one row, spaced about two cell widths apart (take the topmost such row). Check for one unshaded cell beyond each end by looking for the box border. Then crop and run the arrow reader (below) with that cell count. Time signature is guessed from the cell count: even n gives (n/2)/4 (8 cells = 4/4), odd n gives n/8. It is applied to the metronome.
  - **Chord names:** dark-red pixels (r >= 90, r-g >= 45, r-b >= 40, g < 170) are grouped into connected components, then into words (vertically overlapping, horizontal gap under 0.45 of the height). A word counts only if it starts with a capital-height letter and has a bar line (a dark vertical line covering 90 percent of a band 1.2 label-heights above and below) within 1.3 heights to its left or right. This drops the chord-diagram names, the red fingering letters and the footer legend.
  - **Letter recognition:** each letter is recognised separately. The root is matched against A-G, the rest against m 7 # b s u a d i 6 9 5 2 4 + M 1 3 /. Templates are rendered on a canvas in "Barlow Condensed" 700 (the font the chord-sheet tool uses; load it from Google Fonts) plus Arial Narrow and Arial as fallbacks. Matching uses a 24x24 area-averaged grid (soft IoU), aspect ratio, height and baseline position relative to the root capital, and the count of enclosed holes (B=2, A/D=1, C/E/F/G=0; this is font independent). An accidental (# or b) right after the root is attached to it. The remaining suffix string is snapped to the nearest known suffix by edit distance ('', m, 7, m7, maj7, M7, sus2, sus4, sus, dim, dim7, aug, 6, m6, 9, m9, add9, 5, 7sus4, m7b5, 11, 13, +). Also discard labels whose height is far from the median.
  - **Bars:** for each row of labels, find the bar lines across the full page width. The segments between them are the bars, read right to left when the RTL toggle is on. A bar takes the chord written inside it. A bar with no chord keeps the previous chord. A bar with no chord that is mostly grey-filled is skipped, because grey bars mean "leave empty, the next line starts on the next row". Each bar stores its page and a rectangle (fractions of the page) for highlighting. Repeat marks (x2, x3) are ignored.
- The result fills the Chords field (one chord per bar), the strum cells (reversed into play order when RTL) and the time signature. The status line shows e.g. "Read 74 bars · strum ↓ · ↓ ↑ · ↑ ↓ ↑ · 4/4". Changing the RTL toggle re-runs the analysis.
- Fallback: "Select strum strip" lets the user drag a box around the arrow row on the sheet (pointer events; touch-action none only while drawing). Fields Cells and Time sig plus a "Read pattern" button then appear.
- **Arrow reader** (used by both paths): dark ink only (threshold = darkest pixel + 45 percent of the way to 235). Ink columns are grouped into glyphs. With more glyphs than cells, use the N most evenly spaced. A glyph shorter than 45 percent of the tallest is a rest dot. Arrow direction = whether the top or bottom 30 percent of rows holds more ink. Bold (accent) = shaft thickness at least 1.35x the median and at least 1 px more. Missing cells are rests.

**Follow-along.**
- While strumming with a sheet loaded (and the chord count equal to the bar count), the current bar gets a gold translucent box on the sheet. The sheet viewer smooth-scrolls (both axes) to centre it at every bar change.
- Tap a bar on the sheet to start from it (or jump to it while playing). Stopping resets to bar 1.
- When a sheet is loaded the chord pill row is hidden (the sheet shows the chords). The readout shows the current chord, "next X" and "bar n / total".
- **Play along** (accent-coloured button, shown once a sheet is loaded) opens a full-screen view (fixed, z-index 900). Top: close ×, −5 / BPM / +5, Start/Stop. Then the chord readout, the zoom pills (1×-4×, default 2×) and the sheet filling the remaining height. The strum cell row is at the bottom. Implemented by moving the existing readout, zoom pills, sheet viewer and lane elements into the overlay and back on close (placeholders keep their original positions). Toasts use z-index 1000 so they show above it.

## STRUMMING CARD LAYOUT (sheet-first)

- **Header:** "Strumming" with "Full screen" (shown once a sheet is loaded) and Start/Stop.
- **Stage:** the sheet viewer, 72vh tall, opening at 1× zoom. Two overlays float over it on dark, semi-transparent blurred panels:
  - Top left: the current chord with "next X" and "bar n / total". Top right: a compact timing-coach meter, shown only while the coach is on.
  - Bottom: the strum-pattern row, with the playing cell lit in gold.
  - The page list gets about 64 px top and 96 px bottom padding so no bar is stuck under an overlay. Following a bar centres it in the uncovered part of the viewer.
  - Without a sheet, the same readout and row show as normal blocks.
- **Under the stage:** a single "Zoom N×" button that cycles 1-4×, or "Import PDF / image" when no sheet is loaded.
- **Options drawer:** everything else sits in a collapsed `<details>` "Options": sheet import/select strip/remove and the manual read fields, the timing coach switch, map, calibration and mute option, and the pattern editor (brush, cells per bar, presets, chords field, RTL and beat-click toggles).
- **Full screen:** moves the whole stage plus the zoom button into a fixed overlay.
  - Phones: one top row with close, −5 / BPM / +5, zoom and Start.
  - 900 px and wider: the sheet fills the left side and the controls sit in a 190 px column on the right. The strum row is centred at up to 640 px wide.
- **Strip finder:** tries several grey ranges for the shaded cells ([226-248, spread 14], [232-251, 16], [218-242, 16], [236-253, 18]), because renderers shade slightly differently.

## TIMING COACH (microphone)

A section in the Strumming card, under the chord strip, with a switch "Timing coach". It listens to the player through the microphone and judges **timing only** (not which chord is played) against the strums the app expects. It works with the strum pattern, or with the plain metronome (then every click is an expected strum).

**Audio input.**
- `getUserMedia({audio:{echoCancellation:false, noiseSuppression:false, autoGainControl:false}})`.
- Chain: mic → two 4 kHz high-pass biquads (24 dB/oct) → ScriptProcessor(512, 1, 1) → zero-gain node → destination (needed so it runs). ScriptProcessor is used deliberately: AudioWorklet needs a module URL, which locked-down viewers block.
- Block time = `event.playbackTime` (else a sample counter from the first callback). A constant offset doesn't matter because calibration removes it.
- Why 4 kHz: the pick attack of every strum is bright and short, while the ringing chord, room noise and the metronome click (1.0-1.6 kHz) mostly fall below it. This was tuned on strums built from real acoustic guitar recordings: 90% of strums detected, 1 false hit in 183, median timing error 0.6 ms, no false hits from the click.

**Onset detector.**
- Mean-square energy in hops of about 3 ms (sr × 0.003). Keep a history of hop energies.
- A strum is when the mean of the last 2 hops exceeds 1.7× the mean of the 16 hops before them, and exceeds 3× a quiet-room floor (floor follows quiet levels quickly, louder levels very slowly).
- Then step back to the first hop of the rise that is at least 1.5× the earlier mean; that hop's start time is the onset. Refractory period 70 ms.

**Matching.**
- The scheduler records every expected strum: strum mode records cells that are Down or Up; plain mode records every click, with a bar counter.
- Each onset, minus the calibrated latency, is matched to the nearest expected strum within ±min(160 ms, half a cell). The offset is stored (keep the closest if several onsets match).
- An expected strum is finalised once `t + latency + window + 150 ms` has passed; then it goes into its bar's stats (n, hits, sum of offsets, number within ±30 ms).
- Bar colour: fewer than half heard = "not heard" (grey); mean offset within ±30 ms = on time (green); otherwise ahead (blue, early) or behind (amber, late); beyond ±80 ms = way off (red).

**Display.**
- A live meter: a horizontal track from "ahead" to "behind" with a centre line. The needle shows the average of the last 6 offsets (full scale ±120 ms), coloured as above.
- Text under it: "On time" / "N ms ahead: slow down" / "N ms behind: catch up" (or "Listening…" after 2.5 s without strums). A thin microphone-level bar sits below.
- A colour key, then the **timing map**: one small numbered square per finished bar (tooltip "Bar 12: 45 ms behind · heard 5/6").
- On the sheet, a coloured strip under each finished bar (only while following a sheet). All of these are cleared on Start.
- On Stop, a summary: "Last run: 78% of strums on time (±30 ms) · 22 ms behind (dragging) on average · heard 70 of 74 strums."
- In Play along, the live meter (with the text and level bar) moves into the full-screen view under the chord readout.

**Scores (added later).**
- **Per strum:** 100 within ±20 ms, falling linearly to 0 at ±150 ms; a strum that wasn't heard scores 0.
- **Bar and song:** the bar score is the average over its expected strums; the song score is the average of the bar scores so far.
- **Live readout:** the coach overlay shows "Bar NN  Song NN", coloured green (85+), amber (60+) or red.
- **On the sheet:** each finished bar gets a small coloured pill at the bottom centre of the bar with its score, plus "early" / "late" / "missed" on wider screens.
- **On Stop:** a toast shows "Score NN/100 · drift", and the summary line starts with the score.
- **Mic button:** a round microphone button in the card header and in the full-screen controls turns the coach on and off (red when on). If not calibrated, a toast asks to calibrate. In full screen a "Calibrate" button appears while the mic is on.
- **Header:** the full-screen button is a round expand icon so the header fits on phones.

**Calibration** (button "Calibrate"; required once per device or headphones, since Bluetooth adds a lot).
- Stops the metronome and plays 16 clicks 0.6 s apart. The user strums once on each click.
- For clicks 4-16, take the first onset in [click − 100 ms, click + 450 ms].
- The median offset is the device's round-trip delay. It needs at least 6 strums, otherwise "Heard only N of 13 strums…".
- Saved in `gp_listen.latency` and shown as "Calibrated: N ms device delay is subtracted." Before calibrating, a warning says results will be off.

**Option.** "Mute the app's guitar while listening" (default on, `gp_listen.muteGuitar`): the app still schedules and expects strums, but plays only the beat click, so the microphone hears only the player. Headphones are best.

**Errors.** If the microphone can't start (denied, or blocked inside a preview), turn the switch back off and explain: open the app from its own address and allow the microphone.

## iPhone / iPad audio

- **Silent switch:** iOS mutes Web Audio when the ring/silent switch is on, because it counts as "ambient" sound. Set `navigator.audioSession.type = 'playback'` (iOS 16.4+) before creating the AudioContext and on every tap. On older iOS, start a looping silent `<audio>` element (a 0.5 s silent WAV as a data: URL, playsinline) inside a tap instead.
- **Unlock and resume:** on every touchend / pointerup / click / keydown (capture phase), call `resume()` when the context isn't 'running' (iOS uses 'interrupted' after calls, Siri or locking) and play a one-sample buffer. Also resume on visibilitychange.
- **Microphone:** switch to `'play-and-record'` before getUserMedia and back to `'playback'` when the mic stops.

## SONG PRACTICE LOG (Stats tab → "Songs")

- **What gets saved:** every strumming run of at least 10 seconds is saved as `{id:"run_<ms>", kind:"run", date, start (ISO), dur (s), song, bpm, sig, bars, coach}`.
  - `coach` is filled only if the mic was on, and is otherwise null: `{score 0-100, absMs (average absolute offset of heard strums), meanMs (signed: negative = rushing), heard, total}`.
  - To compute absMs, each coach bar also sums `abs` (absolute offsets).
- **Mid-run BPM changes:** the run is split once the tempo has been stable for 1 second, so each part is filed under its own BPM. The coach figures for each part are the difference of the cumulative totals between its start and end.
- **Song name:** the imported file's name (extension removed, underscores turned into spaces), saved in IndexedDB key `name`. It can be edited in Options → "Song name". With no sheet, the name is "Chords: G D Em Em …" or "Strum pattern …".
- **Storage and sync:** runs are stored in localStorage `gp_runs` and synced through the existing save-session function (action "save") into `data/sessions.json`.
  - fetchSessions keeps entries with `kind:"run"` out of the practice sessions and merges them into the runs by id.
  - Test-mode runs are marked `test` and never synced.
- **Songs card**, at the bottom of the Stats tab: one row per song (most recent first) showing runs, total time, days practised, top BPM and the highest BPM averaging ±30 ms or better. Tapping a row expands it:
  - **Tempo-over-time chart (SVG):** one dot per run at (day, BPM), coloured by avgOff (green ≤30 ms, amber ≤60, red >60, grey = no mic), plus a line through each day's top BPM.
  - **By tempo:** BPM, runs, time, average off (weighted by strums heard), score, and drift ("rushes N" / "drags N" / "centred") with the last run's value.
  - **By day:** date, runs, time, BPMs used, and the best average off.

## PLAY SCREEN (current main layout; it replaces the Strumming card and full-screen view)

- **Opening:** the app opens on **Play**, a fixed full-screen page with the bottom nav hidden. It reopens the last active sheet.
- **Top bar:** ☰ menu, sheet **tabs** (scrollable chips with ×, plus "+ Sheet"), a zoom button cycling 1-4× (shown only with a sheet), the mic button and one **Start/Stop**.
- **Stage:**
  - The sheet fills the rest of the screen, with floating panels: chord readout top-left, timing-coach meter top-right while listening.
  - At the bottom: an info row with the goal boxes (today's sessions: done green, short amber, running session pulsing, "done/goal", live session time "06:12 / 10m") on the left and the tempo (−5 / BPM · n/d / +5) on the right. Under it, the strum-pattern row.
  - Each of goal, tempo and pattern can be switched off in the menu (`gp_play` {showGoal, showTempo, showLane, countIn}). On screens 900 px and wider the bottom block is centred, max 760 px.
- **Empty state** (no tabs): "Open a chord sheet" with an Import button, plus a note that Start also works without a sheet and a link to the Metronome page.
- **Side menu** (left drawer, max 380 px, with a scrim):
  - Tempo (−5 / BPM input / +5), time signature (numerator stepper and a /2 /4 /8 /16 select), count-in (Off / 1 bar / 2 bars, default 1 bar).
  - Timing coach: "Listen while playing" (`gp_listen.auto`, default on), the bar map, summary, Calibrate, and the mute option.
  - On-screen toggles.
  - This sheet: song name, open another sheet, select strum strip, close this sheet, status.
  - Strum pattern editor.
  - Go to: Practice timer, Metronome, Log, Stats, Settings, Day/night.
- **Tabs:**
  - IndexedDB `tabs` = [{id, name, cells, chords, beats, denom, bpm, byLen}] and `active` = id. Each tab's pages and bars are stored under `sheet:<id>` = {pages: [data URLs], bars}.
  - Importing always opens a new tab named after the file. Switching saves the current tab's pattern, chords, time signature and BPM, then restores the other tab's.
  - Switching while playing stops the music but keeps the practice session running.
  - Closing asks for confirmation and keeps that song's practice history.
  - The old single-sheet keys (`pages`/`bars`/`name`) are migrated into one tab once.
- **One Start:**
  - It unlocks audio inside the tap, then turns the mic on if "Listen while playing" is on, highlights the start bar, and plays the count-in. The count-in is countIn × numerator clicks with a big countdown number timed to the clicks; strums are not expected or scored during it.
  - Then the strumming starts, and a practice session starts too if none is running (`startTimer(true)`, silent, flagged as started by music).
  - Stop ends the strumming, turns the mic off and stops and saves that session (the toast includes the bar score).
  - Manually stopping the Practice timer also stops music it started.
  - If the audio clock has not moved 0.7 s after Start, a toast says the browser is blocking sound.
- **Mic button:** toggles "Listen while playing" (gold when on, pulsing while actually recording). There is no separate mic step.
- **Metronome page:** the metronome card on its own page (nav "Metro"). Its Start also starts a practice session and Stop saves it. The old "sync with timer" option is removed.
- **Nav:** Play, Timer, Metro, Log, Stats, Settings. The Day/night toggle moved to Settings → Appearance, which also shows the app version.
- **Sessions:** saved sessions also go to localStorage `gp_sessions_local` and are merged by id with the GitHub data, so they survive a reload even if sync failed or GitHub's raw file is still cached.
- **Updates:** register the service worker with `updateViaCache: "none"` and call `update()` on every load. Reload once on `controllerchange` (unless music or the timer is running). netlify.toml sends `Cache-Control: no-cache` for /sw.js.

- **iPhone/iPad audio with the microphone:**
  - Never switch `navigator.audioSession.type` while the AudioContext is running. Doing so on iPad froze the audio clock: "4 get ready" showed and then nothing happened.
  - Use 'auto' when the microphone is wanted (Play screen with "Listen while playing" on, or a mic stream open) and 'playback' otherwise. Set it only inside a tap, in unlockAudio.
- **Start waits for real audio:** it calls `audioReady()`, which resumes the context and requires `currentTime` to advance within about 1.5 s. If that fails, it shows a full-stage "Tap to start the sound" button; that tap resumes audio and begins.
- **Next-page preview:** while the current bar is on the last row of a page, a strip above the bottom controls shows the first row of the next page (or page 1 when the song loops). It's cropped from the page image to that row's bar rectangles, labelled "Next · page N · chord", with the first bar outlined by a dashed line.

## CROSS-DEVICE PRACTICE LOG (current sync design; replaces the raw.githubusercontent read)

- **Reading and writing:** every device reads and writes the log only through the Netlify function at the same address the app is opened from (`location.origin`), so a new device needs no setup. The Settings fields for site URL and repo are optional, under "Advanced".
- **Function** (`netlify/functions/save-session.js`):
  - **GET** returns `data/sessions.json` through the GitHub contents API (works with private repos, no CDN caching).
  - **POST** actions: `save`, `save_many` (several entries in one commit), `delete`, `update_goals`.
  - **Conflicts:** on 409/422 (two devices saving at once) it re-reads and retries up to 4 times.
  - **Commits** say "practice log: <action> [skip netlify]", so saving doesn't trigger a site deploy.
  - **Env vars:** GITHUB_TOKEN (Contents: read and write), GITHUB_REPO, optional GITHUB_BRANCH.
- **Offline-first client:**
  - Sessions go to `gp_sessions_local` and runs to `gp_runs`, each with a `synced` flag. Deletions that couldn't reach GitHub go to `gp_deleted`.
  - `syncPending()` sends everything unsynced in one `save_many` and retries pending deletions. It runs after loading the log, after each save, when the app returns to the foreground (if more than 60 s since the last sync), and every 5 minutes.
  - When the log comes fresh from the function, synced local entries missing from GitHub were deleted on another device and are dropped. Entries GitHub has are marked synced.
- **Status line:** shown in Settings ("Practice log on GitHub", with a Sync now button) and at the bottom of the side menu. It reads "Synced with GitHub at 8:41 PM · everything is up to date", "· N waiting", or a warning with the function's error text.
- **IDs:** use `crypto.randomUUID()` when available, otherwise a timestamp plus random string (older Safari and non-https pages lack randomUUID).
- **Page turns:** while on the last row of a page, scroll so that row and the next page's first row are both in view, centred. If they don't fit, put the current bar at the top of the view. The next-row preview strip was removed.
- **Page width:** 1× zoom is fit-to-width but at most 960 px wide (centred), so on a laptop a row and the next page's first row fit on screen.

## PLAYING EACH BAR AS WRITTEN (strums per bar + tablature)

- **Reading.** After the bars of a page are found, `readBarDetails` reads every bar:
  - **Strum strip:** the band from 1.65 to 0.55 label-heights above the chord label row. Ink is luminance < 130 and not red; each glyph's cell comes from its x position: n cells across the bar, counted from the right when RTL. A glyph shorter than 0.3 label heights is a rest dot. Arrow direction = whether the top or bottom 30% holds more ink. Bold = middle thickness at least 1.6× the page median and at least 1.5 px more. Empty cells are rests. Stored as `bar.cells`, a pattern string.
  - **Tab staff:** six evenly spaced horizontal lines (≥45% of the bar width darker than 205) between the label row and the next row. Digits are black components (luminance < 100, not red) sitting on the lines, grouped into numbers. They're recognised with digit templates rendered in the chord font (grid shape, aspect, holes).
  - **Notes:** string = nearest line (top = high e), MIDI = [64, 59, 55, 50, 45, 40][string] + fret, cell = from x the same way as strums. Stored as `bar.notes` [{slot, s, f, midi}]. The bar's highlight box is extended down over its tab staff.
- **Playback.** With "Play each bar as written" on (side menu → Playback, default on):
  - Each bar uses its own cells and plays its tab notes as single plucked nylon strings (Karplus-Strong, same body EQ). Notes on one cell are 8 ms apart. Both count as expected strums for the timing coach.
  - The strum row at the bottom shows the current bar: tab cells show the fret with the string letter, e.g. "3B".
  - Off = the single pattern for every bar.
- **Older sheets:** sheets imported before this are re-read once automatically when opened (`tab.readV2`).
- **Practice sessions:** Start within 3 minutes of a Stop (same day) continues the same session. The timer resumes from the earlier time, the break isn't counted, and the session is saved again under the same id, so short restarts add up toward the daily goal's minimum session length.
- **Song names:** renaming a sheet renames its runs. Stats → Songs → a song → "Rename / merge" renames all runs of that song; giving the name of another song merges the two histories. Changed runs are marked unsynced and synced again.
- **Sync status line:** also shown at the top of the Log page and in the Stats → Songs card (tap to sync).

- **Tab bars are fingerpicked:** a bar with tab notes plays only its melody notes, with no strums in that bar (single plucked strings at 0.6 × volume).
- **Shared daily goal:** the goal syncs as the `__goals__` entry with `updatedAt`; the newest edit wins. If GitHub has no goal yet (or an older one), the device pushes its own on load.
- **Goal overlay:** shows "done/goal ≥10m". Short sessions are shown as amber outlines, not filled boxes, so they don't look like progress.

## LOG PAGE (replaces the per-session list)

- **Per-day totals:**
  - **Song minutes:** the sum of that day's song runs, grouped by song.
  - **"Other practice":** the day's session time not covered by runs, i.e. session seconds minus run seconds, never below 0 (timer or metronome time).
  - **Time span:** first start to last end across sessions and runs.
- **Card 1, "Minutes per day":**
  - Range pills 2W / 1M / 3M (default 2W), with a total line: "1h 56m in 6 days · tap a day".
  - An SVG stacked bar chart, one bar per day, stacked by song. Colours come from a 10-colour palette assigned by total time in the range; "Other practice" is grey.
  - Gridlines every 5/10/15/30/60 minutes depending on the scale. X labels show weekday letter plus day for 2W, and m/d labels for longer ranges.
  - Tapping a day's column selects it (shaded, label in accent). A legend follows, with song names wrapped in `<bdi>` for Persian.
- **Card 2, the selected day** (default: the most recent day with practice):
  - Date label, total minutes, time span, and goal "n/5 sessions of 10m+".
  - One row per song with a swatch, name (`dir=auto`), a share bar and minutes.
  - A collapsible "N sessions" list (time, duration, ✓ if it met the goal, delete ×).
- **Export:** CSV export is unchanged.
- **Bottom nav:** six buttons share the width equally (flex: 1, small side padding).

- **Daily target line:** the Log chart has a dashed accent line at the daily target (default 30 min, `goals.daily`, synced with the goal). Under the legend sit "Daily target −/+" controls in 5-minute steps (5-240). The summary line says on how many days the target was reached, and the day card shows "✓ 30m target reached" or "N min short of the 30m target". The ranges are 1W / 2W / 1M / 3M.
- **First-time timing coach:**
  - Listening needs a calibration, so `listen.auto` stays false until the device has a latency.
  - The mic button is always in the top bar (accent-outlined while not set up). A one-time "New: tap the mic…" hint appears beside it (`gp_mic_hint`).
  - Tapping the mic (or turning on "Listen while playing", or any Calibrate button) when not calibrated opens a modal that explains what the coach does and why a per-device calibration is needed, with 3 steps.
  - **Calibrate:** shows a live "n / 16" count with 16 dots and "Heard N strums".
  - **On success:** shows the delay in ms, turns listening on, and says to press Start.
  - **On failure:** explains why (mic blocked, or too few strums heard) and offers Try again.
  - The mic is switched off again after calibrating unless music is playing.

- **Goal box on the Play screen (current):**
  - The headline is today's minutes against the daily target: "19m / 30m today", plus "· ▶ 00:42" while a session runs. A continued session isn't counted twice.
  - A green progress bar shows the share of the target.
  - Below it, one solid box per session today: green if it reached the minimum session length, gold if shorter, pulsing while running.
  - The tooltip explains the colours and the "n of 5 sessions ≥10m" count.
- **Tab bars:** they play their strums as written (e.g. ↓ · ↓ ·) and the tab notes in their own cells. The earlier "melody only" rule was reverted.

## WHAT A PRACTICE SESSION IS (current definition)

- **Plays vs sessions:** each Start/Stop (on a sheet, the metronome or the timer) is stored as one "play" with its start and duration. Sessions are derived from plays at display time by `practiceSessions(plays, runningSec)`: sort by start, and keep adding plays to the current session while the gap between the last stop and the next start is at most `goals.gap` minutes (default 5, set in Settings → Daily goal and synced with the goal).
- **Session length:** from the first start to the last stop, so short breaks count.
- **Where sessions are used:**
  - The daily session goal ("n sessions of at least X minutes"), streaks and goal-met days.
  - The Timer screen slots, which include the running play.
  - The Play screen goal box: minutes today = the sum of session lengths; one box per session; "n/5 ≥10m".
  - The Log day total ("Other practice" = session time minus song-run time). The Log's session list shows each session's time span and length, with its individual plays indented beneath (each deletable).
- **No resume:** pressing Start no longer continues the previous play (resume window 0); grouping replaces it.

## SCREEN 2 — LOG (HISTORY)

### Layout:
- **Header row**: `History` title (Fraunces italic) + `Export CSV` button (top right, pill style with download icon)
- **Sessions grouped by date**, newest first
- Each date group has:
  - Date header row: label ("Today", "Yesterday", or formatted date) + pills
  - `GOAL MET` green pill if goal was met that day
  - Session count pill e.g. `3/5` in amber if not met
  - `TEST` purple pill if any session in that day is a test session
  - Individual session rows: time on left, formatted duration center, × delete button right

### Duration formatting:
- `fmtDur(sec)` → `"3m 54s"` (always shows both)
- `fmtDurShort(sec)` → `"3m"` or `"54s"` (used in slots)

### CSV Export (`exportCSV()`):
```
Columns: Date, Start time, Duration (min), Duration (sec), Goal met, Type
```
- Sorted chronologically
- `Goal met` = whether that entire day met the goal (Yes/No)
- `Type` = `real` or `test`
- UTF-8 BOM prepended so Excel opens correctly
- Filename: `{nickname}_practice_{YYYY-MM-DD}.csv`
- Use Blob + `URL.createObjectURL` + append hidden `<a>` to body + click + `setTimeout(cleanup, 1000)` — do NOT use `data:` URI (causes `atob` errors in Chrome)

---

## SCREEN 3 — ANALYTICS (STATS)

### Layout (top to bottom):

#### 1. Bar chart card (at the very top)
Header row with label + window pill buttons: `7d`, `30d`, `1y`

The chart is an SVG rendered via JavaScript (not CSS flexbox bars — percentage heights don't work in flex). Key implementation details:
- SVG total height: 120px
- PAD_TOP = 14px (for count labels above bars)
- PAD_BOT = 18px (for day labels below)
- BAR_AREA = 88px
- Bar heights calculated as `Math.max(4, Math.round((count/max) * BAR_AREA))` pixels
- Zero-count bars render as 0px (invisible)
- Count label above each bar (hidden if 0)
- Day labels: day names for 7d, date every 5 days for 30d, month name every 30 days for 1y
- Bars colored `--green` if that day met goal, `--muted` if sessions but no goal, `--border2` (dim) if zero
- Average line: dashed horizontal line at average session count, colored `--accent`
- Below chart: average stats row showing avg sessions/day and avg min/day

**Switching windows rerenders both the chart AND the 4 stat cards below.**

#### 2. Four stat cards (2×2 grid)
All four update when the window pill changes:
- **Current streak** — always all-time (not windowed)
- **Goal hit rate** — `goalDays / activeDays * 100%`, subtext shows `X/Y days`; label shows e.g. `Goal rate (30d)`
- **Total hours** — sum of durationSec in window / 3600; label shows e.g. `Hours (7d)`
- **Best streak** — longest consecutive goal-met days within the selected window; label shows e.g. `Best streak (1y)`

#### 3. Calendar heatmap
91-day grid (13 columns × 7 rows), always shows past 91 days regardless of window:
- Green cell = goal met that day
- Amber-dim cell with amber border = sessions but goal not met
- Grey cell = no sessions
- Today's cell has `--accent` border

---

## SCREEN 4 — SETTINGS

Sections in order:

### Profile
- Nickname text input → saves to `localStorage('gp_nickname')` on every keystroke
- Updates greeting on Timer screen immediately

### Daily goal
- Sessions/day (number input, 1–20)
- Minutes/session (number input, 0–120)
- Extra seconds/session (number input, 0–59)
- Live preview: `Goal: 5 sessions per day, each at least 10m`
- Save button → saves to `localStorage('gp_goals')` and optionally syncs to GitHub

### GitHub connection
- Netlify site URL input
- GitHub repo (user/repo) input
- Save button → saves to `localStorage('gp_cfg')` and re-fetches sessions

### Practice reminder
Toggle + interval input:
- Toggle enables/disables mid-session reminder
- Interval in minutes (default: 5)
- Saves instantly to `localStorage('gp_reminder')`

### Developer (Test mode)
Toggle row to enable/disable test mode, reveals:
- Speed multiplier input (default 60)
  - Live preview text: `1 real second = 1 minute of practice`
- "Clear all test sessions" button

### Data
- "Clear all local data" button (confirms first)

---

## TEST MODE

Test mode is a developer feature for rapidly testing analytics without waiting real time.

### What it does:
1. **Purple banner** at top of screen: `⚡ test mode — timer runs at 60× speed · sessions not synced`
2. **Timer speed** — timer runs at `testSpeed` × real time (60× = 1 real second counts as 1 virtual minute)
3. **Date injection** — "+ Full day" button appears in the date navigator:
   - Reads the currently selected date from `#view-date`
   - Creates N sessions (N = goal sessions count) spaced 30 minutes apart starting at 9am local time
   - Each session duration = `goalThresholdSec()` (exactly meets the goal)
   - Start times use local time: `new Date(y, mo-1, dy, 9, i*30, 0).toISOString()`
   - All injected sessions have `test: true`
   - Toast: `Injected N sessions on YYYY-MM-DD — goal met`
4. **No sync** — test sessions are never sent to GitHub API
5. **Play button active on any date** — when test mode is on, viewing past/future dates doesn't lock the button
6. **Timer records on viewed date** — when in test mode and timer is stopped, session.date = `viewDateStr()` not `todayStr()`
7. **History shows "TEST" pill** on days with test sessions
8. **"Clear test sessions"** button removes all sessions where `s.test === true`

### Goal threshold:
```javascript
function goalThresholdSec() {
  return (goals.minutes || 0) * 60 + (goals.seconds || 0);
}
```

---

## SOUNDS (Web Audio API)

All sounds are synthesized — no audio files needed. AudioContext is created lazily on first user interaction. **CRITICAL: Always resume the AudioContext before playing** — Chrome suspends it when tab loses focus:

```javascript
let audioCtx = null;

function getAudio() {
  if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  if (audioCtx.state === 'suspended') audioCtx.resume();
  return audioCtx;
}
```

### Start sound (play button):
Rising guitar pluck — three triangle-wave notes (E2→B2→E3), staggered at 0ms, 120ms, 220ms, with slight pitch bend. Volume envelope: fast attack (10ms), slow decay (300ms+).

### Stop sound (stop button):
Resolved G major arpeggio descending (G4→D4→G3) using sine waves, staggered at 0ms, 80ms, 180ms. Softer, slower feel.

### Reminder sound (interval bell):
Two soft sine-wave bell tones — major third (C5→E5), staggered at 0ms and 180ms. Gentler than start/stop sounds. **Must be `async` function that `await ctx.resume()`** before scheduling notes.

### Reminder trigger logic (inside tickTimer):
```javascript
if (reminder.enabled && reminder.intervalMin > 0) {
  const intervalSec = reminder.intervalMin * 60;
  const due = Math.floor(vs / intervalSec);
  if (due > 0 && due > lastReminderAt / intervalSec) {
    lastReminderAt = due * intervalSec;
    if (audioCtx && audioCtx.state === 'suspended') audioCtx.resume();
    playReminderSound();
    vibratePhone();
  }
}
```

### Vibration:
```javascript
function vibratePhone() {
  try { if (navigator.vibrate) navigator.vibrate([200, 100, 200]); } catch {}
}
```

---

## THEME TOGGLE

Fifth nav button (after Settings). Shows sun icon labeled "Day" in night mode; moon icon labeled "Night" in day mode — the label/icon always indicates what you'll switch TO.

- Persisted in `localStorage('gp_theme')` as `'day'` or `'night'`
- Toggling adds/removes `body.day-mode` class
- Updates `<meta name="theme-color">` to `#f5f3ee` (day) or `#0d0d0f` (night)

---

## KEY BUSINESS LOGIC

### Goal met for a day:
```javascript
function goalMet(daySessions) {
  const minSec = goalThresholdSec();
  return daySessions.filter(s => s.durationSec >= minSec).length >= goals.sessions;
}
```

### Current streak:
Walk backwards from today. Count consecutive days where `dayMap[ds].met === true`. Stop at first gap. Today counts even if goal not yet met for the day (it's in progress).

### Date string (LOCAL time, not UTC):
```javascript
function dateStr(d) {
  return d.getFullYear() + '-' +
    String(d.getMonth()+1).padStart(2,'0') + '-' +
    String(d.getDate()).padStart(2,'0');
}
```
NEVER use `new Date('YYYY-MM-DD')` for display — it parses as UTC midnight and shifts the date in timezones west of UTC. Always use `new Date(y, mo-1, dy)` with split parts.

### Date label formatting:
```javascript
function formatDateLabel(str) {
  const [y, mo, dy] = str.split('-').map(Number);
  const d = new Date(y, mo-1, dy);  // local time construction
  if (str === todayStr()) return 'Today';
  if (str === yesterdayStr()) return 'Yesterday';
  return d.toLocaleDateString([], { weekday:'short', month:'short', day:'numeric' });
}
```

### Fetching sessions on load:
```javascript
const url = `https://raw.githubusercontent.com/${cfg.repo}/main/data/sessions.json?t=${Date.now()}`;
// Cache-busting via ?t= timestamp
// Filter: sessions = data.filter(s => s.id !== '__goals__' && !s.test)
// Preserve local test sessions: merge remote real + local test
```

---

## PWA REQUIREMENTS

### manifest.json:
```json
{
  "name": "Guitar Practice Tracker",
  "short_name": "Practice",
  "start_url": "/",
  "display": "standalone",
  "background_color": "#0d0d0f",
  "theme_color": "#0d0d0f",
  "icons": [
    { "src": "icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable" },
    { "src": "icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable" }
  ]
}
```

### sw.js (service worker):
- Cache strategy: network-only (empty-JSON fallback) for API/sessions.json, network-first with cache fallback for HTML pages, cache-first for other static assets
- Cache name: `guitar-practice-v2` (bump it whenever the strategy changes)
- Pre-cache: `/`, `/index.html`, `/manifest.json`
- On API failure: return empty `{}` JSON so app doesn't crash offline

### netlify.toml:
```toml
[build]
  publish = "."
  functions = "netlify/functions"

[[headers]]
  for = "/data/sessions.json"
  [headers.values]
    Access-Control-Allow-Origin = "*"
    Cache-Control = "no-cache"

[[headers]]
  for = "/index.html"
  [headers.values]
    Cache-Control = "no-cache"
```

---

## LOCALSTORAGE KEYS

| Key | Value | Description |
|-----|-------|-------------|
| `gp_goals` | `{"sessions":5,"minutes":10,"seconds":0}` | Daily goal config |
| `gp_cfg` | `{"netlify":"https://...","repo":"user/repo"}` | Connection config |
| `gp_theme` | `"day"` or `"night"` | Theme preference |
| `gp_test` | `{"enabled":true,"speed":60}` | Test mode config |
| `gp_reminder` | `{"enabled":true,"intervalMin":5}` | Reminder config |
| `gp_nickname` | `"Jimi"` | User's display name |
| `gp_runs` | `[{"id":"run_…","kind":"run","date":"2026-11-26","dur":312,"song":"…","bpm":90,"coach":{…}}]` | Song practice runs (also synced to sessions.json) |
| `gp_listen` | `{"latency":0.105,"muteGuitar":true}` | Timing coach: calibrated device delay (seconds) and mute option |
| `gp_strum` | `{"cells":"D - D U - U D U","chords":"G D Em Em","rtl":true,"click":true,"brush":"D"}` | Strum pattern, chords and options (the imported sheet pages and bar list live in IndexedDB `gp_sheet_db`) |
| `gp_metro` | `{"bpm":100,"beats":4,"denom":4,"group":"","accent":true,"sync":false,"volume":60}` | Metronome settings |

---

## EDGE CASES TO HANDLE

1. **No config yet** — app works fully offline/locally; syncing is optional
2. **GitHub API failure** — show toast "Saved locally — sync failed", session still added to local array
3. **Timer too short** — if `dur < 3` seconds virtual time, show "Too short — keep going!" and don't save
4. **AudioContext suspended** — always call `audioCtx.resume()` before scheduling Web Audio nodes; `playReminderSound` must be `async` and `await ctx.resume()`
5. **CSV download blocked** — use Blob + hidden `<a>` appended to `document.body`, not `data:` URI (causes `atob` errors in Chrome)
6. **Date timezone shift** — never use `new Date('YYYY-MM-DD')` (UTC parse); always construct with `new Date(y, mo-1, dy)` for display
7. **Slots grid overflow** — if user records more sessions than goal count, show all of them: `slotCount = Math.max(goals.sessions, todaySessions.length)`
8. **Bar chart heights** — use pixel heights in SVG, NOT `height: X%` on flex children (percentage heights don't work in flexbox)
9. **Test sessions not synced** — check `if (testMode) return` before any `apiSave()` call; also skip in `deleteSession` if `s.test === true`
10. **Injected sessions land on viewed date** — use `viewDateStr()` not `todayStr()` for both inject and timer stop in test mode

---

## DEPLOYMENT STEPS (for the README)

1. Create a **public** GitHub repo named `guitar-practice`
2. Push all files, creating `data/sessions.json` as `[]`
3. Go to github.com/settings/tokens → Fine-grained token → Contents: Read+Write on this repo
4. Deploy to Netlify: connect GitHub repo, auto-detects `netlify.toml`
5. In Netlify → Site config → Environment variables, add:
   - `GITHUB_TOKEN` = the token from step 3
   - `GITHUB_REPO` = `username/guitar-practice`
6. Trigger a redeploy so function picks up env vars
7. Open app → Settings → paste Netlify URL + repo name → Save config
8. On iPhone: Safari → Share → Add to Home Screen
9. On Android: Chrome menu → Add to Home Screen / Install App

---

## WHAT NOT TO DO

- Do NOT use any JS framework (no React, Vue, Svelte)
- Do NOT use percentage heights on flex children for bar charts — use SVG with explicit px heights
- Do NOT use `data:` URI for CSV downloads — use Blob + body-appended anchor
- Do NOT use `new Date('YYYY-MM-DD')` for display — it shifts dates in non-UTC timezones
- Do NOT sync test sessions to GitHub
- Do NOT call `audioCtx.start()` without first resuming the context
- Do NOT put the GitHub token in any client-side code — it must stay in Netlify env vars only

## 2026-11-29f — result card, read-only lane, chord check, accuracy by tempo
- **Result card (#pl-result):** when a run with the microphone ends, a card on the Play screen shows Timing (0–100), Chords %, strums heard, BPM, drift (rushing/dragging) and which wrong chords were heard. It stays until the next Start or the × button (the live score hides when the mic stops, so this is the persistent copy).
- **Stage lane is display-only** (`div.s-cell.ro`, no click). The pattern is edited only in the menu's Strum pattern section: brush pills + its own lane `#strum-edit-lane` (`renderEditLane`, called from `renderStrum`). Sheet bars keep their own strums.
- **Chord check (rough):** the mic graph has two channels into one ScriptProcessor(512, 2, 1) via a ChannelMerger: ch0 = 2×4 kHz high-pass for onsets, ch1 = raw signal into a 2 s ring buffer (`micRing`, `ringPush`, `ringSlice`, same clock as the onset times). Each matched strum whose event carries a chord (`lsExpect(t, bar, cell, chord)`, strum cells only) queues a check; `chordWork()` takes 8192 samples starting 30 ms after the onset, Hann + radix-2 FFT (`fftInPlace`), picks spectral peaks 70–2400 Hz, discounts peaks at 2×/4× (×0.7) and 3×/5× (×0.25) of a stronger lower peak (overtones), folds them into a 12-bin chroma (`chromaOf`). `judgeChord` compares the expected chord's template (its pitch classes from `chordNotes`, root weighted 1.3) with 24 major/minor triads; OK when expected ≥ best other − 0.04, otherwise `heard` = best other. Only runs when the app guitar is muted (`chordCheckOn`). Finalize waits 0.45 s instead of 0.15 s so the check lands first. Bars track `chk`, `chOk`, `wrong{}`; badge shows e.g. "Em?" with a pink outline when <50% of a bar's strums matched; `chordPct()` (≥3 checks) appears in the live score ("Bar · Timing · Chords"), the toast and the card; runs store `coach.chordPct` and `coach.chordN`.
- Offline test: strums built from real guitar note recordings (Em, Am, G, D, C, E, Dm, A; down and up) → right chord accepted 16/16, wrong chord accepted 0/112.
- **Stats → Songs:** "By tempo" has Timing and Chords columns; new "Accuracy by tempo" chart (`accuracyChart`): x = BPM, y = 0–100, blue line = average timing score, orange line = chord accuracy %.

## 2026-11-29g — import any file name, versions log as one song
- The file picker no longer filters by type (`accept` includes `*/*`): macOS greys out PDFs whose name carries invisible right-to-left characters after ".pdf" (common with Persian names). `importSheet` decides by content: first bytes `%PDF-` → PDF, otherwise image. Invisible direction marks are stripped from the tab name.
- `songName()` drops any "(…)" part of the sheet name, so dated versions of one sheet ("Song (29 Nov)") log under the same song. Tab labels keep the full name.

## 2026-11-29h/i — PDFs saved from iPad Safari, 6/8 strips
- pdf.js `getDocument` gets `cMapUrl: PDFJS_BASE + 'cmaps/'`, `cMapPacked: true`, `standardFontDataUrl`. PDFs saved from iOS Safari draw the arrows with an embedded Hiragino CID font (Adobe-Japan1, Identity-H); without the CMaps pdf.js drops those glyphs and the sheet shows no arrows.
- Chord labels may sit up to 3.5× their height away from the bar line (the label is placed over the cell where the chord starts).
- Strum strip finder: grey mask is opened (5×5 core, regrown 2 px) so the box's anti-aliased border no longer joins the grey cells into one blob; grey cells may repeat every 2, 3 or 4 cells (k). k = 3 (only the beats shaded) means compound time → n cells over 8 (e.g. 6/8). Unshaded end cells are counted up to the box border.
- 2026-11-29j: the CMaps are served from the app's own site (`/pdfjs/cmaps/`, copied from pdfjs-dist 3.11.174, 1.7 MB) instead of the CDN; file:// falls back to cdnjs.

## 2026-11-30a — simpler layout: Home, hover side panels, persistent bar marks
- **No bottom nav.** Screens: home, play, timer, metronome, analytics (Log merged in at the bottom; `showScreen('history')` maps to analytics), settings. `currentScreen`; body classes `on-home`, `on-play`.
- **Home** (`#screen-home`): Practice songs tile (full width; lists open sheet tabs as buttons → `openSongTab(id)`, plus "+ Import a sheet"), then Metronome, Analytics, Timer tiles. Startup shows Home, or the Play screen when a sheet tab was open. Closing the last tab returns Home. Importing from anywhere switches to Play.
- **☰ (top-left everywhere)** opens the drawer, now at body level (z 73): Account (sync status, Sync now), Settings (link to full Settings, Day/night, app version), then — only on Play (`.dr-play`) — "This song": tempo, timing coach, playback, on-screen, this sheet, strum pattern. Non-play screens have a sticky `.app-top` (☰, title, home button).
- **Left rail** (`#rail`, hidden on Home): Home, Songs, Timer, Metronome, Analytics, running-session mini readout, Pin. Opens while the pointer is over the left edge strip (`#edge-l`) or the rail; on touch the edge tab toggles it; a tap elsewhere closes it. Pinned (`ui.railPin`, localStorage `gp_ui`, ≥900 px only) it takes its own space (`main` margin / `.screen-play` left).
- **Right panel** (`#perf`, Play only, below the Play top bar via `--pl-top-h`): same hover/tap/pin behaviour (`ui.perfPin`). `renderPerf()` for `songName()`: last run (timing, chords %, drift) and "Work on these bars" (worst bars by score + chord ratio; shows delay in ms and the chord heard; tap → `jumpToBar(i)` sets the start bar), time on the song (today, total, runs, days), By tempo table (runs, time, timing, chords) and `accuracyChart`. Refreshed on open, tab change, run saved, run finished.
- **Bar marks stay until the next Start:** `lsFinish` → `keepMarks()` stores `lastMarks {tab, bpm, bars}`; `renderSheet` calls `restoreMarks()` (live `lsBars` while playing, else `lastMarks` for the same tab); `lsReset` (Start) clears. Badges now show the delay, e.g. "58 · 31ms late · Em?".

## 2026-12-02a — rows that are only tablature
- `findTabOnlyBars(id, chordBars, page, rtl, n)`: finds every 6-line staff on the page (lines ≥45% dark across the systems' width, evenly spaced). A staff starting within 6 label heights below a chord row belongs to that row (read by `readBarDetails`, whose search now stops at 8 label heights). Any other staff is a tab-only row: bar lines = columns dark over the whole staff; each segment becomes a bar `{chord: 'tab', tabOnly: true, cells: all rests, notes}`, read right-to-left when the sheet is RTL. Bars of the page are merged top-to-bottom (stable sort on row y), so playback starts at the first bar of the sheet even when it is tab only.
- Fret digits: `readStaffNotes()` (shared). Thin stubs above/below a digit (staff-line remnants) are trimmed before matching; flat-topped 3 vs 5 decided by a stroke on the left under the top bar; 5 vs 7 by the width of the bottom rows.

## 2026-12-02b — pitch check for tab notes, practise a range of bars
- **Notes are checked too.** `lsExpect(t, bar, cell, chord, notes)`: tab-note cells (no strum) carry their MIDI notes. After the onset, `chordWork` runs `judgeNotes(post, pre, midis)`: chroma of 8192 samples from 30 ms after the onset, minus 0.6× the chroma of the 4096 samples just before it (so the new note stands out from the ones still ringing; skipped when the same note repeats). OK when an expected pitch class is ≥ 0.85× the strongest. Offline test with real guitar notes in riffs (notes ringing on, 0.25 s apart): right note 33/33, wrong note (±1, −2, +5, +7 semitones) accepted 5/132, mostly the previous note still ringing. Same counters as chords (`chk`, `chOk`, `wrong`), so every "Chords" label became **Pitch** (chords + notes); stored as `coach.chordPct`.
- **Practise a range:** "Bars" button in the Play top bar (`loopButton`). Tap the first bar, then the last; tapping the same bar twice selects its whole line (`rowOf`). `loopRange {a, b}` (per sheet tab in localStorage `gp_loops`, restored by `loopLoad` in `openTab`); blue `.sheet-loop` overlays; the button shows "Bars 1–4 ×" (× clears). `strumTick` calls `loopWrap()` first: past bar b → back to bar a, so the scores for repeated bars accumulate. Start begins at a. Tapping a bar outside the range clears it.
- 2026-12-02c: the Bars button shows whenever a sheet is open (a toast explains when its bars weren't read) and resets after a new import.
- Deploys: netlify.toml `ignore` = git diff against $CACHED_COMMIT_REF excluding data/ (log saves no longer carry [skip netlify], which made Netlify skip app updates pushed seconds earlier).

## 2026-12-03a — hosted on GitHub Pages; the log syncs straight to GitHub
- Netlify's free plan ran out of production-deploy credits (15 per deploy, ~20 a month), so the app moved to **GitHub Pages** (repo yasseralizadeh/GuitarTracker, branch main, root) at https://yasseralizadeh.github.io/GuitarTracker/. All paths are relative (manifest, `sw.js`, `pdfjs/cmaps/` via `new URL(…, location.href)`); `sw.js` v3 leaves cross-origin requests alone.
- **No server.** The browser reads/writes `data/sessions.json` on the repo's **`log` branch** through the GitHub contents API (`ghRead`, `ghApply` = the old function's save / save_many / delete / update_goals, `apiSave` PUT with sha and retry on 409/422; UTF-8 safe base64). A separate branch so log saves never rebuild Pages. Reading needs no token (public repo); saving needs a fine-grained token (Contents: read & write, this repo only) stored per device in `cfg.token` (Settings → "GitHub token"). "Copy setup link" gives `…/GuitarTracker/#gh=TOKEN`; opening it once stores the token and strips it from the address bar.
- During the move, `ghLoadLog` also reads `main`'s old file and adds entries the old Netlify app saved there after `GH_MIGRATED` (2026-12-03T06:00Z).
- The Netlify function and netlify.toml stay in the repo but are no longer used.

## 2026-12-03b — sheets with stroke marks (V ⊓), finger letters (p i m a) and red tab
- Newer chord-sheet PDFs draw strokes as **⊓ (down) / V (up)** in blue, optional finger letters **p i m a** under them, tab digits in **red**, and each block (tab, strokes, fingers, lyrics) is optional per sheet.
- On import the PDF's **text layer** is kept per page (`pageTextItems` → `sheetTexts`, saved in the sheet record as `text`). When a page has ≥4 V/⊓ glyphs (`textModeFor`), bars are read from it (`readBarsFromText`): each bar's system = vertical extent of its bar line (`barSystem`); strokes and fingers inside it (above the chord name) → cells (`cellsFromText`; a glyph drawn twice = bold = accent); a 6-line staff inside the system (`findStaffIn`) + text digits → notes (`notesFromText`, string from the digit's height). The pattern box at the top is read the same way. Sheets with arrows keep the pixel reader (identical results on the two older sheets).
- A tab line without chord names is always its own bars ("tab"), played before the row under it, even when it sits right on top of that row (2026-12-03c, per Yasser: the tab line is a separate melody; the row below has its own chords and fingerpicking).
- Cell tokens now carry a finger: `D`, `U!`, `Dp!`, `Ui`, `-m` (`strumParse`/`strumString`). Playback (`strumTick`): a stroke without a finger = strum; tab notes in a cell = play those notes exactly; a finger without tab = that finger's note of the chord (`fingerNote`: p = bass, i/m/a = the chord's notes on strings 3/2/1). The timing/pitch coach expects the plucked notes for finger cells.
- The Play-screen lane shows, per cell of the current bar, the tab note(s) with the finger letter, or the finger letter with a small stroke arrow, or the strum arrow.
- 2026-12-03d: when the pattern box has finger letters, bars that only show stroke marks take the pattern's fingers (slot by slot), so they are fingerpicked and the lane shows p i m a while playing.
- 2026-12-03e: the same fallback also runs at play time in `barPlan`, so sheets imported earlier get it without importing again.
- 2026-12-03f: lane for melody (tab) cells shows fret + string and the pick direction, ⊓ down / V up, alternating from the bar's first note unless the sheet marks the stroke; no finger letters there. When stopped, the lane shows the bar playback starts from (`sheetStartBar`), refreshed when a bar is tapped or picked.

## 2026-12-03g — Keep best (automatic best-take recordings)
- **● Best** button next to the mic (`toggleKeepBest`, localStorage `gp_keepbest`). Turning it on also turns on "mute the app guitar" and the mic. While a take is recorded the metronome clicks are silent (`recWanted()`); the count-in still clicks and is not recorded (the recorder is armed at Start and starts on the first bar's audio time: `recArm` → `recStartAt`).
- `MediaRecorder` on the mic stream (webm/opus or mp4/aac, 64 kb/s). At Stop, `lsFinish` → `recFinish`: score = round((timing `songScore()` + pitch `chordPct()`) / 2). A take is for the **whole song** only if every bar with something to play (`barHasEvents`) was heard; with a Bars range on it is for **that range** (key `song|a-b`); otherwise it's discarded with a toast. Tempo must not change during the take.
- `recBetter(new, best)`: faster tempo wins if score ≥ best − 5; slower must beat best by more than 5; same tempo needs a higher score. Worse takes are discarded silently except for a toast.
- Storage: GitHub branch **`recordings`**: `recordings/index.json` (key → {song, range, score, timing, pitch, bpm, date, dur, mime, file, sha, size}) + one audio file per key. Each save builds a new tree and a parentless commit and force-moves the branch (Git Data API), so replaced takes leave no history. A new best is first kept on the device (IndexedDB `recLocal`) and uploaded by `recUploadPending` (also retried 4 s after app start); another device's better take wins.
- Analytics → "Recordings · best takes": one row per song / section with score, timing, pitch, BPM, length, date, ▶ Play (fetches the blob via the git blobs API) and ⬇ download.
- 2026-12-03h: melody pick direction per cell = the bar's own stroke mark, else the pattern box at the top (slot by slot), else alternate.
- 2026-12-03i: **Metronome in my headphones while recording** (`listen.recClick`, Timing coach) keeps the click during ● Best takes. **Microphone** chooser (`listen.micId`, `fillMicList`); automatic = the device's own mic when the default input is Bluetooth/AirPods (`pickMicId`), so AirPods stay in high-quality playback mode. **Best ever** (`personalBests(song)`: highest timing score, highest pitch %, closest average distance to the beat, each with its BPM, plus the best recorded take) shows in the result card after each run (with "new best timing/pitch!") and in the right-hand panel.
- 2026-12-03j: while recording, the click also keeps playing when the default audio output is headphones/AirPods (`checkHeadphones` at Start and on devicechange; Chrome reports output names, Safari doesn't → use the switch). With the app guitar muted the beat click plays at full level instead of half.
- 2026-12-03k: range picking wording says any order; a tap where two bars overlap picks the one whose middle is closest.
- 2026-12-03l: **Per-song tempo**: `songTempo` (localStorage `gp_songtempo`, keyed by song name) saved whenever the tempo changes on the Play screen, restored in `openTab`. **Speed up when I play it well** (☰ Tempo, `gp_autofaster`, on by default): after a run that covered the whole song or the whole Bars range (`runCoverage`) with timing ≥ 90 and pitch ≥ 90, the tempo goes up 5 BPM (`maybeSpeedUp`, toast).
- 2026-12-04a: best takes get a **Share** button (Web Share with the audio file and a message: song, range, BPM, timing, pitch, overall, date; where there's no share sheet it downloads and copies that text). Downloaded/shared files are named e.g. "جمعه – 90 BPM – timing 88, pitch 84% – Dec 3, 2026.webm".
- 2026-12-04b: Share/Download convert the take to **MP3** (128 kb/s mono) in the browser: decode with Web Audio, encode with LAME (lamejs 1.2.1, LGPL, self-hosted as `vendor/lame.min.js` with `vendor/LAME-LICENSE.txt`; lame.sourceforge.net), so it plays in WhatsApp and on any phone. Falls back to the original file if conversion fails.
- 2026-12-04c: tapping the blue Bars button (range set) clears the range; tap again to pick a new one.
- 2026-12-04d: bar badges show only the score; three colours: green = on time (average within ±30 ms), red = early (rushing) or not heard, blue = late (dragging). No text on the badge (details in its tooltip and the right panel); a pink outline still marks a bar whose chord/notes sounded wrong. The drawer's bar map and key use the same three colours.
- 2026-12-04e: not-heard bars are grey again (red = early only).
- 2026-12-04f: sheet badges are a tiny **tuner**: three bars (red early | green on time | blue late), the one that applies tall and bright, then the bar's average offset in ms (−60 early, +85 late, 12 on time, — not heard). On-time window adjustable: ☰ Timing coach → On time means within ±20/30/50 ms (`listen.goodMs` → `LS_GOOD`, default 30). Overall scores (result card, Keep best, speed-up) still use the 0–100 timing score.
- 2026-12-04g: **Calibration** has two modes. *Automatic* (speaker): plays 8 short noise bursts and times them with the same strum detector the coach uses (speaker → room → mic), nothing to play. *Play along* (headphones): 4-click count-in (shown 1-2-3-4), then 12 clicks at 70 BPM with a pulsing circle; the first 2 are dropped, the strum nearest each click is used; median = delay. In a simulated room both modes gave the same delay (112–113 ms). The dialog lives at page level so it opens from any screen.
- 2026-12-04h: play-along calibration removed from the dialog (per Yasser: his own timing habits would be measured as delay). Calibrate = automatic only, with the speaker. (`runCalModal`/`calibrateListen` remain in the code, unused.)
- 2026-12-04i: **Using AirPods** (☰ Timing coach): `listen.bt` auto/on/off + `listen.btMs` (default 180 ms, ±10 steps). `lsLatency()` = calibrated delay + btMs when `btOn()` (on, or auto and `headphonesOut` detected — Chrome reports output names; Safari doesn't, so pick Always there). Used for matching strums to beats.

## 2026-12-04j — performance panel rebuilt; one "got it" rule
- **One rule** (`passesRule(absMs, heard, total, pitch)`): average distance from the beat ≤ the on-time window (`listen.goodMs`, default 30 ms), ≥ 80% of strums heard, pitch ≥ 90%. Used for the automatic +5 BPM (`maybeSpeedUp`, after a full song or full Bars range) and the tempo ladder. Runs now store `full` (covered every bar) and `range`.
- **Right panel** (`renderPerf`): (1) today (or the latest day) vs the previous day: timing in ms (lower = better) and pitch %, with ▲/▼ and the change; (2) **Progress by day** (`dayCharts`, last 14 days): three small line charts on the same days: tempo (top BPM that day), timing (ms off, weighted by strums heard, drawn so up = tighter), pitch % (weighted by checks); (3) **Tempo ladder**: tempos practised (up to 5) + the next (+5), ✓ when a full run there passed the rule, "now" = current tempo; (4) **Fix these next**: the 3 worst bars of the last run (not heard, wrong chord/notes, or ms early/late), tap to start there. The By-tempo table, Best ever block and 0–100 numbers are gone from the panel.
- 2026-12-04k: **Repeat marks** "×2"/"×3" beside a line (`markRepeats`, per page after the bars are merged): from the text layer ("×2", "x2", or "×" + digit) or from pixels: in the margin just outside the line's first/last bar line, a digit (digit templates + the flat-top 3/5 rule) with a smaller "×" right next to it, either side (RTL sheets draw "2×"). Bars get `row` (page:line) and `rep`. `buildPlayOrder()` → `playOrder` (sheet bar indexes in play order, a ×N line N times); `sbi(k)` maps a play-step bar to its sheet bar, `stepOf(i)` / `lastStepOf(i, from)` go back. Every place that turned a step into a sheet bar (`% sheetBars.length`, chords, plan, follow highlight, marks, coverage, panel, Bars range wrap) uses them. Tuner badge: the two dim bars are taller and more visible (opacity .7), the active one has a light outline.
- 2026-12-04l: in right-to-left sheets the tuner badge's bars run right-to-left (early on the right, late on the left). The result card says when an AirPods amount was added.
- 2026-12-04m: the follow-scroll only looks ahead to the next page when the next played bar is really further on (not a repeat of the same line, nor the song starting over).
- 2026-12-04n: sheets imported before repeat marks were read get them found once when opened (`findRepeatsLater`: re-reads the stored page images + text, saves bars with `row`/`rep`, toast).
- 2026-12-04o: the right panel has a **Best take** section again (`renderPerfTakes`: this song's kept takes, whole song first, with ▶ and Share).
- 2026-12-05a: tapping a bar maps the sheet bar to its played step (`stepOf`) for the start position, highlight and lane; before, with a repeated line earlier in the song, a tap landed that many bars too early (e.g. on the line above).
- 2026-12-05b: timing is milliseconds everywhere the player sees it: result card (average distance from the beat, with a one-line explanation; best ever = tightest run with ≥80% heard), the live line (this bar ±ms, run average ms), takes (stored `ms`; list, toasts, share text and file name). The 0–100 score remains only inside Keep best's ranking.
- 2026-12-05c: Download/Share prepare the MP3 once (`recReady` cache). Because browsers (Safari especially) only allow a download or the share sheet right after a tap, a small bar with a real **Save MP3** link appears after preparing; Share says "MP3 ready: tap Share again" when the share sheet refused.

## 2026-12-06a — Keep best per tempo
- Best takes are keyed song|range|bpm: each tempo keeps its own best (higher score wins at the same tempo); takes at different tempos never replace each other.
- Old song|range keys are re-keyed by their bpm on load (index and local), so existing takes stay.
- Performance panel lists up to 10 takes for the song (range, then fastest first) with BPM, ms and pitch; Analytics list sorted song → range → BPM desc.

## 2026-12-10a — Mic start on iPad + real error in calibration
- startMic asks getUserMedia first (before awaits, so the tap still counts on iPad Safari), with fallback to {audio:true}; a chosen mic is switched to afterwards. Graph setup moved to startMicGraph; the stream is stopped if setup fails.
- toggleListen stores micErr; micErrText(err) explains NotAllowed / NotReadable (busy) / NotFound; the calibration "Let's try again" box shows it.

## 2026-12-10b — Best take: pitch decides inside a timing window
- listen.bestMs (30/50/80/100, default 50; Settings → Timing coach "Best take: timing is good enough within").
- recBetter: both takes ≤ window → higher pitch wins (tie → lower ms); one inside → it wins; both outside → lower ms wins (tie → pitch). Old takes without ms fall back to score.
- "Not kept" toast explains which case applied (recWhy).

## 2026-12-10c — Whole song stops at the end
- strumTick: with no Bars range and a followed sheet, once the play step passes the last step (playOrder length, or bar count) it stops scheduling and calls stopMusic(false) ~0.6 s after the last bar ends (songEndAt guard; reset in startMetronome). A Bars range still loops.

## 2026-12-10d — Clean tempo over time (performance panel)
- cleanTempoChart(): SVG on calendar days since the song's first mic run; every run a dot at its BPM (filled = clean: absMs ≤ listen.bestMs, chordPct ≥ 75, heard ≥ 80% of total; hollow otherwise); line = fastest clean BPM per day; dashed target line.
- Song picker (perfSong; null = open song; reset when a song is opened), per-song target in gp_songtarget (Set / −5 / +5 / ×), "Since <date> · N days, M runs", date labels (all practice days if ≤7, else 5 spread), "N BPM to go".
- Shown in renderPerf after the today cards (also when the open song has no runs yet).

## 2026-12-10e — Clean tempo chart follows the open song only
- Removed the song picker (perfSong / pickPerfSong). The chart and its target are always for the sheet open in the tab; switch tabs to see another song.

## 2026-12-10f — Take playback shows its length
- MediaRecorder WebM has no duration (player shows Infinity, starts at the end, can't seek). recPlay now plays recPlayableBlob(key): WebM decoded and re-encoded as mono 16-bit WAV (wavOf), cached in recPlayable (cleared when a take is replaced). MP4/MP3/WAV play as they are.

## 2026-12-10g — ☰ is just the menu; Song settings button; Consistency screen
- Drawer modes: openDrawer() shows Account + Settings only; openDrawer('song') (new "Song" button on the Play top bar, before Best) shows only the "This song" sections (tempo, timing coach, playback, on screen, this sheet, strum pattern), header "This song".
- Rail gets "Consistency" → screen-consistency, renderConsistency(): stat cards (current streak of days with any practice, days practised in 30, sessions in 30 + per practice day, time in 30 + per day, best streak); last-30-days bars (minutes, session count on top, dashed daily target, brighter when target met); 26-week heatmap (4 blue levels relative to the daily target, today outlined). Sessions = practiceSessions() of each day's plays.

## 2026-12-10h — One Analytics screen; ☰ opens the sections rail; ⚙ opens Settings
- Analytics and Consistency merged into Analytics (Consistency screen/rail item removed; 'consistency' maps to analytics). Layout: title + range pills (1W/2W/1M/3M = logRange) → stat cards for the range (renderAnalyticsTop: current/best streak, days practised N/W, sessions + per practice day, time + per practice day; sessions = practiceSessions per day) → "Every day" stacked-by-song bars (renderHistory; width follows the card, session count on top of each bar, daily target control) → selected day detail → 6-month heatmap (tap a day selects it) → Songs (top BPM shown large on the right) → Best takes → Export CSV.
- Old bar chart / stat grid / 91-day calendar removed from the page (their functions remain but are unused).
- Top bars: the left ☰ toggles the sections rail (Home, Songs, Timer, Metronome, Analytics, Pin), on every screen including Home; a gear at the far right opens the drawer as Settings (Account + Settings). The drawer now slides in from the right; Song settings still open from the "Song" button.
- Pinned rail now also applies on Home.

## 2026-12-13a — Strumming patterns on the Metronome screen
- New card under the metronome: "Strum a pattern with the metronome" switch, an editable lane (brushes ↓ ↑ · Accent p i m a; −/+ cells), a chords field (default G), "Use in my open song" / "Copy from my open song", and "Popular patterns": MP_LIB grouped by signature (4/4, 3/4, 6/8, 12/8, 2/4, 5/4, 7/8, 9/8) with genre, name, pattern (accents in colour) and a one-line tip. Tapping one sets the metronome signature (setSignature(..., true), leaving the song's pattern alone) and loads it.
- Practice pattern state `mpat` (gp_mpat) is separate from the song's `strum`. toggleMetronome with mpat.on → mpBegin(): the song's cells/chords are put aside in mpatSwap and strum plays mpat; stopMetronome → mpEnd() restores them. While swapped: strumSave is skipped, sheetFollowOk() is false, no run is logged and no take is recorded; flashStrum highlights the metronome lane cell.

## 2026-12-13b — Metronome player: Listen / Practice, guitar voices, pattern next to the beat
- Layout: a player card (guitar voice pills, ▶ Listen, Practice/Start, beat dots, BPM, the pattern lane with the current chord, "Strumming pattern" switch) that sticks under the top bar; then the time-signature/volume card; then the pattern editor (brushes, cells, chords, use/copy) and Popular patterns. ≥980 px: two columns, left (player + settings) sticky, right = editor + library; <980 px: one column, player sticky.
- Pattern switch is on by default (mpat.on defaults true); off hides the lane and the editor/library (body.mp-off) and Start is a plain metronome.
- ▶ Listen = toggleMetronome(true): the app strums the pattern (mpListen true). Practice = toggleMetronome(false): clicks + highlighted lane, guitar silent (strumTick silent when mpatSwap && !mpListen). Pressing the other button switches modes.
- Guitar voices (gtrTone, gp_gtrtone, used everywhere incl. the Play screen): classical (nylon: smoothed pluck, dark loop filter, wood body EQ), acoustic (steel: brighter pluck and loop, longer ring, body + air shelf), electric (bright, long sustain, pickup peak, tanh drive, cab low-pass). ksBuffer cached per voice+note; getGuitarBus rebuilds when the voice changes.

## 2026-12-13c — Practice pattern refits when the time signature changes
- Bug: choosing 6/8 with the signature buttons kept the 8-cell 4/4 practice pattern; 8 cells over 6 clicks only line up on beats 1 and 4, so the other clicks and dots were skipped.
- mpFit(oldBeats), called from setSignature (user changes) and before Practice/Listen starts: a library pattern is replaced by the first library pattern of the new signature; a custom pattern is resized to keep its cells per click. While a practice pattern plays, the song's pattern is not refitted. The lane note warns when the cell count doesn't divide into the clicks.

## 2026-12-13d — My patterns
- Name field + "Save to my patterns" in the pattern editor: saves the current lane under the current signature to gp_mpmine (same name + signature overwrites; no name → "My 6/8 pattern N"). Saved patterns are listed first in Popular patterns for their signature (dashed border, "My pattern", × to remove); tapping one loads it like a library pattern. mpAll() = mine + MP_LIB.
- mpFit keeps the note length per cell when resizing a custom pattern (cells per click × oldDen / newDen): 2 per quarter in 4/4 → 1 per eighth in 6/8. The default practice pattern is marked as the library "Old faithful".

## 2026-12-13e — Musical names instead of "cells"
- stepNote/stepWords name a pattern step by its note value from steps per bar, beats and the denominator: 8 in 4/4 = "8 eighths, 2 eighth notes per click"; 6 in 6/8 = "6 eighths, 1 eighth note per click"; 16 = sixteenths; 12 in 4/4 = eighth-note triplets; uneven = "N steps … some clicks are skipped".
- UI text says "steps" (Metronome editor counter and note, Song settings "Steps per bar", sheet "Steps"). Internal names (cells) unchanged.

## 2026-12-13f — Making a pattern: three numbered steps, tap to change
- Pattern editor card now opens with 1) "+ New empty pattern" (mpNew: a bar of rests, 2 eighths per click in n/4, 1 per click in n/8) or start from any library pattern; 2) tap each step in the player lane — default brush 'C' cycles ↓ → ↑ → rest (lane cells dashed while stopped); Length −/+ in eighths etc.; accents and fingers are under a "Accents and fingers" disclosure with "Tap to change" to go back; 3) name + Save.

## 2026-12-14a — Calibrate is easy to find
- ⚙ Settings drawer gets a "Microphone timing" section: calibration status (.cal-line) + Calibrate.
- Song settings → Timing coach: status + Calibrate now sit right under "Listen while playing" and show even when listening is off (before, they were inside the hidden listen body). renderListen fills every .cal-line.

## 2026-12-14b — Bars range: count-in shows the range's first bar
- playBegin clamps sheetStartBar to loopRange.a before highlighting, so the count-in highlight and the bottom lane show the first bar of the range (in reading order, also for right-to-left sheets). stopMetronome keeps sheetStartBar at loopRange.a (not 0) when a range is set. Before, a second Start after Stop showed the count-in on the song's first bar and then jumped into the range.

## 2026-12-15a — ⇅ down-up in one step
- New stroke value k = 'DU' (and 'UD'): token "DU" / "DU!" in strumParse/strumString. strumTick plays the first stroke on the step and the second half a step later (strumStepSeconds()/2; accent only on the first); the timing coach expects the first.
- Shown as ⇅ (strumSvg draws a down and an up arrow side by side; MP_GLYPH; play-lane finger direction). Metronome editor tap cycles ↓ → ↑ → ⇅ → ·; Song settings brushes get "⇅ Down-up".
- Sheet text reader: ⇅ / ⇵ / ↕ / "↑↓" glyphs, or an ↑ and a ↓ in the same step, become DU; heavy arrows (⬇ ⇓ … ⬆ ⇑ …) = accented D/U; arrows now also switch on text mode.

## 2026-12-15b — Arrow bars are strummed, not picked
- cellsFromText flags cells.arrows when the strip uses ↓ ↑ ⇅ (or heavy arrows); the bar gets b.arrows. Such bars no longer receive the top pattern's p i m a (neither at import in applySheetAnalysis nor at play time in barPlan), so ⇅ plays two strums instead of one plucked string. ⊓ / V bars still take the pattern's fingers (picking direction).
- Sheets with arrow glyphs in their text layer that were read before this are read once more on open (tab flag readV3).

## 2026-12-16a — Arrow bars: lane and sound never show/play fingers
- barPlan: a bar with b.arrows, or any ⇅ (two-letter k) step, is treated as strummed: its cells are stripped of finger letters (also undoing fingers an older read baked in), and the pattern's p i m a are not carried in. renderLane and playback both use barPlan, so the bottom lane matches the bar.
- Re-read once on open (tab flag readV4) for sheets with arrow glyphs in the text layer or ⇅ in stored bars.

## 2026-12-24a — Sing mode, last take + Save, optional video
- Play top bar: "Sing" (singMode, gp_sing), a camera button shown when Sing is on (singVideo, gp_singvideo), and "Save take" (shown when the last sung take of the open song isn't saved yet). recWanted = (keepBest || singMode) && mic on && guitar muted && following a sheet; toggling Sing turns the mic on/mutes the app guitar like Best.
- Recording uses the raw mic stream (no echo cancelling / noise suppression / AGC; pickMicId avoids Bluetooth mics, so the click in AirPods isn't recorded). Sung audio 128 kb/s (others 64). With video: front camera started at Start (camStart, 640×360 @24 fps, no preview), combined with the mic's audio track; recMimeVideo prefers MP4 (H.264/AAC) then WebM; 450 kb/s video + 128 kb/s audio (~4 MB/min). Camera stopped when the recorder stops or at Stop.
- recFinish: every sung take ≥5 s is held as lastTake (IndexedDB 'recLast'), whatever its score or coverage; sung full/range takes also go through keep-best in their own category. saveLastTake() stores it as a permanent entry (take.saved timestamp) and uploads it. recKey = song|range|bpm[|sing][|saved-ts]. Video takes upload as .mp4/.webm, play in a <video> (WebM length fixed by a seek to the end), share/download as the video file (no MP3). Take lists show "· singing · video · saved · part".
- Runs record sing: true. Sung runs are left out of the tempo ladder (maybeSpeedUp), personal bests, the day charts and the clean-tempo chart. Performance panel "Singing vs playing only": timing ms, pitch %, heard %, runs — only at tempos played both ways in the last 30 days (singCompare).

## 2026-12-24b — Bar marks no longer cover the lyrics
- Sheet marks (.sheet-mark.v2) now span the bar's box: a 4 px coloured line along the bottom of the bar (green on time / red early / blue late / grey not heard; pink ring if the chord sounded wrong), and the tuner badge (three bars + ms) small and semi-transparent at the bar's end corner (left on right-to-left sheets), at the chord-row height (top 46%).
- While playing (body.is-playing, set in start/stopMetronome) only the line shows; the badges fade in when you stop, for studying.

## 2026-12-24c — Numbered sheet versions are one song
- canonSong(name): strips direction marks, anything in ( ) / （ ） / [ ], and a trailing version number (0-9, ۰-۹, ٠-٩, optionally after v / ver / version / نسخه / # / - / _), up to twice; a name that is only a number stays. songName() uses it, so "جمعه ۷", "جمعه ۱۱", "جمعه (11)", "Song (29 Nov)" log as one song.
- canonRuns() on load and after merging runs from GitHub: runs under a version name are renamed to the song name and marked unsynced so the shared log is updated. Takes are matched by canonSong(take.song). Remembered tempo (gp_songtempo) and targets (gp_songtarget) are re-keyed the same way (higher value wins).

## 2026-12-24d — Bracketed version protects a title's own number
- canonSong: if the name has a bracketed part, only the brackets are removed and a trailing number is kept as part of the title ("Summer of 69 (2)" → "Summer of 69", "1979 (3)" → "1979"). Without brackets a trailing number is still a version ("جمعه ۱۱" → "جمعه").

## 2026-12-24e — Saved takes at the top
- Take lists (performance panel and Analytics) are ordered by takeOrder: Saved (newest first) → Best with singing → Best playing only, with small group headings in the panel (up to 20 takes). Analytics groups songs by canonSong.

## 2026-12-24f — Takes newest first
- takeOrder sorts by recording date, newest first (no group headings); the panel shows date and time; tags (singing · video · saved · part) remain. Analytics: songs A–Z, takes newest first within each.

## 2026-12-24g — Melody (tab-only) lines in the middle of a page
- findTabOnlyBars: when the sheet's rows are known (text-mode systems from the stroke strip), a staff is "claimed" by a chord row only if it lies inside that row's system; a staff outside every row is always its own melody bars. The older rule (staff within ~6 chord-name heights under a chord row = that row's tab) is used only when no systems are known. Before, a melody line right under a lyric row was swallowed and never played.
- Tested by inserting a copy of the top melody line between two rows of the Jome page: found as 4 tab bars in reading order with their notes.

## 2026-12-25a/b — Video takes: upload fix, repair, playback
- Bug: blobToB64 split the data URL at the first comma, but video MIME types contain one ("video/mp4;codecs=avc1,opus"), so every video take was uploaded as ~9 bytes and the good local copy was then removed. Now it takes what follows ";base64,".
- recRepairVideos() (6 s after start, once per last take): finds tiny files on the recordings branch; if one is the last sung take still kept on this device (recLast), it is queued again (take.repair) and uploaded. Saved and repair takes skip the "another device kept a better one" check.
- recMimeVideo: Safari records MP4, other browsers WebM. Video player: if the length is unknown it seeks to the end once and falls back to playing from 0 after 1.5 s. Take rows show the take's length (m:ss).

## 2026-12-25c — New sheets start clean; printed time signature; × muted strum
- Bug: when the pattern box wasn't found (no shaded strip, e.g. a bordered box "× ↓ ↑ ↓"), the previous song's time signature, pattern and step count stayed, and the bars were even read with the old step count.
- sigFromText(T): joins page-1 text on each line (top 40%), Persian/Arabic digits → Western, finds n/d (d ∈ 2,4,8,16; a date like 12/24/26 is ignored). analyzeSheet: nCells = strip.n, else stepsForSig(printed sig) (eighths: 2 per beat in n/4, 1 per beat in n/8), never the old pattern length; returns sigT.
- applySheetAnalysis resets strumStep, sheetStartBar, byLen and the Bars range; with no strip it sets the printed signature and takes the first bar's strokes as the pattern; with a strip, a printed signature that fits the strip wins.
- × (also ✕ ✖ ⨯) = k 'X', a muted strum: chuckSound (60 ms band-passed noise + a short low thump) through the guitar bus; shown as ×; Metronome tap cycle ↓ ↑ ⇅ × ·; Song brush "× Muted"; arrow bars include ×.

## 2026-12-25d — Songs you've only sung still show a trend; one row per take
- renderPerf and cleanTempoChart: playing-only runs drive the charts; if a song has no playing-only runs yet, its sung runs are used, with a note ("All runs of this song so far were sung…"). The wrong "No runs with the microphone on" message no longer appears when sung runs exist.
- Take lists hide a best-take entry when a saved take of the same recording (same date) exists, so each recording shows once.

## 2026-12-26a — Accounts on affectionatealien.ai/guitar-tracker (server/API.md)
- SERVER_MODE when the page path contains /guitar-tracker/ (or localStorage gp_server = '1' for testing). The GitHub Pages copy is unchanged.
- In server mode: no GitHub token or GitHub calls for the log or recordings (cfg cleared; recLoadIndex returns {}; takes stay on the device). The log goes through srv(): GET api/entries (fetchSessions), apiSave → srvSave (PUT entries/{id}, POST entries/bulk in chunks, DELETE with updated_at, goal as entry __goals__). Ids outside [A-Za-z0-9._:-]{1,64} are mapped by srvId. A new account doesn't push the default goal.
- acctCheck() before the log loads: GET api/me. 401 → sign-in screen (Google via api/auth/google?next=, or email link via POST api/auth/email); 402 / allowed false → Subscribe screen (checkout, Download my data, Sign out); 503 → not available yet; offline → last known account from gp_acct. ?paid=1 polls api/me for 30 s; ?signin=failed and ?subscribe=cancelled shown and removed from the address. A different user on the same device clears local data first (gp_acct_uid).
- Account section in Settings and the ☰ drawer: status (trial days left, subscribed, grace, owner), Subscribe or Manage subscription (portal), owner-only "Bring in my GitHub log" (reads the public log, POST entries/bulk, compares counts), Download my data (api/account/export), Sign out (POST api/auth/logout, clears gp_* except theme and the gp_sheet_db IndexedDB, reloads), Delete account (type DELETE; DELETE api/account). Trial/grace banner on Home.
- sw.js (cache v4) never handles /api/ requests. icon-192.png and icon-512.png added (gold pick with an eighth note), plus apple-touch-icon.
