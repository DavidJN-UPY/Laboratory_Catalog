"""Permisos del catálogo: quién puede modificar y quién solo consulta.

- Consultar (GET) es libre: cualquier persona puede ver, buscar y abrir fichas.
- Modificar (crear o editar equipos) requiere una sesión de editor.
- Para registrarse o entrar como editor se usa la contraseña maestra del laboratorio:
  EDITOR_MASTER_PASSWORD en el .env o, si no está definida, la contraseña de
  PostgreSQL (DB_PASSWORD, la misma de pgAdmin). Nunca se envía a los frontends.
"""
import base64
import hashlib
import hmac
import os
import time

from fastapi import Header, HTTPException

# Roles que pueden modificar el catálogo (NFR-02). El resto (Student, Teacher...) solo consulta.
EDITOR_ROLES = {"Technical Coordinator", "Laboratory Staff"}
NEW_EDITOR_ROLE = "Laboratory Staff"
SESSION_SECONDS = 8 * 60 * 60  # una jornada de laboratorio


def master_password() -> str:
    return os.getenv("EDITOR_MASTER_PASSWORD") or os.getenv("DB_PASSWORD") or ""


def check_master_password(candidate: str) -> bool:
    expected = master_password()
    if not expected or not candidate:
        return False
    # Comparación en tiempo constante: no revela cuántos caracteres coinciden.
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))


def _secret() -> bytes:
    base = os.getenv("AUTH_SECRET") or ("lab-catalog:" + master_password())
    return hashlib.sha256(base.encode("utf-8")).digest()


def make_token(user_id: int) -> str:
    """Token firmado (HMAC-SHA256) con el usuario y la hora de vencimiento.

    Al estar firmado, sigue siendo válido aunque la API se reinicie con --reload.
    """
    expires = int(time.time()) + SESSION_SECONDS
    body = f"{user_id}.{expires}"
    sig = hmac.new(_secret(), body.encode(), hashlib.sha256).digest()
    return body + "." + base64.urlsafe_b64encode(sig).decode().rstrip("=")


def read_token(token: str) -> int | None:
    try:
        user_id, expires, sig = token.split(".")
        body = f"{user_id}.{expires}"
        good = base64.urlsafe_b64encode(
            hmac.new(_secret(), body.encode(), hashlib.sha256).digest()
        ).decode().rstrip("=")
        if not hmac.compare_digest(sig, good) or int(expires) < time.time():
            return None
        return int(user_id)
    except (ValueError, AttributeError):
        return None


def bearer_user_id(authorization: str | None = Header(default=None)) -> int:
    """Dependencia de FastAPI: exige 'Authorization: Bearer <token>' válido."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Inicia sesión como editor para modificar el catálogo.")
    user_id = read_token(authorization.split(" ", 1)[1].strip())
    if user_id is None:
        raise HTTPException(status_code=401, detail="Tu sesión venció o no es válida. Vuelve a iniciar sesión.")
    return user_id
