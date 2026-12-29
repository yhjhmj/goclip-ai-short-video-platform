import hashlib
import hmac
import time

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from goclip.core.http import field
from goclip.db import (
    first,
    uid,
    write,
)

router = APIRouter()

passwords = PasswordHasher()


def session(user, req):
    user.pop("password_hash", None)
    now = int(time.time())
    return {
        "user": user,
        "token": jwt.encode(
            {
                "sub": user["id"],
                "name": user["name"],
                "role": user["role"],
                "iat": now,
                "exp": now + 86400,
            },
            req.app.state.key,
            algorithm="HS256",
        ),
    }


def create_user(name, password):
    user = {"id": uid("user"), "name": name, "role": "creator"}
    try:
        hashed = passwords.hash(password) if password else ""
        with write() as c:
            c.execute(
                text(
                    "INSERT INTO users(id,name,role,password_hash,created_at) VALUES(:id,:name,:role,:hash,CURRENT_TIMESTAMP)"
                ),
                dict(**user, hash=hashed),
            )
    except IntegrityError:
        raise HTTPException(409, "昵称已使用")
    return user


@router.post("/api/v1/users", status_code=201)
def users(body: dict):
    return create_user(field(body, "name", 255), "")


@router.post("/api/v1/auth/register", status_code=201)
def register(body: dict, req: Request):
    return session(create_user(field(body, "name", 255), field(body, "password")), req)


@router.post("/api/v1/auth/login")
def login(body: dict, req: Request):
    u = first("SELECT * FROM users WHERE name=:name", name=field(body, "name", 255))
    pw = field(body, "password")
    if u:
        hashed = u["password_hash"]
        try:
            if hashed.startswith("$argon2") and passwords.verify(hashed, pw):
                return session(u, req)
            if ":" in hashed:
                salt, digest = hashed.split(":", 1)
                if hmac.compare_digest(
                    hashlib.sha256(bytes.fromhex(salt) + pw.encode()).hexdigest(),
                    digest,
                ):
                    return session(u, req)
        except (ValueError, VerificationError, InvalidHashError):
            pass
    raise HTTPException(401, "昵称或密码错误")
