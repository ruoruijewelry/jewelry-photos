# Jewelry photo pipeline

Turns photos of handmade jewelry into consistent product photos on pure white with
improved lighting. Hundreds of photos; the user approves the results.

## Status
**Goal now: fix what the user's girlfriend reports.** She tests the app, version 0.1, on this
Mac, which is her computer. It is installed as `/Applications/Jewelry Photos.app`. See
"Current focus" in `docs/plan.md`.

The app is now named **Batch AI Photo Editor**, from version 0.2. Her installed copy is still 0.1
under the old name until it is replaced. On first opening, 0.2 copies the old data folder and
finds the old key; the old folder stays.

Her problem reports are zips in `~/Pictures/Jewelry Photos reports` (0.1) or
`~/Pictures/Batch AI Photo Editor reports` (0.2 on). The user does not want
more test rounds, photo analysis or pilot review first, and should not be asked to test
features one by one. Untested: a real paid photo, the file and folder pickers, and saving a
key in the installed app.

Spent before the hand-off: $1.93 of the $5 cap. The installed app started from a copy of that
total and keeps its own (see Files), so it and the command-line tools no longer see each
other's new spending. Its cap is in its Settings; the tools' cap is in `settings.toml`.

## Working with the user
- One step at a time. The user checks the results before the next step starts.
- Ask before each paid run, giving the photos and expected cost.
- Show results as a before/after sheet in `review/` and open it for them. Look at close-ups
  yourself first and report what changed, including small flaws.
- Explain in plain language. Commit and push when the user agrees to it. The GitHub
  repository, `ruoruijewelry/jewelry-photos`, is public. Push over HTTPS; SSH is not set up.

## Rules
- **Do not alter the jewelry.** Shape, stones, texture and chain links must match the
  original. Lighting, background and framing may change.
- **Never modify originals**, including `examples/before/` and `examples/after/`. Write
  results elsewhere.
- **Never print, log, commit or copy the API key** in `.api_openai`. Code reads it at
  runtime; do not open the file.
- **API calls cost real money.** Tests must not call the paid API. Keep the pilot under $5.
- Photos go only to OpenAI, for editing.

## Commands
- The app: `.venv/bin/python -m pipeline.app`, or double-click `Batch AI Photo Editor.command`
- Build the packaged app and its `.dmg` installer: `./build_app.sh`, then replace the copy in `/Applications`. Raise
  `VERSION` in `pipeline/app.py` first.
- Prepare photos: `.venv/bin/python -m pipeline.prepare [--from examples/before]`
- Edit photos (**paid** with `--pay`): `.venv/bin/python -m pipeline.edit "<name>" --pay`
- Standardize edits (free): `.venv/bin/python -m pipeline.standardize ["<name>"]`
- Flag changes (free): `.venv/bin/python -m pipeline.compare ["<name>"]`
- Review and approve (free): `.venv/bin/python -m pipeline.review` opens a local page
- Tests: `.venv/bin/python -m unittest`

For several paid edits, run one process per photo at the same time; each takes about 30 s.

## Files
- `prompt.md`: the approved editing prompt. `examples/prompt.md` is the user's original.
- `settings.toml`: model, output sizes, folders, spending cap. `photos.toml`: optional crop
  and size for single photos.
- `work/prepared/<name>.png`: upright, sRGB, cropped input for the edit. The `.json` beside
  it has the crop box and output size.
- `work/edited/<name>/v1.png, v2.png, ...`: raw results, never overwritten. The `.json`
  beside each has its cost, prompt and size.
- `work/standardized/<name>.png`: finished version of the newest edit. The `.json` beside it
  has the source version, scale and shift.
- `work/compared/<name>.json, .jpg`: flagged spots, in pixels of the raw edit shrunk to a
  1500 long side. `review/flagged.jpg` shows the most suspicious photos.
- `work/decisions.json`: the user's approve, redo and reject choices. Only the review page
  writes it and `final/`; a choice counts only for the version that was shown.
- `pipeline/app.py`, `app.html`: the app, one pywebview window that shows pages served to this
  Mac only. Its Review tab is `review.html`. `pipeline/batch.py` runs the steps. The user
  chose a single window over mixing browser and desktop.
- `work/app/`: the app's own photos, laid out like `work/`, plus `choices.json` (its settings).
  Approved photos go to the folder picked in the app, and existing files are never replaced.
- `~/Library/Application Support/Batch AI Photo Editor/work/` (0.1: `Jewelry Photos`): the installed app's photos, settings,
  spending and `app/errors.jsonl`. These are her real data; never delete them.
- `originals/` is for the user's full set (empty so far), `review/` for sheets to check,
  `final/` for approved photos only.
- Photos and these folders are not in git, so they exist only on this Mac.

## Decisions
- Shipping: an unsigned `.dmg` on GitHub Releases. The user chose not to join Apple's paid
  developer program, so other Macs need "Open Anyway"; the README explains it. The file must
  stay named `Batch-AI-Photo-Editor.dmg` for the README's download link to work.
- Editing: OpenAI `gpt-image-2.6-sunburst`, high quality, through `/v1/images/edits`.
  Omit `input_fidelity`. Photoshop 2026 is installed and is the fallback for pieces the
  model keeps altering.
- Cost: about $0.12 for 2000x2000 and $0.11 for 3000x2000 or 2000x3000. This model's page
  says the Batch API is not supported, so do not plan on half price.
- Output: 2000x2000 when the jewelry fits, otherwise 3000x2000 or 2000x3000. Crops are
  never enlarged.
- The API needs sides that are multiples of 16, so 3000 is requested as 3008 and the raw
  result must be trimmed.
- Look: pure white (255) with a faint shadow close to the jewelry. Raw results have a
  253-255 background, which step 5 corrects.
- Framing: centered, at least 10% margin, never enlarged, so small pieces fill less of the
  frame. The user accepted this, and off-center pieces whose chains leave by two edges.
- Prompt wording must be true of every photo. The user rejected "lying flat" because some
  pieces are propped up. The prompt follows the pose and shadow in each photo instead.
- Chains: show only the chain visible in the photo, ending or fading near the top where it
  enters a card slit. Never invent extra chain. Remove loose chain showing beyond the card.

## Known limits of the model
- Redraws out-of-focus chain as crisp, tidy links that are not the exact originals.
- Slightly changes tiny facets, prongs and pits, differently on each try. The user called
  the results excellent; this level of accuracy is acceptable.
- Can shift or slightly enlarge the piece (`_MG_8434` v3), and extend a chain to the edge of
  the photo (same edit). `pipeline/compare.py` flags both.

## About the photos
- Camera files are 6240x4160 JPG in **Adobe RGB**. They have **no embedded profile**; only
  EXIF (interop index `R03`) says so, and most libraries ignore that.
  `load_upright_srgb` in `pipeline/prepare.py` handles this and EXIF rotation; use it.
- Use the JPGs. The WEBPs in `examples/before/` are small, heavily compressed copies.
- `examples/before/` has the 11 pilot photos: 4 pieces with a finished ChatGPT version in
  `examples/after/`, plus 7 necklaces (`_MG_*.JPG`) without one. One pair differs in
  spelling: "Earings" in before, "Earrings" in after.
- Hard cases: fine chains that leave the frame, chains passing through slits in a display
  card, loose chain behind the card, clear tape touching the jewelry, stray hairs, dust.

## Tools
- `.claude/agents/photo-reviewer.md`: read-only before/after accuracy check. Not used yet.
- Python 3.13 in `.venv/`. Direct dependencies are in `requirements.in`, exact versions in
  `requirements.txt`.
- Homebrew here is in `/usr/local` on an Apple silicon Mac and may build from source, which
  is slow. Prefer prebuilt downloads. `gh` is installed and signed in as ruoruijewelry.
