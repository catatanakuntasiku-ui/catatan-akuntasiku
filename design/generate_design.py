import json

def node(ntype, name, x=0, y=0, width=None, height=None, props=None, children=None, text=None):
    d = {"type": ntype, "name": name, "x": x, "y": y}
    if width is not None:
        d["width"] = width
    if height is not None:
        d["height"] = height
    if text is not None:
        d["text"] = text
    if props:
        d["props"] = props
    if children:
        d["children"] = children
    return d

def text_node(name, txt, x, y, size=14, weight=600, color="#FFFFFF", width=None):
    props = {
        "fontFamily": "Inter",
        "fontSize": size,
        "fontWeight": weight,
        "fill": color,
    }
    return node("text", name, x=x, y=y, width=width, text=txt, props=props)

def rect(name, x, y, w, h, fill, radius=16, stroke=None):
    props = {"fill": fill, "cornerRadius": radius}
    if stroke:
        props["stroke"] = stroke
        props["strokeWeight"] = 1
    return node("rectangle", name, x=x, y=y, width=w, height=h, props=props)

def pill(name, x, y, w, h, bg, label, text_color="#FFFFFF", size=12, weight=600):
    return node(
        "frame",
        name,
        x=x,
        y=y,
        width=w,
        height=h,
        props={"fill": bg, "cornerRadius": h / 2, "clip": True},
        children=[
            text_node(f"{name}-Label", label, x=14, y=int((h - size * 1.25) / 2), size=size, weight=weight, color=text_color)
        ],
    )

sidebar_icons = []
icon_labels = ["D", "P", "T", "+", "B", "R", "L"]
for idx, lbl in enumerate(icon_labels):
    iy = 96 + idx * 54
    is_active = idx == 0
    bg = "#0EA5E9" if is_active else "#204472"
    sidebar_icons.append(
        node(
            "frame",
            f"Sidebar-Icon-{idx+1}",
            x=21,
            y=iy,
            width=40,
            height=40,
            props={"fill": bg, "cornerRadius": 20},
            children=[text_node(f"Icon-{lbl}", lbl, x=15, y=11, size=13, weight=700, color="#FFFFFF")],
        )
    )

sidebar_icons.append(
    node(
        "frame",
        "Sidebar-Logout",
        x=21,
        y=828,
        width=40,
        height=40,
        props={"fill": "#204472", "cornerRadius": 20},
        children=[text_node("Icon-Out", "X", x=15, y=11, size=13, weight=700, color="#FFFFFF")],
    )
)

# Left status rows inside frosted card
status_rows = []
statuses = [
    ("Pelanggan Berpiutang", "12", "#0EA5E9"),
    ("Belum Lunas / Cicilan", "18", "#D97706"),
    ("Transaksi Lunas", "45", "#16A34A"),
    ("Piutang Jatuh Tempo", "3", "#DC2626"),
]
for idx, (label, cnt, badge_col) in enumerate(statuses):
    ry = 56 + idx * 46
    status_rows.append(
        node(
            "frame",
            f"Status-Row-{idx+1}",
            x=18,
            y=ry,
            width=264,
            height=38,
            props={"fill": "#1B4272", "cornerRadius": 12},
            children=[
                text_node(f"Status-Lbl-{idx+1}", label, x=12, y=10, size=12, weight=500, color="#E2E8F0"),
                pill(f"Status-Cnt-{idx+1}", 214, 7, 38, 24, badge_col, cnt, "#FFFFFF", size=11, weight=700),
            ],
        )
    )

# Reminder checklist items
reminder_items = []
reminders = [
    ("Toko Maju Jaya • Lewat 3 hari", "Rp 1.500.000", "#FEE2E2", "#B91C1C"),
    ("CV Berkah • Jatuh tempo besok", "Rp 850.000", "#FEF3C7", "#B45309"),
    ("Budi Santoso • 4 hari lagi", "Rp 400.000", "#E0F2FE", "#0369A1"),
]
for idx, (title, amt, dot_bg, dot_fg) in enumerate(reminders):
    ry = 56 + idx * 54
    reminder_items.extend([
        node("frame", f"Rem-Dot-{idx+1}", x=18, y=ry + 2, width=22, height=22, props={"fill": dot_bg, "cornerRadius": 11},
             children=[text_node(f"Bang-{idx+1}", "!", x=9, y=3, size=12, weight=800, color=dot_fg)]),
        text_node(f"Rem-Title-{idx+1}", title, x=48, y=ry, size=12, weight=600, color="#0F172A"),
        text_node(f"Rem-Amt-{idx+1}", amt, x=48, y=ry + 18, size=11, weight=700, color="#0F294A"),
    ])

# Chart bars (6 months)
chart_bars = []
months = ["Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
pay_heights = [65, 88, 78, 118, 105, 138]
rec_heights = [98, 110, 95, 140, 126, 158]
for idx, m in enumerate(months):
    bx = 44 + idx * 145
    ph = pay_heights[idx]
    rh = rec_heights[idx]
    chart_bars.append(rect(f"Bar-Pay-{m}", bx, 232 - ph, 32, ph, "#0EA5E9", radius=8))
    chart_bars.append(rect(f"Bar-Rec-{m}", bx + 38, 232 - rh, 32, rh, "#0F294A", radius=8))
    chart_bars.append(text_node(f"Lbl-{m}", m, bx + 24, 244, size=11, weight=600, color="#64748B"))

# Recent transactions rows
tx_rows = []
tx_data = [
    ("PIU-202612-0001", "Toko Maju Jaya", "Rp 2.500.000", "Rp 1.000.000", "Cicilan", "#FEF3C7", "#B45309"),
    ("PIU-202612-0002", "CV Berkah Abadi", "Rp 1.800.000", "Rp 0", "Lunas", "#DCFCE7", "#15803D"),
    ("PIU-202611-0009", "Siti Aminah", "Rp 900.000", "Rp 900.000", "Jatuh Tempo", "#FEE2E2", "#B91C1C"),
]
for idx, (no, cust, tot, rem, st, sbg, sfg) in enumerate(tx_data):
    ry = 86 + idx * 46
    tx_rows.extend([
        text_node(f"Tx-No-{idx+1}", no, 22, ry, size=12, weight=700, color="#0F294A"),
        text_node(f"Tx-Cust-{idx+1}", cust, 180, ry, size=12, weight=500, color="#0F172A"),
        text_node(f"Tx-Tot-{idx+1}", tot, 390, ry, size=12, weight=600, color="#475569"),
        text_node(f"Tx-Rem-{idx+1}", rem, 540, ry, size=12, weight=700, color="#0F294A"),
        pill(f"Tx-St-{idx+1}", 700, ry - 4, 110, 24, sbg, st, sfg, size=11, weight=700),
    ])

root_frame = node(
    "frame",
    "Sistem Informasi Pencatatan Piutang Usaha — Finance UI",
    x=0,
    y=0,
    width=1440,
    height=900,
    props={
        "fills": [
            {
                "type": "linearGradient",
                "stops": ["#071529", "#0F294A", "#1A4B84"],
                "from": [0, 0],
                "to": [1, 1],
            }
        ],
        "cornerRadius": 24,
        "clip": True,
    },
    children=[
        # Left Icon Rail
        node(
            "frame",
            "Left-Icon-Rail",
            x=0,
            y=0,
            width=82,
            height=900,
            props={"fill": "#091B34"},
            children=[
                node("frame", "Brand-Badge", x=21, y=22, width=40, height=40, props={"fill": "#0EA5E9", "cornerRadius": 20},
                     children=[text_node("Brand-SP", "SP", x=10, y=11, size=14, weight=800, color="#FFFFFF")]),
                *sidebar_icons,
            ],
        ),
        # Topbar
        text_node("App-Brand-Title", "Piutang Usaha", x=112, y=28, size=17, weight=800, color="#FFFFFF"),
        node(
            "frame",
            "Topbar-Segmented-Pills",
            x=470,
            y=20,
            width=410,
            height=40,
            props={"fill": "#1B4272", "cornerRadius": 20},
            children=[
                pill("Pill-Ringkasan", 4, 4, 100, 32, "#FFFFFF", "Ringkasan", "#0F294A", size=12, weight=700),
                text_node("Pill-Piutang", "Piutang", x=126, y=12, size=12, weight=600, color="#E2E8F0"),
                text_node("Pill-Bayar", "Pembayaran", x=214, y=12, size=12, weight=600, color="#E2E8F0"),
                text_node("Pill-Laporan", "Laporan", x=326, y=12, size=12, weight=600, color="#E2E8F0"),
            ],
        ),
        pill("Topbar-User-Pill", 1220, 22, 185, 36, "#1B4272", "Admin Operasional", "#FFFFFF", size=12, weight=600),

        # Hero Title + Inline Finance Metrics
        text_node("Hero-Title", "Ringkasan Keuangan Piutang", x=112, y=90, size=24, weight=800, color="#FFFFFF"),
        text_node("Hero-Subtitle", "Pantau piutang pelanggan, cicilan masuk, dan tagihan jatuh tempo secara real-time.", x=112, y=124, size=13, weight=400, color="#BAE6FD"),

        text_node("Hero-Metric1-Lbl", "Total Sisa Piutang", x=860, y=88, size=11, weight=600, color="#BAE6FD"),
        text_node("Hero-Metric1-Val", "Rp 18.450.000", x=860, y=106, size=20, weight=800, color="#FFFFFF"),
        text_node("Hero-Metric2-Lbl", "Jatuh Tempo", x=1060, y=88, size=11, weight=600, color="#BAE6FD"),
        text_node("Hero-Metric2-Val", "3 nota", x=1060, y=106, size=20, weight=800, color="#FFFFFF"),
        pill("Hero-CTA", 1210, 94, 195, 42, "#FFFFFF", "+ Tambah Piutang", "#0F294A", size=13, weight=700),

        # Left Bento Column
        node(
            "frame",
            "Left-Frosted-Status-Card",
            x=112,
            y=168,
            width=300,
            height=252,
            props={"fill": "#163863", "cornerRadius": 20, "stroke": "#2E5B94", "strokeWeight": 1},
            children=[
                text_node("Frosted-Title", "Ringkasan Status Tagihan", x=18, y=18, size=15, weight=700, color="#FFFFFF"),
                *status_rows,
            ],
        ),
        node(
            "frame",
            "Left-White-Reminders-Card",
            x=112,
            y=438,
            width=300,
            height=230,
            props={"fill": "#FFFFFF", "cornerRadius": 20},
            children=[
                text_node("Rem-Card-Title", "Pengingat Jatuh Tempo", x=18, y=18, size=15, weight=700, color="#0F294A"),
                *reminder_items,
            ],
        ),
        node(
            "frame",
            "Left-White-Export-Card",
            x=112,
            y=686,
            width=300,
            height=180,
            props={"fill": "#FFFFFF", "cornerRadius": 20},
            children=[
                text_node("Exp-Card-Title", "Aksi Cepat Laporan", x=18, y=18, size=15, weight=700, color="#0F294A"),
                pill("Btn-Unpaid", 18, 58, 264, 38, "#F1F5F9", "Laporan Belum Lunas  ->", "#0F294A", size=12, weight=600),
                pill("Btn-Excel", 18, 108, 264, 38, "#16A34A", "Export Excel (.xlsx)", "#FFFFFF", size=12, weight=700),
            ],
        ),

        # Right Main Workspace Area
        # 3 KPI Cards
        node(
            "frame", "KPI-1", x=434, y=168, width=310, height=104,
            props={"fill": "#FFFFFF", "cornerRadius": 18},
            children=[
                text_node("KPI1-Lbl", "TOTAL PIUTANG AWAL", x=20, y=18, size=11, weight=700, color="#64748B"),
                text_node("KPI1-Val", "Rp 42.500.000", x=20, y=42, size=22, weight=800, color="#0F294A"),
                text_node("KPI1-Sub", "Akumulasi penjualan kredit", x=20, y=72, size=11, weight=500, color="#475569"),
            ],
        ),
        node(
            "frame", "KPI-2", x=764, y=168, width=310, height=104,
            props={"fill": "#FFFFFF", "cornerRadius": 18},
            children=[
                text_node("KPI2-Lbl", "PEMBAYARAN DITERIMA", x=20, y=18, size=11, weight=700, color="#64748B"),
                text_node("KPI2-Val", "Rp 24.050.000", x=20, y=42, size=22, weight=800, color="#16A34A"),
                text_node("KPI2-Sub", "Uang muka & cicilan masuk", x=20, y=72, size=11, weight=500, color="#475569"),
            ],
        ),
        node(
            "frame", "KPI-3", x=1094, y=168, width=310, height=104,
            props={"fill": "#FFFFFF", "cornerRadius": 18},
            children=[
                text_node("KPI3-Lbl", "TOTAL SISA PIUTANG", x=20, y=18, size=11, weight=700, color="#64748B"),
                text_node("KPI3-Val", "Rp 18.450.000", x=20, y=42, size=22, weight=800, color="#0EA5E9"),
                text_node("KPI3-Sub", "Saldo harus ditagih", x=20, y=72, size=11, weight=500, color="#475569"),
            ],
        ),

        # Chart Panel
        node(
            "frame",
            "Main-Chart-Panel",
            x=434,
            y=292,
            width=970,
            height=300,
            props={"fill": "#FFFFFF", "cornerRadius": 20},
            children=[
                text_node("Chart-Title", "Grafik Pembayaran & Piutang Per Bulan", x=22, y=18, size=16, weight=700, color="#0F294A"),
                pill("Chart-Legend-1", 670, 16, 150, 26, "#E0F2FE", "Pembayaran Masuk", "#0369A1", size=11, weight=700),
                pill("Chart-Legend-2", 832, 16, 118, 26, "#E2E8F0", "Piutang Baru", "#0F294A", size=11, weight=700),
                *chart_bars,
            ],
        ),

        # Recent Transactions Table Panel
        node(
            "frame",
            "Main-Transactions-Panel",
            x=434,
            y=612,
            width=970,
            height=254,
            props={"fill": "#FFFFFF", "cornerRadius": 20},
            children=[
                text_node("Tx-Card-Title", "Daftar Transaksi Terbaru", x=22, y=18, size=16, weight=700, color="#0F294A"),
                rect("Tx-Head-Bg", 16, 52, 938, 28, "#F8FAFC", radius=8),
                text_node("Th-1", "NO. TRANSAKSI", 22, 59, size=10, weight=700, color="#64748B"),
                text_node("Th-2", "PELANGGAN", 180, 59, size=10, weight=700, color="#64748B"),
                text_node("Th-3", "TOTAL", 390, 59, size=10, weight=700, color="#64748B"),
                text_node("Th-4", "SISA PIUTANG", 540, 59, size=10, weight=700, color="#64748B"),
                text_node("Th-5", "STATUS", 700, 59, size=10, weight=700, color="#64748B"),
                *tx_rows,
            ],
        ),
    ],
)

script = [
    {"command": "node.create", "params": root_frame}
]

with open("design/build_figcraft.json", "w", encoding="utf-8") as fh:
    json.dump(script, fh, indent=2)
print("Generated design/build_figcraft.json successfully")
