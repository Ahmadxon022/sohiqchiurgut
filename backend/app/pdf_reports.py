from datetime import datetime, timedelta, timezone
import io
from typing import List, Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import AuditLog, Order, OrderStatus, Product, User

TASHKENT_TZ = timezone(timedelta(hours=5))

PRIMARY = colors.HexColor("#0f766e")
PRIMARY_LIGHT = colors.HexColor("#e6f4f2")
DARK = colors.HexColor("#0f172a")
MUTED = colors.HexColor("#475569")
BORDER = colors.HexColor("#cbd5e1")
RED_BG = colors.HexColor("#fef2f2")
GREEN_BG = colors.HexColor("#f0fdf4")


def _clean(val: object) -> str:
    """Normalize Uzbek curly apostrophes & unsupported glyphs for clean Helvetica PDF rendering."""
    s = str(val if val is not None else "")
    replacements = {
        "\u2018": "'",
        "\u2019": "'",
        "\u02bb": "'",
        "\u02bc": "'",
        "`": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2192": "->",
        "\u00d7": "x",
        "\u00a0": " ",
    }
    for old, new in replacements.items():
        s = s.replace(old, new)
    return s.encode("latin-1", "ignore").decode("latin-1")


def _uzs(amount: int) -> str:
    return f"{int(amount or 0):,}".replace(",", " ") + " so'm"


def _fmt_dt(dt: Optional[datetime]) -> str:
    if not dt:
        return "-"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(TASHKENT_TZ).strftime("%Y-%m-%d %H:%M")


def _make_styles():
    styles = getSampleStyleSheet()
    title = ParagraphStyle(
        "TitleUZ",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=17,
        textColor=PRIMARY,
        spaceAfter=4,
    )
    subtitle = ParagraphStyle(
        "SubUZ",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        textColor=MUTED,
        spaceAfter=10,
    )
    section = ParagraphStyle(
        "SecUZ",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=12,
        textColor=DARK,
        spaceBefore=10,
        spaceAfter=5,
    )
    cell = ParagraphStyle(
        "CellUZ",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8,
        leading=10,
        textColor=DARK,
    )
    cell_bold = ParagraphStyle(
        "CellBoldUZ",
        parent=cell,
        fontName="Helvetica-Bold",
    )
    return title, subtitle, section, cell, cell_bold


def _styled_table(data: List[List], col_widths: List[float], header_bg=PRIMARY) -> Table:
    tbl = Table(data, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), header_bg),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, 0), 8),
                ("ALIGN", (0, 0), (-1, -1), "LEFT"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return tbl


def _add_stats_section(story, db: Session, title_txt: str, section_style, cell, cell_bold, only_today: bool = False):
    now_t = datetime.now(TASHKENT_TZ)
    today_date = now_t.date()

    orders = list(
        db.scalars(
            select(Order).where(Order.status != OrderStatus.REJECTED.value)
        ).all()
    )
    if only_today:
        orders = [
            o for o in orders
            if o.created_at and (o.created_at.replace(tzinfo=timezone.utc) if o.created_at.tzinfo is None else o.created_at).astimezone(TASHKENT_TZ).date() == today_date
        ]

    total_rev = 0
    card_rev = 0
    cash_rev = 0
    for o in orders:
        amt = int(o.total_amount or 0)
        total_rev += amt
        if (o.payment_method or "").lower() in {"karta", "demo_card"}:
            card_rev += amt
        else:
            cash_rev += amt

    total_customers = db.scalar(select(func.count(User.id))) or 0
    total_products = db.scalar(select(func.count(Product.id))) or 0
    pending_cnt = sum(1 for o in orders if o.status in {OrderStatus.PENDING_REVIEW.value, OrderStatus.PAID_DEMO.value})
    accepted_cnt = sum(1 for o in orders if o.status == OrderStatus.ACCEPTED.value)
    completed_cnt = sum(1 for o in orders if o.status == OrderStatus.COMPLETED.value)

    story.append(Paragraph(_clean(title_txt), section_style))
    rows = [
        ["Ko'rsatkich", "Qiymat", "Ko'rsatkich", "Qiymat"],
        [
            Paragraph("Jami tushum", cell_bold),
            Paragraph(_clean(_uzs(total_rev)), cell_bold),
            Paragraph("Jami buyurtmalar", cell_bold),
            Paragraph(str(len(orders)), cell),
        ],
        [
            Paragraph("Karta orqali", cell),
            Paragraph(_clean(_uzs(card_rev)), cell),
            Paragraph("Kutilmoqda", cell),
            Paragraph(str(pending_cnt), cell),
        ],
        [
            Paragraph("Naqd to'lov", cell),
            Paragraph(_clean(_uzs(cash_rev)), cell),
            Paragraph("Qabul qilingan", cell),
            Paragraph(str(accepted_cnt), cell),
        ],
        [
            Paragraph("Jami mijozlar", cell),
            Paragraph(str(total_customers), cell),
            Paragraph("Tugallangan", cell),
            Paragraph(str(completed_cnt), cell),
        ],
        [
            Paragraph("Jami mahsulotlar", cell),
            Paragraph(str(total_products), cell),
            Paragraph("Hisobot sanasi", cell),
            Paragraph(_clean(now_t.strftime("%Y-%m-%d %H:%M")), cell),
        ],
    ]
    story.append(_styled_table(rows, [45 * mm, 45 * mm, 45 * mm, 45 * mm]))
    story.append(Spacer(1, 6))


def _add_orders_section(story, orders: List[Order], heading: str, section_style, cell, header_bg=PRIMARY):
    story.append(Paragraph(_clean(f"{heading} ({len(orders)} ta)"), section_style))
    if not orders:
        story.append(Paragraph("Bu bo'limda buyurtmalar yo'q.", cell))
        story.append(Spacer(1, 4))
        return

    rows = [["ID", "Sana", "Mijoz / Tel", "Mahsulotlar", "To'lov / Holat", "Summa"]]
    status_map = {
        "pending_review": "Kutilmoqda",
        "paid_demo": "Kutilmoqda",
        "accepted": "Qabul qilindi",
        "completed": "Tugallangan",
        "rejected": "Rad etilgan",
    }
    for o in orders:
        items_str = ", ".join(f"{it.product_name} ({it.size}) x{it.quantity}" for it in (o.items or []))
        if o.admin_note:
            items_str += f" | Izoh: {o.admin_note}"
        cust = f"{o.customer_name}\n{o.customer_phone}\n{o.delivery_address}"
        pay_st = f"{o.payment_method}\n{status_map.get(o.status, o.status)}"
        if o.handled_by_name:
            pay_st += f"\n({o.handled_by_name})"
        rows.append([
            Paragraph(f"#{o.id}", cell),
            Paragraph(_clean(_fmt_dt(o.created_at)), cell),
            Paragraph(_clean(cust).replace("\n", "<br/>"), cell),
            Paragraph(_clean(items_str), cell),
            Paragraph(_clean(pay_st).replace("\n", "<br/>"), cell),
            Paragraph(_clean(_uzs(o.total_amount)), cell),
        ])

    story.append(_styled_table(rows, [12 * mm, 24 * mm, 38 * mm, 56 * mm, 27 * mm, 23 * mm], header_bg=header_bg))
    story.append(Spacer(1, 6))


def _add_products_section(story, db: Session, section_style, cell):
    products = list(
        db.scalars(
            select(Product)
            .options(selectinload(Product.variants))
            .order_by(Product.created_at.desc())
        ).unique().all()
    )
    story.append(Paragraph(_clean(f"3. Mahsulotlar va ombor qoldig'i ({len(products)} ta)"), section_style))
    if not products:
        story.append(Paragraph("Mahsulotlar yo'q.", cell))
        return
    rows = [["ID", "Nomi", "Kategoriya", "Razmerlar, narxlar va soni", "Holat"]]
    for p in products:
        vars_lines = []
        for v in p.variants or []:
            st = "cheksiz" if v.stock is None else (f"{v.stock} dona" if v.stock > 0 else "QOLMAGAN (0)")
            vars_lines.append(f"{v.size}: {_uzs(v.price)} [{st}]")
        rows.append([
            Paragraph(str(p.id), cell),
            Paragraph(_clean(p.name), cell),
            Paragraph(_clean(p.category), cell),
            Paragraph(_clean("\n".join(vars_lines)).replace("\n", "<br/>"), cell),
            Paragraph("Faol" if p.is_active else "Nofaol", cell),
        ])
    story.append(_styled_table(rows, [12 * mm, 42 * mm, 28 * mm, 82 * mm, 16 * mm]))
    story.append(Spacer(1, 6))


def _add_customers_section(story, db: Session, section_style, cell):
    users = list(db.scalars(select(User).order_by(User.created_at.desc())).all())
    stats_rows = db.execute(
        select(
            Order.user_id,
            func.count(Order.id),
            func.coalesce(func.sum(Order.total_amount), 0),
        )
        .where(Order.status != OrderStatus.REJECTED.value)
        .group_by(Order.user_id)
    ).all()
    stats_map = {r[0]: (int(r[1]), int(r[2])) for r in stats_rows}

    story.append(Paragraph(_clean(f"4. Mijozlar ro'yxati ({len(users)} ta)"), section_style))
    if not users:
        story.append(Paragraph("Mijozlar yo'q.", cell))
        return
    rows = [["Ism", "Telefon", "Username", "Buyurtmalar", "Jami xarid", "Rol"]]
    for u in users:
        cnt, spent = stats_map.get(u.id, (0, 0))
        rows.append([
            Paragraph(_clean(u.full_name or "-"), cell),
            Paragraph(_clean(u.phone or "-"), cell),
            Paragraph(_clean(f"@{u.username}" if u.username else "-"), cell),
            Paragraph(str(cnt), cell),
            Paragraph(_clean(_uzs(spent)), cell),
            Paragraph("Admin" if u.role == "admin" else "Mijoz", cell),
        ])
    story.append(_styled_table(rows, [42 * mm, 32 * mm, 30 * mm, 22 * mm, 34 * mm, 20 * mm]))
    story.append(Spacer(1, 6))


def _add_history_section(story, db: Session, section_style, cell, limit: int = 40):
    logs = list(
        db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)).all()
    )
    story.append(Paragraph(_clean(f"5. Harakatlar tarixi (oxirgi {len(logs)} ta)"), section_style))
    if not logs:
        story.append(Paragraph("Tarix bo'sh.", cell))
        return
    rows = [["Sana", "Admin", "Tafsilotlar"]]
    for l in logs:
        adm = f"{l.admin_name}" + (f" (@{l.admin_username})" if l.admin_username else "")
        rows.append([
            Paragraph(_clean(_fmt_dt(l.created_at)), cell),
            Paragraph(_clean(adm), cell),
            Paragraph(_clean(l.details), cell),
        ])
    story.append(_styled_table(rows, [28 * mm, 38 * mm, 114 * mm]))
    story.append(Spacer(1, 6))


def _build_pdf(builder_fn) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
    )
    story = []
    builder_fn(story)
    doc.build(story)
    buf.seek(0)
    return buf.getvalue()


def generate_daily_report_pdf(db: Session) -> bytes:
    now_t = datetime.now(TASHKENT_TZ)
    today_date = now_t.date()
    title, subtitle, section, cell, cell_bold = _make_styles()

    def build(story):
        story.append(Paragraph("Sochiqchi Urgut - Kunlik Hisobot", title))
        story.append(Paragraph(_clean(f"Sana: {today_date.strftime('%Y-%m-%d')} | Shakllantirildi: {now_t.strftime('%Y-%m-%d %H:%M')} (Toshkent)"), subtitle))

        _add_stats_section(story, db, "1. Bugungi statistika va tushum", section, cell, cell_bold, only_today=True)

        all_orders = list(
            db.scalars(
                select(Order)
                .options(selectinload(Order.items))
                .order_by(Order.created_at.desc())
            ).unique().all()
        )
        today_orders = [
            o for o in all_orders
            if o.created_at and (o.created_at.replace(tzinfo=timezone.utc) if o.created_at.tzinfo is None else o.created_at).astimezone(TASHKENT_TZ).date() == today_date
        ]
        active_today = [o for o in today_orders if o.status != OrderStatus.COMPLETED.value]
        done_today = [o for o in today_orders if o.status == OrderStatus.COMPLETED.value]

        _add_orders_section(story, active_today, "2a. Bugungi faol buyurtmalar", section, cell, header_bg=colors.HexColor("#b45309"))
        _add_orders_section(story, done_today, "2b. Bugungi tugallangan buyurtmalar", section, cell, header_bg=PRIMARY)
        _add_products_section(story, db, section, cell)
        _add_customers_section(story, db, section, cell)
        _add_history_section(story, db, section, cell, limit=30)

    return _build_pdf(build)


def generate_full_report_pdf(db: Session) -> bytes:
    now_t = datetime.now(TASHKENT_TZ)
    title, subtitle, section, cell, cell_bold = _make_styles()

    def build(story):
        story.append(Paragraph("Sochiqchi Urgut - To'liq Ma'lumotlar Hisoboti", title))
        story.append(Paragraph(_clean(f"Shakllantirildi: {now_t.strftime('%Y-%m-%d %H:%M')} (Toshkent)"), subtitle))

        _add_stats_section(story, db, "1. Umumiy statistika va tushum", section, cell, cell_bold, only_today=False)

        all_orders = list(
            db.scalars(
                select(Order)
                .options(selectinload(Order.items))
                .order_by(Order.created_at.desc())
                .limit(300)
            ).unique().all()
        )
        active_orders = [o for o in all_orders if o.status != OrderStatus.COMPLETED.value]
        done_orders = [o for o in all_orders if o.status == OrderStatus.COMPLETED.value]

        _add_orders_section(story, active_orders, "2a. Faol buyurtmalar", section, cell, header_bg=colors.HexColor("#b45309"))
        _add_orders_section(story, done_orders, "2b. Tugallangan buyurtmalar", section, cell, header_bg=PRIMARY)
        _add_products_section(story, db, section, cell)
        _add_customers_section(story, db, section, cell)
        _add_history_section(story, db, section, cell, limit=60)

    return _build_pdf(build)


def generate_orders_report_pdf(db: Session) -> bytes:
    now_t = datetime.now(TASHKENT_TZ)
    title, subtitle, section, cell, cell_bold = _make_styles()

    def build(story):
        story.append(Paragraph("Sochiqchi Urgut - Buyurtmalar Hisoboti", title))
        story.append(Paragraph(_clean(f"Shakllantirildi: {now_t.strftime('%Y-%m-%d %H:%M')} (Toshkent)"), subtitle))

        all_orders = list(
            db.scalars(
                select(Order)
                .options(selectinload(Order.items))
                .order_by(Order.created_at.desc())
                .limit(400)
            ).unique().all()
        )
        active_orders = [o for o in all_orders if o.status != OrderStatus.COMPLETED.value]
        done_orders = [o for o in all_orders if o.status == OrderStatus.COMPLETED.value]

        _add_orders_section(story, active_orders, "1. Faol buyurtmalar", section, cell, header_bg=colors.HexColor("#b45309"))
        _add_orders_section(story, done_orders, "2. Tugallangan buyurtmalar", section, cell, header_bg=PRIMARY)

    return _build_pdf(build)


def generate_order_receipt_pdf(order: Order) -> bytes:
    """Generate a compact A5 delivery receipt PDF with QR code for both courier and customer."""
    from reportlab.lib.pagesizes import A5
    from reportlab.graphics.barcode import qr
    from reportlab.graphics.shapes import Drawing

    title, subtitle, section, cell, cell_bold = _make_styles()
    pay_map = {"naqd": "Naqd (yetkazib berishda)", "karta": "Karta (chek yuborilgan)", "demo_card": "Karta"}
    pay_txt = pay_map.get((order.payment_method or "").lower(), order.payment_method or "-")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A5,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
    )
    story = []
    story.append(Paragraph("Sochiqchi Urgut", title))
    story.append(
        Paragraph(
            _clean(f"BUYURTMA CHEKI #{order.id}  |  {_fmt_dt(order.created_at)} (Toshkent)"),
            subtitle,
        )
    )

    info_rows = [
        ["Maydon", "Ma'lumot"],
        [Paragraph("Mijoz", cell_bold), Paragraph(_clean(order.customer_name), cell_bold)],
        [Paragraph("Telefon", cell_bold), Paragraph(_clean(order.customer_phone), cell)],
        [Paragraph("Manzil", cell_bold), Paragraph(_clean(order.delivery_address or "-"), cell)],
        [Paragraph("To'lov turi", cell_bold), Paragraph(_clean(pay_txt), cell)],
    ]
    if order.note:
        info_rows.append([Paragraph("Mijoz izohi", cell_bold), Paragraph(_clean(order.note), cell)])
    if order.admin_note:
        info_rows.append([Paragraph("Admin/kuryer", cell_bold), Paragraph(_clean(order.admin_note), cell)])

    story.append(_styled_table(info_rows, [32 * mm, 92 * mm]))
    story.append(Spacer(1, 6))

    story.append(Paragraph("Mahsulotlar:", section))
    item_rows = [["Nomi", "Razmer", "Soni", "Narxi", "Jami"]]
    for it in order.items or []:
        item_rows.append([
            Paragraph(_clean(it.product_name), cell),
            Paragraph(_clean(it.size), cell),
            Paragraph(f"{it.quantity}", cell),
            Paragraph(_clean(_uzs(it.unit_price)), cell),
            Paragraph(_clean(_uzs(it.subtotal)), cell_bold),
        ])
    story.append(_styled_table(item_rows, [40 * mm, 24 * mm, 12 * mm, 24 * mm, 24 * mm]))
    story.append(Spacer(1, 8))

    total_tbl = Table(
        [[Paragraph("JAMI TO'LOV:", cell_bold), Paragraph(_clean(_uzs(order.total_amount)), ParagraphStyle("Tot", parent=cell_bold, fontSize=12, textColor=PRIMARY, alignment=2))]],
        colWidths=[62 * mm, 62 * mm],
    )
    total_tbl.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), PRIMARY_LIGHT),
            ("BOX", (0, 0), (-1, -1), 0.8, PRIMARY),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ])
    )
    story.append(total_tbl)
    story.append(Spacer(1, 10))

    # Build QR code pointing to the exact signed receipt page (opens directly in any phone browser!)
    from app.auth import make_receipt_sig
    from app.config import get_settings

    settings = get_settings()
    base_url = (settings.webapp_url or "https://sohiqchiurgut.onrender.com").rstrip("/")
    sig = make_receipt_sig(order.id, settings)
    qr_data = f"{base_url}/receipt/{order.id}?sig={sig}"

    qr_widget = qr.QrCodeWidget(qr_data)
    bounds = qr_widget.getBounds()
    w = bounds[2] - bounds[0]
    h = bounds[3] - bounds[1]
    qr_size = 36 * mm
    d = Drawing(qr_size, qr_size, transform=[qr_size / w, 0, 0, qr_size / h, 0, 0])
    d.add(qr_widget)

    qr_note = Paragraph(
        "<b>QR kod</b><br/>Skaner qilganda ushbu chekning to‘liq elektron ko‘rinishi va lokatsiya ochiladi.<br/><br/>"
        "<i>Sochiqchi Urgut — xaridingiz uchun rahmat!</i>",
        cell,
    )
    qr_tbl = Table([[d, qr_note]], colWidths=[42 * mm, 82 * mm])
    qr_tbl.setStyle(
        TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("BOX", (0, 0), (-1, -1), 0.4, BORDER),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ])
    )
    story.append(qr_tbl)

    doc.build(story)
    buf.seek(0)
    return buf.getvalue()


def generate_qr_svg(data: str, size_px: int = 180) -> bytes:
    """Render a crisp QR code as SVG bytes using reportlab (zero extra dependencies)."""
    from reportlab.graphics import renderSVG
    from reportlab.graphics.barcode import qr
    from reportlab.graphics.shapes import Drawing

    qr_widget = qr.QrCodeWidget(data)
    bounds = qr_widget.getBounds()
    w = bounds[2] - bounds[0]
    h = bounds[3] - bounds[1]
    d = Drawing(size_px, size_px, transform=[size_px / w, 0, 0, size_px / h, 0, 0])
    d.add(qr_widget)
    return renderSVG.drawToString(d).encode("utf-8")
