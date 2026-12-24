from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.schemas.user import UserProfileUpdate

class UserService:
    def __init__(self, db:AsyncSession):
        self.user_repo = UserRepository(db)

    async def update_profile(
        self,
        current_user: User,
        profile_in: UserProfileUpdate,
    ) -> User:
        """Cập nhật họ tên, avatar URL hoặc sở thích ăn uống của user hiện tại."""
        updates = profile_in.model_dump(exclude_unset=True)
        if not updates:
            return current_user

        if "full_name" in updates:
            cleaned_name = (updates["full_name"] or "").strip()
            if not cleaned_name:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Không để trống họ tên."
                )
            updates["full_name"] = cleaned_name

        # Merge các trường hồ sơ chi tiết (bio, quote, cover_url, interests, photos) vào dietary_preferences
        extended_keys = ("bio", "quote", "cover_url", "interests", "photos")
        has_extended = any(k in updates for k in extended_keys)
        if has_extended or "dietary_preferences" in updates:
            merged_prefs = dict(
                current_user.dietary_preferences
                if isinstance(current_user.dietary_preferences, dict)
                else {}
            )
            if isinstance(updates.get("dietary_preferences"), dict):
                merged_prefs.update(updates["dietary_preferences"])
            for k in extended_keys:
                if k in updates:
                    val = updates.pop(k)
                    if isinstance(val, str):
                        merged_prefs[k] = val.strip()
                    elif isinstance(val, list):
                        merged_prefs[k] = [str(x).strip() for x in val if str(x).strip()]
                    else:
                        merged_prefs[k] = val
            updates["dietary_preferences"] = merged_prefs

        return await self.user_repo.update(current_user, updates)