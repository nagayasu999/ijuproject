web: gunicorn config.wsgi --workers=2 --timeout=25 --max-requests=500 --max-requests-jitter=30
release: python manage.py migrate --noinput
