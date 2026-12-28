# Baseline test report

Run on 28 December 2026 against commit `8e9e869`, before any code change. The reported "100 passing tests" was checked independently: **100 of 100 pass.**

| | |
|---|---|
| Tests | 100 in 8 files |
| Passed / failed / skipped | 100 / 0 / 0 |
| Wall time | 7 min 17 s, with 4 files running in parallel on 4 CPU cores |
| Added up per file | 18 min |
| Warnings reported by pytest | None |
| Environment | Linux container, Python 3.13.18, ffmpeg 6.1.1 |

| File | Tests | Time |
|---|---|---|
| `test_pipeline.py` | 19 | 370 s |
| `test_llm.py` | 9 | 174 s |
| `test_features.py` | 15 | 143 s |
| `test_platforms.py` | 7 | 140 s |
| `test_viral.py` | 16 | 104 s |
| `test_media.py` | 18 | 85 s |
| `test_learning.py` | 15 | 64 s |
| `test_config.py` | 1 | 0.2 s |

Times were taken with other files running at once, so they are higher than each file alone. Slowest test: `test_approve_is_idempotent_and_reject_deletes`, 104 s.

## Run it again

```bash
python -m pytest tests                       # one after another
ls tests/test_*.py | xargs -P 4 -n 1 python -m pytest   # one process per file
```

## What the tests do not prove

- **Python version.** The Dockerfile uses 3.12 and this run used 3.13. CI (F-1) should run 3.12.
- **Outside services are mocked:** Whisper, yt-dlp, AI providers and platform uploads. A green run says nothing about whether YouTube, Instagram, Facebook or TikTok accept a post today.
- **Not covered at all:** the YouTube and TikTok upload functions, YouTube sign-in, Celery mode, crash recovery, concurrent writes, and the web page.
- **Not run in this audit:** real uploads, the Telegram bot, Whisper on real speech, a real live stream, and `docker compose up`.
- **Green tests hid real bugs.** B-01 to B-11 in [PRODUCT_AUDIT.md](PRODUCT_AUDIT.md) all exist with 100 tests passing. Each fix must bring a test that fails first.

## Known limits of the suite

- It is slow because many tests render real video. That is also why it is worth keeping. New product tests should not render unless rendering is what they test.
- There is no CI, lock file, lint or type check, so "passing" depends on whatever versions were installed that day.
