# 🚀 Autonomous Viral Reels Engine (Quality Upgrade Suite)

![YouTube Master Autopilot](https://github.com/mayanksllm/youtube-autopilot/actions/workflows/daily_autopilot.yml/badge.svg)

An industrial-grade, 100% autonomous YouTube Shorts and Instagram Reels production engine. Engineered with an automated **Multi-Tier AI Failover Cascade** across scripting, image generation, voice synthesis, thumbnail creation, and community engagement.

---

## 🌟 Quality Upgrade Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ 1. VARIETY & COOLDOWN ENGINE (yt_variety.py)                                │
│   • Persistent store: variety_store.json (tracks production history)        │
│   • Cooldowns: Visual Style: 15 videos | Hook: 4 | Camera: 3 | Caption: 4   │
│                Music Mood: 4 | Voice: 3 | Topic Category: 3                 │
│   • Freshness Gate: is_fresh() uses similarity checks (Jaccard + Sequence)  │
│     on topics, titles, and scene prompts with a configurable threshold.     │
├─────────────────────────────────────────────────────────────────────────────┤
│ 2. MULTI-SOURCE TREND RESEARCH & CONTRARIAN ANGLES (trend_aggregator.py)     │
│   • YouTube Data API: regionCode=IN / Category 27 mostPopular videos        │
│   • Google Trends RSS: India (geo=IN) & US real-time trending queries       │
│   • Reddit Breakouts: r/todayilearned, r/damnthatsinteresting, r/science    │
│     (with automatic fallback from keyless JSON to RSS / topic vaults)       │
│   • Contrarian Angle: LLM synthesizes an original paradox angle; never      │
│     summarizes or copies the raw trend.                                     │
├─────────────────────────────────────────────────────────────────────────────┤
│ 3. TWO-PASS SCRIPTWRITER + ADVERSARIAL CRITIC (script_critic.py)             │
│   • Pass 1 (Writer): Crafts 6-scene viral narrative with loop hook          │
│   • Pass 2 (Critic): Evaluates Hook (1-10), Pacing (1-10), Retention (1-10) │
│   • Auto-Rewrite Gate: If composite score < 7.0, triggers focused rewrite   │
│   • Model Cascade: Gemini 3.8/3.6/3.5-flash → Groq → OpenRouter → Fallback  │
├─────────────────────────────────────────────────────────────────────────────┤
│ 4. VISUAL STYLE DNA, PARALLAX MOTION & VISION GATE (visual_quality_gate.py) │
│   • Visual DNA: Single style reference prompt injected into all scenes      │
│   • Motion: Ken Burns 2.5D dynamic parallax zoom & pan                      │
│   • Captions: Dynamic animated word-by-word active text highlighting        │
│   • Post-Processing: Cinematic 35mm film grain & color grading in FFmpeg    │
│   • Quality Gate: Validates image size, luminance (10-248), entropy, and    │
│     Gemini Vision inspection (regenerates blurry or artifacted images)      │
├─────────────────────────────────────────────────────────────────────────────┤
│ 5. 3-VARIANT THUMBNAIL GENERATOR & CTR SCORING (thumbnail_generator.py)     │
│   • Generates 3 visual variants: Close-Up Yellow, Neon Cyan, Golden Amber   │
│   • Strict Rule: <= 3 words bold, high-contrast overlay text                │
│   • Vision CTR Ranking: AI Vision model selects the highest-CTR winner      │
│   • Uploads via thumbnails().set() with graceful local fallback             │
├─────────────────────────────────────────────────────────────────────────────┤
│ 6. COMMUNITY MANAGER & AUTO-REPLIES (community_manager.py)                  │
│   • Pinned Question: Posts top-level engagement question on upload          │
│   • Auto-Replies: Channel-only (allThreadsRelatedToChannelId)               │
│   • Smart Filters: Skips spam, promo links, and negative/toxic comments     │
│   • Anti-Repetition: Generates unique, non-repeating empathetic replies;   │
│     logs replied IDs in variety_store.json to never reply twice             │
├─────────────────────────────────────────────────────────────────────────────┤
│ 7. QUOTA MANAGEMENT & GRACEFUL DEGRADATION (autopilot_config.py)            │
│   • Daily budget: 10,000 units (resets at 00:00 Pacific Time)               │
│   • Cost tracking: videos.insert (1600), thumbnails.set (50), comments (50) │
│   • Safety Gate: Stops gracefully with code 0 when quota is below safety    │
│     margin (1750 units) instead of failing GitHub Actions builds            │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 📌 Important YouTube API Notes

### 1. Comment Pinning in YouTube Studio
> [!NOTE]
> The YouTube Data API v3 does **not** support setting a comment as pinned via API.
> The pipeline posts your engagement question as a normal top-level comment on your video via `commentThreads().insert`.
> **To pin it:** Open **YouTube Studio** or the **YouTube mobile app**, find your uploaded Short, click the **3 dots** beside the top comment, and select **"Pin"** (1 click).

### 2. Custom Thumbnail Permissions & Verification
> [!IMPORTANT]
> The YouTube Data API endpoint `thumbnails().set` requires an **account verified via phone number** in YouTube Studio (Feature Eligibility -> Intermediate Features).
> - If your channel is verified, the winning thumbnail is automatically set on YouTube.
> - If your channel is not yet phone-verified, YouTube returns HTTP 403 `thumbnailUploadDisabled`.
> - **Zero-Crash Resilience:** The engine catches this error gracefully, logs a helpful reminder, and preserves the winning thumbnail locally in `assets/thumbnails/` so your workflow never fails.

### 3. API Quota Budgeting
> [!TIP]
> Google gives every YouTube Data API project **10,000 free quota units per day**, resetting at **00:00 Pacific Time (12:30 PM / 1:30 PM IST)**.
> - Video upload: `~1600` units
> - Thumbnail upload: `50` units
> - Top-level comment: `50` units
> - Auto-reply: `50` units
> - Comment listing: `1` unit
>
> The built-in `QuotaManager` monitors consumption across runs and stops gracefully when remaining units are below 1750, ensuring zero failed workflow runs.

---

## 🌐 Consolidated GitHub Actions Workflow

All legacy, overlapping workflows have been consolidated into **one master workflow**:
- [`.github/workflows/daily_autopilot.yml`](.github/workflows/daily_autopilot.yml)

### Schedule (Peak Indian Discovery Windows):
- `02:00 UTC` (7:30 AM IST) — Morning discovery surge.
- `11:00 UTC` (4:30 PM IST) — Evening Indian commute & leisure window.

### Manual Trigger (`workflow_dispatch`):
You can manually run the pipeline anytime from GitHub Actions tab:
- **pipeline**: `autonomous_viral_reels` (default) or `daily_autopilot`
- **dry_run**: `true` (test without uploading) or `false` (publish live)

---

## 🧪 Testing Locally Before Pushing

Run these commands in PowerShell or Bash to verify the quality upgrades locally:

```bash
# 1. Test Variety Engine & Cooldowns
python -c "from yt_variety import variety_engine; print(variety_engine.pick_production_bundle())"

# 2. Test Multi-Source Trend Aggregator
python -c "from trend_aggregator import trend_aggregator; print(trend_aggregator.get_fresh_trend_topic('psychology_thrillers'))"

# 3. Test Script Critic Quality Gate
python -c "import script_critic; print('Critic engine ready')"

# 4. Test Visual Quality Gate
python -c "import visual_quality_gate; print('Visual quality gate ready')"

# 5. Test 3-Variant Thumbnail Generator (Dry-Run)
python -c "from thumbnail_generator import thumbnail_generator; print(thumbnail_generator.produce_3_variants('The Ambergris Mystery', 'psychology_thrillers'))"

# 6. Test Community Manager & Spam Filter
python -c "from community_manager import community_manager; print('Constructive:', community_manager.is_constructive_comment('Amazing video!'), 'Spam:', community_manager.is_constructive_comment('Subscribe here http://spam.com'))"

# 7. Run Full Pipeline Dry-Run (Renders complete video locally, tests all gates without uploading)
python autonomous_viral_reels_engine.py --dry-run
```

---

## 🔒 Security & Git Hygiene

- `client_secret*.json`, `token*.json`, `.env`, and secret keys are protected by `.gitignore` and **must never be committed to git**.
- The git commit history on branch `quality-upgrade` has been verified clean of all credentials and tokens.
- In production / GitHub Actions, credentials are fed securely via repository secrets:
  - `YOUTUBE_TOKEN_JSON`
  - `CLIENT_SECRETS_JSON`
  - `YOUTUBE_CLIENT_SECRET_BASE64`
  - `YOUTUBE_REFRESH_TOKEN`
  - `GEMINI_API_KEY`
  - `GROQ_API_KEY`

---

## 🎞️ Motion Upgrade: Animated, Unique, 30-60s Shorts (100% free)

- **No more static images.** Default `VIDEO_VISUAL_MODE=animated`: each scene's AI image gets a depth map
  (Depth-Anything-V2-Small, Apache-2.0, CPU) and a virtual 3D camera move (dolly, orbit, pull-back, rise)
  with close-up cuts (`parallax_animator.py`). Set the repo variable `VIDEO_VISUAL_MODE=stock` to use real
  stock-video clips instead (Pexels/Pixabay, `motion_clips.py`).
- **30-60 seconds.** 10-12 scenes, a cut about every 3 seconds, scene length follows the voice.
- **Retention scripts.** Hook, open loop, escalating beats with mini-cliffhangers, payoff, loop ending.
- **Every video unique.** `asset_history.py` remembers used stock clips and a perceptual hash of every scene
  image (`asset_history.json`); look-alike images are regenerated and used clips are never reused.
- Optional secret: `PIXABAY_API_KEY`. If the depth model cannot load, a built-in pseudo-depth is used.

---

## 🔁 Performance Feedback Loop & Analytics Setup

The automated performance feedback loop turns your YouTube channel into a self-improving content engine:
1. **Recipe Logging (`recipe_logger.py`)**: Records every video's production recipe to `data/videos/<video_id>.json` (topic, hook type, duration, subtitle style palette, voice, visual style, ending type, upload time).
2. **Pre-Upload QA (`qa_checker.py`)**: Blocking quality gate before upload. Checks 4 extracted frames for text margins (90px left/right, not in bottom 480px, inside frame), 2s hook existence, duration (30-45s), and loudness (-14 LUFS). Auto-rerenders with smaller font/tighter wrapping if subtitle bounds fail. Logs all attempts to `data/qa_log.json`.
3. **Daily Stats Collector (`stats_collector.py`)**: Separate daily workflow (`stats_collector.yml`) at 06:00 UTC. Queries YouTube Data API v3 and YouTube Analytics API to snapshot views, likes, comments, `averageViewDuration`, and `averageViewPercentage` at ~24h, 72h, and 7d into `data/stats/<video_id>.json`.
4. **Performance Analyzer (`analyzer.py`)**: Evaluates recipe fields with at least 10 videos per option. Calculates softmax weights favoring higher `averageViewPercentage` and views, outputs `data/strategy.json`, and writes a human-readable markdown summary to `reports/weekly.md`.
5. **Strategy Application (`strategy_reader.py`)**: Bundle and subtitle selection follow learned weights with 20% reserved exploration. Only changes ONE variable per experiment cycle.
6. **Safety & Auto-Revert (`data/changes.md`)**: Caps uploads at max 1/day (`MAX_DAILY_UPLOADS`), never modifies/deletes existing videos or channel settings, and automatically reverts the last strategy change if the next 10 videos perform >10% worse.
7. **Approved Subtitle Palettes (`subtitle_styles.py`)**: 4 high-contrast palettes (`white_yellow`, `white_green`, `yellow_white`, `white_cyan`), all with thick black outline (`stroke_width=5`), word-by-word active highlight, and 1.25x larger emphasis on numbers and proper names.

---

### 🔑 Google Cloud & YouTube API Setup (GitHub Secrets Only)

All credentials must be stored strictly in **GitHub Secrets** (never committed to git).

#### Step 1: Create Google Cloud Project & Enable APIs
1. Go to the [Google Cloud Console](https://console.cloud.google.com/).
2. Create a new project (e.g. `youtube-shorts-autopilot`).
3. In **APIs & Services > Library**, search for and **Enable** both:
   - **YouTube Data API v3** (for uploading and retrieving video statistics)
   - **YouTube Analytics API** (for retention and averageViewPercentage metrics)

#### Step 2: Configure OAuth Consent Screen
1. Navigate to **APIs & Services > OAuth consent screen**.
2. Select **External** user type and click **Create**.
3. Fill in required App name and Support email.
4. In **Scopes**, add:
   - `https://www.googleapis.com/auth/youtube.upload`
   - `https://www.googleapis.com/auth/youtube.readonly`
   - `https://www.googleapis.com/auth/yt-analytics.readonly`
5. **Important**: Under **Publishing status**, click **Publish App** (or add your YouTube Google account under **Test users**). *Publishing ensures the refresh token does not expire after 7 days.*

#### Step 3: Create OAuth 2.0 Client Credentials
1. Go to **APIs & Services > Credentials > Create Credentials > OAuth client ID**.
2. Select **Desktop app** as the Application type.
3. Name it (e.g. `YouTube Autopilot CLI`) and click **Create**.
4. Download the JSON file and save it locally as `client_secret.json`.

#### Step 4: Authorize & Generate Refresh Token
Run the local authentication helper:
```bash
python auth_youtube.py
```
This opens your browser to sign in to your YouTube channel account and grants access. It saves `token.json` containing your `refresh_token`.

#### Step 5: Configure GitHub Repository Secrets
Go to your GitHub repository: **Settings > Secrets and variables > Actions > Secrets**:

| Secret Name | Value Description |
|---|---|
| `CLIENT_SECRETS_JSON` | Full raw text content of `client_secret.json` |
| `YOUTUBE_TOKEN_JSON` | Full raw text content of `token.json` |
| `YOUTUBE_REFRESH_TOKEN` | The `refresh_token` string extracted from `token.json` |
| `YOUTUBE_CLIENT_SECRET_BASE64` | Base64-encoded content of `client_secret.json` |
| `GEMINI_API_KEY` | Google Gemini API key (for script generation & visual quality gate) |
| `GROQ_API_KEY` | Groq API key (optional failover tier) |
| `PEXELS_API_KEY` | Pexels API key (optional for stock footage clips) |
| `PIXABAY_API_KEY` | Pixabay API key (optional for stock footage clips) |

*(Optional Repository Variables under **Settings > Secrets and variables > Actions > Variables**):*
- `MAX_DAILY_UPLOADS`: Set to `1` (default: 1 upload per day).
- `VIDEO_VISUAL_MODE`: `animated` (3D parallax, default) or `stock` (b-roll footage).
