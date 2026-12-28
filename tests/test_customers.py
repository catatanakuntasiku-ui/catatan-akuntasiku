from tests.conftest import login_as


def test_debtors_categories_and_owner_cross_store_identity_linking(client):
    # Toko 1 buat debitur PT Nusantara
    login_as(client, "toko1", "Toko1#2026!")
    client.post(
        "/debtors",
        data={
            "name": "PT Nusantara Jaya",
            "category": "toko_rekanan",
            "phone": "081290001111",
            "pic_name": "Bpk. Andi",
            "registered_date": "2026-12-01",
        },
    )
    client.post("/logout")

    # Toko 2 buat debitur PT Nusantara cabang timur
    login_as(client, "toko2", "Toko2#2026!")
    client.post(
        "/debtors",
        data={
            "name": "PT Nusantara Cabang",
            "category": "toko_rekanan",
            "phone": "081290001111",
            "pic_name": "Ibu Sinta",
            "registered_date": "2026-12-02",
        },
    )
    client.post("/logout")

    # Owner menautkan kedua debitur tersebut ke satu identitas
    login_as(client, "owner", "Owner#2026!")
    link_resp = client.post(
        "/debtors/link-identity",
        data={
            "canonical_name": "PT Nusantara Grup",
            "debtor_ids[]": ["1", "2"],
            "notes": "Satu grup perusahaan",
        },
        follow_redirects=True,
    )
    assert link_resp.status_code == 200
    assert b"IDN-0001" in link_resp.data

    # Owner melihat eksposur lintas toko di detail debitur 1
    owner_det = client.get("/debtors/1")
    assert b"PT Nusantara Grup" in owner_det.data
    assert b"PT Nusantara Cabang" in owner_det.data
    client.post("/logout")

    # Manajemen Toko 1 TIDAK boleh melihat data/eksposur Toko 2 meskipun tertaut!
    login_as(client, "toko1", "Toko1#2026!")
    m1_det = client.get("/debtors/1")
    assert m1_det.status_code == 200
    assert b"PT Nusantara Cabang" not in m1_det.data
