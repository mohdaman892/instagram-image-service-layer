# Instagram Image Service Layer

This project is a small backend for uploading, listing, downloading, and deleting images.

It runs locally with:

- LocalStack, which pretends to be AWS on your machine
- API Gateway, for HTTP APIs
- Lambda, for Python code
- S3, for image files
- DynamoDB, for image metadata

## 1. Install Requirements

You need these installed first:

- Docker Desktop
- Python 3.9 or newer
- AWS CLI v2
- Make, optional

Create a Python virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
```

On macOS/Linux:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

## 2. Start LocalStack

```bash
make localstack-up
```

Without Make:

```bash
docker compose -f infra/docker-compose.yml up -d
```

## 3. Deploy the Local API

```bash
make deploy-local
```

Without Make:

```bash
python infra/scripts/deploy_local.py
```

This creates the local S3 bucket, DynamoDB table, Lambda function, and API Gateway.

The API base URL is saved here:

```text
.localstack/api-url.txt
```

## 4. Check Health

Open this in a browser after replacing the API URL with the value from `.localstack/api-url.txt`:

```text
{API_URL}/health
```

Example:

```text
http://localhost:4566/restapis/your-api-id/local/_user_request_/health
```

Expected response:

```json
{"status":"ok"}
```

## 5. Test With Insomnia or Postman

Import this file:

```text
docs/postman_collection.json
```

Then:

1. Open the `Upload Image - File Picker` request.
2. Choose an image in the `file` field.
3. Send the request.
4. Copy the returned `image_id`.
5. Put that value into the collection variable named `image_id`.
6. Try list, view, download, and delete requests.

If you redeploy the API and the API id changes, update the collection variable named `base_url`.

## 6. API Endpoints

| Method | Path | What it does |
| --- | --- | --- |
| `GET` | `/health` | Checks that the API is running |
| `POST` | `/images` | Uploads an image and metadata |
| `GET` | `/images` | Lists images |
| `GET` | `/images/{image_id}` | Shows image metadata and a temporary S3 download URL |
| `GET` | `/images/{image_id}/download` | Downloads the actual image file |
| `DELETE` | `/images/{image_id}` | Deletes the image and metadata |

List filters:

```text
/images?owner_id=user-123
/images?content_type=image/png
/images?tag=sample
```

## 7. Curl Examples

Upload an image file:

```bash
API_URL="$(cat .localstack/api-url.txt)"
curl -X POST "${API_URL}/images" \
  -F "owner_id=user-123" \
  -F "caption=hello" \
  -F "tags=travel,sunset" \
  -F "file=@photo.png"
```

List images:

```bash
curl "$(cat .localstack/api-url.txt)/images"
```

Download an image:

```bash
curl "$(cat .localstack/api-url.txt)/images/{image_id}/download" --output downloaded-image
```

Delete an image:

```bash
curl -X DELETE "$(cat .localstack/api-url.txt)/images/{image_id}"
```

There is also a curl helper file:

```text
docs/curl_collection.sh
```

## 8. Run Tests

```bash
make test
```

Without Make:

```bash
pytest -q
```

## 9. Useful Commands

```bash
make localstack-up
make deploy-local
make upload-sample
make test
make lint
make format
make localstack-down
```

## 10. API Documentation

OpenAPI documentation is here:

```text
openapi.yaml
```
