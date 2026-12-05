from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.contrib.admin.sites import AdminSite
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, override_settings
from django.urls import reverse
from PIL import Image
from rest_framework import status

from api.v1.collects.views import CollectViewSet
from collects.admin import CollectAdmin
from collects.models import Collect
from payments.models import Payment
from payments.services import create_payment


def _cover_file():
    image = BytesIO()
    Image.new("RGB", (10, 10), color="red").save(image, format="PNG")
    return SimpleUploadedFile(
        "cover.png", image.getvalue(), content_type="image/png"
    )


def _payment_before_save(user, transaction_id="race_tx"):
    original_perform_update = CollectViewSet.perform_update

    def perform_update(view, serializer):
        create_payment(
            payer=user,
            collect=serializer.instance,
            amount=Decimal("100.00"),
            transaction_id=transaction_id,
        )
        return original_perform_update(view, serializer)

    return perform_update


@pytest.mark.django_db
@pytest.mark.parametrize("method", ["patch", "put"])
def test_payment_between_collect_read_and_update_is_preserved(
    auth_client, user, collect_factory, method
):
    collect = collect_factory(
        created_by=user, collected_amount=Decimal("25.00")
    )
    data = {"title": "Updated title"}
    if method == "put":
        data.update(
            {
                "description": collect.description,
                "occasion": collect.occasion,
                "goal_amount": str(collect.goal_amount),
                "end_date": "",
                "is_active": collect.is_active,
            }
        )

    with patch.object(
        CollectViewSet, "perform_update", _payment_before_save(user)
    ):
        response = getattr(auth_client, method)(
            reverse("v1:collect-detail", kwargs={"id": collect.id}),
            data,
        )

    collect.refresh_from_db()
    assert response.status_code == status.HTTP_200_OK
    assert Payment.objects.filter(transaction_id="race_tx").exists()
    assert collect.title == "Updated title"
    assert collect.collected_amount == Decimal("125.00")
    assert Decimal(response.data["collected_amount"]) == Decimal("125.00")


@pytest.mark.django_db
def test_empty_patch_keeps_payment_and_returns_current_amount(
    auth_client, user, collect_factory
):
    collect = collect_factory(
        created_by=user, collected_amount=Decimal("25.00")
    )

    with patch.object(
        CollectViewSet, "perform_update", _payment_before_save(user)
    ):
        response = auth_client.patch(
            reverse("v1:collect-detail", kwargs={"id": collect.id}), {}
        )

    collect.refresh_from_db()
    assert response.status_code == status.HTTP_200_OK
    assert Payment.objects.filter(transaction_id="race_tx").exists()
    assert collect.collected_amount == Decimal("125.00")
    assert Decimal(response.data["collected_amount"]) == Decimal("125.00")


@pytest.mark.django_db
def test_cover_patch_keeps_payment_amount(
    auth_client, user, collect_factory, tmp_path
):
    collect = collect_factory(
        created_by=user, collected_amount=Decimal("25.00")
    )

    with (
        override_settings(MEDIA_ROOT=tmp_path),
        patch.object(
            CollectViewSet, "perform_update", _payment_before_save(user)
        ),
    ):
        response = auth_client.patch(
            reverse("v1:collect-detail", kwargs={"id": collect.id}),
            {"cover": _cover_file()},
        )

    collect.refresh_from_db()
    assert response.status_code == status.HTTP_200_OK
    assert Payment.objects.filter(transaction_id="race_tx").exists()
    assert collect.collected_amount == Decimal("125.00")
    assert collect.cover.name


@pytest.mark.django_db
def test_admin_update_does_not_overwrite_payment_amount(user, collect_factory):
    collect = collect_factory(
        created_by=user, collected_amount=Decimal("25.00")
    )
    stale_collect = Collect.objects.get(pk=collect.pk)
    create_payment(
        payer=user,
        collect=collect,
        amount=Decimal("100.00"),
        transaction_id="admin_race_tx",
    )
    stale_collect.title = "Updated in admin"

    request = RequestFactory().post("/admin/collects/collect/")
    request.user = user
    form = SimpleNamespace(changed_data=["title"])
    CollectAdmin(Collect, AdminSite()).save_model(
        request, stale_collect, form, change=True
    )

    collect.refresh_from_db()
    assert "collected_amount" in CollectAdmin.readonly_fields
    assert Payment.objects.filter(transaction_id="admin_race_tx").exists()
    assert collect.title == "Updated in admin"
    assert collect.collected_amount == Decimal("125.00")
