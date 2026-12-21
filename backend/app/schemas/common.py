from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str


class ReadyResponse(BaseModel):
    status: str
    database: str
    redis: str
    instance_id: str


class MessageResponse(BaseModel):
    message: str
