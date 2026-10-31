import json
import os
from pathlib import Path
from fastapi import Request
from fastapi.testclient import TestClient

from app.main import app
from app.handlers import validate_signature

from pytest import fixture
import fakeredis

TEST_ASSETS_DIR = Path(__file__).parent / "assets"

MOCK_ENV_VARIABLES = {
    # "OPENEDX_WATCHED_FORKS": '["open-craft/edx-platform"]',
    # "OPENEDX_MFE_FORKS": '["open-craft/frontend-app-authn"]',
    # "OPENEDX_DEFAULT_PLATFORM_URL": "https://github.com/open-craft/edx-platform",
    # "GROVE_PROJECT_ID": "test",
    # "GITHUB_AUTHORIZED_USERS": '["testuser"]',
    # "GITHUB_AUTHORIZED_TEAMS": '["open-craft/testteam"]',
    # "GITHUB_WATCHED_ORGANIZATIONS": '["open-craft"]',
    # "DIGITALOCEAN_SPACES_ENDPOINT_REGION": "nyc3",
    "PR_SANDBOX_PR_LABEL": "opencraft-sandbox"
}


def pytest_configure(config):
    """
    Configure pytest before running any tests.
    """
    for k, v in MOCK_ENV_VARIABLES.items():
        os.environ.setdefault(k, v)


@fixture(autouse=True)
def setup_env(monkeypatch):
    for k, v in MOCK_ENV_VARIABLES.items():
        monkeypatch.setenv(k, v)


# @fixture
# def fake_redis_client():
#     client = fakeredis.FakeRedis(decode_responses=True)
#     yield client
#     client.flushall()


@fixture
def patched_redis_client(monkeypatch):
    monkeypatch.setattr(
        "app.handlers.redis_client", fakeredis.FakeRedis(decode_responses=True)
    )
    # monkeypatch.setattr('app.handlers', "Redis", lambda *args, **kwargs: fake_redis_client)


@fixture
def patched_get_secret(monkeypatch):
    def mock_secret(*args, **kwargs):
        return "abcd123456789"

    monkeypatch.setattr("app.helpers.validations.get_secret", mock_secret)
    # return "abcd1234"
    # def return_secret_value(key):
    #     if key == "pr-sandbox-github-webhook-secret":
    #         return ""Large Number""
    #     return "Small Number"

    # # 2. Patch the function path and pass your custom function to side_effect
    # mocked_func = mocker.patch("math_utils.process_number", side_effect=dynamic_return)
    # return mocked_func
    # with patch("app.helpers.utils.get_secret") as mock:
    #     mock.return_value = "abcd12345"
    #     yield mock


@fixture
def pull_request_labeled() -> dict:
    """
    Returns the github webhook request for pull request labeled event.
    """
    with open(TEST_ASSETS_DIR / "pull_request_labeled.json") as f:
        return json.loads(f.read())


@fixture
def pull_request_unlabeled() -> dict:
    """
    Returns the github webhook request for pull request unlabeled event.
    """
    with open(TEST_ASSETS_DIR / "pull_request_unlabled.json") as f:
        return json.loads(f.read())


@fixture
def pull_request_closed() -> dict:
    """
    Returns the github webhook request for pull request closed event.
    """
    with open(TEST_ASSETS_DIR / "pull_request_closed.json") as f:
        return json.loads(f.read())


async def override_validate_signature(request: Request):
    pass


@fixture
def client_without_signature_validation():
    # Apply dependency override
    app.dependency_overrides[validate_signature] = override_validate_signature

    with TestClient(app) as test_client:
        yield test_client

    # Clear overrides after test
    app.dependency_overrides.clear()
