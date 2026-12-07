import time

WINDOW_SECONDS = 60
MAX_GENERATES = 8


def allow_generate(buckets: dict, user_id: str) -> bool:
    now = time.time()
    hits = [t for t in buckets.get(user_id, []) if now - t < WINDOW_SECONDS]
    if len(hits) >= MAX_GENERATES:
        buckets[user_id] = hits
        return False
    hits.append(now)
    buckets[user_id] = hits
    return True
