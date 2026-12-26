# Jewelry photo pipeline

Turns photos of handmade jewelry into consistent product photos on pure white with
improved lighting. Hundreds of photos; the user approves the results.

## Status
Step 1 (setup) is done. Step 2 (`pipeline/prepare.py`) is done; the user approved
the crops. Step 3 (`pipeline/edit.py`) is done; the user called the first
edit, the cuff ring, excellent, so it is the accuracy standard. Step 4 (tune the prompt) is
in progress. The plan is in `docs/plan.md`. Work one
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
- Output: 2000x2000 when the jewelry fits, otherwise 3000x2000 or 2000x3000. Defaults are in
  `settings.toml`, per-photo sizes and crops in `photos.toml`. Crops are never enlarged.
  API sides must be multiples of 16, so request 3008 and trim to 3000.
- Look: pure white (255) with a subtle shadow. The model tends to return 253-254, so
  correct it in code.
- Prompt: `prompt.md`, based on the user's `examples/prompt.md` plus lighting and chains.
- Cost: 2000x2000 at high quality measured $0.117 (29 s). Larger sizes not measured yet.
  This model's page says the Batch API is not supported, so do not plan on half price.
- Chains: show only the chain visible in the photo, ending or fading near the top where it
  enters a card slit. Never invent extra chain.

## About the photos
- Camera files are 6240x4160 JPG in **Adobe RGB**. They have **no embedded profile**;
  only EXIF (interop index `R03`) says so, and most libraries ignore that.
  `load_upright_srgb` in `pipeline/prepare.py` handles this and EXIF rotation; use it.
- Use the JPGs. The WEBPs in `examples/before/` are small, heavily compressed copies.
- `examples/before/` has 4 pieces with a finished version in `examples/after/`, plus 7
  necklaces (`_MG_*.JPG`) without one. One pair differs in spelling: "Earings" in
  before, "Earrings" in after.
- Hard cases: fine chains that leave the frame, chains passing through slits in a display
  card, loose chain behind the card, clear tape touching the jewelry, stray hairs, dust.
- Jewelry often fills little of the frame, so crop closer before editing. Do not cut
  through a pendant or assume the whole chain is visible.

## Commands
- Prepare photos: `.venv/bin/python -m pipeline.prepare [--from examples/before]`
- Edit photos (**paid** with `--pay`): `.venv/bin/python -m pipeline.edit "<name>" --pay`
- Tests: `.venv/bin/python -m unittest`

## Tools
- `.claude/agents/photo-reviewer.md`: read-only before/after accuracy check.
- Python 3.13 in `.venv/`; run code with `.venv/bin/python`. Direct dependencies are in
  `requirements.in`, exact versions in `requirements.txt`. Settings are in `settings.toml`.
- Homebrew here is in `/usr/local` on an Apple silicon Mac and may build from source, which
  is slow. Prefer prebuilt downloads. `gh` is installed.
