"""Register, log in, and work out who is making a request."""
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from . import users
from .config import settings
from .credentials import RegisterRequest, hash_password, verify_password

router = APIRouter(tags=["auth"])

# reads the "Authorization: Bearer <token>" header and adds the Authorize button in /docs
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="login")

def create_token(user_id: str) -> str:
    expires = datetime.now(timezone.utc) + timedelta(minutes=settings.token_minutes)
    return jwt.encode({"sub": user_id, "exp": expires}, settings.jwt_secret, algorithm="HS256")


def current_user(token: str = Depends(oauth2_scheme)) -> dict:
    """Add this as a dependency to any route that needs a logged-in user."""
    unauthorized = HTTPException(
        status_code=401,
        detail="Invalid or expired token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=["HS256"],
            options={"require": ["sub", "exp"]},
        )
    except jwt.InvalidTokenError:
        raise unauthorized

    user = users.find_by_id(payload["sub"])
    if not user:
        raise unauthorized
    return {"id": user["id"], "email": user["email"]}


@router.post("/register", status_code=201)
def register(req: RegisterRequest):
    email = req.email.lower()
    user_id = users.create_user(email, hash_password(req.password))
    if not user_id:
        raise HTTPException(status_code=409, detail="Email is already registered")
    return {"id": user_id, "email": email}


@router.post("/login")
def login(form: OAuth2PasswordRequestForm = Depends()):
    # the standard login form calls the field "username"; we put the email in it
    user = users.find_by_email(form.username.lower())
    if not user or not verify_password(form.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Wrong email or password")
    return {"access_token": create_token(user["id"]), "token_type": "bearer"}


@router.get("/me")
def me(user: dict = Depends(current_user)):
    return user
