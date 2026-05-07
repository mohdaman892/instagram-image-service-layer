# API Client Files

Use these files to test the API without writing requests by hand.

## Insomnia or Postman

Import:

```text
docs/postman_collection.json
```

Use `Upload Image - File Picker` to upload a real image file.

After upload, copy the returned `image_id` into the collection variable named `image_id`.

## Curl

Use:

```text
docs/curl_collection.sh
```

Set `IMAGE_PATH` if your image file is not `./sample.png`:

```bash
IMAGE_PATH="./photo.png" bash docs/curl_collection.sh
```
