import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

PASSWORD = "Test-auth-password-2026!"


@pytest.mark.django_db
def test_user_can_register_login_and_access_protected_api(
    api_client: APIClient,
) -> None:
    credentials = {
        "username": "jwt-user",
        "email": "jwt-user@example.com",
        "password": PASSWORD,
    }

    registration = api_client.post(
        reverse("user-list"), credentials, format="json"
    )

    assert registration.status_code == status.HTTP_201_CREATED

    token_response = api_client.post(
        reverse("jwt-create"),
        {"username": credentials["username"], "password": PASSWORD},
        format="json",
    )

    assert token_response.status_code == status.HTTP_200_OK
    access_token = token_response.data["access"]
    assert token_response.data["refresh"]

    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {access_token}")
    protected_response = api_client.get(reverse("v1:collect-list"))

    assert protected_response.status_code == status.HTTP_200_OK


@pytest.mark.django_db
def test_user_can_refresh_jwt(api_client: APIClient) -> None:
    user = get_user_model().objects.create_user(
        username="jwt-refresh-user", password=PASSWORD
    )
    token_response = api_client.post(
        reverse("jwt-create"),
        {"username": user.username, "password": PASSWORD},
        format="json",
    )

    assert token_response.status_code == status.HTTP_200_OK

    refresh_response = api_client.post(
        reverse("jwt-refresh"),
        {"refresh": token_response.data["refresh"]},
        format="json",
    )

    assert refresh_response.status_code == status.HTTP_200_OK
    api_client.credentials(
        HTTP_AUTHORIZATION=f"Bearer {refresh_response.data['access']}"
    )
    protected_response = api_client.get(reverse("v1:collect-list"))

    assert protected_response.status_code == status.HTTP_200_OK


@pytest.mark.django_db
def test_jwt_creation_rejects_invalid_credentials(
    api_client: APIClient,
) -> None:
    get_user_model().objects.create_user(
        username="jwt-invalid-user", password=PASSWORD
    )

    response = api_client.post(
        reverse("jwt-create"),
        {"username": "jwt-invalid-user", "password": "incorrect-password"},
        format="json",
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED
