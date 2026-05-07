"""API Gateway Lambda entrypoint.

The project deliberately avoids a web framework inside Lambda. API Gateway
passes a proxy event dictionary, this module extracts the HTTP method/path/body,
and then delegates real work to services. Keeping this router small makes local
testing simple and keeps AWS-specific event handling out of business logic.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Mapping
from dataclasses import dataclass
from email.message import EmailMessage
from email.parser import BytesParser
from email.policy import default
from typing import Any, Callable, Optional, cast

from botocore.exceptions import BotoCoreError, ClientError

from src.models.image_metadata import ImageMetadata
from src.repositories.metadata_repository import ImageFilters
from src.services.health_service import HealthService
from src.services.image_service import (
    ImageNotFoundError,
    ImageService,
    ImageValidationError,
    UploadImageRequest,
)
from src.utils.config import Config, ConfigError
from src.utils.container import build_health_service, build_image_service
from src.utils.logging import get_logger
from src.utils.responses import error_response, json_response

logger = get_logger(__name__)

LambdaContext = Any
ApiEvent = Mapping[str, Any]
ApiResponse = dict[str, Any]


@dataclass(frozen=True)
class ApiServices:
    """Services required by the router.

    Tests pass mocks here, while the real Lambda handler builds concrete
    services from environment configuration.
    """

    health: HealthService
    images: ImageService


def lambda_handler(event: ApiEvent, context: LambdaContext) -> ApiResponse:
    """AWS Lambda entrypoint used by API Gateway proxy integration."""
    try:
        config = Config.from_env()
        services = ApiServices(
            health=build_health_service(config),
            images=build_image_service(config),
        )
        return route_request(event, context, services)
    except ConfigError as exc:
        logger.error("configuration_error", extra={"error": str(exc)})
        return error_response(500, "configuration_error", str(exc))
    except (BotoCoreError, ClientError):
        logger.exception("aws_connection_error")
        return error_response(503, "aws_connection_error", "Unable to reach local AWS services.")
    except Exception:
        logger.exception("unhandled_error")
        return error_response(500, "internal_error", "Unexpected server error.")


def route_request(event: ApiEvent, context: LambdaContext, services: ApiServices) -> ApiResponse:
    """Validate common request state and dispatch to an endpoint handler."""
    method = _extract_http_method(event)
    path = _extract_path(event)

    if not method or not path:
        return error_response(
            400,
            "invalid_request",
            "API Gateway event is missing method or path.",
        )

    if _remaining_time_ms(context) < 500:
        return error_response(503, "timeout_risk", "Not enough time remaining to process request.")

    try:
        return _dispatch(method, path, event, services)
    except json.JSONDecodeError:
        return error_response(400, "invalid_json", "Request body must contain valid JSON.")
    except ImageValidationError as exc:
        return error_response(400, "invalid_request", str(exc))
    except ImageNotFoundError as exc:
        return error_response(404, "not_found", str(exc))


def _dispatch(
    method: str,
    path: str,
    event: ApiEvent,
    services: ApiServices,
) -> ApiResponse:
    """Route a normalized HTTP method/path pair to the correct service call."""
    if path == "/health":
        if method != "GET":
            return error_response(
                405,
                "method_not_allowed",
                f"{method} is not supported for {path}.",
            )
        return json_response(200, services.health.check().to_dict())

    if path == "/images":
        if method == "POST":
            metadata = _upload_image(event, services.images)
            return json_response(201, {"image": metadata.to_dict()})
        if method == "GET":
            images = services.images.list(_image_filters(event))
            return json_response(200, {"images": [image.to_dict() for image in images]})
        return error_response(405, "method_not_allowed", f"{method} is not supported for {path}.")

    download_image_id = _match_image_download_path(path)
    if download_image_id is not None:
        if method == "GET":
            return _download_response(services.images, download_image_id)
        return error_response(405, "method_not_allowed", f"{method} is not supported for {path}.")

    image_id = _match_image_path(path)
    if image_id is not None:
        if method == "GET":
            return json_response(200, services.images.get_download(image_id))
        if method == "DELETE":
            services.images.delete(image_id)
            return json_response(200, {"deleted": True, "image_id": image_id})
        return error_response(405, "method_not_allowed", f"{method} is not supported for {path}.")

    return error_response(404, "not_found", f"No route registered for {path}.")


def _extract_http_method(event: ApiEvent) -> Optional[str]:
    """Read the HTTP method from REST API or HTTP API style events."""
    method = event.get("httpMethod")
    if isinstance(method, str):
        return method.upper()

    request_context = event.get("requestContext")
    if isinstance(request_context, Mapping):
        http_context = request_context.get("http")
        if isinstance(http_context, Mapping):
            http_method = http_context.get("method")
            if isinstance(http_method, str):
                return http_method.upper()

    return None


def _extract_path(event: ApiEvent) -> Optional[str]:
    """Read the request path from REST API or HTTP API style events."""
    raw_path = event.get("path") or event.get("rawPath")
    if isinstance(raw_path, str) and raw_path.startswith("/"):
        return raw_path
    return None


def _match_image_path(path: str) -> Optional[str]:
    """Return an image id for `/images/{image_id}` paths."""
    parts = [part for part in path.split("/") if part]
    if len(parts) == 2 and parts[0] == "images":
        return parts[1]
    return None


def _match_image_download_path(path: str) -> Optional[str]:
    """Return an image id for `/images/{image_id}/download` paths."""
    parts = [part for part in path.split("/") if part]
    if len(parts) == 3 and parts[0] == "images" and parts[2] == "download":
        return parts[1]
    return None


def _upload_image(event: ApiEvent, service: ImageService) -> ImageMetadata:
    """Upload from multipart/form-data or JSON depending on the content type."""
    content_type = _header(event, "content-type")
    if content_type.startswith("multipart/form-data"):
        return service.upload_file(_multipart_upload_request(event, content_type))
    return service.upload(_json_body(event))


def _json_body(event: ApiEvent) -> dict[str, Any]:
    """Parse a JSON request body into an object dictionary."""
    body = event.get("body")
    if not isinstance(body, str) or not body.strip():
        raise ImageValidationError("Request body is required.")
    parsed = json.loads(body)
    if not isinstance(parsed, dict):
        raise ImageValidationError("Request body must be a JSON object.")
    return parsed


def _multipart_upload_request(event: ApiEvent, content_type: str) -> UploadImageRequest:
    """Parse a multipart/form-data event into an upload request.

    API Gateway may deliver binary multipart bodies as base64 text. The helper
    decodes the event body first, then uses Python's email parser because
    multipart/form-data has the same boundary-based structure as MIME messages.
    """
    message = cast(
        EmailMessage,
        BytesParser(policy=default).parsebytes(
            b"Content-Type: " + content_type.encode("utf-8") + b"\r\n\r\n" + _body_bytes(event)
        ),
    )
    if not message.is_multipart():
        raise ImageValidationError("multipart/form-data body must contain form parts.")

    fields: dict[str, str] = {}
    file_name = ""
    file_content_type = "application/octet-stream"
    file_bytes = b""

    for part in message.iter_parts():
        name_value = part.get_param("name", header="content-disposition")
        if not isinstance(name_value, str) or not name_value:
            continue
        raw_payload = part.get_payload(decode=True)
        if not isinstance(raw_payload, bytes):
            raw_payload = b""
        if name_value == "file":
            file_name = part.get_filename() or ""
            file_content_type = part.get_content_type()
            file_bytes = raw_payload
        else:
            fields[name_value] = raw_payload.decode("utf-8").strip()

    if not file_bytes:
        raise ImageValidationError("file is required.")

    tags = [tag.strip() for tag in fields.get("tags", "").split(",") if tag.strip()]
    return UploadImageRequest(
        owner_id=_required_field(fields, "owner_id"),
        file_name=file_name,
        content_type=file_content_type,
        image_bytes=file_bytes,
        caption=fields.get("caption", ""),
        tags=tuple(dict.fromkeys(tags)),
    )


def _body_bytes(event: ApiEvent) -> bytes:
    """Return request body bytes, decoding API Gateway base64 bodies when needed."""
    body = event.get("body")
    if not isinstance(body, str):
        raise ImageValidationError("Request body is required.")
    if event.get("isBase64Encoded") is True:
        return base64.b64decode(body)
    return body.encode("utf-8")


def _required_field(fields: Mapping[str, str], key: str) -> str:
    """Read a required non-blank multipart form field."""
    value = fields.get(key)
    if not value:
        raise ImageValidationError(f"{key} is required.")
    return value


def _download_response(service: ImageService, image_id: str) -> ApiResponse:
    """Build an API Gateway response containing base64-encoded image bytes."""
    metadata, body = service.download_file(image_id)
    return {
        "statusCode": 200,
        "headers": {
            "Content-Type": metadata.content_type,
            "Content-Disposition": f'attachment; filename="{metadata.file_name}"',
            "Cache-Control": "no-store",
        },
        "body": base64.b64encode(body).decode("ascii"),
        "isBase64Encoded": True,
    }


def _image_filters(event: ApiEvent) -> ImageFilters:
    """Convert query string parameters into image list filters."""
    params = event.get("queryStringParameters")
    if not isinstance(params, Mapping) or not params:
        return ImageFilters()
    return ImageFilters(
        owner_id=_query_string(params, "owner_id"),
        content_type=_query_string(params, "content_type"),
        tag=_query_string(params, "tag"),
    )


def _query_string(params: Mapping[str, Any], key: str) -> Optional[str]:
    """Read a non-blank query string value."""
    value = params.get(key)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _header(event: ApiEvent, key: str) -> str:
    """Read a request header case-insensitively."""
    headers = event.get("headers")
    if not isinstance(headers, Mapping):
        return ""
    for header_key, value in headers.items():
        if isinstance(header_key, str) and header_key.lower() == key:
            return str(value)
    return ""


def _remaining_time_ms(context: LambdaContext) -> int:
    """Return Lambda time remaining, or a safe default in unit tests."""
    getter: Optional[Callable[[], int]] = getattr(context, "get_remaining_time_in_millis", None)
    if getter is None:
        return 30_000
    return getter()
