#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:4566/restapis/kugbvdadcs/local/_user_request_}"
IMAGE_PATH="${IMAGE_PATH:-./sample.png}"
IMAGE_ID="${IMAGE_ID:-replace-with-uploaded-image-id}"

curl "${BASE_URL}/health"

curl -X POST "${BASE_URL}/images" \
  -F "owner_id=user-123" \
  -F "caption=Uploaded from curl" \
  -F "tags=sample,local" \
  -F "file=@${IMAGE_PATH}"

curl -X POST "${BASE_URL}/images" \
  -H "Content-Type: application/json" \
  -d '{
    "owner_id": "user-123",
    "file_name": "sample.png",
    "content_type": "image/png",
    "caption": "Local sample upload",
    "tags": ["sample", "local"],
    "image_base64": "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMB/axFZ9sAAAAASUVORK5CYII="
  }'

curl "${BASE_URL}/images"
curl "${BASE_URL}/images?owner_id=user-123"
curl "${BASE_URL}/images?content_type=image/png"
curl "${BASE_URL}/images?tag=sample"
curl "${BASE_URL}/images/${IMAGE_ID}"
curl -L "${BASE_URL}/images/${IMAGE_ID}/download" --output downloaded-image
curl -X DELETE "${BASE_URL}/images/${IMAGE_ID}"
