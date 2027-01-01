#!/usr/bin/env bash
# Update the live Tusome AI (the VM behind ai.tusome.ug) to the newest main on GitHub.
#
# Pushing to GitHub changes nothing live: the web pages are built here, on the VM, from
# frontend/ into frontend/dist (which is not in git), and the API keeps running old code
# until it is restarted. Run this on the VM, from anywhere:
#
#     bash ~/tusome-ai/scripts/update-live.sh
#
# Settings (environment variables, all optional):
#   API_SERVICE   the systemd service that runs the API (uvicorn on 8090); default tusome-ai-api.
#                 Not found: you are told to restart the API yourself.
#
# Afterwards https://ai.tusome.ug/version.txt shows the commit that is live.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
API_SERVICE="${API_SERVICE:-tusome-ai-api}"
cd "$ROOT"

before="$(git rev-parse HEAD)"
echo "== Getting the newest main from GitHub"
git pull --ff-only origin main
after="$(git rev-parse HEAD)"
changed() { [ "$before" != "$after" ] && git diff --name-only "$before" "$after" -- "$@" | grep -q .; }

if changed backend/requirements.txt; then
  echo "== Installing the API's new Python packages"
  backend/.venv/bin/pip install -q -r backend/requirements.txt
fi

# The model that reads photos of handwriting (1.5 GB, once)
for f in Qwen3VL-2B-Instruct-Q4_K_M.gguf mmproj-Qwen3VL-2B-Instruct-Q8_0.gguf; do
  if [ ! -f "models/$f" ]; then
    echo "== Getting $f"
    curl -fL --retry 5 -C - -o "models/$f.part" "https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct-GGUF/resolve/main/$f" \
      && mv "models/$f.part" "models/$f" || echo "!! $f did not arrive: everything else works, photos cannot be read yet. Run this again later."
  fi
done

echo "== Building the web pages"
cd frontend
if changed frontend/package-lock.json || [ ! -d node_modules ]; then npm ci --no-audit --no-fund; fi
npm run build
git -C "$ROOT" log -1 --format='%h %ad %s' --date=format:'%Y-%m-%d %H:%M' > dist/version.txt
cd "$ROOT"

if changed backend/; then
  if command -v systemctl > /dev/null && systemctl list-unit-files "$API_SERVICE.service" 2> /dev/null | grep -q "$API_SERVICE"; then
    echo "== Restarting the API ($API_SERVICE)"
    sudo systemctl restart "$API_SERVICE"
  else
    echo "!! The API's code changed: restart it (uvicorn app.main:app on port 8090) so the change is used."
  fi
fi

if changed models/presets.ini; then
  echo "!! The list of models changed: restart the model server (llama-server on port 8091) so it is used."
fi

echo "== Live now: $(cat frontend/dist/version.txt)"
