# Jewelry photo pipeline: plan

**Goal:** turn a folder of jewelry photos into consistent, well-lit images on pure white, without altering the jewelry.
We build one step at a time, and you check each before the next.

## Inputs
- Received: 4 before/after pairs, 7 harder necklace photos, full-size camera JPGs, your prompt, output size, and an API key in `.api_openai` (never printed or shared)
- Default output: 2000x2000, with 2000x3000, 3000x2000 or a custom size available per run or per photo
- Default look: pure white with a subtle shadow, as in your examples
- That makes 11 pilot photos, enough for step 8

## Build steps
1. **Set up:** current Python version and environment, settings file, and `originals/`, `work/`, `review/` and `final/` folders. Originals are never modified.
2. **Prepare photos:** fix rotation, convert Adobe RGB color to sRGB, accept JPG/WEBP/HEIC/PNG, and crop closer to the jewelry so it gets more detail. *Check: every pilot photo opens correctly.*
3. **Edit one photo:** send it to `gpt-image-2.6-sunburst` at high quality; record the actual cost. *Check: you like the result.*
4. **Tune the prompt:** adjust on 3 photos against your finished examples, starting from your prompt and adding lighting instructions, then lock the wording.
5. **Standardize:** code turns near-white (253-254) into pure white (255) while keeping the shadow, then sets centering, margins and size. *Check: finished photos match side by side.*
6. **Flag changes:** compare the jewelry's outline, color and detail with the original. This only prioritizes review; it can miss changes.
7. **Review page:** local before/after view with zoom and approve, redo or reject buttons. Only approved photos reach `final/`.
8. **Run the pilot:** all 11 photos through OpenAI, and the same set through a basic Photoshop script.

## Decision point: you pick the method
- Compare jewelry accuracy, appearance, cost per photo and redo rate.
- Default: OpenAI if the jewelry stays accurate; Photoshop for pieces it keeps altering.

## Full run
9. **Make it reliable:** retries, resume after interruption, no paying twice for a finished photo, and a hard spending cap.
10. **Test batch pricing:** use the half-price rate only if it supports these edits.
11. **Process in groups of about 25:** review each group before starting the next.
12. **Hand off:** one command to run it, plus a short guide for future photos.

## Budget
- Pilot: capped at $5 of your $10 credit. The earlier $10-15 per 100 photos was for 1024x1024; 2000-pixel output may cost more, so step 3 measures it.
- Photos are uploaded to OpenAI for editing; everything else stays on your Mac.
