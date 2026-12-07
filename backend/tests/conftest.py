import os

os.environ.setdefault("JWT_SECRET", "test-jwt-secret-that-is-at-least-32-characters-long")
os.environ.setdefault("WORKER_TOKEN", "test-worker-token-that-is-at-least-32-chars-long")
os.environ.setdefault("DB_MODE", "local")
