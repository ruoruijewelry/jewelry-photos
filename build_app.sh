#!/bin/zsh
# Make the packaged app and its installer: build/dist/Batch AI Photo Editor.app and
# build/dist/Batch-AI-Photo-Editor.dmg. They must not contain the API key.
set -e
cd "${0:A:h}"
name="Batch AI Photo Editor"
app="build/dist/$name.app"
dmg="build/dist/Batch-AI-Photo-Editor.dmg"  # the README's download link needs this exact name
version="$(.venv/bin/python -c 'from pipeline.app import VERSION; print(VERSION)')"
mkdir -p build
print 'from pipeline.app import main\nmain()' > build/launch.py
.venv/bin/pyinstaller --noconfirm --windowed --log-level WARN \
  --name "$name" --osx-bundle-identifier local.batch-ai-photo-editor \
  --paths . --specpath build --workpath build/work --distpath build/dist \
  --add-data "$PWD/settings.toml:." --add-data "$PWD/prompt.md:." \
  --add-data "$PWD/pipeline/app.html:pipeline" \
  --add-data "$PWD/pipeline/review.html:pipeline" \
  --add-data "$PWD/pipeline/guide.html:pipeline" \
  build/launch.py
if [[ -n "$(find "$app" -name '.api_openai')" ]]; then
  print "Stop: the API key is in the app." >&2
  exit 1
fi
plutil -replace CFBundleShortVersionString -string "$version" "$app/Contents/Info.plist"
plutil -replace LSMinimumSystemVersion -string 14.0 "$app/Contents/Info.plist"  # numpy and scipy need it
codesign --force --deep --sign - "$app"  # the changes above undo PyInstaller's signature
codesign --verify --deep --strict "$app"
"$app/Contents/MacOS/$name" --check

# The installer window shows the app beside a shortcut to Applications.
rm -rf build/dmg
mkdir build/dmg
ditto "$app" "build/dmg/$name.app"
ln -s /Applications build/dmg/Applications
hdiutil create -quiet -ov -format UDZO -volname "$name" -srcfolder build/dmg "$dmg"
rm -rf build/dmg
print "Made $app and $dmg, version $version"
