import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.core import storage
from apps.tenants.models import Tenant

URL = "/api/v1/auth/me/avatar/"


@pytest.fixture
def user(db):
    t = Tenant.objects.create(name="Alpha", slug="alpha", country="SL", status="active")
    return User.objects.create_user("a@a.test", "Str0ng-Pass-Phrase!", full_name="A", role=Role.COMPANY_ADMIN, tenant=t)


@pytest.fixture
def cloud(settings, monkeypatch):
    settings.CLOUDINARY_CLOUD_NAME = "demo"
    calls = {"uploaded": [], "deleted": []}

    def upload(data, folder, private):
        calls["uploaded"].append((data, folder, private))
        return {"public_id": f"{folder}/pic{len(calls['uploaded'])}"}

    monkeypatch.setattr(storage, "_upload", upload)
    monkeypatch.setattr(storage, "_destroy", lambda public_id, private: calls["deleted"].append(public_id))
    return calls


def client_for(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def picture(size=(900, 600), fmt="PNG"):
    out = io.BytesIO()
    Image.new("RGB", size, "red").save(out, fmt)
    return SimpleUploadedFile("me.png", out.getvalue(), content_type="image/png")


def test_upload_replace_and_remove(user, cloud):
    c = client_for(user)
    r = c.post(URL, {"file": picture()}, format="multipart")
    assert r.status_code == 200 and r.data["avatar_url"].startswith("https://res.cloudinary.com/demo/")
    data, folder, private = cloud["uploaded"][0]
    assert folder == f"rental/{user.tenant_id}/avatars" and private is False
    with Image.open(io.BytesIO(data)) as stored:
        assert stored.format == "JPEG" and stored.size == (512, 512)
    first = User.objects.get(pk=user.pk).profile_picture

    assert c.post(URL, {"file": picture()}, format="multipart").status_code == 200
    assert cloud["deleted"] == [first]
    assert c.get("/api/v1/auth/me/").data["avatar_url"].endswith("pic2")

    r = c.delete(URL)
    assert r.status_code == 200 and r.data["avatar_url"] == "" and len(cloud["deleted"]) == 2
    assert User.objects.get(pk=user.pk).profile_picture == ""


def test_rejects_files_that_are_not_images(user, cloud):
    bad = SimpleUploadedFile("x.png", b"<svg onload=alert(1)>", content_type="image/png")
    c = client_for(user)
    assert c.post(URL, {"file": bad}, format="multipart").status_code == 400
    assert c.post(URL, {}, format="multipart").status_code == 400
    assert cloud["uploaded"] == []


def test_requires_sign_in_and_a_permanent_password(user, cloud):
    assert APIClient().post(URL, {"file": picture()}, format="multipart").status_code == 401
    user.must_change_password = True
    user.save()
    assert client_for(user).post(URL, {"file": picture()}, format="multipart").status_code == 403
