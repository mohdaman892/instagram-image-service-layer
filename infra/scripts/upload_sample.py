"""Upload a tiny sample image through the local API."""

from __future__ import annotations

import base64
import json
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
API_URL_PATH = ROOT_DIR / ".localstack" / "api-url.txt"


def main() -> None:
    api_url = API_URL_PATH.read_text(encoding="utf-8").strip().rstrip("/")
    payload = {
        "owner_id": "local-developer",
        "file_name": "sample.png",
        "content_type": "image/png",
        "caption": "LocalStack sample upload",
        "tags": ["sample", "local"],
        "image_base64": base64.b64encode(_tiny_png()).decode("ascii"),
    }
    request = urllib.request.Request(
        f"{api_url}/images",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        print(response.read().decode("utf-8"))


def _tiny_png() -> bytes:
    return base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMB/axF"
        "Z9sAAAAASUVORK5CYII="
    )


if __name__ == "__main__":
    main()
