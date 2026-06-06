"""Tests for payments module."""

from unittest.mock import patch

from app.payments import process_payment, process_refund


def test_process_payment() -> None:
    with patch("app.payments.charge") as mock_charge:
        mock_charge.return_value = {"id": "ch_123", "status": "succeeded"}
        result = process_payment(amount=10.0, token="tok_visa")
        mock_charge.assert_called_once_with(amount=10.0, token="tok_visa", idempotency_key=None)
        assert result["status"] == "succeeded"


def test_process_payment_with_idempotency() -> None:
    with patch("app.payments.charge") as mock_charge:
        mock_charge.return_value = {"id": "ch_456", "status": "succeeded"}
        result = process_payment(amount=20.0, token="tok_mc", idempotency_key="idem_1")
        mock_charge.assert_called_once_with(amount=20.0, token="tok_mc", idempotency_key="idem_1")
        assert result["id"] == "ch_456"


def test_process_refund() -> None:
    with patch("app.payments.refund") as mock_refund:
        mock_refund.return_value = {"id": "rf_123", "status": "refunded"}
        result = process_refund(charge_id="ch_123")
        mock_refund.assert_called_once_with(charge_id="ch_123", amount=None)
        assert result["status"] == "refunded"


def test_process_refund_partial() -> None:
    with patch("app.payments.refund") as mock_refund:
        mock_refund.return_value = {"id": "rf_456", "status": "refunded"}
        result = process_refund(charge_id="ch_456", amount=5.0)
        mock_refund.assert_called_once_with(charge_id="ch_456", amount=5.0)
        assert result["id"] == "rf_456"
