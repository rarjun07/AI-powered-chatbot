from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class UserRead(ORMModel):
    id: UUID
    email: str
    created_at: datetime
    preferred_chatbot_name: str = "Nova"
    theme_mode: str = "light"
    is_admin: bool = False
