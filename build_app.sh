#!/bin/zsh
# Make the packaged app: build/dist/Jewelry Photos.app. It must not contain the API key.
set -e
cd "${0:A:h}"
mkdir -p build
print 'from pipeline.app import main\nmain()' > build/launch.py
.venv/bin/pyinstaller --noconfirm --windowed --log-level WARN \
  --name "Jewelry Photos" --osx-bundle-identifier local.jewelry-photos \
  --paths . --specpath build --workpath build/work --distpath build/dist \
  --add-data "$PWD/settings.toml:." --add-data "$PWD/prompt.md:." \
  --add-data "$PWD/pipeline/app.html:pipeline" \
  --add-data "$PWD/pipeline/review.html:pipeline" \
  --add-data "$PWD/pipeline/guide.html:pipeline" \
  build/launch.py
app="build/dist/Jewelry Photos.app"
if [[ -n "$(find "$app" -name '.api_openai')" ]]; then
  print "Stop: the API key is in the app." >&2
  exit 1
fi
"$app/Contents/MacOS/Jewelry Photos" --check
print "Made $app"
