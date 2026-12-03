import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "api"))

from api.main import app


client = TestClient(app)

# Editor de pruebas: el Technical Coordinator de los datos de ejemplo + contraseña maestra del .env
EDITOR_EMAIL = "didier.gamboa@upy.edu.mx"


def editor_headers():
    password = os.getenv("EDITOR_MASTER_PASSWORD") or os.getenv("DB_PASSWORD")
    r = client.post("/auth/login", json={"email": EDITOR_EMAIL, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_root_returns_static_frontend():
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


def test_openapi_available():
    response = client.get("/openapi.json")
    assert response.status_code == 200
    assert "Laboratory Catalog API" in response.json()["info"]["title"]


def test_catalog_items_endpoint():
    response = client.get("/catalog-items")
    assert response.status_code == 200
    assert isinstance(response.json(), list)


def test_categories_endpoint():
    response = client.get("/categories")
    assert response.status_code == 200
    assert len(response.json()) >= 1


def test_locations_endpoint():
    response = client.get("/physical-locations")
    assert response.status_code == 200
    assert len(response.json()) >= 1


def test_users_endpoint():
    response = client.get("/users")
    assert response.status_code == 200
    assert isinstance(response.json(), list)


def test_audit_logs_endpoint():
    response = client.get("/audit-logs")
    assert response.status_code == 200
    assert isinstance(response.json(), list)


def test_create_catalog_item():
    payload = {
        "standardized_name": "Equipo QA Client",
        "technical_description": "Prueba automatizada TestClient",
        "category_id": 1,
        "location_id": 1,
    }
    response = client.post("/catalog-items", json=payload, headers=editor_headers())
    assert response.status_code == 201
    assert response.json()["standardized_name"] == payload["standardized_name"]


def test_update_existing_catalog_item():
    items = client.get("/catalog-items").json()
    assert items
    item_id = items[0]["item_id"]
    response = client.put(
        f"/catalog-items/{item_id}",
        json={"technical_description": "Actualizado por prueba automatizada"},
        headers=editor_headers(),
    )
    assert response.status_code == 200
    assert response.json()["item_id"] == item_id


def test_update_missing_catalog_item():
    response = client.put(
        "/catalog-items/999999",
        json={"technical_description": "No debe existir"},
        headers=editor_headers(),
    )
    assert response.status_code == 404


def test_create_requires_editor_session():
    response = client.post("/catalog-items", json={"standardized_name": "Sin sesión"})
    assert response.status_code == 401


def test_login_rejects_wrong_master_password():
    response = client.post("/auth/login", json={"email": EDITOR_EMAIL, "password": "incorrecta"})
    assert response.status_code == 401

def test_remove_requires_editor_session():
    response = client.delete("/catalog-items/1")
    assert response.status_code == 401


def test_remove_missing_catalog_item():
    response = client.delete("/catalog-items/999999", headers=editor_headers())
    assert response.status_code == 404
