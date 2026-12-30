#!/bin/sh
# Build the frontend and deploy to Vercel. First-time setup is described in the README.
set -eu
cd "$(dirname "$0")/.."
(cd frontend && npm ci --no-audit --no-fund && npm run build)
rm -rf public
cp -r frontend/dist public
exec npx --yes vercel@latest deploy --prod --yes "$@"
