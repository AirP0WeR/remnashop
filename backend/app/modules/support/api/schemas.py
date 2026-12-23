from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.core.dto import ResponseModel


class SupportReplyRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    body: str = Field(min_length=1, max_length=3000, pattern=r"^[^\x00]+$")


class OpenSupportTicketRequest(SupportReplyRequest):
    subject: str = Field(min_length=2, max_length=90, pattern=r"^[^\r\n\x00]+$")


class SupportTicketResponse(ResponseModel):
    id: int
    user_id: int
    subject: str
    closed: bool
    answered: bool
    created_at: datetime
    updated_at: datetime


class SupportTicketPageResponse(ResponseModel):
    items: list[SupportTicketResponse]
    total: int


class SupportMessageResponse(ResponseModel):
    id: int
    staff: bool
    body: str
    created_at: datetime


class SupportConversationResponse(ResponseModel):
    ticket: SupportTicketResponse
    items: list[SupportMessageResponse]
    total: int
