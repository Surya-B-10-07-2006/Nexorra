from pydantic import BaseModel, Field


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody


class GenerateResponse(BaseModel):
    job_id: str


class JobView(BaseModel):
    job_id: str
    asset_id: str | None = None
    status: str
    stage: str
    percent: int = 0
    error: str | None = None
    retries: int = 0
    match_score: dict | None = None


class HeartbeatBody(BaseModel):
    stage: str
    percent: int = Field(ge=0, le=100)


class FailBody(BaseModel):
    message: str
    stage: str | None = None
