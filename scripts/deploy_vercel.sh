#!/bin/sh
# Build the frontend and deploy to Vercel. First-time setup is described in the README.
set -eu
cd "$(dirname "$0")/.."
(cd frontend && npm ci --no-audit --no-fund && npm run build)
rm -rf public
cp -r frontend/dist public
if [ -n "$(git status --porcelain)" ]; then echo "commit your changes first, so that /healthz names the right commit" >&2; exit 1; fi
exec npx --yes vercel@latest deploy --prod --yes --env "AGENTSENTINEL_COMMIT=$(git rev-parse HEAD)" "$@"
