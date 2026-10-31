from fastapi.testclient import TestClient
import hmac
import hashlib
import json
from base64 import b64encode
from unittest.mock import patch

from app.main import app
from app.helpers.constants import (
    SIGNATURE_HEADER,
    SIGNATURE_PREFIX,
    AUTHORIZATION_HEADER,
    AUTHORIZATION_PREFIX,
    GithubEventTypes,
)
from app.helpers.conf import config

client = TestClient(app)


def assert_missing_required_fields_error(response):
    """
    The response should be a 422 error due to missing required fields in the dummy request
    """
    assert response.status_code == 422
    resp = response.json()
    assert "detail" in resp
    assert "type" in resp["detail"][0]
    assert resp["detail"][0]["type"] == "missing"


def generate_encoded_auth_header(password):
    encoded_password = b64encode(f":{password}".encode("utf-8"))
    return f"{AUTHORIZATION_PREFIX}{encoded_password.decode('utf-8')}"


def test_github_signature_validation(patched_get_secret):
    payload = b'{"title":"Dummy Payload","description":"This is a dummy test payload"}'

    # Malformed Signature
    response = client.post(
        "/github-webhook/",
        headers={SIGNATURE_HEADER: "000000000000000000000000"},
        content=payload,
    )
    assert response.status_code == 422
    assert response.json() == {
        "detail": [
            {
                "type": "request_not_actionable",
                "loc": ["body"],
                "msg": f"{SIGNATURE_HEADER} header missing or malformed",
            }
        ]
    }

    # Missing Signature
    response = client.post(
        "/github-webhook/",
        content=payload,
    )
    assert response.status_code == 422
    assert response.json() == {
        "detail": [
            {
                "type": "request_not_actionable",
                "loc": ["body"],
                "msg": f"{SIGNATURE_HEADER} header missing or malformed",
            }
        ]
    }

    # Incorrect Signature
    response = client.post(
        "/github-webhook/",
        headers={SIGNATURE_HEADER: f"{SIGNATURE_PREFIX}000000000000000000000000"},
        content=payload,
    )
    assert response.status_code == 403
    assert response.json() == {"detail": "Request signature could not be validated"}

    # Valid Signature
    from app.helpers.validations import get_secret

    payload_signature = hmac.new(
        get_secret().encode("utf-8"),
        payload,
        hashlib.sha256,
    ).hexdigest()

    response = client.post(
        "/github-webhook/",
        headers={SIGNATURE_HEADER: f"{SIGNATURE_PREFIX}{payload_signature}"},
        content=payload,
    )
    assert_missing_required_fields_error(response)


def test_malformed_argocd_webhook_auth(patched_get_secret):
    payload = b'{"title":"Dummy Payload","description":"This is a dummy test payload"}'

    # Malformed Auth Header
    response = client.post(
        "/argocd-webhook/",
        headers={AUTHORIZATION_HEADER: "000000000000000000000000"},
        content=payload,
    )
    assert response.status_code == 422
    assert response.json() == {
        "detail": [
            {
                "type": "request_not_actionable",
                "loc": ["body"],
                "msg": f"{AUTHORIZATION_HEADER} header missing or malformed",
            }
        ]
    }

    # Missing Auth Header
    response = client.post(
        "/argocd-webhook/",
        content=payload,
    )
    assert response.status_code == 422
    assert response.json() == {
        "detail": [
            {
                "type": "request_not_actionable",
                "loc": ["body"],
                "msg": f"{AUTHORIZATION_HEADER} header missing or malformed",
            }
        ]
    }

    # Incorrect Auth Header
    response = client.post(
        "/argocd-webhook/",
        headers={AUTHORIZATION_HEADER: generate_encoded_auth_header("12345")},
        content=payload,
    )
    assert response.status_code == 403
    assert response.json() == {
        "detail": "Request authorization details could not be validated"
    }

    # Valid Auth Header
    from app.helpers.validations import get_secret

    response = client.post(
        "/argocd-webhook/",
        headers={
            AUTHORIZATION_HEADER: generate_encoded_auth_header(
                get_secret("pr-sandbox-argocd-webhook-auth")
            )
        },
        content=payload,
    )
    assert_missing_required_fields_error(response)


@patch("app.handlers.validate_request")
@patch("app.handlers.handle_github_webhook")
def test_github_request_deduplication(
    patched_handle_github_webhook,
    patched_validate_request,
    client_without_signature_validation,
    pull_request_labeled,
    patched_get_secret,
    patched_redis_client,
):
    """
    Verify duplicate requests are rejected.
    """
    # Generate a real payload signature which is validated for duplication
    from app.helpers.validations import get_secret

    payload_digest = hmac.new(
        get_secret().encode("utf-8"),
        json.dumps(pull_request_labeled).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    payload_signature = f"{SIGNATURE_PREFIX}{payload_digest}"
    request_header = {
        "X-Github-Event": GithubEventTypes.PULL_REQUEST,
        "X-Hub-Signature-256": payload_signature,
        "X-Github-Hook-Id": "dummy-hook-id",
        "X-Github-Delivery": "dummy-delivery",
    }
    duplicate_response_json = {
        "detail": [
            {
                "type": "request_not_actionable",
                "loc": ["body"],
                "msg": f"The request with id {payload_signature} is not unique",
            }
        ]
    }

    # Original Request
    response = client_without_signature_validation.post(
        "/github-webhook/", headers=request_header, json=pull_request_labeled
    )

    assert response.status_code == 200

    # Duplicate Request
    response = client_without_signature_validation.post(
        "/github-webhook/", headers=request_header, json=pull_request_labeled
    )
    assert response.status_code == 422
    assert response.json() == duplicate_response_json


@patch("app.handlers.validate_request_not_duplicate")
@patch("app.handlers.handle_github_webhook")
def test_installation_id_validation(
    patched_handle_github_webhook,
    patched_validate_request_not_duplicate,
    client_without_signature_validation,
    patched_get_secret,
    pull_request_labeled,
):
    from app.helpers.validations import get_secret

    request_header = {
        "X-Github-Event": GithubEventTypes.PULL_REQUEST,
        "X-Hub-Signature-256": "dummy-signature",
        "X-Github-Hook-Id": "dummy-hook-id",
        "X-Github-Delivery": "dummy-delivery",
    }

    # Invalid installation id
    response = client_without_signature_validation.post(
        "/github-webhook/", headers=request_header, json=pull_request_labeled
    )
    assert response.status_code == 422
    assert response.json() == {
        "detail": [
            {
                "type": "request_not_actionable",
                "loc": ["body"],
                "msg": "The provided installation id is invalid",
            }
        ]
    }

    # Valid installation id
    pull_request_labeled["installation"]["id"] = get_secret()
    response = client_without_signature_validation.post(
        "/github-webhook/", headers=request_header, json=pull_request_labeled
    )
    assert response.status_code == 200


def setup_request_label(request: dict, label: dict):
    request["label"] = {"name": label}
    request["pull_request"]["labels"] = [{"name": label}]


@patch("app.handlers.validate_request_not_duplicate")
@patch("app.handlers.handle_github_webhook")
def test_pr_label_validation(
    patched_handle_github_webhook,
    patched_validate_request_not_duplicate,
    client_without_signature_validation,
    patched_get_secret,
    pull_request_labeled,
    pull_request_unlabeled,
    pull_request_closed,
):
    from app.helpers.validations import get_secret

    request_header = {
        "X-Github-Event": GithubEventTypes.PULL_REQUEST,
        "X-Hub-Signature-256": "dummy-signature",
        "X-Github-Hook-Id": "dummy-hook-id",
        "X-Github-Delivery": "dummy-delivery",
    }

    # Pull Request Labeled Action and Wrong Label
    pull_request_labeled["installation"]["id"] = get_secret()
    setup_request_label(pull_request_labeled, "wrong-label")
    response = client_without_signature_validation.post(
        "/github-webhook/", headers=request_header, json=pull_request_labeled
    )
    assert response.status_code == 422
    assert response.json() == {
        "detail": [
            {
                "type": "request_not_actionable",
                "loc": ["body"],
                "msg": f"Incorrect label for '{pull_request_labeled['action']}' action for 'pull_request' event",
            }
        ]
    }

    # Pull Request Labeled Action and Correct Label
    setup_request_label(pull_request_labeled, config.pr_label)
    response = client_without_signature_validation.post(
        "/github-webhook/", headers=request_header, json=pull_request_labeled
    )
    assert response.status_code == 200

    # Pull Request Unlabeled Action and Correct Label
    pull_request_unlabeled["installation"]["id"] = get_secret()
    setup_request_label(pull_request_unlabeled, config.pr_label)
    response = client_without_signature_validation.post(
        "/github-webhook/", headers=request_header, json=pull_request_unlabeled
    )
    assert response.status_code == 200

    # Pull Request Closed Action and Wrong Label
    pull_request_closed["installation"]["id"] = get_secret()
    setup_request_label(pull_request_closed, "wrong-label")
    response = client_without_signature_validation.post(
        "/github-webhook/", headers=request_header, json=pull_request_closed
    )
    assert response.status_code == 422
    assert response.json() == {
        "detail": [
            {
                "type": "request_not_actionable",
                "loc": ["body"],
                "msg": f"Incorrect label for '{pull_request_closed['action']}' action for 'pull_request' event",
            }
        ]
    }

    # Pull Request Unlabeled Action and Correct Label
    pull_request_closed["installation"]["id"] = get_secret()
    setup_request_label(pull_request_closed, config.pr_label)
    response = client_without_signature_validation.post(
        "/github-webhook/", headers=request_header, json=pull_request_closed
    )
    assert response.status_code == 200
