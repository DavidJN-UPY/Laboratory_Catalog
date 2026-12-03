from datetime import datetime
from pathlib import Path
import uuid

from fastapi import Body, Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import inspect, text
from scripts.db_config import get_engine
from api.auth import (EDITOR_ROLES, NEW_EDITOR_ROLE, bearer_user_id,
                      check_master_password, make_token, SESSION_SECONDS)

BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(
    title="Laboratory Catalog API",
    description="API de inventario para el laboratorio de PCB",
    version="1.2.0"
)

# Permite que el HTML se abra desde otro origen (archivo local, Live Server, Streamlit 8501)
# y aun así consulte esta API en el puerto 8000.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^(null|https?://(localhost|127\.0\.0\.1)(:\d+)?)$",
    allow_methods=["*"],
    allow_headers=["*"],
)

# Fotos de los equipos: frontend/img/<internal_code>.jpg  ->  http://127.0.0.1:8000/img/<internal_code>.jpg
app.mount("/img", StaticFiles(directory=BASE_DIR.parent / "frontend" / "img"), name="img")

engine = get_engine()

# Baja lógica (AI-06): un equipo dado de baja no se borra, para conservar su historial en audit_logs.
# La columna se agrega sola al arrancar si la base de un integrante aún no la tiene.
with engine.begin() as _c:
    _c.execute(text("ALTER TABLE catalog_items ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE"))

HIDDEN_ITEM_COLS = {"is_active"}  # columnas internas que no se muestran ni se editan desde los formularios


def _rows(sql: str):
    try:
        with engine.connect() as connection:
            return [dict(r) for r in connection.execute(text(sql)).mappings().all()]
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def _clean(table: str, pk: str, payload: dict):
    """Deja solo columnas que existen en la tabla (y nunca la llave primaria)."""
    valid = {c["name"] for c in inspect(engine).get_columns(table)} - {pk} - HIDDEN_ITEM_COLS
    data = {k: v for k, v in payload.items() if k in valid}
    if not data:
        raise HTTPException(status_code=400, detail="No llegó ningún campo válido.")
    return data


def _user(connection, user_id: int):
    row = connection.execute(
        text("SELECT user_id, full_name, email, role FROM users WHERE user_id = :u"), {"u": user_id}
    ).mappings().first()
    return dict(row) if row else None


def require_editor(user_id: int = Depends(bearer_user_id)) -> dict:
    """Solo deja pasar a usuarios con rol de editor (Technical Coordinator o Laboratory Staff)."""
    with engine.connect() as connection:
        user = _user(connection, user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="El usuario de la sesión ya no existe.")
    if user["role"] not in EDITOR_ROLES:
        raise HTTPException(status_code=403, detail="Tu rol solo permite consultar el catálogo.")
    return user


def _audit(connection, item_id: int, user_id: int, action: str, detail: str):
    """Registra el cambio en audit_logs dentro de la misma transacción (FR-04)."""
    log_id = connection.execute(text("SELECT COALESCE(MAX(log_id), 0) + 1 FROM audit_logs")).scalar_one()
    connection.execute(
        text("INSERT INTO audit_logs (log_id, item_id, user_id, action_performed, timestamp, modified_attributes) "
             "VALUES (:l, :i, :u, :a, :t, :m)"),
        {"l": log_id, "i": item_id, "u": user_id, "a": action, "t": datetime.now().replace(microsecond=0), "m": detail},
    )


@app.post("/auth/login")
def login(payload: dict = Body(...)):
    """Entra (o se registra) como editor con su correo y la contraseña maestra del laboratorio.

    - Correo ya registrado con rol de editor: inicia sesión.
    - Correo registrado con rol de solo consulta: pasa a Laboratory Staff.
    - Correo nuevo: se crea el usuario como Laboratory Staff (requiere full_name).
    """
    email = str(payload.get("email") or "").strip().lower()
    password = str(payload.get("password") or "")
    full_name = str(payload.get("full_name") or "").strip()
    if "@" not in email:
        raise HTTPException(status_code=400, detail="Escribe un correo válido.")
    if not check_master_password(password):
        raise HTTPException(status_code=401, detail="Contraseña maestra incorrecta.")
    with engine.begin() as connection:
        row = connection.execute(
            text("SELECT user_id, full_name, email, role FROM users WHERE lower(email) = :e"), {"e": email}
        ).mappings().first()
        if row is None:
            if not full_name:
                raise HTTPException(status_code=400, detail="Correo nuevo: escribe tu nombre completo para registrarte.")
            user_id = connection.execute(text("SELECT COALESCE(MAX(user_id), 0) + 1 FROM users")).scalar_one()
            connection.execute(
                text("INSERT INTO users (user_id, full_name, email, role) VALUES (:u, :n, :e, :r)"),
                {"u": user_id, "n": full_name, "e": email, "r": NEW_EDITOR_ROLE},
            )
        else:
            user_id = row["user_id"]
            if row["role"] not in EDITOR_ROLES:
                connection.execute(text("UPDATE users SET role = :r WHERE user_id = :u"),
                                   {"r": NEW_EDITOR_ROLE, "u": user_id})
        user = _user(connection, user_id)
    return {"token": make_token(user_id), "expires_in": SESSION_SECONDS, "user": user}


@app.get("/auth/me")
def me(user: dict = Depends(require_editor)):
    return user


@app.get("/", include_in_schema=False)
def root():
    return FileResponse(BASE_DIR.parent / "frontend" / "index.html")


@app.get("/categories")
def list_categories():
    return _rows("SELECT * FROM categories ORDER BY category_id")


@app.get("/physical-locations")
def list_physical_locations():
    """Ubicación = laboratorio + edificio. El anaquel (shelf_cabinet) ya no se usa y no se muestra."""
    return _rows("SELECT location_id, lab, building FROM physical_locations ORDER BY location_id")


@app.get("/users")
def list_users():
    return _rows("SELECT * FROM users ORDER BY user_id")


def _public(row: dict) -> dict:
    return {k: v for k, v in row.items() if k not in HIDDEN_ITEM_COLS}


@app.get("/catalog-items")
def list_catalog_items():
    """Equipos activos (los dados de baja no aparecen en el catálogo)."""
    return [_public(r) for r in _rows("SELECT * FROM catalog_items WHERE is_active ORDER BY item_id")]


@app.get("/audit-logs")
def list_audit_logs():
    """Historial con el nombre del equipo (aunque esté dado de baja) y de quien hizo el cambio."""
    return _rows(
        "SELECT a.*, c.standardized_name AS item_name, c.internal_code AS item_code, u.full_name AS user_name "
        "FROM audit_logs a "
        "LEFT JOIN catalog_items c ON c.item_id = a.item_id "
        "LEFT JOIN users u ON u.user_id = a.user_id "
        "ORDER BY a.timestamp DESC, a.log_id DESC"
    )


@app.post("/catalog-items", status_code=201)
def create_catalog_item(payload: dict = Body(...), user: dict = Depends(require_editor)):
    data = _clean("catalog_items", "item_id", payload)
    # Los formularios mandan null o "" cuando el campo queda vacío: también se genera el código.
    if not str(data.get("internal_code") or "").strip():
        data["internal_code"] = f"LAB-{uuid.uuid4().hex[:10].upper()}"
    cols = ", ".join(data)
    params = ", ".join(f":{k}" for k in data)
    try:
        with engine.begin() as connection:
            item_id = connection.execute(
                text("SELECT COALESCE(MAX(item_id), 0) + 1 FROM catalog_items")
            ).scalar_one()
            data["item_id"] = item_id
            cols = "item_id, " + cols
            params = ":item_id, " + params
            sql = f"INSERT INTO catalog_items ({cols}) VALUES ({params}) RETURNING *"
            row = dict(connection.execute(text(sql), data).mappings().one())
            _audit(connection, item_id, user["user_id"], "INSERT", f"Alta de equipo: {row.get('standardized_name')}")
            return _public(row)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/catalog-items/{item_id}")
def update_catalog_item(item_id: int, payload: dict = Body(...), user: dict = Depends(require_editor)):
    data = _clean("catalog_items", "item_id", payload)
    sets = ", ".join(f"{k} = :{k}" for k in data)
    sql = f"UPDATE catalog_items SET {sets} WHERE item_id = :item_id_ RETURNING *"
    try:
        with engine.begin() as connection:
            before = connection.execute(
                text("SELECT * FROM catalog_items WHERE item_id = :i AND is_active"), {"i": item_id}
            ).mappings().first()
            if before is None:
                raise HTTPException(status_code=404, detail="El equipo no existe.")
            row = dict(connection.execute(text(sql), {**data, "item_id_": item_id}).mappings().one())
            changed = [k for k in data if before.get(k) != row.get(k)]
            if changed:
                _audit(connection, item_id, user["user_id"], "UPDATE", "Cambios: " + ", ".join(changed))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    return _public(row)


@app.delete("/catalog-items/{item_id}")
def remove_catalog_item(item_id: int, user: dict = Depends(require_editor)):
    """Da de baja un equipo (baja lógica): deja de verse en el catálogo y queda registrado quién lo hizo."""
    with engine.begin() as connection:
        row = connection.execute(
            text("UPDATE catalog_items SET is_active = FALSE WHERE item_id = :i AND is_active RETURNING *"),
            {"i": item_id},
        ).mappings().first()
        if row is None:
            raise HTTPException(status_code=404, detail="El equipo no existe o ya fue dado de baja.")
        _audit(connection, item_id, user["user_id"], "REMOVED", f"Baja de equipo: {row['standardized_name']}")
    return {"item_id": item_id, "removed": True}