# Skydive video breakdown → what bemtevi should build now

Research note for `bemtevi`. Source: YouTube video
`https://youtu.be/aWAr232z0-g` — **"OpenAI Skydive Explained in 10 Mins"** (KodeKloud, 608 s), transcript
`transcript_en.txt` (auto-captions; timestamps below are transcript timestamps in seconds).

> Scope: this document only *describes* what the video claims and maps each idea to bemtevi's current
> implementation (`src/bemtevi/...`, `docs/...`, `README.en.md`), then proposes concrete, testable work.
> No source files were changed. Claims about OpenAI's internals are the video's claims, not independently verified
> facts (e.g. the ASR renders "GPT 6.1 terra", "30th second" = 30 fps, "Code Cloud" = KodeKloud).

---

Historical research. Quoted localized UI strings are translated for readability.

## 1. Claim-by-claim summary of the video

| # | Timestamp | Claim in the video | Notes / caveats |
|---|---|---|---|
| 1 | 1.1–15.6 | Cold open: "nobody's touching this mouse, but the cursor is moving on its own"; it writes an email to Sarah, attaches the Q3 report, clicks Send. This is **Skydive**, computer use inside the ChatGPT app, a model "looking at your screen and clicking for you". | The visible agent cursor is the hook: the agent moves the *real* pointer. |
| 2 | 17.7–31.8 | Older computer use worked from **screenshots**: a new photo after every action. Skydive "watches a **live video feed** on your screen, so it sees every change as it happens. And the moment you move your mouse away, it stops." | Live feed + user-input-first. |
| 3 | 34.1–51.0 | Demo: Mac with a photo editor. Cursor moves on its own, opens a menu, picks a tool, draws a circle around the button you want next. | Agent cursor + on-screen annotations. |
| 4 | 54.0–56.5 | OpenAI released Skydive on **December 14** inside the **ChatGPT app for Mac**. | Launch platform: Mac only. |
| 5 | 58.8–112.4 | Why GUI computer use: apps are built for eyes and hands, not APIs ("every app has a screen… nobody needs an API"). Computer use = model looks + decides; a **small program** on the Mac moves the mouse and presses keys. | Division: model (cloud) + native local "small program". |
| 6 | 130.3–194.3 | How a model sees: the screen is a grid of colored dots — 1920×1080 ≈ 2 million pixels, each a color number. The model doesn't read 2M numbers one by one; it cuts the picture into **patches**, turns each patch into a short list of numbers (**tokens**), and reads tokens like prompt tokens. | Standard patch-token vision encoder; video adds "so a model can answer any picture". |
| 7 | 201.0–224.9 | The answer comes back as a **position**: 1,495 px from the left, 908 px from the top = the Send button. A pair of numbers (X, Y) is the button's "address" — that is how the model points at things on screen. | Grounding = coordinates. |
| 8 | 227.9–284.2 | The model has a short action list like mouse/keyboard: move pointer, click, type, scroll, press a key. It writes a small instruction like `click at 1,495 and 908`; the **small program** reads it, moves the pointer there and clicks. To the email app the click looks exactly like yours. | Action-as-instruction + native executor. |
| 9 | 286.6–297.4 | A real job is not one click; it's a loop: see → pick action → act → again. "Technically computer use has been around for a while, but it has been slow." | Snapshot loop. |
| 10 | 300.0–356.3 | Why screenshots are slow: model asks for screenshot → waits → looks → picks action → sends → asks for another screenshot to verify. Every action costs a full loop and adds latency. A screenshot "is already old by the time it arrives": report upload shows 4% in the photo, but by the time the model decides the upload finished and Send is ready; the model still sees 4%, waits for the next screenshot. | Stale-frame problem. |
| 11 | 358.5–399.9 | Skydive instead sends a **live video feed of the whole desktop**; the model sees the screen all the time, even while the pointer moves and a click happens. OpenAI hasn't said how many pictures per second, "but at 30 per second, a new picture arrives every 33 ms". The model never waits for a photo: upload bar fills, Send turns blue, model sees both happen. | **30 fps / 33 ms** is the video's illustrative assumption, not an OpenAI-published number. |
| 12 | 402.3–417.8 | Voice comes in the same way: Skydive feeds speech to the model as a **stream of audio tokens**, so it can start while you're still talking. "Email the Q3 report to Sarah" → before you finish the sentence it is already opening the email. | Streaming audio + early start. |
| 13 | 417.8–434.8 | Catch: a program moving your mouse/pressing keys has a lot of control; what if it is about to do something wrong? OpenAI gives **three ways** to stop or change it. | Safety framing. |
| 14 | 434.8–450.6 | **(1) Take the mouse back.** Skydive always puts **your input ahead of its own**: the moment you move the mouse, it stops and lets you have control. Because the model watches the live stream, your action shows up in the very next frames. | User-input-first / hands-on takeover + re-observe. |
| 15 | 451.3–458.9 | **(2) Talk to it mid-task.** If it opens the wrong folder, tell it right away during the task and it changes what it was doing. | Mid-task voice steering. |
| 16 | 459.8–474.7 | **(3) Some actions wait for you.** Before Skydive **sends a message or permanently deletes files**, it pauses for a few seconds and asks you to review — e.g. sending Sarah the email — so you can read it first. | Consequential-action review pause. |
| 17 | 474.7–478.4 | To stop everything: a **stop button**, or press **Esc twice**. | Kill switch. |
| 18 | 480.9–488.7 | Other safety checks are invisible — "more like **guardrails**": they look at what Skydive is actually doing or saying and can **block it before it happens**. | Hidden output/action guardrails. |
| 19 | 491.5–503.9 | **Retention:** OpenAI says it never keeps your screen images, videos, or voice recordings. But **if a safety check flags something**, it may keep a transcript, a text summary of the screen, and a record of the actions it took. | No media retained; flagged metadata may be. |
| 20 | 505.1–516.9 | OpenAI also **rebuilt the small program** on the Mac, "for speed and real-time control". | Native local program rebuilt. |
| 21 | 518.2–538.4 | Speed test vs ChatGPT's earlier computer use on **GPT 6.1 Terra**, measuring how quickly the model sees something and acts/clicks on it: on the **default speed setting Skydive is ~17× faster**; the fastest setting, "which only pro users get", makes it **up to 26× faster**. | Marketing benchmark; methodology not shown. |
| 22 | 541.9–553.9 | Limits: Skydive still has to wait for apps and websites to load/respond. **At launch it only runs on Mac**; Windows release "is probably coming up soon". | Mac-only at launch; loading waits remain. |
| 23 | 555.7–595.3 | Recap: model sees screen as patches → finds button → picks one action with an X/Y address → small program clicks/types. Old way = take a new screenshot and wait; Skydive = live feed, so it follows the screen as it changes and notices the moment you take the mouse back. | Recap. |

---

## 2. Status in bemtevi today, gap, and what to build

Legend: **EXISTS** (working, tested) · **PARTIAL** (some code, missing the property that matters) · **MISSING**.

### 2.1 Screen understanding: pixels → patches → tokens, coordinates pointing (#6, #7)

- **Status: EXISTS (conceptually equivalent, different plumbing).** bemtevi does not run its own vision encoder: the
  planner/realtime provider tokenizes the JPEG. bemtevi's grounding layer is:
  - image-space coordinates + linear mapping to screen (`Observation.map_to_screen` / `map_to_image`,
    `src/bemtevi/core/types.py:132-144`), with `capture` rect + `image_size` stored on every observation;
  - numbered UIA elements `#N` with re-validation before acting (`src/bemtevi/core/uia.py:150-168`,
    `src/bemtevi/core/executor.py:284-288`), preferred over raw pixel clicks (`prompts.py:12`).
  - Prompt says explicitly "Coordinates … are in SCREENSHOT pixels (top-left = 0,0). The harness maps them to the
    real screen" (`src/bemtevi/brain/prompts.py:12`).
- **Gap:** none that matters for this feature. The video's "X/Y address" is already how `click X Y` works. One
  nuance: the planner sees a *downscaled* JPEG (default width 1280) and never sees where the agent cursor is
  unless `capture.cursor=true` burns the amber ring into the capture (`core/screen.py:114-129`).
- **Plan now:** none required; keep UIA-first, pixel-second. (Optionally: log the model's raw coordinates vs the
  mapped screen coordinates in the journal for grounding evals — `journal.add("command", ...)` already stores args.)

### 2.2 Live screen stream: "Skydive mode" (#2, #11) — **the biggest gap**

- **Status: PARTIAL.**
  - Live engine (`bemtevi popup --engine live`) has continuous audio + a **~1 fps** screen loop:
    `RealtimeSession._screen_loop` (`src/bemtevi/realtime/session.py:164-181`) calls
    `desktop.observe(include_image=True, include_elements=False, max_width=width)` and `backend.send_video(jpeg)`.
    FPS is clamped to **0.2–3.0** (`session.py:166`), default `realtime.screen_fps = 1.0` (`config.py:82`), and the
    wait floor is 150 ms (`session.py:181`). No motion detection, no frame ring, no burst on change.
  - Frame transport exists for Gemini (`realtimeInput.video`, JPEG — `realtime/protocol.py:323-324`) and Qwen
    (`input_image_buffer.append`, ≤2/s per code comment — `protocol.py:264-266`, gated on first audio in
    `backends.py:215-218`). OpenAI Realtime has **no** video in this adapter (`supports_video=False`,
    `encode_video -> []`, `protocol.py:103,160-161`).
  - `FakeRealtimeBackend.supports_video = False` and `send_video` is a no-op (`realtime/backends.py:59,82-83`), so
    offline runs do not exercise streaming at all.
  - Docs are honest about it: "Screen streaming is approximately 1 fps in this implementation" (`docs/realtime.md:94-95`).
  - Dive loop (the default engine) takes **one screenshot per planner turn** (`brain/loop.py:133-141, 478-480`) and,
    after `click/double/right/drag/open/focus`, one cheap 480p diff frame (`_quick_observe`, `loop.py:225-230`,
    threshold `planner.change_threshold = 0.03`, `config.py:60`). `screen.image_diff_score` compares two JPEGs by
    decoding both and resizing to 96×54 (`core/screen.py:20-40`).
- **Why this matters:** the video's "upload bar at 4%" failure is *exactly* what bemtevi's Dive loop does today:
  a single frame per turn, and a binary "screen changed (Δ ≥ 0.03) → cancel rest of plan and re-plan" rule. A
  progress bar going 4% → 52% is a ~0.01–0.02 diff: below threshold, so the planner is told nothing changed; or if
  above, the planner only gets a single new screenshot with no sense of direction/speed. And the Live engine sends
  a still frame only once per second even while things move.

#### Design: local 30 fps ring + perceptual diff + adaptive streaming ("Skydive mode")

Split the problem in two, honestly:

1. **Local capture at 30 fps** (Rust core when available, Python fallback ~10–15 fps) into an in-memory **frame
   ring** with perceptual frame-diff. This is where "30 fps / 33 ms" lives.
2. **Network pacing is adaptive and provider-capped.** Sending 30 JPEGs/s to a cloud realtime model is wasteful and
   most APIs don't want it (Gemini Live is documented for ~1 fps image input; Qwen's adapter comment says ≤2/s;
   OpenAI Realtime here has no video). So: send **idle keyframes** (default 1 fps) and, when motion is detected,
   **burst up to `min(realtime.screen_active_fps, provider.max_video_fps)`** until the screen is quiet again. Models
   that can't take frames (OpenAI) get motion facts + a filmstrip via the tool result instead.

New module `src/bemtevi/core/stream.py` (pure Python, no Tk, testable offline):

```python
@dataclass
class Frame:
    seq: int
    ts: float            # time.monotonic() at capture
    image: bytes         # JPEG of the monitor (or private-mode crop)
    size: tuple[int, int]
    thumb: bytes         # 64x36 grayscale ("L") raw bytes, used for diffing (no repeated JPEG decode)
    score: float = 0.0   # fraction of changed cells vs previous frame (0..1)
    bbox: tuple[int, int, int, int] | None = None  # changed region in thumb coords, optional

class FrameRing:          # time-bounded deque, RAM only, never touches disk
    def push(self, frame: Frame) -> None
    def latest(self) -> Frame | None
    def nearest(self, ts: float) -> Frame | None
    def between(self, t0: float, t1: float) -> list[Frame]
    def motion(self, now: float) -> MotionState   # active, score, peak, last_motion_ms_ago

def thumb_diff(a: bytes, b: bytes, w: int = 64, h: int = 36, delta: int = 24) -> tuple[float, tuple | None]
def compose_strip(frames: list[Frame], labels: list[str], tile_w: int = 426, gap: int = 4, label_h: int = 22) -> bytes

class FrameStream:        # background capture thread with pluggable source
    def __init__(self, source: FrameSource, fps: float, ring: FrameRing, on_motion=None)
    # sources: PythonScreenSource (runtime.desktop.observe(..., include_image=True, include_elements=False))
    #          NativeScreenSource  (native/bridge.py, later)
    #          SyntheticSource     (tests: yields generated frames, e.g. a progress bar)
```

- Diff detail: store the 64×36 grayscale thumb per frame; `thumb_diff` compares byte arrays (or 4×4 cell means),
  counts cells with mean |Δ| ≥ 24/255 → `score = changed_cells / (w*h)`. Motion = `score ≥ stream.motion_threshold`
  (default 0.01; calibrate against the existing 0.03 on 96×54 — small progress bars move few cells, so keep a low
  motion threshold and use hysteresis: enter at 0.01, exit after `stream.quiet_s = 0.8` without motion). For
  progress bars, also track the **peak score decay** so the planner gets "was moving 200 ms ago" even after the bar
  stops.
- Memory bound: `ring_s = 2.0` s × 30 fps × ~80 KB JPEG (1280 px, q65) ≈ 4.8 MB; acceptable. Drop frames beyond
  `ring_s` strictly; `stop()` clears the ring.

**Config keys (new defaults in `config.py`):**

```toml
[stream]
enabled = true            # local frame ring + motion detection (Dive motion strip, Live adaptive stream)
backend = "auto"          # auto | native | python   (native = Rust bemtevi-core.exe when present)
fps = 30                  # capture/ingest target per monitor (Python fallback typically reaches ~10-15)
ring_s = 2.0              # seconds of frames kept in RAM; nothing is ever written to disk by default
max_width = 1280          # width of ring frames (JPEG quality = stream.quality)
quality = 65
diff_width = 64           # perceptual diff grid
diff_height = 36
motion_threshold = 0.01   # fraction of changed cells (mean delta >= 24/255)
quiet_s = 0.8             # motion hold time before reporting "still"
private_follow = true     # when safety.private, ring captures only the focused-window rect

[realtime]
# existing keys stay: model, voice, send_screen, screen_fps (now = idle fps), screen_width
screen_mode = "adaptive"  # adaptive | fixed (fixed = old behavior: constant screen_fps, clamp 0.2..3.0)
screen_active_fps = 2.0   # burst rate while motion is active; clamped to provider.max_video_fps
screen_quality = 60       # JPEG quality for frames sent upstream
screen_keyframe_s = 2.0   # resend at least one frame every N s even if static (keeps model oriented)
screen_max_queue = 2      # drop frames when the sender is behind (never build latency)
strip_frames = 3          # frames included in tool-result motion strip
strip_span_ms = 900
capture_wait_ms = 600     # act(): wait up to this long for motion to settle before returning (default 0 = off)

[planner]
# existing: reactive, change_threshold ...
motion_strip = true       # attach a timestamped filmstrip to the next planner turn when the screen changed
motion_strip_frames = 3
motion_strip_span_ms = 1200
motion_strip_tile_width = 426
motion_settle_ms = 1500   # max time to wait for a changing screen to go quiet before re-observing
```

**Wire format (protocols):** unchanged for providers. Gemini keeps
`{"realtimeInput": {"video": {"mimeType": "image/jpeg", "data": b64}}}`; Qwen keeps
`{"type": "input_image_buffer.append", "image": b64}`; OpenAI stays `[]`. Add a capability attr per protocol:
`max_video_fps` — `GeminiProtocol: 2.0` (configurable down to 1.0), `QwenProtocol: 2.0`, `OpenAIProtocol: 0.0`;
`FakeRealtimeBackend` gets `supports_video = True`, `max_video_fps = 30.0`, records `(ts, jpeg)` in `self.video`
(plus a `video_stats()` helper) so `--engine live --model fake:demo --fake` and tests exercise the real path.
`WSRealtimeBackend.supports_video` / `max_video_fps` already proxy to the protocol (`backends.py:158-159`).

**`RealtimeSession` changes (`src/bemtevi/realtime/session.py`):**

- Replace `_screen_loop` with `_stream_loop`: own a `FrameStream` (capture at `stream.fps`), loop at ~20 ms ticks,
  and send the **latest ring frame** when:
  `(t - last_send) >= 1/idle_fps`, or `(motion.active and (t - last_send) >= 1/min(active_fps, cap))`, or
  `(t - last_send) >= screen_keyframe_s`; skip while not `_ready` or `supports_video` is false or `cap == 0`;
  re-encode to `realtime.screen_width`/`screen_quality` only if the ring width differs; if
  `_pending_frames > screen_max_queue`, drop the oldest candidate (keep freshness).
- `observe_screen` tool result gains a `motion` block:
  `{"active": true, "score": 0.12, "peak_recent": 0.31, "last_motion_ms_ago": 80, "idle_fps": 1.0, "sent_fps": 2.0}`
  and, when `last_motion_ms_ago < strip_span_ms`, `strip_ref: "attached"`; `act` accepts optional
  `wait_until_stable_ms` (bounded by `realtime.capture_wait_ms`, max 3000) and waits on `FrameStream.wait_quiet()`
  before its final re-observation, appending `"screen_still_changing": true` when it times out — the model learns
  to wait rather than click a 4%-ready Send button.
- Invalidate `self.obs = None` when a human takeover happens (see 2.4) so refs are never reused after the user
  touched the screen.
- Emit `{"type": "stream_stats", "sent": n, "fps": x, "motion": bool}` every ~2 s (popup chip/bench; journal event
  `stream_stats` in `session`? RealtimeSession has no journal — emit event only; bench reads events).
- Update `REALTIME_SYSTEM_PROMPT` (`backends.py:17-52`) and `docs/realtime.md`: remove "about once per second" and
  describe keyframes + motion bursts + strip; mention that frames are not stored.

**Dive planner "motion strip" (`brain/loop.py`, `brain/prompts.py`, `providers/base.py`):**

- `DiveRunner` lazily starts a `FrameStream` when `stream.enabled and planner.motion_strip` (injectable for tests
  via `frame_stream=` kwarg; stop in `_finish`). `FrameStream` is capture-only and works on `FakeDesktop` too.
- After each real action (`REACTIVE_KINDS`), instead of a single `_quick_observe` diff: look at
  `ring.motion(now)`; if `active`, wait up to `planner.motion_settle_ms` for quiet (poll every 60 ms), recording
  peak score and motion duration. History line becomes e.g.
  `- [screen changed after 'click #3' (Δ peak 0.14, motion for 620 ms, settled); motion strip attached to next turn]`
  or, when still moving: `- [screen still changing (Δ 0.09 40 ms ago); wait for loading to finish]`. Then break
  the turn as today (reactive) and re-observe.
- At the next turn, if `ring` had motion or change since the previous turn (`stream.motion_threshold`), build
  `strip = compose_strip(ring.between(now - span, now) sampled at K points, labels=["t-1.2s","t-0.6s","agora"])`
  and pass it to `build_turn_messages(..., extra_images=[strip], motion_note=note)`. Extend
  `providers/base.user_message(text, image_jpeg=None, extra_images=None)` to emit additional `image_url` content
  parts (OpenAI-compatible + Ollama providers pass `messages` through unchanged; `openai_compat._body_messages`
  is identity, `brain/providers/openai_compat.py:130-131`). Keep the filmstrip as a **second image** so the main
  screenshot stays full-res; models with a single-image adapter still work because the composite is a valid JPEG.
- Prompt (`PLANNER_SYSTEM`): add "You may receive a MOTION STRIP: 2–3 timestamped frames from the last ~1.2 s
  (left = oldest, right = now). Use it to see progress bars, uploads, animations and loading. If the screen is
  still changing, prefer `wait N` (or `done` only when the final frame shows completion) instead of clicking."
- `Observation` itself stays unchanged (no new fields needed; keeps MCP schema stable).

**How to test offline (no Windows, no keys, no network):**

1. `SyntheticSource` (in `core/stream.py` or `tests/conftest.py`) yields 1280×720 JPEG frames drawn with Pillow:
   static screen; progress bar 0→100% over 1.5 s; toast popup appearing. Unit-test `thumb_diff`,
   `FrameRing.motion` hysteresis, `compose_strip` (tile count, label pixels, valid JPEG).
2. `RealtimeSession` + `ScriptedBackend(supports_video=True, max_video_fps=30)` and injected `FrameStream(source=
   SyntheticSource(...))`: assert static screen sends ≈ idle fps (± tolerance) over 1.5 s; changing screen sends a
   burst (> idle count, ≤ active cap × elapsed + 1); after quiet_s it returns to idle; first frame arrives as JPEG
   (`\xff\xd8`); `realtime.screen_mode="fixed"` keeps the old constant rate; `screen_width` respected.
3. Provider gating: with `QwenProtocol` fake WS server (`tests/test_realtime.py:190` pattern) assert no
   `input_image_buffer.append` before first audio, then ≤ `max_video_fps`; `OpenAIProtocol` receives zero image
   events; `GeminiProtocol` non-audio events are `realtimeInput.video`.
4. Motion strip in Dive: `DiveRunner(..., frame_stream=FakeFrameStream([...]))` + `FakeProvider("fake:demo")`-like
   scripted provider capturing `messages`; assert turn-2 user message contains 2 `image_url` parts, the history
   line mentions motion, and `done` after a progress bar gets the strip. Assert that with `motion_strip=false` the
   message is unchanged (regression).
5. Settle logic: source that keeps changing → reactive check waits ≤ `motion_settle_ms`, history says "AINDA
   mudando"; source that becomes static at 400 ms → history says "settled" with duration.
6. `bench`: `bemtevi bench --stream --fake` prints capture fps, diff ms, p50/p95 frame age at send, sent fps
   (see 2.10).

### 2.3 Streaming audio input, acting before the sentence ends (#12)

- **Status: PARTIAL (two different engines).**
  - **Live engine:** true continuous PCM16 mic streaming: `AudioIO` (sounddevice, ~40 ms blocks,
    `realtime/audio.py:34-43`) → `RealtimeSession.send_audio` (`session.py:222-228`) → protocol `encode_audio`
    (Gemini `realtimeInput.audio`, OpenAI `input_audio_buffer.append`, Qwen). Server VAD + barge-in (`interrupted`
    clears playback queue, `session.py:276-282`). This is the closest thing to "audio tokens": the provider does
    its own streaming encoder. Not tested against live keys; tested with local WS server (`tests/test_realtime.py:477`).
  - **Dive engine (default):** local faster-whisper on segmented audio from `ContinuousListener`
    (`voice/continuous.py`): energy VAD, pre-roll 300 ms, silence 750 ms, partials every **1.1 s**
    (`SegmenterConfig.partial_interval_s`, `continuous.py:60-68`). Partials: (a) show live caption, (b) "parar"
    stops immediately, (c) instant-grammar commands execute before the sentence ends, (d) with
    `voice.early_start=true` and ≥4 words + `_looks_like_request`, a **provisional planner task starts from the
    partial**; when the final transcript arrives, the delta/full sentence is injected as `USER UPDATE` via
    `DiveRunner.inject_user_update` (`popup.py:2854-2883`, `loop.py:110-116`, rendered in `prompts.py:73-76`).
  - `OverlayVoice` (MCP/TkHUD path) has wake word, confirm, steer, stop, launch — but **no early start / partial
    execution** (`voice/overlay_voice.py:1-13`).
- **Gaps:**
  1. Dive early start is 1.1 s-partial-bound (≥1100 ms audio + STT time before the first token); no sub-second
     partial cadence, no audio-token streaming into the planner (chat completions can't take raw audio anyway).
  2. Early start only in the **Dive** engine and only in the popup; if the Live engine is connected but used by
     typing, partials do nothing; the overlay/MCP voice path does not early-start.
  3. No **speculative cancel**: if the partial triggered a provisional task and the final transcript diverges
     (wake-word false positive, or Whisper hallucinated a request from noise), the provisional task keeps running.
     Current code only handles "final completes early text" or "provisional finished; send full utterance".
  4. While a task is busy, partials do not steer — steering waits for utterance end (`_on_continuous_text` line
     2846 → `_send` → `inject_user_update`); "the wrong folder → tell it right away" has up to ~1–2 s extra lag.
  5. `FakeRealtimeBackend` has no way to inject user audio/partial transcripts, so early-start behavior can only be
     tested through Tk-heavy popup tests.
- **Plan now (S–M):**
  - Extract a pure `voice/early_start.py` state machine (`EarlyStartPolicy`) used by popup and `OverlayVoice`:
    inputs `partial(text, t)`, `final(text, t)`, `busy`, `last_action_kind`; outputs `start_provisional(goal)`,
    `inject_update(text)`, `steer_partial(text)`, `cancel_speculative(reason)`, `stop()`. Config:
    `voice.partial_interval_s = 0.6` (was hard-coded 1.1), `voice.partial_steer = true` (inject steering from
    partials while busy once a wake word/follow-up window is active and text differs from last injected),
    `voice.speculative_cancel = true` (if final vs early normalized token overlap < 0.5 → stop runner, wait for
    its thread, send final as a fresh task; never cancel if any consequential action already executed or a
    confirmation is pending — instead inject a correction update), `voice.early_min_words = 4`.
  - Add `FakeRealtimeBackend.feed_user_transcript(text, final)` and `feed_audio(pcm)` test hooks so tests can
    simulate "partial → tool call before final" without a mic; `RealtimeSession.send_text` already drives the fake.
  - Lower-latency STT is config, not code: `SegmenterConfig.partial_interval_s` from config, keep
    `roles.stt = "local:faster-whisper:small"`, optionally `:base` for partials (`voice.partial_stt` spec).
  - Tests: pure state-machine tests (divergence, wake-word false positive, busy steer, stop mid-partial); popup
    tests via existing `test_bar_ux.py`/`test_p2.py` patterns; `OverlayVoice` test with a scripted listener.

### 2.4 User-input-first / hands-on takeover (#2, #14) — **biggest correctness gap**

- **Status: PARTIAL (aborts one action, does not pause the agent).**
  - What exists: global `WH_KEYBOARD_LL` / `WH_MOUSE_LL` hooks ignore injected events
    (`hooks.py:44-47,224,312`), timestamp `last_activity_ts` and call `on_activity()` on any physical key/mouse
    event (`hooks.py:228-235,313-322`). `Executor._abort_check` returns
    `monitor.physical_activity_since(started)` (`executor.py:134-136`), checked inside `smooth_move` steps, before
    clicks and during drags/background actions (`act.py:128-135,158-160,185-190`). Esc×2 within 1 s → kill switch
    (`hooks.py:246-254`).
  - What's missing:
    - `on_activity` is **never wired** in `Runtime` or `PopupChat` (grep: only assigned in `hooks.py`); only the
      in-action abort check uses the timestamp.
    - When an action is aborted, `result.ok=False, detail="action interrupted…"`; the Dive loop treats that as
      "replanning" and **continues on the next turn** (`loop.py:420-423` → `turn += 1` → fresh observe): the agent
      will observe the user moving the mouse and try again. That is the opposite of "the moment you move your
      mouse, it stops and lets you have control".
    - `type_text` and `press_combo` take no `abort_check` (`act.py:292-353`): typing a long paragraph cannot be
      interrupted mid-way.
    - Live engine: no pause concept; `_run_act` only checks `self._stop` between commands (`session.py:364`); the
      realtime model may keep talking and calling tools after the user grabbed the mouse; the ongoing audio
      response is not cancelled at the provider.
    - No visible "you're in control" state; no resume affordance (README claims "physical mouse/keyboard takeover
      pauses the agent" — `README.en.md:20` — which overstates today's behavior).
    - Edge case to respect: the user typing in the popup's own composer is physical keyboard input; that must
      count as the user taking control (pause is right), not be ignored. Enter that sends the message should
      resume/steer, not stay paused.
- **Plan now (M, high impact):** a `TakeoverController` owned by `Runtime`:
  - Hooks: keep `on_activity()` cheap; add optional detail `on_activity(kind, info)` where kind ∈
    `{"mouse_move","click","wheel","key"}`; for mouse moves ignore micro-jitter below `safety.takeover_move_px`
    (default 6 px from the position at last agent action). Add `InputMonitor.set_suspended(bool)` so the
    controller doesn't re-trigger on the user's own stream of events.
  - `Runtime.request_takeover(reason="physical_input")`: sets `self.human_paused = Event()` + generation counter;
    marks any active `DiveRunner.pause(reason)` and any active `RealtimeSession.pause_for_human()`; executor
    `abort_check` returns True when `runtime.human_paused` is set; shows status
    `"paused, you are in control (say continue or press ▶ to resume)"` via HUD/popup `_set_status`;
    journal event `{"type":"takeover"}`; emits `on_event` so the popup shows a chip.
  - `DiveRunner`: new `paused` state (distinct from `stop`). Wait loop in the turn loop and before each command:
    while paused and not stopped → `Event.wait(0.1)`; on resume: discard `obs`, clear element state, inject
    `USER UPDATE: "the user took over and returned control; observe the screen again and resume from the current state"`,
    re-observe, continue. `stop()` always wins. `pause()` must not count as failure; `_finish()` still records
    `paused`/`stopped` reason.
  - `RealtimeSession`: `pause_for_human()` — stop sending frames (or keep idle), clear audio queue
    (`audio.clear()`), send provider cancel if supported (new `protocol.encode_cancel()`: OpenAI/Qwen
    `{"type":"response.cancel"}`, Gemini none → just drop audio), make `_run_act` break out of its command loop
    between commands and prepend `"paused_by_user": true` to the tool result so the model stops; `self.obs=None`
    so stale `#N` refs are rejected by the policy; `resume()` clears the flag and emits
    `{"type":"takeover", "paused": false}`. The popup pill shows `"paused, you are in control (say continue)"`.
  - Resume paths: voice/text intents `voice.intents`: `resume_intent(text)` for `"continue"`, `"you can continue"`,
    `"retoma"`, `"volta"`, `"segue"` (and after wake word); popup ▶ button / Enter in an empty composer; MCP tool
    `bemtevi_resume` optional. `"parar"`/Esc×2 while paused → full stop.
  - `act.type_text`/`press_combo`: add optional `abort_check` checked every N chars/key events (e.g. every 8 chars
    via `act.type_text(text, abort_check=...)`), wired from `Executor`.
  - Status visibility: HUD/popup/overlay + journal. Also update `README.en.md:20` and `docs/safety.md:45-58` to
    describe pause/resume precisely.
  - Tests (`tests/test_takeover.py`): fake monitor with `fire_activity()`; DiveRunner with a streaming fake
    provider pauses between commands, executes nothing while paused, re-observes and continues after `resume()`;
    in-flight `click` aborted (FakeDesktop records no click); Live `_run_act` with 5 commands stops after 1 when
    paused and returns `paused_by_user`; `"continue"` intent resolves; Esc×2 still fully stops; stop reason kept.

### 2.5 Mid-task voice steering (#15)

- **Status: EXISTS (works at utterance granularity).**
  - Dive: `inject_user_update` sets `_wake`; the streaming loop breaks (`loop.py:357-358, 439-440`), next turn
    includes `USER UPDATES … take priority` (`prompts.py:73-76`). Popup routes speech while `busy` to
    `_active_runner.inject_user_update` (`popup.py:1501`); `OverlayVoice` does the same for MCP-launched tasks;
    `_dive_memory` keeps last 6 turns as `CONVERSA RECENTE`.
  - Live: server VAD interrupts model speech (`interrupted` event clears audio queue, `popup.py:1948-1955`); the
    user's next audio is streamed raw.
- **Gap:** lag (only at utterance end, ~silence 750 ms + STT), and no partial steering (2.3). No "steering
  acknowledged" visual beyond the chip. Dive cancels the rest of the **current plan** only on `_wake` at line
  boundaries (`loop.py:357`); an in-flight `type_text` keeps typing until finished (no abort check, 2.4).
- **Plan:** comes free with 2.3 (`voice.partial_steer`) and 2.4 (`abort_check` in typing). Add an explicit popup
  chip `"↪ steering recebido: …"` when an update is injected mid-turn.

### 2.6 Confirmation pauses before consequential actions (#16)

- **Status: PARTIAL (word list on the clicked label, not intent-aware).**
  - Exists: `PolicyEngine.evaluate` → `Verdict.CONFIRM` for click/double/right when the target element label
    matches `safety.risky_words` (`policy.py:134-143`), for `risky_keys` (`policy.py:119-125`), anchored physical
    confirm capsule with countdown/hover-pause/Enter/Esc/buttons/voice (`overlay.py:307-472`, `popup.py` confirm
    capsule, hooks `key_decision_handler`), timeout = no; `auto` skips soft confirms; `guide` never acts.
  - Gaps (concrete bypasses):
    1. **Enter-to-send after typing**: `type "…"` then `press enter` (or `ctrl+enter`, `alt+s` in mail clients) on
       a composed message is **ALLOWED** with no confirmation. The risky-word check only sees the clicked label;
       many send buttons are unnamed icons or send via Enter. Same for `press delete`/`shift+delete` on files in
       Explorer (`shift+delete` is not in `risky_keys`).
    2. `drag` is always ALLOWED (`policy.py:145-146`) — dragging a file to the Recycle Bin/Trash or dragging a
       message to "Delete" is never reviewed.
    3. `open` is only checked against `deny_apps` by basename (`policy.py:127-132`): `open "cmd"`, `open
       "powershell ..."`, `open "x.bat"`, `open "mshta:..."` pass the policy engine (the Windows layer may still
       run them). Shells/scripts should be hard-denied or confirmed by default.
    4. `Executor.context()` hard-codes `self_elevated=False` (`executor.py:119`), so the documented advice "run
       bemtevi elevated" (`policy.py:98`) can never actually unlock elevated windows.
    5. `safety.max_actions` (60) and `safety.max_runtime_s` (600) exist in `DEFAULTS` (`config.py:93-94`) but are
       never enforced (no reads outside config.py).
    6. No "review what will be sent" content: the question is "Clicar em 'Enviar'?" — the user cannot read the
       composed recipient/subject/body from the capsule, unlike Skydive's "pauses … so you get a chance to read
       it first".
    7. Risky-word list misses common send/confirm icon names and security-dialog buttons ("allow", "always
       allow", "trust", "run anyway", "disable", "permitir", "sempre permitir", "confiar", "executar assim
       mesmo"), and Portuguese variants like "encaminhar", "responder", "confirmar envio".
    8. Live engine calls executor per command (`session.py:376`); confirm works, but the realtime model already
       gets audio "sent!" before the pause; the tool result correctly waits though.
- **Plan now (S–M):**
  - `policy.py` new rules:
    - **Send/submit-by-key:** `press enter|ctrl+enter|alt+s|ctrl+shift+enter` → CONFIRM when (a) recent typed text
      exists (Executor tracks `_typed_burst`: text of consecutive `type` commands within the same window/target,
      cleared on focus/window change) with length ≥ `safety.send_text_min_chars` (default 25) and no confirm yet,
      or (b) the foreground process is in `safety.compose_apps` (default: `olk*`, `outlook*`, `thunderbird*`,
      `slack*`, `discord*`, `teams*`, `telegram*`, `whatsapp*`, `chrome*`/`msedge*` only when a text burst exists —
      keep browser out of (b) to avoid noise). Reason: `"send message (Enter after typing …)"`, and the capsule
      shows an excerpt `'To: … · text: "<first 80 chars>"'`.
    - **Dangerous keys:** add `shift+delete`, `ctrl+enter`, `alt+s`, `ctrl+d`? (no — ctrl+d is bookmark/duplicate),
      `win+e` is fine. Confirm `press delete` when foreground process is `explorer*`. `risky_keys` stays
      configurable.
    - **Drag-to-destroy:** `drag` → look up labels of `obs.element_at(x1,y1)` and `obs.element_at(x2,y2)`; confirm
      if either matches `risky_words` (`lixeira`, `recycle`, `trash`, `excluir`, `delete`, `apagar`) or if source
      label matches `risky_words`; respect `guide/dry-run/auto` as usual.
    - **Open hardening:** hard-deny shells/script hosts and dangerous extensions by default (`safety.open_deny`:
      `cmd`, `cmd.exe`, `powershell`, `powershell.exe`, `pwsh`, `wscript`, `cscript`, `mshta`, `regedit`,
      `regedt32`, `taskkill`, `diskpart`, `format`, `bcdedit`, `vssadmin`, plus `*.exe|*.bat|*.cmd|*.ps1|*.vbs|*.js|*.msi|*.scr`
      for local files outside an allow-list) and confirm `mailto:`/`tel:`/`sms:` URIs (`risk medium`).
    - **Self-elevation fix:** `executor.context()` uses `winapi.self_elevated()` (cached) instead of `False`.
    - **Compose review:** add optional read of focused compose fields (UIA `ValuePattern`/`TextPattern` for
      non-password Edit/Document controls, capped 400 chars) and attach to `PolicyDecision` (`review_excerpt`) so
      the confirm capsule displays `"Send to sarah@… — 'Subject: Q3 report…'"` before approval. Never read
      password fields (`IsPassword` check first).
    - **Expanded risky words** as above.
  - `loop.py` / `realtime/session.py`: enforce `max_actions` (count executed non-annotation commands; deny/stop
    with a clear reason when exceeded) and `max_runtime_s`.
  - `act.type_text`: accept `abort_check` (2.4).
  - Tests: add table-driven cases to `tests/test_policy_executor.py` (Enter after composing → confirm; plain
    Enter after `press tab` → allow; `shift+delete` → confirm; drag onto "Lixeira" → confirm; `open "powershell"`
    → deny; `open "mailto:..."` → confirm; elevated self → allowed, non-elevated → denied; max_actions stops
    after N with FakeProvider("fake:loop")).

### 2.7 Esc×2 and Stop button (#17)

- **Status: EXISTS.** Physical Esc twice within 1.0 s → `on_kill` (`hooks.py:245-254`); Esc consumed as "no" while
  a confirm pill is pending (`hooks.py:237-244`); `Runtime._on_kill` stops active tasks + HUD `"Parado (Esc×2)"`
  (`runtime.py:156-161`); popup overrides `mon.on_kill = self._hook_kill` → `_stop_current("Parado (Esc×2)")` +
  cancel recording (`popup.py:2575-2577, 2588-2589, 3045`), which also stops Live sessions, engine runs and Dive
  runners. Tray "Stop everything" and popup ■ button exist.
- **Gaps:** minor — Live `stop()` closes the WS and audio but does not send a provider `response.cancel` first
  (add in 2.4/2.6); Esc×2 while paused (2.4) must fully stop; the kill-switch window (1.0 s) is fixed, could be
  configurable (`safety.esc_kill_window_ms`, nicety). Also note the hook can't fire if `SetWindowsHookExW` failed
  (Runtime warns on stderr, `runtime.py:140-141`).
- **Plan:** covered by 2.4; add `encode_cancel()` and one test that Esc×2 during a Live session tears down WS +
  audio + tool worker.

### 2.8 Hidden guardrails (#18)

- **Status: PARTIAL.** The policy gate is deterministic and pre-action: deny lists, risky words/keys, password and
  elevation blocks, repeat-click guard (`loop.py:215-222`), prompt-injection instruction (`prompts.py:47`),
  element re-validation. Nothing inspects *content being typed* for secrets/exfiltration, nothing is model-based,
  and the words "what Skydive is doing or saying" have no counterpart.
- **Plan now:**
  - **Deterministic output monitor** in `PolicyEngine` (runs on every `type`, `open`, `press`, `drag`):
    - `type`: hard-deny/confirm when text matches secret patterns — provider keys (`sk-[A-Za-z0-9]{20,}`,
      `ghp_…`, `github_pat_…`, `AKIA[0-9A-Z]{16}`, `-----BEGIN … PRIVATE KEY-----`, `xox[baprs]-…`, `AIza…`) or
      high-entropy tokens ≥ 32 chars — reason `"segredo detectado no texto"` (never echo the secret in the
      reason/journal; log pattern name only).
    - `type` into terminals/editors: confirm when text contains destructive shell patterns (`rm -rf /`,
      `Remove-Item -Recurse -Force`, `del /s /q`, `format `, `cipher /w`, `vssadmin delete shadows`,
      `reg delete`, `takeown`, `icacls … /grant`, `curl … | sh`, `iwr … | iex`, `Invoke-Expression`) — configurable
      `safety.dangerous_text_patterns`.
    - `press`: confirm `win+r` (exists in risky_keys) and `ctrl+shift+esc` (exists); leave as is.
    - `open`: 2.6 rules (shells/scripts hard-deny).
  - **Optional model guard (L, opt-in):** `roles.guard = "off" | "local" | "chat:<spec>"`; before a CONFIRM-class
    action (or any action when `safety.guard_actions = "all"`), ask the guard decider (existing `ChatDecider`
    `_ask` pattern, `brain/decider.py:65-76`) with: goal last user message, pending command, review excerpt, and
    optionally the current screenshot; expect `{"allow":bool,"reason":str}`; `deny` becomes `Verdict.DENY
    "guardrail: <reason>"`. Fail-open for soft classes, fail-closed only for hard classes (secrets, shells,
    password managers). Add `guard_events` to journal. Offline tests use a scripted fake provider.
  - **Saying vs doing:** in Live mode the model emits `say`/callouts; there is no policy issue (annotations are
    harmless). Guard only actions. Do not over-engineer speech moderation.
  - **Journal for flagged events:** see 2.9.
- **Tests:** pattern table tests in `tests/test_policy_executor.py` (secrets never appear in `decision.reason` or
  journal), fake guard provider allows/denies, `safety.guard_actions="all"` path.

### 2.9 Retention policy (#19)

- **Status: EXISTS for the core promise; MISSING for the "flagged" nuance and lifecycle.**
  - Already true: screenshots live in memory only; journal `events.jsonl` stores metadata (no images)
    (`docs/safety.md:63-64`, `core/journal.py`); audio never written to disk (`realtime/audio.py`,
    `voice/continuous.py`); opt-in `console.store_frames=true` writes local thumbnails only
    (`loop.py:143-170`); HUD/annotations/popup excluded from capture via `WDA_EXCLUDEFROMCAPTURE`
    (`annotations.py:21-36`, `overlay.py:168-172`); consent per provider (`core/consent.py`); keys via DPAPI.
  - Missing: (a) no explicit retention window or cleanup for `runs/` (grows forever except console.max_frames);
    (b) nothing specifically retained/annotated for **safety-flagged** events (a denied/confirmed consequential
    action is just another `command` event mixed in history, and there is no `flagged.jsonl` or flag field);
    (c) no single user-facing statement in the exact Skydive terms (what is never kept, what may be kept when
    flagged, for how long, how to purge); (d) ring buffer (2.2) must be documented as RAM-only.
- **Plan now (S):**
  - Journal: add `"flagged": true` on command events whose initial policy verdict was `CONFIRM` or `DENY`
    (risk ≥ medium) and write `runs/<id>/flagged.jsonl` with `{ts, run_id, kind, cmd_redacted, decision, reason,
    target_label, goal_excerpt, typed_excerpt (≤120 chars, never password/secret-pattern text)}` — **text only,
    no images or audio**. Config: `safety.flagged_log = true` (default) to keep the audit trail; `false` disables.
  - Retention config: `history.retention_days = 30` (0 = keep forever), `history.flagged_retention_days = 90`;
    cleanup on startup (cheap `mtime` scan) or `bemtevi runs prune [--days N] [--dry-run]`; `console.retention_days`
    alias. Tests with temp dirs.
  - Docs: "Retention" section in `docs/safety.md` and a bullet in `README.en.md`/`README.md`:
    "Never kept by default: screenshots, video frames, audio recordings. Kept locally as metadata:
    `runs/<id>/events.jsonl` (+ `flagged.jsonl` with action/decision text for flagged safety events). Kept only if
    you opt in: `console.store_frames` JPEG thumbnails. In RAM during a session: the last `stream.ring_s` seconds of
    frames and live audio chunks, discarded on stop. Sent to the provider you choose: see the table in
    `docs/safety.md`."
  - `bemtevi consent --show` prints the same summary + list of providers consented.

### 2.10 Native "small program" rebuilt for speed; 17×/26× claim; Mac-only (#5, #8, #20, #21, #22)

- **Status: MISSING (no native component) — entire stack is Python.**
  - Capture: `mss` + Pillow full-frame convert/downscale/JPEG every observation (`core/screen.py:73-133`); measured
    in journal `capture_ms`; can't hold 30 fps at 1280 px with per-frame alloc/encode (likely 10–20 fps best case).
  - UIA: Python `uiautomation` tree walk with 1.1 s budget per observation (`core/uia.py:10,45-147`); full tree
    re-walk before every `#N` action (`validate_element`, 0.7 s budget).
  - Input: ctypes `SendInput` in a Python loop with `time.sleep(dt)` per step (`core/act.py:114-136`), typing gap
    15 ms/char due to RichEdit drops (`act.py:331-353`); hooks in Python ctypes callbacks (`core/hooks.py`).
  - Overlay/HUD: Tk windows (`core/overlay.py`, `core/annotations.py`).
  - Benchmark story: `bemtevi bench` measures local capture+UIA only (`cli.py:812`, `1075`). No stream/loop
    comparison; the 17×/26× numbers cannot be reproduced (closed model + Mac app, no methodology in the video).
- **Plan: Rust core `bemtevi-core` (L, phased) with Python fallback preserved.**
  - Location: `native/bemtevi-core/` (Cargo bin crate, `crt-static` for a single `.exe`, no admin). Shipped as a
    GitHub release asset + optional wheel data (`bemtevi/resources/bin/bemtevi-core.exe`), resolved via
    `BEMTEVI_CORE_PATH` / `capture.backend`/`stream.backend`; absent → current Python paths (no regression, tests
    stay Python-only).
  - Crates/modules:
    - `capture`: Windows Graphics Capture (WGC) or DXGI Desktop Duplication per monitor; D3D11 downscale; JPEG
      encode (`turbojpeg`/`jpeg-encoder`, q65) on a worker thread with frame pool; target 30 fps @ 1280 px
      (`stream.fps`), latest-frame slot + ring. Private mode = crop rect only (never copy other windows).
    - `diff`: 64×36 grayscale cell diff in Rust (microseconds), motion state machine (`quiet_s` hysteresis),
      emits `motion` events.
    - `input`: `SendInput` with absolute/virtual-desktop coords, smooth interpolation driven by a high-resolution
      waitable timer (1 ms) with abort flag checked every step, `KEYEVENTF_UNICODE` typing with per-app gap from
      config, `abort_check` equivalent via a pause flag toggled from the IPC/hook thread.
    - `hooks`: `WH_KEYBOARD_LL`/`WH_MOUSE_LL` in Rust, injected-flag filtering, PTT/toggle/listen combos, Esc×2,
      confirm Enter/Esc routing, physical activity events with kind/coords/delta; `on_activity` stream to Python.
    - `uia` (phase 2): COM UI Automation worker with `SetWinEventHook` (`EVENT_OBJECT_FOCUS`, `EVENT_SYSTEM_FOREGROUND`,
      `EVENT_OBJECT_NAMECHANGE`, `EVENT_OBJECT_LOCATIONCHANGE`) to invalidate a cached element snapshot; Python
      requests `elements(hwnd, budget_ms)` and gets the same JSON element list; re-validation becomes cache check
      + targeted `ElementFromPoint`.
    - `audio` (phase 3, optional): WASAPI capture 16 kHz PCM in 20 ms packets (replaces sounddevice jitter) —
      only if measurements show Python audio is the bottleneck.
  - IPC: JSON-lines commands on stdin (`capture.start{monitor,fps,max_width,quality,crop}`, `capture.stop`,
    `ring.latest`, `input.move/click/drag/scroll/type/press`, `hooks.start{combos}`, `hooks.suspend`,
    `uia.elements{hwnd,budget_ms}`, `ping`); frames and events on stdout with a tiny binary framing:
    `[magic u8 0xB7][kind u8: 1=frame,2=motion,3=event_json][seq u32][ts_ms u64][w u16][h u16][flags u16][len u32][payload]`
    little-endian; kind=1 payload = JPEG, kind=2 = `score f32, changed u32, active u8, bbox i16×4`, kind=3 = UTF-8
    JSON (`{"id":…,"ok":true,…}` replies, `{"event":"activity","kind":"mouse_move","x":…}`, `{"event":"kill"}`,
    `{"event":"confirm_key","enter":true}`). Stderr = logs. Python side: `src/bemtevi/native/bridge.py`
    (`NativeCore` with reader thread, request futures with timeout, `available()`, `doctor` check, heartbeat +
    auto-restart, clean shutdown).
  - Python integration: `core/stream.py` `NativeScreenSource` (frames arrive in ring without Python capture);
    `core/desktop.py` delegates `move/click/drag/scroll/type/press` and hooks to native when enabled; `core/hooks.py`
    gets a `NativeInputMonitor` implementing the same attributes (`on_activity`, `on_kill`, `on_ptt_*`,
    `physical_activity_since`, `key_decision_handler`). `bemtevi doctor` prints `native core: vX (ok|missing|fallback)`.
  - Phasing & exit criteria:
    - M1 `capture+diff` (1–2 days): `bench --stream` shows ≥28 fps @1280 px, capture-to-ring p95 < 8 ms, diff < 1 ms.
    - M2 `input+hooks` (1–2 days): click-to-click latency parity or better than Python; typing 200 chars no drops;
      Esc×2/PTT/takeover tests via scripted hook replay + manual checklist.
    - M3 `uia` cache (2–3 days): observation UIA p95 < 150 ms vs current ~1 s budget; `#N` validation < 30 ms.
    - M4 packaging/CI: `cargo build --release` on `windows-latest`, upload artifact, `bemtevi doctor` check, README.
  - Honest benchmarking instead of 17×/26×: extend `bemtevi bench` with `--stream --fake` comparing
    `screenshot loop (1 frame/turn)` vs `stream mode (ring + strip)`: report capture fps, diff p95, frame age at
    planner request (ms), `ttft_ms`, `first_action_ms`, `total_ms` using `fake:demo` and real providers; publish
    p50/p95 in README as bemtevi's own numbers, never as a Skydive multiplier.
  - Windows-first advantage: Skydive is Mac-only at launch (#22); bemtevi already runs on Windows with UIA +
    SendInput + hooks, so the Rust core + UIA hybrid is a defensible differentiator (not just a re-implementation).
  - Also: `roles.pointer = "off"` in `config.py:50` is unused. Either remove it or use it for an optional
    speculative-pointer role (fast small model predicts the next click target; overlay cursor pre-glides there) —
    not needed for the first pass.

---

## 3. Visible agent cursor / pointer (#1, #3)

- **Status: PARTIAL.**
  - Foreground actions move the **real** cursor with ease-out cubic interpolation over `safety.smooth_mouse_ms`
    (default 140 ms) (`act.py:114-136`, `executor.py:123-124`). Captures draw an amber ring around the real cursor
    when `capture.cursor=true` (`screen.py:114-129`). The overlay draws a pulsing **halo** before a click, a
    **ripple** after, drag trails, rings, key/type/scroll HUDs, numbered callouts (`annotations.py:240-612`,
    `executor.py:275-307,430-456`). There is no persistent cursor sprite that glides on its own; in **background
    mode** (`desktop.background=true`, UIA patterns + window messages, `core/background.py`) and in **guide** /
    **dry-run**, nothing moves visually except a momentary halo; the halo also pops at the target rather than
    travelling there.
- **Why it matters:** the single most legible Skydive behavior is "a cursor moving on its own". For accessibility,
  demos, teaching (`guide`) and background mode, an overlay agent cursor is the visible proof of what is happening
  and where; it also gives the model (and screen recordings) a clean signal if desired — though our overlay is
  excluded from capture, so the model must never rely on it.
- **Plan (M):**
  - `AnnotationLayer` gets a singleton **cursor layer** (one `Toplevel`, transparent-color key, topmost,
    click-through, `WDA_EXCLUDEFROMCAPTURE`, same `_exclude` treatment): 32×32 canvas with a classic arrow polygon
    + small amber dot/label `"bemtevi"`; states `idle`, `moving`, `pressing`, `hidden`.
  - Pure-logic helpers in `annotations.py` for testability: `ease_out_cubic(t)`, `glide_positions((x0,y0),(x1,y1),
    duration_ms, fps=60) -> list[(x,y)]`, `level_path(x, y)`; the Tk class only schedules `after(16ms)` frames.
  - Annotation kind `{"kind": "cursor", "x": .., "y": .., "ms": 160, "label": "bemtevi", "pulse": false,
    "ttl_s": 4.0}`; `AnnotationLayer.show` routes it to the singleton (`window.show(items)` already additive).
    It is **not** removed by `clear()` while a task runs (or is re-created), and hides on TTL/idle/task end.
  - `Executor`: before any pointer action, emit `cursor` feedback from its last known cursor position to the
    target (synchronized with `smooth_move` duration; in foreground mode the real pointer is already doing that
    motion, so the overlay cursor is drawn slightly trailing/around it or only when `background`/`guide`/`dry-run`
    is active — config `overlay.cursor = "auto" | "always" | "off"`, default `"auto"`: sprite only when the physical
    cursor does not travel). On click, pulse at target; after typing/press, small keycap beside the cursor (already
    exists). `point`/`callout` glide the cursor to the element first, then draw the bubble.
  - Popup/TkHUD must route cursor annotations through their existing `annotate` path (RemoteHud → popup
    `_apply_annotate` already forwards arbitrary items; `popup.py` `_apply_annotate` delegates to
    `AnnotationLayer`).
  - Config: `overlay.cursor = "auto"`, `overlay.cursor_ms = 160`, `overlay.cursor_ttl_s = 4.0`,
    `overlay.cursor_label = "bemtevi"`.
  - Tests: `tests/test_overlay_rich.py` — trajectory math (monotonic, endpoint exact, count = ms/16 + 1); annotation
    dict routing for `kind="cursor"` through a fake layer; executor emits a `cursor` item before `click` with
    target coords (FakeHUD records annotations). Tk rendering smoke optional (skipped without display).
  - Do **not** draw the model-facing cursor marker from the overlay (excluded from capture already); keep the
    burned-in amber ring in `screen.py` for captures.

---

## 4. Privacy / retention statement (draft for docs)

Put this (adapted) in `docs/safety.md` and link from `README.en.md`:

> **What bemtevi never keeps by default:** screenshots, video frames and microphone audio. Frames and audio exist
> only in memory during a session (Live: streaming PCM chunks + the last `stream.ring_s` seconds of frames;
> Dive: one screenshot per planner turn + optional motion strip). Nothing is written to disk unless you opt in
> (`console.store_frames = true` → local JPEG thumbnails in `runs/<id>/frames/`).
> **What is kept locally:** run metadata (`runs/<id>/events.jsonl`, `run.json`: commands, decisions, timings,
> token usage; typed text is not stored for `type` commands). When a safety check flags something (an action that
> required confirmation or was denied), bemtevi also records a short **text** summary in `runs/<id>/flagged.jsonl`:
> the action, the reason, the target label and a ≤120-char excerpt — never images, audio or secrets.
> **Retention:** metadata is kept `history.retention_days` (default 30) and flagged summaries
> `history.flagged_retention_days` (default 90); purge anytime with `bemtevi runs prune`.
> **What leaves your computer:** only what the table in `docs/safety.md` lists, only for providers you consented
> to; the provider's own retention policy applies.

Implementation: journal `flagged` flag + `flagged.jsonl` writer (`core/journal.py`), `history.*` config keys,
`bemtevi runs prune` CLI (`cli.py`), tests with temp `BEMTEVI_HOME`.

---

## 5. Ranked "implement now" list

| Rank | Item | Effort | Why now | Files touched |
|---|---|---|---|---|
| 1 | **Hands-on takeover**: wire `on_activity`, pause/cancel agent actions & Live, visible paused status, resume by voice/text/▶, abortable typing, provider cancel | **M** | Directly fixes the largest behavioral gap vs Skydive and an overstated README claim; makes user input truly first | `core/hooks.py`, `core/executor.py`, `core/act.py`, `brain/loop.py`, `realtime/session.py`, `realtime/protocol.py`, `realtime/backends.py`, `runtime.py`, `popup.py`, `voice/intents.py`, `voice/overlay_voice.py`, `config.py`, `README.en.md`, `docs/safety.md`, `docs/architecture.md`, `tests/test_takeover.py` |
| 2 | **Consequential-action review + policy hardening**: Enter/ctrl+enter after composing, shift+delete/Delete in Explorer, drag-to-trash, `open` shells/scripts deny, self-elevation bug, enforce `max_actions`/`max_runtime_s`, expanded risky words, compose excerpt in confirm | **S–M** | Closes real bypasses in the safety gate; directly mirrors video #16 | `core/policy.py`, `core/executor.py`, `core/winapi.py` (use existing `self_elevated`), `config.py`, `brain/loop.py`, `realtime/session.py`, `tests/test_policy_executor.py`, `docs/safety.md` |
| 3 | **`core/stream.py` + Dive motion strip**: frame ring (RAM), 64×36 thumb diff, motion hysteresis, `compose_strip`, settle-wait after actions, second image part + history note + prompt rule | **M** | Solves the "upload bar at 4%" stale-frame failure in the default Dive engine without any provider change | new `core/stream.py`, `brain/loop.py`, `brain/prompts.py`, `brain/providers/base.py`, `config.py`, `core/fake.py` (optional synthetic frames), `tests/test_stream.py`, `tests/test_reactive.py` |
| 4 | **Adaptive Live screen streaming ("Skydive mode")**: `_stream_loop` over `FrameStream`, motion bursts capped by `max_video_fps`, idle keyframes, queue drop, motion info + `wait_until_stable_ms` in tools, recordable fake backend | **M** | Turns Live from ~1 fps stills into event-driven near-real-time vision; honest about provider caps | `realtime/session.py`, `realtime/backends.py`, `realtime/protocol.py`, `core/stream.py`, `config.py`, `popup.py` (stream_stats chip/status), `docs/realtime.md`, `tests/test_realtime.py` |
| 5 | **Output guardrails (deterministic)**: secret patterns in `type`, destructive shell text, optional guard decider role hook | **S** | "Guardrails that block before it happens"; cheap, testable, differentiator in OSS | `core/policy.py`, `config.py`, `brain/decider.py`, `core/executor.py`, `tests/test_policy_executor.py` |
| 6 | **Overlay agent cursor**: singleton gliding cursor layer, `cursor` annotation kind, executor routing, config `overlay.cursor` | **M** | Signature Skydive visual; makes background/guide/dry-run/demo legible | `core/annotations.py`, `core/executor.py`, `config.py`, `tests/test_overlay_rich.py`, `docs/architecture.md` |
| 7 | **Privacy/retention**: `flagged.jsonl` (text-only) + `flagged` journal flag, `history.retention_days`/`flagged_retention_days`, `bemtevi runs prune`, docs/README statement | **S** | Codifies Skydive's retention nuance; completes existing "no media on disk" promise | `core/journal.py`, `config.py`, `cli.py`, `brain/loop.py`, `realtime/session.py` (no change needed for audio), `docs/safety.md`, `README.en.md`, `README.md`, `tests/test_history.py` |
| 8 | **Early-start/speculative voice polish**: `EarlyStartPolicy` shared state machine, `voice.partial_interval_s=0.6`, partial steer while busy, speculative cancel on divergence, parity in `OverlayVoice`, fake-realtime transcript hooks | **S–M** | Closes "acts before you finish the sentence" quality gaps and false-start risk | `voice/early_start.py` (new), `voice/continuous.py`, `voice/overlay_voice.py`, `voice/intents.py`, `popup.py`, `realtime/backends.py`, `config.py`, `tests/test_bar_ux.py`, `tests/test_voice_overlay.py`, `tests/test_realtime.py` |
| 9 | **Native Rust core `bemtevi-core.exe`**: capture 30 fps + diff, SendInput, hooks, (later) UIA cache; JSON-lines + binary frame IPC; `native/bridge.py`; auto-fallback; doctor; CI artifact | **L** | The "rebuilt small program for speed and real-time control"; unlocks true 30 fps ring on Windows | new `native/bemtevi-core/` (Rust), new `native/bridge.py`, `core/stream.py`, `core/desktop.py`, `core/hooks.py`, `runtime.py`, `cli.py` (`doctor`, `bench --stream`), `.github/workflows/*`, `pyproject.toml` (optional package data), `docs/architecture.md`, `tests/test_native_bridge.py` |
| 10 | **Honest bench + guard model (optional)**: `bench --stream --fake` comparison (frame age, capture fps, first_action_ms), then `roles.guard` chat model | **S / L** | Replaces unverifiable 17×/26× claims with reproducible local numbers | `cli.py`, `core/stream.py`, `brain/decider.py`, `core/policy.py`, `README.en.md` |

Suggested order of execution: **1 → 2 → 3 → 4 → 5 → 6 → 7 → 8 → 10 (bench) → 9 (native M1–M4)**. Items 1–8 are all
pure Python and testable offline (FakeDesktop/FakeHUD/FakeProvider/SyntheticSource); the Rust core then accelerates
items 3–4 and 1 (higher capture fps, lower input/hook latency) without changing their contracts.

---

## 6. Offline test matrix (no Windows desktop, no keys, no network)

| Area | Fixture | Asserts |
|---|---|---|
| Takeover | `FakeMonitor` with `fire_activity(kind)`; scripted streaming provider; FakeDesktop | action aborted, runner paused (no further commands), resume injects update + re-observes, Esc×2 stops, Live `_run_act` returns `paused_by_user` |
| Policy | FakeProvider scripts (`fake:demo`, `enviar`, `loop`, `password`) + custom desktop images | Enter-after-compose confirm, shift+delete, drag-to-trash, open shell deny, compose excerpt, secret pattern never echoed, max_actions/runtime stop |
| Stream/Ring | `SyntheticSource` (static, progress bar, toast) + Pillow | diff score/bbox, motion enter/exit hysteresis, ring eviction, strip JPEG with K tiles + labels |
| Live adaptive | `ScriptedBackend(supports_video=True, max_video_fps=…)` + injected `FrameStream` | idle fps, burst on motion, quiet return, `screen_mode=fixed` unchanged, queue drop, `observe_screen`/`act` motion + settle fields |
| Realtime transport | local WS fake servers (existing `tests/test_realtime.py` helpers) | Gemini video events only while motion/burst; Qwen gated on audio then ≤2 fps; OpenAI zero image events; `response.cancel` on takeover |
| Cursor | Fake `AnnotationLayer` recorder + pure easing functions | cursor item emitted before click with target coords and duration; background/guide uses overlay cursor; endpoint exact |
| Retention | `tmp_path` + `BEMTEVI_HOME` | `flagged.jsonl` text-only (no JPEG bytes, no secrets), retention prune removes old runs, `store_frames=false` leaves no images |
| Voice early start | pure `EarlyStartPolicy` + synthetic transcripts | provisional start, final delta update, divergence cancel, busy partial steer, stop mid-partial |
| Native bridge | fake core process (Python script emitting framed stdout) | request/reply correlation, frame reassembly, heartbeat timeout → fallback, `available()` false when exe missing |

---

## 7. Risks, limits, and what NOT to claim

- **30 fps ≠ 30 fps to the model.** Local ring at 30 fps is feasible; upstream frames stay idle-keyframe + motion
  burst within provider limits (Gemini/Qwen ~1–2 fps; OpenAI none). Do not advertise "30 fps live video to the
  model"; advertise "30 fps local capture, motion-triggered frames and motion strips".
- **Provider protocols untested live.** `docs/realtime.md:88-93` already says this; adaptive pacing must not
  change encoding shapes, only when frames are sent. Validate against local WS servers and keep per-provider
  `max_video_fps` conservative.
- **CPU/battery:** a 30 fps capture thread costs power on laptops; default `stream.enabled=true` but
  `stream.fps` can be lowered, and the ring should pause when no Dive task/Live session needs it (start/stop
  ref-counted).
- **Capture cost in Python fallback:** `mss` + Pillow + JPEG at 1280 px may only reach ~10–15 fps; that is fine
  for motion strips (M3) and tests; the native core (L) is what reaches 30 fps. Do not gate items 3–4 on item 9.
- **Takeover false positives:** the user's own typing in the popup composer is physical input; pause is desirable,
  but pressing Enter to send the typed message should resume+steer automatically rather than leave a paused task.
  Debounce mouse jitter (`takeover_move_px`) and suspend hook triggers while the agent is not acting? No — the
  user grabbing the mouse at any time during a task should pause, but ignore events during the 120 ms after an
  agent-injected action only if they carry the injected flag (already filtered).
- **17×/26× and "GPT 6.1 Terra":** unverifiable marketing numbers from the video; bemtevi publishes only its own
  reproducible `bench` numbers. The video's Mac-only launch is an opportunity: bemtevi is Windows-first today.

---

## 8. Evidence map (file:line highlights)

- Screen capture + diff: `src/bemtevi/core/screen.py:10,20-40,73-133`; `core/desktop.py:105-185`.
- UIA + validation: `src/bemtevi/core/uia.py:10,45-147,150-168`.
- Input + typing: `src/bemtevi/core/act.py:114-136,146-194,292-353`.
- Hooks / kill / activity: `src/bemtevi/core/hooks.py:44-47,127-141,220-254,308-325`.
- Policy: `src/bemtevi/core/policy.py:73-152`; risky words/keys `config.py:29-43,85-96`.
- Executor: `src/bemtevi/core/executor.py:112-136,219-237,267-457` (self_elevated hard-coded at 119).
- Overlay/annotations: `core/overlay.py:76-472`; `core/annotations.py:21-36,162-262,397-544`.
- Dive loop: `src/bemtevi/brain/loop.py:34-49,110-116,133-170,225-230,284-492`; prompts `brain/prompts.py:10-52,55-101`.
- Real-time: `src/bemtevi/realtime/session.py:90-209,222-228,255-306,320-437`; `backends.py:17-52,55-137,140-295`;
  `protocol.py:48-69,99-237,240-266,269-383`; `audio.py:14-128`.
- Popup wiring: `src/bemtevi/popup.py:1798-1991,2014-2051,2573-2589,2771-2937,3033-3057`.
- Runtime: `src/bemtevi/runtime.py:68-161,200-315`.
- Voice: `src/bemtevi/voice/continuous.py:17-68,122-204`; `voice/overlay_voice.py:1-13,64-93`.
- Config defaults: `src/bemtevi/config.py:45-140` (`roles.pointer` 50; `realtime` 78-84; `safety.max_actions/max_runtime_s` 93-94; `voice` 98-115).
- Docs: `docs/realtime.md:88-100`; `docs/safety.md:12-70,94-124`; `docs/architecture.md:61-145`; `docs/competitors.md:1-24`;
  `README.en.md:14-21,46-66,125-132`.
- Tests: `tests/test_realtime.py:130-504`; `tests/test_policy_executor.py`; `tests/test_reactive.py`; `tests/test_loop.py`;
  `tests/test_overlay_rich.py`; `tests/test_bar_ux.py`; `tests/test_p2.py`; `tests/test_voice_overlay.py`.
