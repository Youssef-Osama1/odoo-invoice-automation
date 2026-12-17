from fastapi import APIRouter, HTTPException, Response, UploadFile, status

from app.api.deps import AppSettings, CurrentUser, DbSession, Enqueue, Storage
from app.models.enums import InvoiceSource
from app.schemas.invoice import InvoiceRead
from app.services.intake import EmptyFile, FileTooLarge, NotAPdf, receive_invoice

router = APIRouter()

INTAKE_ERRORS = {
    EmptyFile: status.HTTP_422_UNPROCESSABLE_CONTENT,
    FileTooLarge: status.HTTP_413_CONTENT_TOO_LARGE,
    NotAPdf: status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
}


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post(
    "/invoices/upload",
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
