from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from decimal import Decimal
from threading import Barrier, BrokenBarrierError

import pytest
from django.db import connection, connections

from payments.models import Payment
from payments.services import create_payment


@pytest.mark.django_db(transaction=True)
def test_concurrent_payments_for_one_collect_do_not_deadlock(
    user, collect_factory
):
    if connection.vendor != "mysql":
        pytest.skip("This regression test requires MySQL row locks")

    collect = collect_factory(collected_amount=Decimal("25.00"))
    inserted_payments = Barrier(2, timeout=1)
    original_create = Payment.objects.create

    def synchronized_create(*args, **kwargs):
        payment = original_create(*args, **kwargs)
        with suppress(BrokenBarrierError):
            inserted_payments.wait()
        return payment

    def pay(number):
        connections.close_all()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT CONNECTION_ID()")
                connection_id = cursor.fetchone()[0]
            create_payment(
                payer=user,
                collect_id=collect.pk,
                amount=Decimal("100.00"),
                transaction_id=f"concurrent_deadlock_{number}",
            )
            return connection_id
        finally:
            connection.close()

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(Payment.objects, "create", synchronized_create)
        with ThreadPoolExecutor(max_workers=2) as executor:
            connection_ids = list(executor.map(pay, range(2)))

    collect.refresh_from_db()
    assert connection_ids[0] != connection_ids[1]
    assert (
        Payment.objects.filter(
            transaction_id__in=(
                "concurrent_deadlock_0",
                "concurrent_deadlock_1",
            )
        ).count()
        == 2
    )
    assert collect.collected_amount == Decimal("225.00")
