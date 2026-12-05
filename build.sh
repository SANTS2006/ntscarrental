#!/usr/bin/env bash
# Run by Render on every deploy: builds the website, prepares Django and updates the database.
set -o errexit

if [ -z "${DATABASE_URL:-}" ]; then
  echo "DATABASE_URL is not set. Add your Neon connection string in the Render dashboard." >&2
  exit 1
fi

cd frontend
npm ci --include=dev
npm run build
cd ../backend
pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate --no-input
python manage.py createcachetable
