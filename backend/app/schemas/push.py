import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=10, max_length=255)
    auth: str = Field(min_length=6, max_length=255)


class PushSubscribeRequest(BaseModel):
    endpoint: HttpUrl
    keys: PushKeys
    match_id: uuid.UUID | None = None


class PushUnsubscribeRequest(BaseModel):
    endpoint: HttpUrl


class VapidPublicKeyResponse(BaseModel):
    public_key: str
    enabled: bool


class PushSubscriptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    match_id: uuid.UUID | None
    endpoint: str
    created_at: datetime
