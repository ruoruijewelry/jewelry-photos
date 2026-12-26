# Jewelry photo pipeline: plan

**Goal:** turn a folder of jewelry photos into consistent, well-lit images on pure white, without altering the jewelry.
We build one step at a time, and the user checks each before the next.

## Done
1. **Set up:** Python environment, settings, folders, git.
2. **Prepare photos** (`pipeline/prepare.py`): rotation, Adobe RGB to sRGB, crop closer to the jewelry. All 11 pilot photos are prepared and the crops approved.
3. **Edit a photo** (`pipeline/edit.py`): sends a photo to OpenAI, keeps every version, records cost, enforces the spending cap.
4. **Tune the prompt** (`prompt.md`): third wording approved and locked.

Edited so far; the latest version of each uses the locked prompt unless noted:
- Hammered Silver Open Cuff Ring: v2
- Emerald Wavy Silver Earings: v3
- _MG_8434: v3
- _MG_8381: v2, made with the second wording ("lying flat"); redo in the pilot

Not edited yet: Hammered Silver Amber Teardrop Earrings, Silver and Amber Drop Earrings, _MG_8382, _MG_8390, _MG_8407, _MG_8426, _MG_8439.

## Next
5. **Standardize** (free; build and test on the edits above):
   - Turn the 253-255 background into exact pure white while keeping the faint shadow and bright silver.
   - Trim 3008 to 3000 and save at the exact output size, tagged sRGB.
   - Center each piece with consistent margins.
   - Where a chain runs off an edge, keep it touching that edge so it doesn't stop in midair.
   - *Check: finished photos match side by side.*
6. **Flag changes:** compare outline, proportions, stone color and detail with the prepared photo. Allow for the piece being shifted or slightly enlarged. This only prioritizes review; it can miss changes.
7. **Review page:** local before/after view with zoom and approve, redo or reject buttons. Only approved photos reach `final/`.
8. **Run the pilot:** all 11 photos through OpenAI (about $1 for the 8 without a locked-prompt edit). Compare a few with a basic Photoshop script only if the user still wants that.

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
