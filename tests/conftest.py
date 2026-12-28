import pytest
from app import create_app


@pytest.fixture()
def app(tmp_path):
    ops_db = tmp_path / "test_ops.db"
    demo_db = tmp_path / "test_demo.db"
    upload_dir = tmp_path / "uploads"
    application = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": str(ops_db),
            "DEMO_DATABASE_PATH": str(demo_db),
            "UPLOAD_FOLDER": str(upload_dir),
            "CSRF_ENABLED": False,
        }
    )
    yield application


@pytest.fixture()
def csrf_app(tmp_path):
    ops_db = tmp_path / "test_csrf_ops.db"
    demo_db = tmp_path / "test_csrf_demo.db"
    upload_dir = tmp_path / "uploads_csrf"
    application = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": str(ops_db),
            "DEMO_DATABASE_PATH": str(demo_db),
            "UPLOAD_FOLDER": str(upload_dir),
            "CSRF_ENABLED": True,
        }
    )
    yield application


@pytest.fixture()
def client(app):
    return app.test_client()


def login_as(client, username: str, password: str, mode: str = "ops"):
    return client.post(
        "/login",
        data={"username": username, "password": password, "app_mode": mode},
        follow_redirects=True,
    )
