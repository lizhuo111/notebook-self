from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from src.config import get_settings
from src.db.models import User
from src.db.session import get_session
from src.schemas.auth import Principal


def get_current_principal(session: Session = Depends(get_session)) -> Principal:
    settings = get_settings()
    user = session.get(User, settings.local_user_id)
    if user is None:
        if not settings.local_mode:
            raise HTTPException(status_code=401, detail="Authentication is required")
        user = User(
            id=settings.local_user_id,
            display_name=settings.local_user_name,
            is_local=True,
        )
        session.add(user)
        session.commit()
    return Principal(user_id=user.id, display_name=user.display_name)
