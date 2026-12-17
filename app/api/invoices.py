from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import FileResponse

from app.api.deps import (
    AppSettings,
    CurrentUser,
    DbSession,
    Enqueue,
    EnqueuePosting,
    Manager,
    Storage,
)
from app.models import Invoice
from app.models.enums import InvoiceSource, InvoiceStatus
from app.schemas.extraction import InvoiceCorrection
from app.schemas.invoice import (
    ApproveRequest,
    AuditEntryRead,
    GlAccountChoice,
    InvoiceDetail,
    InvoicePage,
    InvoiceRead,
    InvoiceSummary,
    RejectRequest,
)
from app.services.approvals import (
    ApprovalBlocked,
    ApprovalRules,
    NotAllowed,
    ReasonRequired,
    approve_invoice,
    reject_invoice,
)
from app.services.audit import invoice_events
from app.services.corrections import NotReviewable, correct_invoice
from app.services.gl_accounts import UnknownGlAccount, set_gl_account
from app.services.intake import EmptyFile, FileTooLarge, NotAPdf, receive_invoice
from app.services.invoice_queries import count_by_status, list_invoices
from app.services.posting import NotRetryable, retry_posting
from app.services.validation.findings import Tolerances

router = APIRouter(prefix="/invoices", tags=["invoices"])

INTAKE_ERRORS = {
    EmptyFile: status.HTTP_422_UNPROCESSABLE_CONTENT,
    FileTooLarge: status.HTTP_413_CONTENT_TOO_LARGE,
    NotAPdf: status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
}


DECISION_ERRORS = {
    NotReviewable: status.HTTP_409_CONFLICT,
    ApprovalBlocked: status.HTTP_409_CONFLICT,
    NotAllowed: status.HTTP_403_FORBIDDEN,
    ReasonRequired: status.HTTP_422_UNPROCESSABLE_CONTENT,
}


def get_invoice_or_404(session: DbSession, invoice_id: int, lock: bool = False) -> Invoice:
    invoice = session.get(Invoice, invoice_id, with_for_update=lock)
    if invoice is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invoice not found")
    return invoice


@router.post(
    "/upload",
    response_model=InvoiceRead,
    status_code=status.HTTP_201_CREATED,
    responses={200: {"description": "The same file was already received", "model": InvoiceRead}},
)
def upload_invoice(
    file: UploadFile,
    response: Response,
    session: DbSession,
    storage: Storage,
    settings: AppSettings,
    enqueue: Enqueue,
    user: CurrentUser,
) -> InvoiceRead:
    data = file.file.read(settings.max_invoice_bytes + 1)
    try:
        result = receive_invoice(
            session,
            storage,
            data,
            file.filename,
            InvoiceSource.UPLOAD,
            settings.max_invoice_bytes,
            user=user,
        )
    except (EmptyFile, FileTooLarge, NotAPdf) as error:
        raise HTTPException(INTAKE_ERRORS[type(error)], str(error)) from error
    session.commit()
    if result.created:
        enqueue(result.invoice.id)
    else:
        response.status_code = status.HTTP_200_OK
    return InvoiceRead.model_validate(result.invoice)


@router.get("")
def get_invoices(
    session: DbSession,
    user: CurrentUser,
    status: InvoiceStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> InvoicePage:
    rows, total = list_invoices(session, status, limit, offset)
    items = [
        InvoiceSummary(
            id=invoice.id,
            status=invoice.status,
            source=invoice.source,
            original_filename=invoice.original_filename,
            vendor=invoice.vendor,
            vendor_name=invoice.vendor_name,
            invoice_number=invoice.invoice_number,
            invoice_date=invoice.invoice_date,
            total=invoice.total,
            currency=invoice.currency,
            exception_count=count,
            created_at=invoice.created_at,
        )
        for invoice, count in rows
    ]
    return InvoicePage(items=items, total=total)


@router.get("/stats")
def get_stats(session: DbSession, user: CurrentUser) -> dict[InvoiceStatus, int]:
    return count_by_status(session)


@router.get("/{invoice_id}")
def get_invoice(invoice_id: int, session: DbSession, user: CurrentUser) -> InvoiceDetail:
    return InvoiceDetail.model_validate(get_invoice_or_404(session, invoice_id))


@router.get("/{invoice_id}/file", response_class=FileResponse)
def get_invoice_file(
    invoice_id: int, session: DbSession, storage: Storage, user: CurrentUser
) -> FileResponse:
    invoice = get_invoice_or_404(session, invoice_id)
    path = storage.path_of(invoice.file_path)
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invoice file is missing")
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=invoice.original_filename,
        content_disposition_type="inline",
    )


@router.get("/{invoice_id}/audit")
def get_invoice_audit(
    invoice_id: int, session: DbSession, user: CurrentUser
) -> list[AuditEntryRead]:
    get_invoice_or_404(session, invoice_id)
    return [AuditEntryRead.model_validate(entry) for entry in invoice_events(session, invoice_id)]


@router.patch("/{invoice_id}")
def patch_invoice(
    invoice_id: int,
    correction: InvoiceCorrection,
    session: DbSession,
    settings: AppSettings,
    user: CurrentUser,
) -> InvoiceDetail:
    invoice = get_invoice_or_404(session, invoice_id, lock=True)
    try:
        correct_invoice(session, invoice, correction, user, Tolerances.from_settings(settings))
    except NotReviewable as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    session.commit()
    return InvoiceDetail.model_validate(invoice)


@router.put("/{invoice_id}/gl-account")
def put_gl_account(
    invoice_id: int, body: GlAccountChoice, session: DbSession, user: CurrentUser
) -> InvoiceDetail:
    invoice = get_invoice_or_404(session, invoice_id, lock=True)
    try:
        set_gl_account(session, invoice, body.gl_account_id, user)
    except NotReviewable as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    except UnknownGlAccount as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    session.commit()
    return InvoiceDetail.model_validate(invoice)


@router.post("/{invoice_id}/approve")
def approve(
    invoice_id: int,
    body: ApproveRequest,
    session: DbSession,
    settings: AppSettings,
    enqueue_posting: EnqueuePosting,
    user: CurrentUser,
) -> InvoiceDetail:
    invoice = get_invoice_or_404(session, invoice_id, lock=True)
    rules = ApprovalRules(manager_threshold=settings.manager_approval_threshold)
    try:
        approve_invoice(session, invoice, user, body.note, rules)
    except tuple(DECISION_ERRORS) as error:
        raise HTTPException(DECISION_ERRORS[type(error)], str(error)) from error
    session.commit()
    enqueue_posting(invoice.id)
    return InvoiceDetail.model_validate(invoice)


@router.post("/{invoice_id}/reject")
def reject(
    invoice_id: int, body: RejectRequest, session: DbSession, user: CurrentUser
) -> InvoiceDetail:
    invoice = get_invoice_or_404(session, invoice_id, lock=True)
    try:
        reject_invoice(session, invoice, user, body.reason)
    except tuple(DECISION_ERRORS) as error:
        raise HTTPException(DECISION_ERRORS[type(error)], str(error)) from error
    session.commit()
    return InvoiceDetail.model_validate(invoice)


@router.post("/{invoice_id}/post")
def post_again(
    invoice_id: int, session: DbSession, enqueue_posting: EnqueuePosting, user: Manager
) -> InvoiceDetail:
    invoice = get_invoice_or_404(session, invoice_id, lock=True)
    try:
        retry_posting(session, invoice, user)
    except NotRetryable as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    session.commit()
    enqueue_posting(invoice.id)
    return InvoiceDetail.model_validate(invoice)
