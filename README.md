# Batch AI Photo Editor

A Mac app that turns batches of photos into consistent product photos: pure white
background, better light, same framing. It is designed for jewelry.

It sends your photos to OpenAI for editing, marks places where the jewelry may have changed,
and lets you compare each result with your photo. Only the ones you approve are saved, and
your original photos are never changed.

## What you need

- A Mac with an Apple chip (M1 or newer) and macOS 14 or newer
- An OpenAI API account with credit. This is separate from a ChatGPT subscription.
  Editing one photo costs about $0.12, paid to OpenAI.

## Install

1. **[Download Batch AI Photo Editor](https://github.com/ruoruijewelry/batch-ai-photo-editor/releases/latest/download/Batch-AI-Photo-Editor.dmg)**.
2. Open the downloaded file and drag **Batch AI Photo Editor** onto the **Applications** folder
   beside it.
3. Open **Batch AI Photo Editor** from your Applications folder. Your Mac will refuse the first
   time. Press **Done**, not "Move to Trash".
4. Open **System Settings**, then **Privacy & Security**. Scroll down to the message about
   Batch AI Photo Editor and press **Open Anyway**. Confirm with your Mac password.

You only do steps 3 and 4 once for each version. Your Mac asks because the app is not
registered with Apple, so Apple has not checked it. Only continue if you downloaded it from
this page. If **Open Anyway** is missing, try to open the app again first: the button
disappears after about an hour.

**To update,** quit the app and repeat these steps, choosing **Replace** when asked. Your
photos, settings and key are kept.

## Set up your OpenAI key

You only do this once.

1. Sign in at [platform.openai.com](https://platform.openai.com) and add credit under
   **Billing**.
2. Open **API keys** and create a key. It starts with `sk-`. Copy it right away, because
   OpenAI shows it only once.
3. In the app, open **Settings**, paste the key and press **Save key**. It is stored in your
   Mac's keychain.

Treat the key like a password: anyone who has it can spend your credit. If OpenAI says your
organization must be verified, follow
[its instructions](https://help.openai.com/en/articles/10910291-api-organization-verification).

## Use

1. On the **Photos** tab, press **Add photos**. Start with one or two.
2. Choose where to save approved photos and the most you want to spend.
3. Press **Start**. The app shows the expected cost and sends nothing until you press
   **Send photos**.
4. In the **Review** tab, zoom in and compare each result with your photo:
   - **Approve** saves the finished photo in your folder.
   - **Redo** marks it for another try. Say what was wrong, then press **Start** again on the
     Photos tab. Each try costs the same again.
   - **Reject** means you don't want to use it.

**Check every photo before you use it.** The AI can change small details or add things, such
as extra chain, and the app does not catch every change.

The **Guide** tab in the app explains more. If something goes wrong, press **Report a
problem**. It saves a file on your Mac that you can send to whoever is helping you. The file
includes your photo if you pick one, but never your key.

## Privacy

Photos you send for editing go to OpenAI and nowhere else. Everything else stays on your Mac.

## For developers

You need Python 3.13.

```sh
git clone https://github.com/ruoruijewelry/batch-ai-photo-editor.git
cd batch-ai-photo-editor
python3.13 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m pipeline.app
```

- Run the tests, which never call the paid API: `.venv/bin/python -m unittest`
- Build the packaged app and its `.dmg` installer in `build/dist/`: `./build_app.sh`
