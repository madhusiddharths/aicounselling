"""Verifies Clerk session tokens. The user id always comes from the token, never from the request."""
import logging

import jwt
from fastapi import Header, HTTPException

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
