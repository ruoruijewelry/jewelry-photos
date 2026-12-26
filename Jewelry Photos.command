#!/bin/zsh
# Double-click to open the app.
cd "${0:A:h}" && exec .venv/bin/python -m pipeline.app
