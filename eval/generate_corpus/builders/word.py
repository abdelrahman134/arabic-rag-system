"""Word documents (.docx): policies, procedures, minutes, memos."""

from __future__ import annotations

import tempfile
from io import BytesIO
from pathlib import Path

from docx.shared import Cm

from eval.generate_corpus import docx_tools as dt
from eval.generate_corpus import render
from eval.generate_corpus.context import Corpus
from eval.generate_corpus.facts import CEO_AR, ORG_AR, ORG_EN, PUBLIC

LEAVE_ROOT = "سياسة الإجازات"


def build_leave_policy(c: Corpus, version: int) -> None:
    """HR leave policy, two versions (heading styles, table, footnote)."""
    v2 = version == 2
    path = f"hr/leave_policy_v{version}.docx"
    e = c.add(
        path,
        title=f"سياسة الإجازات - الإصدار {version}",
        languages=["ar"],
        features=["heading_styles", "table", "footnote", "versioned"],
        allowed_roles=PUBLIC,
        document_key="hr_leave_policy",
        version=version,
        is_latest=v2,
    )
    annual, carry = (30, 15) if v2 else (21, 10)
    effective = "1 يناير 2026" if v2 else "1 مارس 2024"
    doc = dt.new_document(True, e.title)
    fn = dt.Footnotes(rtl=True)
    dt.heading(doc, LEAVE_ROOT, 1)
    dt.para(doc, f"الإصدار رقم {version}")
    intro = (
        f"تصدر هذه السياسة عن إدارة الموارد البشرية في {ORG_AR}، وتسري اعتباراً من "
        f"{effective}" + ("، وتلغي الإصدار السابق الصادر في عام 2024." if v2 else ".")
    )
    dt.para(doc, intro)
    if v2:
        c.place(e, "leave.effective.v2", "اعتباراً من 1 يناير 2026", section=LEAVE_ROOT)
    dt.para(
        doc,
        "تهدف السياسة إلى تنظيم حصول الموظفين على الإجازات بما يحقق التوازن بين متطلبات العمل "
        "واحتياجات الموظف، وتطبق على جميع الموظفين السعوديين وغير السعوديين المتعاقدين مع الشركة.",
    )

    sec = f"{LEAVE_ROOT} > الإجازة السنوية"
    dt.heading(doc, "الإجازة السنوية", 2)
    p = dt.para(doc, f"يستحق الموظف إجازة سنوية مدتها {annual} يوماً براتب كامل عن كل سنة خدمة.")
    fn.add(p, "يجب تقديم طلب الإجازة السنوية قبل 14 يوماً على الأقل من تاريخ بدايتها.")
    c.place(e, f"leave.annual.v{version}", f"إجازة سنوية مدتها {annual} يوماً", section=sec)
    c.place(e, "leave.request_notice", "قبل 14 يوماً على الأقل", section=sec, part="footnote")
    dt.para(
        doc,
        f"يجوز ترحيل ما لا يزيد على {carry} يوماً من رصيد الإجازة السنوية إلى السنة التالية، "
        "ويسقط ما زاد على ذلك ما لم يوافق الرئيس التنفيذي كتابياً على خلافه.",
    )
    c.place(e, f"leave.carryover.v{version}", f"ترحيل ما لا يزيد على {carry} يوماً", section=sec)
    dt.para(
        doc,
        "لا يجوز تجزئة الإجازة السنوية إلى أكثر من ثلاث فترات في السنة الواحدة، ويحدد المدير "
        "المباشر مواعيد الإجازات وفق احتياجات العمل.",
    )

    sec = f"{LEAVE_ROOT} > الإجازة المرضية"
    dt.heading(doc, "الإجازة المرضية", 2)
    dt.para(
        doc,
        "يستحق الموظف إجازة مرضية بأجر كامل عن الثلاثين يوماً الأولى، ثم بنسبة 75% من الأجر عن "
        "الستين يوماً التالية، وذلك خلال السنة الواحدة وبناءً على تقرير طبي معتمد.",
    )
    c.place(e, "leave.sick", "بنسبة 75% من الأجر عن الستين يوماً التالية", section=sec)

    sec = f"{LEAVE_ROOT} > جدول أنواع الإجازات"
    dt.heading(doc, "جدول أنواع الإجازات", 2)
    dt.table(
        doc,
        [
            ["نوع الإجازة", "المدة", "الأجر"],
            ["إجازة سنوية", f"{annual} يوماً", "كامل"],
            ["إجازة مرضية", "حتى 90 يوماً", "كامل ثم 75%"],
            ["إجازة أمومة", "10 أسابيع", "كامل"],
            ["إجازة زواج", "5 أيام", "كامل"],
            ["إجازة وفاة قريب", "3 أيام", "كامل"],
        ],
        rtl=True,
    )
    c.place(e, "leave.maternity", "10 أسابيع", section=sec, part="table")
    c.place(e, "leave.marriage", "إجازة زواج 5 أيام", section=sec, part="table")
    c.place(e, "leave.bereavement", "إجازة وفاة قريب 3 أيام", section=sec, part="table")

    if v2:
        sec = f"{LEAVE_ROOT} > العمل عن بعد"
        dt.heading(doc, "العمل عن بعد", 2)
        dt.para(
            doc,
            "يجوز للموظف العمل عن بعد بحد أقصى يومين في الأسبوع بعد موافقة مديره المباشر، على أن "
            "تكون طبيعة عمله مناسبة لذلك.",
        )
        c.place(e, "leave.remote.v2", "يومين في الأسبوع", section=sec)

    dt.heading(doc, "أحكام عامة", 2)
    dt.para(
        doc,
        "تختص إدارة الموارد البشرية بتفسير هذه السياسة، ويُرجع إليها في كل ما لم يرد فيه نص، "
        "وتُراجع السياسة مرة كل سنتين على الأقل.",
    )
    fn.attach(doc)
    dt.save(doc, c.path(path))


def build_it_security(c: Corpus) -> None:
    """English IT security policy: heading styles, tracked change, footnote, comment."""
    path = "it/information_security_policy.docx"
    e = c.add(
        path,
        title="Information Security Policy",
        languages=["en"],
        features=["heading_styles", "tracked_changes", "footnote", "comment"],
        allowed_roles=PUBLIC,
    )
    root = "Information Security Policy"
    doc = dt.new_document(False, e.title, author="Reem Al-Shehri")
    fn = dt.Footnotes(rtl=False)
    dt.heading(doc, root, 1)
    dt.para(
        doc,
        f"This policy applies to all employees and contractors of {ORG_EN} (ESES). It is owned by "
        "the Information Technology department and is reviewed annually.",
    )
    c.place(e, "itsec.owner", "reviewed annually", section=root)

    sec = f"{root} > 1. Passwords"
    dt.heading(doc, "1. Passwords", 2)
    p = dt.para(doc, "User passwords must be at least ", rtl=False)
    dt.tracked_change(
        p,
        "",
        "8",
        "12",
        " characters long and must combine upper-case letters, lower-case letters, digits and "
        "symbols.",
        author="Reem Al-Shehri",
    )
    c.place(e, "itsec.password_length", "at least 12 characters long", section=sec)
    dt.para(doc, "Passwords expire every 90 days and the last five passwords cannot be reused.")
    c.place(e, "itsec.password_expiry", "expire every 90 days", section=sec)
    dt.para(
        doc,
        "An account is locked after 5 consecutive failed login attempts and can only be unlocked "
        "by the IT Service Desk.",
    )
    c.place(e, "itsec.lockout", "locked after 5 consecutive failed login attempts", section=sec)

    sec = f"{root} > 2. Multi-factor authentication"
    dt.heading(doc, "2. Multi-factor authentication", 2)
    dt.para(
        doc,
        "Multi-factor authentication (MFA) is mandatory for remote access (VPN) and for webmail. "
        "Hardware tokens are issued to staff who cannot use the mobile authenticator.",
    )
    c.place(e, "itsec.mfa", "mandatory for remote access (VPN) and for webmail", section=sec)

    sec = f"{root} > 3. Devices"
    dt.heading(doc, "3. Devices", 2)
    p = dt.para(doc, "All company laptops must use full-disk encryption.")
    fn.add(p, "The approved encryption tool is BitLocker with a TPM-backed key.")
    c.place(e, "itsec.encryption", "full-disk encryption", section=sec)
    dt.para(doc, "Personal USB storage devices must not be connected to company equipment.")

    sec = f"{root} > 4. Incident reporting"
    dt.heading(doc, "4. Incident reporting", 2)
    p = dt.para(
        doc,
        "Any suspected security incident must be reported to the Security Desk (extension 4455) "
        "within 24 hours of discovery.",
    )
    doc.add_comment(p.runs, text="Legal to confirm the 24-hour window.", author="Legal Review")
    c.place(e, "itsec.incident_hours", "within 24 hours of discovery", section=sec)

    sec = f"{root} > 5. Email"
    dt.heading(doc, "5. Email", 2)
    dt.para(doc, "Email is retained for 2 years and then deleted automatically.")
    # Deliberately contradicts the mail system configuration (365 days): conflicting sources.
    c.place(e, "conf.mail_retention_policy", "retained for 2 years", section=sec)
    fn.attach(doc)
    dt.save(doc, c.path(path))


def build_procurement(c: Corpus) -> None:
    """Arabic procedure WITHOUT heading styles: bold numbered lines, table, text box."""
    path = "procurement/procurement_procedure.docx"
    e = c.add(
        path,
        title="إجراءات الشراء والتعاقد",
        languages=["ar"],
        features=["no_heading_styles", "table", "text_box", "numbered_headings"],
        allowed_roles=PUBLIC,
    )
    doc = dt.new_document(True, e.title)
    dt.para(doc, "إجراءات الشراء والتعاقد", bold=True, size=16)
    dt.para(doc, "1. نطاق التطبيق", bold=True, size=13)
    dt.para(
        doc,
        "تطبق هذه الإجراءات على جميع عمليات شراء السلع والخدمات والأعمال في الشركة وفروعها، "
        "ويلتزم بها جميع الموظفين المعنيين بطلب الشراء أو اعتماده أو تنفيذه.",
    )
    sec = "2. حدود الصلاحيات المالية"
    dt.para(doc, sec, bold=True, size=13)
    dt.para(doc, "يجوز الشراء المباشر للمشتريات التي لا تتجاوز قيمتها 50,000 ريال.")
    c.place(e, "prc.direct_limit", "لا تتجاوز قيمتها 50,000 ريال", section=sec)
    dt.table(
        doc,
        [
            ["قيمة الشراء", "الإجراء المطلوب"],
            ["حتى 50,000 ريال", "شراء مباشر"],
            ["من 50,001 إلى 500,000 ريال", "ثلاثة عروض أسعار على الأقل"],
            ["أكثر من 500,000 ريال", "منافسة عامة"],
        ],
        rtl=True,
    )
    c.place(e, "prc.quotes_band", "ثلاثة عروض أسعار على الأقل", section=sec, part="table")
    c.place(e, "prc.tender", "منافسة عامة", section=sec, part="table")
    dt.text_box(
        doc,
        ["ملاحظة مهمة: يجب إرفاق النموذج PRC-07 مع كل طلب شراء، ولا يقبل أي طلب بدونه."],
        rtl=True,
    )
    c.place(e, "prc.form", "PRC-07", section=sec, part="text_box")
    sec = "3. لجنة المشتريات"
    dt.para(doc, sec, bold=True, size=13)
    dt.para(
        doc,
        "تتكون لجنة المشتريات من خمسة أعضاء برئاسة مدير إدارة المشتريات، وتجتمع مرة كل أسبوعين "
        "لدراسة العروض والتوصية بالترسية.",
    )
    c.place(e, "prc.committee", "خمسة أعضاء", section=sec)
    sec = "4. سداد مستحقات الموردين"
    dt.para(doc, sec, bold=True, size=13)
    dt.para(doc, "تسدد مستحقات الموردين خلال 45 يوماً من تاريخ استلام الفاتورة المعتمدة.")
    c.place(e, "prc.payment_terms", "خلال 45 يوماً من تاريخ استلام الفاتورة", section=sec)
    dt.save(doc, c.path(path))


def build_minutes(c: Corpus) -> None:
    """Arabic minutes: plain paragraphs only (no headings, no structure)."""
    path = "admin/meeting_minutes_2026_03.docx"
    e = c.add(
        path,
        title="محضر اجتماع الإدارة العليا رقم 3/2026",
        languages=["ar"],
        features=["no_heading_styles", "plain_paragraphs"],
        allowed_roles=PUBLIC,
    )
    doc = dt.new_document(True, e.title)
    lines = [
        "محضر اجتماع الإدارة العليا رقم 3/2026",
        f"عقد اجتماع الإدارة العليا يوم الأحد 15 مارس 2026 في قاعة الاجتماعات الرئيسية بالمقر "
        f"الرئيسي في الدمام، برئاسة {CEO_AR} الرئيس التنفيذي، وبحضور 9 أعضاء.",
        "افتتح الرئيس التنفيذي الاجتماع بالترحيب بالحضور، ثم استعرض المجتمعون نتائج الربع "
        "الرابع من عام 2025 ومستوى تنفيذ المشاريع الرئيسية.",
        "وبعد المناقشة والمداولة اتخذ المجتمعون القرارات التالية:",
        "القرار الأول: الموافقة على افتتاح فرع الشركة في جدة خلال الربع الثالث من عام 2026.",
        "القرار الثاني: تخصيص مبلغ 1.2 مليون ريال لبرامج تدريب الموظفين وتطويرهم.",
        "القرار الثالث: تكليف إدارة تقنية المعلومات بإعداد خطة لتحديث أنظمة الشبكات خلال شهرين.",
        "وفي ختام الاجتماع تقرر أن يعقد الاجتماع القادم يوم الأحد 12 أبريل 2026.",
        "أمين سر الاجتماع: هند المالكي",
    ]
    for line in lines:
        dt.para(doc, line)
    c.place(e, "min.date", "15 مارس 2026")
    c.place(e, "min.attendees", "وبحضور 9 أعضاء")
    c.place(e, "min.jeddah", "افتتاح فرع الشركة في جدة خلال الربع الثالث من عام 2026")
    c.place(e, "min.training_budget", "1.2 مليون ريال")
    c.place(e, "min.next", "12 أبريل 2026")
    dt.save(doc, c.path(path))


def build_memo(c: Corpus) -> None:
    """Bilingual Arabic/English memo (mixed-direction paragraphs)."""
    path = "admin/memo_it_relocation_bilingual.docx"
    e = c.add(
        path,
        title="مذكرة داخلية: نقل إدارة تقنية المعلومات / Internal memo: IT relocation",
        languages=["ar", "en"],
        features=["mixed_language", "no_heading_styles"],
        allowed_roles=PUBLIC,
    )
    doc = dt.new_document(True, e.title)
    dt.para(doc, "مذكرة داخلية | Internal Memo", bold=True, size=15, rtl=True)
    dt.para(doc, "إلى: جميع الموظفين | To: All staff", rtl=True)
    dt.para(
        doc, "تقرر نقل إدارة تقنية المعلومات إلى المبنى C، الطابق الرابع، اعتباراً من 1 مايو 2026."
    )
    dt.para(doc, "The IT department will move to Building C, 4th floor, effective 1 May 2026.")
    c.place(e, "memo.relocation", "المبنى C، الطابق الرابع، اعتباراً من 1 مايو 2026")
    c.place(e, "memo.relocation", "Building C, 4th floor, effective 1 May 2026")
    dt.para(doc, "خلال فترة النقل تستخدم مواقف السيارات P3 بشكل مؤقت.")
    dt.para(doc, "During the move, parking lot P3 will be used temporarily.")
    c.place(e, "memo.parking", "مواقف السيارات P3")
    c.place(e, "memo.parking", "parking lot P3")
    dt.para(doc, "شكراً لتعاونكم | Thank you for your cooperation", rtl=True)
    dt.save(doc, c.path(path))


def build_travel(c: Corpus) -> None:
    """English travel policy with a per-diem table."""
    path = "finance/business_travel_policy.docx"
    e = c.add(
        path,
        title="Business Travel Policy",
        languages=["en"],
        features=["heading_styles", "table"],
        allowed_roles=PUBLIC,
    )
    root = "Business Travel Policy"
    doc = dt.new_document(False, e.title)
    dt.heading(doc, root, 1)
    dt.para(
        doc,
        "This policy sets the rules for business travel by ESES employees inside and outside the "
        "Kingdom. Travel must be approved in advance by the employee's line manager.",
    )
    sec = f"{root} > Per diem"
    dt.heading(doc, "Per diem", 2)
    dt.para(doc, "Daily allowances depend on the employee's grade:")
    dt.table(
        doc,
        [
            ["Grade", "Daily allowance (SAR)", "Hotel cap (SAR/night)"],
            ["A", "1,200", "1,500"],
            ["B", "800", "1,000"],
            ["C", "500", "700"],
        ],
        rtl=False,
    )
    c.place(e, "travel.perdiem_a", "1,200", section=sec, part="table")
    c.place(e, "travel.perdiem_b", "800", section=sec, part="table")
    c.place(e, "travel.perdiem_c", "500", section=sec, part="table")
    sec = f"{root} > Air travel"
    dt.heading(doc, "Air travel", 2)
    dt.para(
        doc,
        "Business class is permitted only for Grade A employees on flights longer than 6 hours; "
        "all other air travel is in economy class.",
    )
    c.place(
        e, "travel.business_class", "Grade A employees on flights longer than 6 hours", section=sec
    )
    sec = f"{root} > Expense claims"
    dt.heading(doc, "Expense claims", 2)
    dt.para(
        doc, "Expense claims must be submitted within 30 days of return, with original receipts."
    )
    c.place(e, "travel.claims", "within 30 days of return", section=sec)
    dt.save(doc, c.path(path))


def build_training(c: Corpus) -> None:
    """Arabic programme document whose key number exists only inside an embedded image."""
    path = "hr/training_program_2026.docx"
    e = c.add(
        path,
        title="برنامج التدريب والتطوير 2026",
        languages=["ar"],
        features=["heading_styles", "embedded_image_text"],
        allowed_roles=PUBLIC,
    )
    root = "برنامج التدريب والتطوير 2026"
    doc = dt.new_document(True, e.title)
    dt.heading(doc, root, 1)
    dt.para(
        doc,
        "يقدم البرنامج عبر منصة نماء الإلكترونية للتعلم، ويشمل دورات فنية وإدارية ودورات في "
        "السلامة المهنية لجميع الموظفين.",
    )
    c.place(e, "train.platform", "منصة نماء", section=root)
    sec = f"{root} > الساعات التدريبية"
    dt.heading(doc, "الساعات التدريبية", 2)
    dt.para(doc, "توضح الصورة التالية متطلبات الساعات التدريبية المعتمدة:")
    img = render.text_image(
        [
            ("متطلبات التدريب الإلزامي", 46, True),
            ("", 20, False),
            ("عدد ساعات التدريب الإلزامية لكل موظف: 40 ساعة سنوياً", 38, False),
        ],
        width=1400,
        height=360,
        margin=60,
        bg="#f3f7fb",
        border=True,
    )
    buf = BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    doc.add_picture(buf, width=Cm(15))
    c.place(e, "train.hours", "40 ساعة سنوياً", section=sec, check="ocr_only", part="image")
    c.drawn(path, img, section=sec)
    dt.para(doc, "يتابع المدير المباشر استكمال الساعات التدريبية ضمن تقييم الأداء السنوي.")
    sec = f"{root} > الميزانية"
    dt.heading(doc, "الميزانية", 2)
    dt.para(doc, "تبلغ ميزانية برنامج التدريب لعام 2026 مبلغ 1.5 مليون ريال.")
    # Deliberately contradicts the March minutes (1.2 million): conflicting sources.
    c.place(e, "conf.training_budget_program", "1.5 مليون ريال", section=sec)
    dt.save(doc, c.path(path))


def build_newsletter(c: Corpus) -> None:
    """HR newsletter whose headcount contradicts the annual report (1,152 vs 1,140)."""
    path = "hr/hr_newsletter_q4_2025.docx"
    e = c.add(
        path,
        title="النشرة الإخبارية للموارد البشرية - الربع الرابع 2025",
        languages=["ar"],
        features=["no_heading_styles", "conflicting_source"],
        allowed_roles=PUBLIC,
    )
    doc = dt.new_document(True, e.title)
    dt.para(doc, "النشرة الإخبارية للموارد البشرية - الربع الرابع 2025", bold=True, size=15)
    dt.para(
        doc,
        "بلغ عدد موظفي الشركة 1,152 موظفاً في نهاية ديسمبر 2025، بعد انضمام دفعة "
        "جديدة من المهندسين حديثي التخرج.",
    )
    dt.para(
        doc,
        "كما أطلقت الإدارة برنامج الإرشاد المهني للموظفين الجدد بالتعاون مع مكتب إدارة المشاريع.",
    )
    c.place(e, "conf.headcount_newsletter", "1,152 موظفاً")
    dt.save(doc, c.path(path))


def build_jeddah_announcement(c: Corpus) -> None:
    """Announcement whose opening date contradicts the March minutes (Q3 vs October)."""
    path = "admin/jeddah_branch_announcement.docx"
    e = c.add(
        path,
        title="إعلان افتتاح فرع جدة",
        languages=["ar"],
        features=["no_heading_styles", "conflicting_source"],
        allowed_roles=PUBLIC,
    )
    doc = dt.new_document(True, e.title)
    dt.para(doc, "إعلان", bold=True, size=15)
    dt.para(
        doc,
        "يسر الشركة أن تعلن أن افتتاح فرعها الجديد في مدينة جدة سيكون في شهر أكتوبر "
        "2026، وسيتم الإعلان عن العنوان التفصيلي لاحقاً.",
    )
    c.place(e, "conf.jeddah_opening_announcement", "في شهر أكتوبر 2026")
    dt.save(doc, c.path(path))


def legacy_sources(c: Corpus, tmp: Path) -> dict[str, Path]:
    """Create .docx sources for the legacy .doc/.rtf/.odt files (converted later)."""
    out: dict[str, Path] = {}

    doc = dt.new_document(True, "سياسة حفظ السجلات والأرشفة")
    dt.heading(doc, "سياسة حفظ السجلات والأرشفة", 1)
    dt.para(doc, "تحدد هذه السياسة مدد الاحتفاظ بالسجلات الورقية والإلكترونية وطريقة إتلافها.")
    dt.heading(doc, "مدد الاحتفاظ", 2)
    dt.para(doc, "تحفظ السجلات المالية لمدة 10 سنوات من تاريخ انتهاء السنة المالية.")
    dt.para(doc, "تحفظ ملفات الموظفين لمدة 5 سنوات بعد انتهاء خدمة الموظف.")
    out["legacy/archive_policy.doc"] = tmp / "archive_policy.docx"
    dt.save(doc, out["legacy/archive_policy.doc"])

    doc = dt.new_document(True, "تعميم ساعات العمل في رمضان")
    dt.para(doc, "تعميم إداري", bold=True, size=15)
    dt.para(doc, "تكون ساعات العمل خلال شهر رمضان من الساعة 10:00 صباحاً حتى الساعة 15:00.")
    dt.para(doc, "Ramadan working hours are from 10:00 to 15:00.")
    out["legacy/ramadan_hours_announcement.rtf"] = tmp / "ramadan_hours_announcement.docx"
    dt.save(doc, out["legacy/ramadan_hours_announcement.rtf"])

    doc = dt.new_document(True, "سياسة استخدام سيارات الشركة")
    dt.heading(doc, "سياسة استخدام سيارات الشركة", 1)
    dt.heading(doc, "استبدال السيارات", 2)
    dt.para(
        doc,
        "تستبدل سيارات الشركة كل 5 سنوات أو عند بلوغ عداد المسافة 200,000 كيلومتر، أيهما أسبق.",
    )
    out["legacy/vehicle_policy.odt"] = tmp / "vehicle_policy.docx"
    dt.save(doc, out["legacy/vehicle_policy.odt"])
    return out


def register_legacy_word(c: Corpus) -> None:
    """Manifest entries for the converted legacy Word-family files."""
    e = c.add(
        "legacy/archive_policy.doc",
        title="سياسة حفظ السجلات والأرشفة",
        languages=["ar"],
        features=["legacy_format", "heading_styles"],
        allowed_roles=PUBLIC,
        source_of="archive_policy.docx",
    )
    sec = "سياسة حفظ السجلات والأرشفة > مدد الاحتفاظ"
    c.place(e, "archive.financial", "السجلات المالية لمدة 10 سنوات", section=sec)
    c.place(e, "archive.hr", "لمدة 5 سنوات بعد انتهاء خدمة الموظف", section=sec)
    e = c.add(
        "legacy/ramadan_hours_announcement.rtf",
        title="تعميم ساعات العمل في رمضان",
        languages=["ar", "en"],
        features=["legacy_format", "mixed_language"],
        allowed_roles=PUBLIC,
        source_of="ramadan_hours_announcement.docx",
    )
    c.place(e, "rtf.ramadan_hours", "من الساعة 10:00 صباحاً حتى الساعة 15:00")
    c.place(e, "rtf.ramadan_hours", "from 10:00 to 15:00")
    e = c.add(
        "legacy/vehicle_policy.odt",
        title="سياسة استخدام سيارات الشركة",
        languages=["ar"],
        features=["legacy_format", "heading_styles"],
        allowed_roles=PUBLIC,
        source_of="vehicle_policy.docx",
    )
    c.place(
        e,
        "odt.vehicle_replace",
        "كل 5 سنوات أو عند بلوغ عداد المسافة 200,000 كيلومتر",
        section="سياسة استخدام سيارات الشركة > استبدال السيارات",
    )


def build_all(c: Corpus) -> dict[str, Path]:
    """Build every Word document; return legacy sources still to be converted."""
    build_leave_policy(c, 1)
    build_leave_policy(c, 2)
    build_it_security(c)
    build_procurement(c)
    build_minutes(c)
    build_memo(c)
    build_travel(c)
    build_training(c)
    build_newsletter(c)
    build_jeddah_announcement(c)
    tmp = Path(tempfile.mkdtemp(prefix="legacy-word-"))
    return legacy_sources(c, tmp)
