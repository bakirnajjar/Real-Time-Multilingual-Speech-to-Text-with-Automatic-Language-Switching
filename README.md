# Continuous LID → Dynamic STT Switching (EN/AR)

True continuous mic streaming with a small delay buffer so language ID (LID) can drive real-time switching between two Azure Speech-to-Text containers.

## What’s included
- Continuous mic streaming into LID.
- Fixed delay buffer (default 1500 ms) before audio reaches STT.
- One active STT recognizer at a time; it recreates on language change.
- Host authentication using `SpeechConfig(host=...)` so the SDK targets local containers.

## Project layout
- continuous_lid_switch_stt.py — main streaming + switching pipeline
- docker-compose.yml — local containers (EN STT, AR STT, LID)
- .env.example — environment variable template for container billing/keys
- requirements.txt — Python dependencies

## Prerequisites
- Python 3.10+
- Microphone access
- Docker (for local containers)

## Setup
1. Create a `.env` from `.env.example` and add your keys.
2. Start containers with docker-compose.
3. Install Python dependencies.
4. Run the script.

## Run
The script defaults to:
- LID: http://localhost:5002
- EN STT: http://localhost:5001
- AR STT: http://localhost:5000

Example tweaks:
- Lower delay for “more live” feel: `--delay-ms 800`
- Add overlap to reduce boundary clipping: `--overlap-ms 300`

## Notes
- Keep sample rate at 16 kHz for correct time alignment.
- If you previously exposed a key, rotate it in Azure and update your `.env`.
