"""Works out who is calling: a signed-in Clerk user, or a guest if guest access is on.

A user id always comes from a verified token, never from the request.
"""
import hashlib
import hmac
import ipaddress
import logging
import os
from dataclasses import dataclass

import jwt
from fastapi import Header, HTTPException, Request

import config

log = logging.getLogger("auth")

_jwks = jwt.PyJWKClient(f"{config.CLERK_ISSUER}/.well-known/jwks.json", timeout=5) if config.CLERK_ISSUER else None


def _signing_key(token: str):
    return _jwks.get_signing_key_from_jwt(token).key


def verify_token(token: str) -> str:
    """Return the Clerk user id for a valid session token; raise jwt.PyJWTError otherwise."""
    claims = jwt.decode(
        token,
        _signing_key(token),
        algorithms=["RS256"],
        issuer=config.CLERK_ISSUER,
        leeway=5,
        options={"require": ["exp", "iat", "iss", "sub"], "verify_aud": False},
    )
    # azp is the origin the token was issued to.
    if claims.get("azp") not in config.ALLOWED_ORIGINS:
        raise jwt.InvalidTokenError("token issued for another origin")
    if claims.get("sts") == "pending":
        raise jwt.InvalidTokenError("session is pending")
    return claims["sub"]


def current_user(authorization: str = Header(default="")) -> str:
    if not config.CLERK_ISSUER:
        log.error("CLERK_ISSUER is not set; refusing all requests")
        raise HTTPException(503, "Sign-in is not configured")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "Sign in required")
    try:
        return verify_token(token)
    except jwt.PyJWKClientConnectionError as e:
        log.error("could not fetch Clerk signing keys: %s", e)
        raise HTTPException(503, "Could not check sign-in")
    except jwt.PyJWTError as e:
        log.warning("rejected token: %s", e)
        raise HTTPException(401, "Sign in required")


@dataclass(frozen=True)
class Caller:
    user_id: str | None  # None for a guest
    guest_network: str | None = None  # keyed hash of a guest's network, used only to count turns


def _client_ip(request: Request) -> str:
    # Google adds the real address at the end of X-Forwarded-For; anything before it can be made up by the
    # caller. K_SERVICE is set only on Cloud Run; elsewhere the header can't be trusted at all.
    if os.getenv("K_SERVICE"):
        return request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
    return request.client.host if request.client else ""


def _guest_network(request: Request) -> str:
    """Hash of the caller's address. IPv6 is cut to its /64, since one connection owns all of those addresses."""
    try:
        ip = ipaddress.ip_address(_client_ip(request))
        network = str(ipaddress.ip_network((ip, 64), strict=False)) if ip.version == 6 else str(ip)
    except ValueError:
        network = "unknown"  # all such callers share one allowance
    key = os.getenv("SAFETY_HASH_KEY", "").encode()
    return hmac.new(key, f"guest:{network}".encode(), hashlib.sha256).hexdigest()


def current_caller(request: Request, authorization: str = Header(default=""), x_guest: str = Header(default="")) -> Caller:
    # Guests say so explicitly. A missing or expired sign-in is an error, never a silent switch to guest.
    if authorization or x_guest != "1":
        return Caller(user_id=current_user(authorization))
    if not config.GUEST_ACCESS:
        raise HTTPException(403, "Guest access is off")
    return Caller(user_id=None, guest_network=_guest_network(request))
