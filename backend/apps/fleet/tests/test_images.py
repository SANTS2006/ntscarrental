import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from rest_framework.test import APIClient

from apps.core import storage
from apps.fleet.models import Vehicle, VehicleImage
from apps.fleet.tests.test_fleet import client, w  # noqa: F401  (shared fixtures/helpers)


def png(size=(8, 8), fmt="PNG"):
    buf = io.BytesIO()
    Image.new("RGB", size, "red").save(buf, fmt)
    return buf.getvalue()


def upload(name="car.png", data=None, ctype="image/png"):
    return SimpleUploadedFile(name, data if data is not None else png(), content_type=ctype)


@pytest.fixture
def cloud(monkeypatch):
    calls = {"up": [], "del": []}

    def fake_upload(data, folder, private):
        calls["up"].append((folder, private))
        n = len(calls["up"])
        return {"public_id": f"{folder}/img{n}", "secure_url": f"https://res.cloudinary.test/{folder}/img{n}.png"}

    monkeypatch.setattr(storage, "_upload", fake_upload)
    monkeypatch.setattr(storage, "_destroy", lambda public_id, private: calls["del"].append(public_id))
    return calls


def url(v, suffix=""):
    return f"/api/v1/vehicles/{v.id}/images/" + (f"{suffix}/" if suffix else "")


def test_upload_stores_in_company_folder_and_first_becomes_primary(w, cloud):
    r = client(w["fleet1"]).post(url(w["v1"]), {"file": upload(), "kind": "interior"}, format="multipart")
    assert r.status_code == 201, r.data
    img = VehicleImage.objects.get()
    assert img.is_primary and img.kind == "interior" and img.tenant == w["a"]
    assert cloud["up"] == [(f"rental/{w['a'].pk}/vehicles/{w['v1'].pk}", False)]
    r2 = client(w["fleet1"]).post(url(w["v1"]), {"file": upload()}, format="multipart")
    assert r2.status_code == 201 and r2.data["is_primary"] is False


@pytest.mark.parametrize("name,data,ctype", [
    ("evil.png", b"<script>alert(1)</script>", "image/png"),
    ("evil.svg", b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>", "image/svg+xml"),
    ("empty.png", b"", "image/png"),
    ("anim.gif", png(fmt="GIF"), "image/gif"),
])
def test_malicious_or_unsupported_files_rejected(w, cloud, name, data, ctype):
    r = client(w["fleet1"]).post(url(w["v1"]), {"file": upload(name, data, ctype)}, format="multipart")
    assert r.status_code == 400 and not cloud["up"] and not VehicleImage.objects.exists()


def test_oversized_image_rejected(w, cloud, settings):
    settings.UPLOAD_MAX_IMAGE_BYTES = 100
    r = client(w["fleet1"]).post(url(w["v1"]), {"file": upload(data=png((200, 200)))}, format="multipart")
    assert r.status_code == 400 and not cloud["up"]


def test_missing_file_bad_kind_and_limit(w, cloud):
    c = client(w["fleet1"])
    assert c.post(url(w["v1"]), {}, format="multipart").status_code == 400
    assert c.post(url(w["v1"]), {"file": upload(), "kind": "selfie"}, format="multipart").status_code == 400
    for i in range(VehicleImage.MAX_PER_VEHICLE):
        VehicleImage.objects.create(tenant=w["a"], vehicle=w["v1"], public_id=f"x{i}", url="https://x.test/i")
    assert c.post(url(w["v1"]), {"file": upload()}, format="multipart").status_code == 400


def test_permissions_and_isolation(w, cloud):
    f = {"file": upload()}
    assert client(w["cashier1"]).post(url(w["v1"]), f, format="multipart").status_code == 403
    assert client(w["fleet1"]).post(url(w["v2"]), {"file": upload()}, format="multipart").status_code == 404  # other branch
    assert client(w["admin"]).post(url(w["vb"]), {"file": upload()}, format="multipart").status_code == 404  # other company
    assert APIClient().post(url(w["v1"]), {"file": upload()}, format="multipart").status_code == 401
    assert not cloud["up"]


def test_storage_failure_returns_clean_error_without_orphan_row(w, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("cloudinary down")
    monkeypatch.setattr(storage, "_upload", boom)
    r = client(w["fleet1"]).post(url(w["v1"]), {"file": upload()}, format="multipart")
    assert r.status_code == 400 and not VehicleImage.objects.exists()


def test_unconfigured_storage_is_reported_not_faked(w):
    r = client(w["fleet1"]).post(url(w["v1"]), {"file": upload()}, format="multipart")
    assert r.status_code == 400 and "not configured" in str(r.data)


def test_delete_promotes_next_primary_and_removes_remote_asset(w, cloud):
    c = client(w["fleet1"])
    a = c.post(url(w["v1"]), {"file": upload()}, format="multipart").data
    b = c.post(url(w["v1"]), {"file": upload()}, format="multipart").data
    assert c.delete(url(w["v1"], f"{a['id']}")).status_code == 204
    assert VehicleImage.objects.get(pk=b["id"]).is_primary and len(cloud["del"]) == 1
    assert c.delete(url(w["v2"], f"{b['id']}")).status_code == 404  # wrong vehicle / branch


def test_set_primary_keeps_single_primary(w, cloud):
    c = client(w["fleet1"])
    c.post(url(w["v1"]), {"file": upload()}, format="multipart")
    b = c.post(url(w["v1"]), {"file": upload()}, format="multipart").data
    assert c.post(url(w["v1"], f"{b['id']}/primary")).status_code == 200
    primaries = [str(i) for i in VehicleImage.objects.filter(vehicle=w["v1"], is_primary=True).values_list("id", flat=True)]
    assert primaries == [str(b["id"])]


def test_vehicles_themselves_can_never_be_deleted(w):
    assert client(w["admin"]).delete(f"/api/v1/vehicles/{w['v1'].id}/").status_code == 405
    assert Vehicle.objects.filter(pk=w["v1"].pk).exists()


def test_images_appear_in_staff_and_public_payloads(w, cloud):
    client(w["fleet1"]).post(url(w["v1"]), {"file": upload()}, format="multipart")
    staff = client(w["admin"]).get(f"/api/v1/vehicles/{w['v1'].id}/").data
    pub = APIClient().get(f"/api/v1/public/tenants/alpha/vehicles/{w['v1'].id}/").data
    assert staff["images"][0]["url"].startswith("https://res.cloudinary.test/")
    assert pub["images"][0]["is_primary"] is True and "public_id" not in pub["images"][0]


def test_tenant_folder_check_helper(w):
    assert storage.belongs_to_tenant(f"rental/{w['a'].pk}/x", w["a"])
    assert not storage.belongs_to_tenant(f"rental/{w['b'].pk}/x", w["a"])
