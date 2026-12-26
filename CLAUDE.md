# Jewelry photo pipeline

Turns photos of handmade jewelry into consistent product photos on pure white with
improved lighting. Hundreds of photos; the user approves the results.

## Status
Step 1 (setup) is done. No pipeline
code yet; step 2 (prepare photos) is next. The plan is in `docs/plan.md`. Work one
step at a time and let the user check each step before starting the next. Update this
section as steps are finished.

## Rules
- **Do not alter the jewelry.** Shape, stones, texture and chain links must match the
  original. Lighting, background and framing may change.
- **Never modify originals**, including `examples/before/` and `examples/after/`. Write
  results elsewhere.
- **Never print, log, commit or copy the API key** in `.api_openai`. Code reads it at
  runtime; do not open the file.
- **API calls cost real money** ($10 of credit at the start). Say the expected cost
  before a paid run, record the actual cost, and keep the pilot under $5 in total. Tests
  must not call the paid API.
- Photos go only to OpenAI, for editing.

## Decisions
- Editing: OpenAI `gpt-image-2.6-sunburst`, high quality, through `/v1/images/edits`.
  Omit `input_fidelity`. Photoshop 2026 is installed and is the fallback for pieces the
  model keeps altering.
- Output: 2000x2000 by default; 2000x3000, 3000x2000 and custom sizes per run or photo.
  API sides must be multiples of 16, so request 3008 and trim to 3000.
- Look: pure white (255) with a subtle shadow. The model tends to return 253-254, so
  correct it in code.
- Prompt: start from `examples/prompt.md`, adding lighting instructions.
- Chains: show only the chain visible in the photo, ending or fading near the top where it
  enters a card slit. Never invent extra chain.

## About the photos
- Camera files are 6240x4160 JPG in **Adobe RGB**. Convert to sRGB using the embedded
  profile; dropping the profile dulls the stones. Apply EXIF rotation first.
- Use the JPGs. The WEBPs in `examples/before/` are small, heavily compressed copies.
- `examples/before/` has 4 pieces with a finished version in `examples/after/`, plus 7
  necklaces (`_MG_*.JPG`) without one. One pair differs in spelling: "Earings" in
  before, "Earrings" in after.
- Hard cases: fine chains that leave the frame, chains passing through slits in a display
  card, loose chain behind the card, clear tape touching the jewelry, stray hairs, dust.
- Jewelry often fills little of the frame, so crop closer before editing. Do not cut
  through a pendant or assume the whole chain is visible.

## Tools
- `.claude/agents/photo-reviewer.md`: read-only before/after accuracy check.
- Python 3.13 in `.venv/`; run code with `.venv/bin/python`. Direct dependencies are in
  `requirements.in`, exact versions in `requirements.txt`. Settings are in `settings.toml`.
- Homebrew here is in `/usr/local` on an Apple silicon Mac and may build from source, which
  is slow. Prefer prebuilt downloads. `gh` is installed.
