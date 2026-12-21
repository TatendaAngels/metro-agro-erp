"""
Adapter interface for ZIMRA fiscalisation.
We do NOT invent endpoints or certificates. The default adapter is a safe
NullFiscalAdapter. When official ZIMRA FDMS test documentation is provided,
implement a new adapter subclass and switch FISCALISATION_ADAPTER setting.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class FiscalSubmissionResult:
    success: bool
    fiscal_invoice_number: str = ""
    fiscal_signature: str = ""
    qr_data: str = ""
    error: str = ""


class FiscalAdapter(ABC):
    @abstractmethod
    def submit_invoice(self, *, sale, device) -> FiscalSubmissionResult:
        ...

    @abstractmethod
    def submit_credit_note(self, *, sale_return, device) -> FiscalSubmissionResult:
        ...

    @abstractmethod
    def open_fiscal_day(self, *, device) -> dict:
        ...

    @abstractmethod
    def close_fiscal_day(self, *, device, fiscal_day) -> dict:
        ...


class NullFiscalAdapter(FiscalAdapter):
    """
    Safe default: does not attempt to talk to ZIMRA.
    Marks submissions as failed with an explicit explanation so nothing is
    silently treated as fiscalised.
    """

    def submit_invoice(self, *, sale, device) -> FiscalSubmissionResult:
        return FiscalSubmissionResult(
            success=False,
            error="Fiscal adapter is not configured. "
                  "Configure official ZIMRA FDMS integration before fiscalising.",
        )

    def submit_credit_note(self, *, sale_return, device) -> FiscalSubmissionResult:
        return FiscalSubmissionResult(
            success=False,
            error="Fiscal adapter is not configured.",
        )

    def open_fiscal_day(self, *, device) -> dict:
        return {"ok": False, "error": "Fiscal adapter is not configured."}

    def close_fiscal_day(self, *, device, fiscal_day) -> dict:
        return {"ok": False, "error": "Fiscal adapter is not configured."}


class ZimraFDMSAdapter(FiscalAdapter):
    """
    Placeholder for the official ZIMRA FDMS integration.
    Do not implement endpoints/certs until official documentation is supplied
    and verified against the ZIMRA test environment.
    """

    def submit_invoice(self, *, sale, device) -> FiscalSubmissionResult:
        raise NotImplementedError(
            "ZIMRA FDMS adapter not implemented yet. "
            "Awaiting official test API documentation and credentials."
        )

    def submit_credit_note(self, *, sale_return, device) -> FiscalSubmissionResult:
        raise NotImplementedError("ZIMRA FDMS credit note integration pending.")

    def open_fiscal_day(self, *, device) -> dict:
        raise NotImplementedError("ZIMRA FDMS fiscal day open pending.")

    def close_fiscal_day(self, *, device, fiscal_day) -> dict:
        raise NotImplementedError("ZIMRA FDMS fiscal day close pending.")