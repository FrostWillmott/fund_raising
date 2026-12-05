import random
from datetime import timedelta
from typing import Any, NoReturn

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, models
from django.utils import timezone

from collects.models import Collect
from payments.models import Payment


@pytest.mark.django_db
def test_generate_test_data_uses_persisted_user_for_collect_creator() -> None:
    call_command("generate_test_data", users=1, collects=1, payments=0)

    collect = Collect.objects.get()

    assert collect.created_by_id is not None
    assert get_user_model().objects.filter(pk=collect.created_by_id).exists()


@pytest.mark.django_db
def test_generate_test_data_uses_only_requested_records_after_bulk_create(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    User = get_user_model()
    bulk_create_users = User.objects.bulk_create
    bulk_create_collects = Collect.objects.bulk_create

    def bulk_create_with_concurrent_user(
        *args: Any, **kwargs: Any
    ) -> list[Any]:
        users = bulk_create_users(*args, **kwargs)
        for user in users:
            user.pk = None
        User.objects.create(username="concurrent-user")
        return users

    def bulk_create_with_concurrent_collect(
        *args: Any, **kwargs: Any
    ) -> list[Any]:
        collects = bulk_create_collects(*args, **kwargs)
        Collect.objects.create(
            title="concurrent collect",
            created_by=User.objects.get(username="concurrent-user"),
        )
        return collects

    monkeypatch.setattr(
        User.objects, "bulk_create", bulk_create_with_concurrent_user
    )
    monkeypatch.setattr(
        Collect.objects, "bulk_create", bulk_create_with_concurrent_collect
    )
    random_choice = random.choice

    def choose_only_requested_records(values: Any) -> Any:
        if values and isinstance(values[0], User):
            assert len(values) == 1
            assert values[0].username != "concurrent-user"
        elif values and isinstance(values[0], Collect):
            assert len(values) == 1
            assert values[0].title != "concurrent collect"
        return random_choice(values)

    monkeypatch.setattr(random, "choice", choose_only_requested_records)

    call_command("generate_test_data", users=1, collects=1, payments=1)

    payment = Payment.objects.get()
    collect = payment.collect
    assert collect is not None
    assert payment.payer is not None
    assert collect.pk is not None
    assert payment.collect_id == collect.pk
    assert payment.payer.username != "concurrent-user"
    assert collect.title != "concurrent collect"


@pytest.mark.django_db
def test_generate_test_data_saves_collects_when_bulk_insert_does_not_return_pk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        type(connection.features), "can_return_rows_from_bulk_insert", False
    )

    def fail_bulk_create(*_args: Any, **_kwargs: Any) -> NoReturn:
        raise AssertionError("bulk_create should not be used by this backend")

    monkeypatch.setattr(Collect.objects, "bulk_create", fail_bulk_create)

    call_command("generate_test_data", users=1, collects=1, payments=1)

    payment = Payment.objects.get()
    collect = Collect.objects.get()
    assert collect.pk is not None
    assert payment.collect_id == collect.pk


@pytest.mark.django_db
def test_generate_test_data_reports_missing_bulk_created_collect_pk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        type(connection.features), "can_return_rows_from_bulk_insert", True
    )
    bulk_create = Collect.objects.bulk_create

    def bulk_create_without_returned_pks(
        *args: Any, **kwargs: Any
    ) -> list[Any]:
        collects = bulk_create(*args, **kwargs)
        for collect in collects:
            collect.pk = None
        return collects

    monkeypatch.setattr(
        Collect.objects, "bulk_create", bulk_create_without_returned_pks
    )

    with pytest.raises(
        CommandError,
        match="Database did not return primary keys for created collects",
    ):
        call_command("generate_test_data", users=1, collects=1, payments=1)


@pytest.mark.django_db
def test_generate_test_data_rejects_collects_without_persisted_users() -> None:
    with pytest.raises(
        CommandError, match="Cannot create collects without persisted users"
    ):
        call_command("generate_test_data", users=0, collects=1, payments=1)


@pytest.mark.django_db
def test_generate_test_data_rejects_payments_without_collects() -> None:
    with pytest.raises(
        CommandError, match="without persisted users and collects"
    ):
        call_command("generate_test_data", users=1, collects=0, payments=1)


@pytest.mark.django_db
def test_generate_test_data_preserves_payment_date_and_auto_now_add(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    generated_at = timezone.now()
    monkeypatch.setattr(
        "dev_tools.management.commands.generate_test_data.timezone.now",
        lambda: generated_at,
    )
    monkeypatch.setattr(
        "dev_tools.management.commands.generate_test_data.random.randint",
        lambda min_value, max_value: max_value,
    )

    call_command("generate_test_data", users=1, collects=1, payments=1)

    payment = Payment.objects.get()
    payment_date_field = Payment._meta.get_field("payment_date")

    assert isinstance(payment_date_field, models.DateTimeField)
    assert payment.payment_date == generated_at - timedelta(
        days=90, hours=23, minutes=59
    )
    assert payment_date_field.auto_now_add is True


@pytest.mark.django_db
def test_generate_test_data_restores_auto_now_add_when_bulk_create_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payment_date_field = Payment._meta.get_field("payment_date")
    assert isinstance(payment_date_field, models.DateTimeField)
    original_auto_now_add = payment_date_field.auto_now_add

    def fail_bulk_create(*_args: Any, **_kwargs: Any) -> NoReturn:
        raise RuntimeError("bulk_create failed")

    monkeypatch.setattr(Payment.objects, "bulk_create", fail_bulk_create)

    with pytest.raises(RuntimeError, match="bulk_create failed"):
        call_command("generate_test_data", users=1, collects=1, payments=1)

    assert payment_date_field.auto_now_add is original_auto_now_add
