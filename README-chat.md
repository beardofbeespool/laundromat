# safe-chat

Local chat UI that sanitizes everything before it reaches the model. Replaces the VS Code chat box for anything sensitive.

## Setup (once)
1. API key (you run this; never paste the key into a chat):
   `mkdir -p ~/.config/safe-chat && read -rs k && printf %s "$k" > ~/.config/safe-chat/api_key && chmod 600 ~/.config/safe-chat/api_key`
2. OCR English data (needed for images; without it images are blocked): `sudo pacman -S tesseract-data-eng`

## Run
`./run.sh` then open http://127.0.0.1:8765/ . `SAFECHAT_DRYRUN=1 ./run.sh` shows the exact payload instead of sending it.

## Guarantees
- Text and text files go through the shared **pii-guard engine** (`~/.claude/pii-guard/engine.py`), the same module the Claude Code hooks and the pii-cleanse GUI use. Rules, the salted-hash blacklist and the allow-list live only there; add terms here and pii-cleanse sees them, and vice versa.
- `extra_rules.py` is a SUPPLEMENT applied after the engine (SSN, phone, cards, `pw=` secrets, "Name: X") for gaps found by testing. Upstream into the engine, then delete rules here.
- Like pii-cleanse: if the engine "withholds" output as possibly still containing PII, sending is blocked.
- Every message stops at a review screen showing exactly what will be sent. No auto-send. Images need a per-image approval tick.
- Images: EXIF/metadata stripped, OCR (normal, inverted, sparse passes) blacks out flagged lines/words, you can draw more boxes.
- Fails closed: sanitizer or OCR error, or a canary leak at startup, means nothing is sent.
- Knowledge base (mirrors pii-cleanse): Add selection to blacklist (confirm), Add terms..., Allow selection (this session only), Reset allowed. Terms are stored as salted hashes by the engine and cannot be listed back. Manage/check/remove with `pii-blacklist`. Bare names need a blacklist entry.
- Raw input is never stored server-side; only the sanitized payload is held for sending.
- Not detectable: faces, handwriting, logos. Review images yourself.

Tests (fake data only): `python3 -I tests/test_pipeline.py`
