"""Entry point: `flask --app wsgi run --debug` locally, or `gunicorn wsgi:app` in production."""
from app import create_app

app = create_app()
