"""Unit tests for the Lambda API handler."""

from __future__ import annotations

import base64
import json
from typing import Any
from unittest.mock import Mock

from botocore.exceptions import EndpointConnectionError

from src.handlers.api_handler import ApiServices, lambda_handler, route_request
from src.models.image_metadata import ImageMetadata
from src.models.responses import HealthResponse
from src.services.health_service import HealthService
from src.services.image_service import ImageNotFoundError, ImageService


class LambdaContext:
    """Small Lambda context test double."""

    def __init__(self, remaining_ms: int = 30_000) -> None:
        self._remaining_ms = remaining_ms

    def get_remaining_time_in_millis(self) -> int:
        return self._remaining_ms


def test_route_health_success() -> None:
    services = _services()
    services.health.check.return_value = HealthResponse(status="ok")

    response = route_request({"httpMethod": "GET", "path": "/health"}, LambdaContext(), services)

    assert response["statusCode"] == 200
    assert json.loads(response["body"]) == {"status": "ok"}
    services.health.check.assert_called_once_with()


def test_route_upload_image_success() -> None:
    services = _services()
    services.images.upload.return_value = _metadata()

    response = route_request(
        {
            "httpMethod": "POST",
            "path": "/images",
            "body": json.dumps({"owner_id": "u1"}),
        },
        LambdaContext(),
        services,
    )

    assert response["statusCode"] == 201
    body = json.loads(response["body"])
    assert body["image"]["image_id"] == "img-1"
    services.images.upload.assert_called_once_with({"owner_id": "u1"})


def test_route_upload_image_with_multipart_file_success() -> None:
    services = _services()
    services.images.upload_file.return_value = _metadata()
    boundary = "----test-boundary"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="owner_id"\r\n\r\n'
        "u1\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="caption"\r\n\r\n'
        "hello\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="tags"\r\n\r\n'
        "cat,local\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="cat.png"\r\n'
        "Content-Type: image/png\r\n\r\n"
        "png-bytes\r\n"
        f"--{boundary}--\r\n"
    )

    response = route_request(
        {
            "httpMethod": "POST",
            "path": "/images",
            "headers": {"Content-Type": f"multipart/form-data; boundary={boundary}"},
            "body": base64.b64encode(body.encode("utf-8")).decode("ascii"),
            "isBase64Encoded": True,
        },
        LambdaContext(),
        services,
    )

    assert response["statusCode"] == 201
    upload_request = services.images.upload_file.call_args.args[0]
    assert upload_request.owner_id == "u1"
    assert upload_request.file_name == "cat.png"
    assert upload_request.content_type == "image/png"
    assert upload_request.image_bytes == b"png-bytes"
    assert upload_request.tags == ("cat", "local")


def test_route_upload_invalid_json_returns_400() -> None:
    services = _services()

    response = route_request(
        {"httpMethod": "POST", "path": "/images", "body": "{"},
        LambdaContext(),
        services,
    )

    assert response["statusCode"] == 400
    assert json.loads(response["body"])["error"]["code"] == "invalid_json"
    services.images.upload.assert_not_called()


def test_route_list_images_with_filters() -> None:
    services = _services()
    services.images.list.return_value = [_metadata()]

    response = route_request(
        {
            "httpMethod": "GET",
            "path": "/images",
            "queryStringParameters": {"owner_id": "u1", "tag": "cat"},
        },
        LambdaContext(),
        services,
    )

    assert response["statusCode"] == 200
    assert json.loads(response["body"])["images"][0]["image_id"] == "img-1"
    filters = services.images.list.call_args.args[0]
    assert filters.owner_id == "u1"
    assert filters.tag == "cat"


def test_route_get_image_download_success() -> None:
    services = _services()
    services.images.get_download.return_value = {
        "image": _metadata().to_dict(),
        "download_url": "http://example.com/download",
    }

    response = route_request(
        {"httpMethod": "GET", "path": "/images/img-1"},
        LambdaContext(),
        services,
    )

    assert response["statusCode"] == 200
    assert json.loads(response["body"])["download_url"] == "http://example.com/download"
    services.images.get_download.assert_called_once_with("img-1")


def test_route_download_image_bytes_success() -> None:
    services = _services()
    services.images.download_file.return_value = (_metadata(), b"image-bytes")

    response = route_request(
        {"httpMethod": "GET", "path": "/images/img-1/download"},
        LambdaContext(),
        services,
    )

    assert response["statusCode"] == 200
    assert response["headers"]["Content-Type"] == "image/png"
    assert response["isBase64Encoded"] is True
    assert base64.b64decode(response["body"]) == b"image-bytes"


def test_route_delete_image_success() -> None:
    services = _services()

    response = route_request(
        {"httpMethod": "DELETE", "path": "/images/img-1"},
        LambdaContext(),
        services,
    )

    assert response["statusCode"] == 200
    assert json.loads(response["body"]) == {"deleted": True, "image_id": "img-1"}
    services.images.delete.assert_called_once_with("img-1")


def test_route_missing_image_returns_404() -> None:
    services = _services()
    services.images.get_download.side_effect = ImageNotFoundError("Image img-1 was not found.")

    response = route_request(
        {"httpMethod": "GET", "path": "/images/img-1"},
        LambdaContext(),
        services,
    )

    assert response["statusCode"] == 404


def test_route_missing_path_returns_validation_error() -> None:
    services = _services()

    response = route_request({"httpMethod": "GET"}, LambdaContext(), services)

    assert response["statusCode"] == 400
    assert json.loads(response["body"])["error"]["code"] == "invalid_request"
    services.health.check.assert_not_called()


def test_route_unknown_path_returns_404() -> None:
    services = _services()

    response = route_request({"httpMethod": "GET", "path": "/unknown"}, LambdaContext(), services)

    assert response["statusCode"] == 404
    services.health.check.assert_not_called()


def test_route_wrong_method_returns_405() -> None:
    services = _services()

    response = route_request({"httpMethod": "POST", "path": "/health"}, LambdaContext(), services)

    assert response["statusCode"] == 405
    services.health.check.assert_not_called()


def test_route_low_remaining_time_returns_503() -> None:
    services = _services()

    response = route_request({"httpMethod": "GET", "path": "/health"}, LambdaContext(200), services)

    assert response["statusCode"] == 503
    assert json.loads(response["body"])["error"]["code"] == "timeout_risk"
    services.health.check.assert_not_called()


def test_lambda_handler_missing_env_returns_config_error(monkeypatch: Any) -> None:
    for key in ("AWS_REGION", "DYNAMODB_TABLE_NAME", "IMAGE_BUCKET_NAME", "AWS_ENDPOINT_URL"):
        monkeypatch.delenv(key, raising=False)

    response = lambda_handler({"httpMethod": "GET", "path": "/health"}, LambdaContext())

    assert response["statusCode"] == 500
    assert json.loads(response["body"])["error"]["code"] == "configuration_error"


def test_lambda_handler_image_upload_aws_failure_returns_503(monkeypatch: Any) -> None:
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.setenv("DYNAMODB_TABLE_NAME", "images")
    monkeypatch.setenv("IMAGE_BUCKET_NAME", "bucket")
    monkeypatch.setenv("AWS_ENDPOINT_URL", "http://localhost:4566")

    client = Mock()
    client.put_item.side_effect = EndpointConnectionError(endpoint_url="http://localhost:4566")
    monkeypatch.setattr("src.utils.container.boto3.client", Mock(return_value=client))

    response = lambda_handler(
        {
            "httpMethod": "POST",
            "path": "/images",
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(
                {
                    "owner_id": "u1",
                    "file_name": "cat.png",
                    "content_type": "image/png",
                    "image_base64": base64.b64encode(b"image bytes").decode("ascii"),
                }
            ),
        },
        LambdaContext(),
    )

    assert response["statusCode"] == 503
    assert json.loads(response["body"])["error"]["code"] == "aws_connection_error"


def _services() -> ApiServices:
    return ApiServices(
        health=Mock(spec=HealthService),
        images=Mock(spec=ImageService),
    )


def _metadata() -> ImageMetadata:
    return ImageMetadata(
        image_id="img-1",
        owner_id="u1",
        object_key="images/u1/img-1/cat.png",
        file_name="cat.png",
        content_type="image/png",
        size_bytes=12,
        created_at="2026-05-07T00:00:00+00:00",
        caption="hello",
        tags=("cat",),
    )
