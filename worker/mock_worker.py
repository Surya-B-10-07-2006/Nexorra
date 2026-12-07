"""Same claim / heartbeat / upload contract as the GPU worker, without torch."""

import os

from pymongo import MongoClient

from nexorra_worker import poll_forever


def main():
    uri = os.environ["MONGODB_URI"]
    backend = os.environ["BACKEND_URL"]
    token = os.environ["WORKER_TOKEN"]
    db = MongoClient(uri)["nexorra"]
    poll_forever(db, os.environ.get("WORKER_ID", "mock"), backend, token, pipeline="mock", once=os.environ.get("MOCK_ONCE") == "1")


if __name__ == "__main__":
    main()
