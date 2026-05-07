"""Deploy the local API stack to LocalStack."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
BUILD_DIR = ROOT_DIR / ".localstack" / "build"
ZIP_PATH = BUILD_DIR / "lambda.zip"

ENDPOINT_URL = os.environ.get("AWS_ENDPOINT_URL", "http://localhost:4566")
LAMBDA_AWS_ENDPOINT_URL = os.environ.get("LAMBDA_AWS_ENDPOINT_URL", "http://localstack:4566")
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
BUCKET_NAME = os.environ.get("IMAGE_BUCKET_NAME", "instagram-images-local")
TABLE_NAME = os.environ.get("DYNAMODB_TABLE_NAME", "image-metadata-local")
FUNCTION_NAME = os.environ.get("LAMBDA_FUNCTION_NAME", "instagram-image-api-local")
ROLE_ARN = "arn:aws:iam::000000000000:role/lambda-role"
API_NAME = "instagram-image-api"
STAGE_NAME = "local"


def main() -> None:
    os.environ.setdefault("AWS_ACCESS_KEY_ID", "test")
    os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "test")
    os.environ.setdefault("AWS_DEFAULT_REGION", AWS_REGION)

    wait_for_localstack()
    package_lambda()
    create_bucket()
    create_table()
    upsert_lambda()
    create_api_gateway()


def aws_local(*args: str, capture: bool = False, check: bool = True) -> str:
    command = [
        "aws",
        "--endpoint-url",
        ENDPOINT_URL,
        "--region",
        AWS_REGION,
        *args,
    ]
    result = subprocess.run(
        command,
        check=check,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )
    return result.stdout.strip() if capture and result.stdout else ""


def wait_for_localstack() -> None:
    print(f"Waiting for LocalStack at {ENDPOINT_URL}...")
    for _ in range(30):
        result = subprocess.run(
            [
                "aws",
                "--endpoint-url",
                ENDPOINT_URL,
                "--region",
                AWS_REGION,
                "sts",
                "get-caller-identity",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            return
        time.sleep(2)
    raise RuntimeError("LocalStack did not become ready in time.")


def package_lambda() -> None:
    if BUILD_DIR.exists():
        shutil.rmtree(BUILD_DIR)
    package_dir = BUILD_DIR / "package"
    package_dir.mkdir(parents=True)

    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "-r",
            str(ROOT_DIR / "requirements.txt"),
            "-t",
            str(package_dir),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    shutil.copytree(ROOT_DIR / "src", package_dir / "src")

    with zipfile.ZipFile(ZIP_PATH, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in package_dir.rglob("*"):
            if path.is_file():
                archive.write(path, path.relative_to(package_dir))


def create_bucket() -> None:
    if _aws_succeeds("s3api", "head-bucket", "--bucket", BUCKET_NAME):
        print(f"S3 bucket exists: {BUCKET_NAME}")
        return
    aws_local("s3api", "create-bucket", "--bucket", BUCKET_NAME)
    print(f"Created S3 bucket: {BUCKET_NAME}")


def create_table() -> None:
    if _aws_succeeds("dynamodb", "describe-table", "--table-name", TABLE_NAME):
        print(f"DynamoDB table exists: {TABLE_NAME}")
        ensure_global_secondary_index(
            "owner_id-created_at-index",
            "owner_id",
        )
        ensure_global_secondary_index(
            "content_type-created_at-index",
            "content_type",
        )
        return

    aws_local(
        "dynamodb",
        "create-table",
        "--table-name",
        TABLE_NAME,
        "--attribute-definitions",
        "AttributeName=image_id,AttributeType=S",
        "AttributeName=owner_id,AttributeType=S",
        "AttributeName=content_type,AttributeType=S",
        "AttributeName=created_at,AttributeType=S",
        "--key-schema",
        "AttributeName=image_id,KeyType=HASH",
        "--global-secondary-indexes",
        (
            "IndexName=owner_id-created_at-index,"
            "KeySchema=[{AttributeName=owner_id,KeyType=HASH},{AttributeName=created_at,KeyType=RANGE}],"
            "Projection={ProjectionType=ALL}"
        ),
        (
            "IndexName=content_type-created_at-index,"
            "KeySchema=[{AttributeName=content_type,KeyType=HASH},{AttributeName=created_at,KeyType=RANGE}],"
            "Projection={ProjectionType=ALL}"
        ),
        "--billing-mode",
        "PAY_PER_REQUEST",
    )
    aws_local("dynamodb", "wait", "table-exists", "--table-name", TABLE_NAME)
    print(f"Created DynamoDB table: {TABLE_NAME}")


def ensure_global_secondary_index(index_name: str, hash_key: str) -> None:
    description = aws_local(
        "dynamodb",
        "describe-table",
        "--table-name",
        TABLE_NAME,
        "--query",
        f"Table.GlobalSecondaryIndexes[?IndexName=='{index_name}'].IndexName | [0]",
        "--output",
        "text",
        capture=True,
    )
    if description and description != "None":
        return
    aws_local(
        "dynamodb",
        "update-table",
        "--table-name",
        TABLE_NAME,
        "--attribute-definitions",
        f"AttributeName={hash_key},AttributeType=S",
        "AttributeName=created_at,AttributeType=S",
        "--global-secondary-index-updates",
        (
            "Create={"
            f"IndexName={index_name},"
            f"KeySchema=[{{AttributeName={hash_key},KeyType=HASH}},{{AttributeName=created_at,KeyType=RANGE}}],"
            "Projection={ProjectionType=ALL}"
            "}"
        ),
    )
    aws_local("dynamodb", "wait", "table-exists", "--table-name", TABLE_NAME)
    print(f"Added DynamoDB index: {index_name}")


def upsert_lambda() -> None:
    zip_file_uri = f"fileb://{ZIP_PATH.as_posix()}"
    environment = (
        "Variables={"
        f"AWS_REGION={AWS_REGION},"
        f"AWS_ENDPOINT_URL={LAMBDA_AWS_ENDPOINT_URL},"
        f"DYNAMODB_TABLE_NAME={TABLE_NAME},"
        f"IMAGE_BUCKET_NAME={BUCKET_NAME}"
        "}"
    )

    if _aws_succeeds("lambda", "get-function", "--function-name", FUNCTION_NAME):
        aws_local(
            "lambda",
            "update-function-code",
            "--function-name",
            FUNCTION_NAME,
            "--zip-file",
            zip_file_uri,
        )
        aws_local(
            "lambda",
            "update-function-configuration",
            "--function-name",
            FUNCTION_NAME,
            "--runtime",
            "python3.11",
            "--handler",
            "src.handlers.api_handler.lambda_handler",
            "--timeout",
            "10",
            "--memory-size",
            "256",
            "--environment",
            environment,
        )
        print(f"Updated Lambda: {FUNCTION_NAME}")
        return

    aws_local(
        "lambda",
        "create-function",
        "--function-name",
        FUNCTION_NAME,
        "--runtime",
        "python3.11",
        "--handler",
        "src.handlers.api_handler.lambda_handler",
        "--role",
        ROLE_ARN,
        "--zip-file",
        zip_file_uri,
        "--timeout",
        "10",
        "--memory-size",
        "256",
        "--environment",
        environment,
    )
    print(f"Created Lambda: {FUNCTION_NAME}")


def create_api_gateway() -> None:
    existing_api_id = aws_local(
        "apigateway",
        "get-rest-apis",
        "--query",
        f"items[?name=='{API_NAME}'].id | [0]",
        "--output",
        "text",
        capture=True,
    )
    if existing_api_id and existing_api_id != "None":
        aws_local("apigateway", "delete-rest-api", "--rest-api-id", existing_api_id)

    api_id = aws_local(
        "apigateway",
        "create-rest-api",
        "--name",
        API_NAME,
        "--query",
        "id",
        "--output",
        "text",
        capture=True,
    )
    root_id = aws_local(
        "apigateway",
        "get-resources",
        "--rest-api-id",
        api_id,
        "--query",
        "items[?path=='/'].id | [0]",
        "--output",
        "text",
        capture=True,
    )
    proxy_id = aws_local(
        "apigateway",
        "create-resource",
        "--rest-api-id",
        api_id,
        "--parent-id",
        root_id,
        "--path-part",
        "{proxy+}",
        "--query",
        "id",
        "--output",
        "text",
        capture=True,
    )

    aws_local(
        "apigateway",
        "put-method",
        "--rest-api-id",
        api_id,
        "--resource-id",
        proxy_id,
        "--http-method",
        "ANY",
        "--authorization-type",
        "NONE",
    )

    lambda_arn = aws_local(
        "lambda",
        "get-function",
        "--function-name",
        FUNCTION_NAME,
        "--query",
        "Configuration.FunctionArn",
        "--output",
        "text",
        capture=True,
    )
    integration_uri = (
        f"arn:aws:apigateway:{AWS_REGION}:lambda:path/2015-03-31/"
        f"functions/{lambda_arn}/invocations"
    )
    aws_local(
        "apigateway",
        "put-integration",
        "--rest-api-id",
        api_id,
        "--resource-id",
        proxy_id,
        "--http-method",
        "ANY",
        "--type",
        "AWS_PROXY",
        "--integration-http-method",
        "POST",
        "--uri",
        integration_uri,
    )
    aws_local(
        "lambda",
        "add-permission",
        "--function-name",
        FUNCTION_NAME,
        "--statement-id",
        f"apigateway-local-{api_id}",
        "--action",
        "lambda:InvokeFunction",
        "--principal",
        "apigateway.amazonaws.com",
        "--source-arn",
        f"arn:aws:execute-api:{AWS_REGION}:000000000000:{api_id}/*/*/*",
        check=False,
    )
    aws_local(
        "apigateway",
        "create-deployment",
        "--rest-api-id",
        api_id,
        "--stage-name",
        STAGE_NAME,
    )

    api_url = f"{ENDPOINT_URL}/restapis/{api_id}/{STAGE_NAME}/_user_request_"
    output_path = ROOT_DIR / ".localstack" / "api-url.txt"
    output_path.parent.mkdir(exist_ok=True)
    output_path.write_text(f"{api_url}\n", encoding="utf-8")
    print(f"API URL: {api_url}")


def _aws_succeeds(*args: str) -> bool:
    result = subprocess.run(
        ["aws", "--endpoint-url", ENDPOINT_URL, "--region", AWS_REGION, *args],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
        check=False,
    )
    return result.returncode == 0


if __name__ == "__main__":
    main()
