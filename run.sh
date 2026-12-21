#!/bin/zsh
# Start the dashboard. Creates the virtual environment on first run, and
# installs dependencies again whenever requirements.txt changes.
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv || exit 1
fi
if [ ! -f .venv/.installed ] || [ requirements.txt -nt .venv/.installed ]; then
  .venv/bin/pip install -q -r requirements.txt && touch .venv/.installed || exit 1
fi
.venv/bin/streamlit run app.py
