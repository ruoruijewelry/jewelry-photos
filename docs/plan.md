# Jewelry photo pipeline: plan

**Goal:** turn a folder of jewelry photos into consistent, well-lit images on pure white, without altering the jewelry.
We build one step at a time, and the user checks each before the next.

## Done
1. **Set up:** Python environment, settings, folders, git.
2. **Prepare photos** (`pipeline/prepare.py`): rotation, Adobe RGB to sRGB, crop closer to the jewelry. All 11 pilot photos are prepared and the crops approved.
3. **Edit a photo** (`pipeline/edit.py`): sends a photo to OpenAI, keeps every version, records cost, enforces the spending cap.
4. **Tune the prompt** (`prompt.md`): third wording approved and locked.
5. **Standardize** (`pipeline/standardize.py`): pure white background with the shadow kept, exact size, sRGB tag, centered with at least a 10% margin. Chains that run off an edge still reach it. Approved on the four edits below; shrinking an oversized piece is covered only by tests so far.
6. **Flag changes** (`pipeline/compare.py`): lines each edit up with its prepared photo and marks spots that moved, differ, went missing or changed color. Caught 33 of 36 areas damaged on purpose; the misses were on necklaces. Cannot judge the color of clear or very pale stones, and gives some false alarms.

Edited so far; the latest version of each uses the locked prompt unless noted:
- Hammered Silver Open Cuff Ring: v2
- Emerald Wavy Silver Earings: v3
- _MG_8434: v3; redo in the pilot, because it is 6% larger and the right chain was extended to the top edge
- _MG_8381: v2, made with the second wording ("lying flat"); redo in the pilot

Not edited yet: Hammered Silver Amber Teardrop Earrings, Silver and Amber Drop Earrings, _MG_8382, _MG_8390, _MG_8407, _MG_8426, _MG_8439.

## Current focus: her feedback
The app was handed over on Dec 26, 2026 as version 0.1. Her computer is this Mac, so no Windows version is needed.

- `./build_app.sh` makes the app and its installer. Version 0.2 is installed as `/Applications/Batch AI Photo Editor.app` and published on GitHub; 0.1 was named Jewelry Photos. It needs neither Python nor this folder.
- Settings has the overall spending cap. It started at $5, with the $1.93 already spent counted.
- "Report a problem" saves one zip in `~/Pictures`, in the folder "Batch AI Photo Editor reports" ("Jewelry Photos reports" in 0.1): her note, the photo before and after, settings and recent errors, never the key.
- The guide is the app's Guide tab (`pipeline/guide.html`). It opens first until a key is saved.

Not tried yet: a real paid photo, the file and folder pickers, and saving a key in the installed app.

Known gap: the change check does not notice things the AI adds. In _MG_8407 it turned the card slits into chain.

Everything under "Next" and "Full run" waits for her feedback.

## Next
7. **Review page:** local before/after view with zoom and approve, redo or reject buttons. Only approved photos reach `final/`.
8. **Run the pilot** (edited; 7 photos still to review)**:** all 11 photos through OpenAI (about $1.10 for 9: the 7 not edited yet, plus redos of _MG_8381 and _MG_8434). Compare a few with a basic Photoshop script only if the user still wants that.

## Decision point: the user picks the method
- Compare jewelry accuracy, appearance, cost per photo and redo rate.
- Default: OpenAI, which is doing well so far; Photoshop for pieces it keeps altering.

## Full run
9. **Make it reliable:** retries, resume after interruption, no paying twice for a finished photo, a higher cap agreed with the user.
10. **Process in groups of about 25:** review each group before starting the next.
11. **Hand off:** one command to run it, plus a short guide for future photos.

Batch pricing was dropped: the model's page says it isn't supported.

## Budget
- Pilot: $1.12 spent of the $5 cap, from $10 of credit.
- Full run: about $11-12 per 100 photos, or $17-18 with 50% extra for redos. Credit must be topped up first for hundreds of photos.
