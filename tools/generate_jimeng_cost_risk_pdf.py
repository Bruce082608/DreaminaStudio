from __future__ import annotations

import os
from datetime import date
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    Image,
    KeepTogether,
    ListFlowable,
    ListItem,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)


ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "output" / "pdf"
REPORT_PATH = OUT_DIR / "jimeng_cost_profit_risk_report.pdf"
IMAGE_PATH = Path(
    r"C:\Users\1\Documents\xwechat_files\wxid_ew9bum3jgf3y22_887a\temp\RWTemp\2026-06\31fcfddb33d06d1cf874c909626be01b\8fa9326458956b25bd7973cac9475427.jpg"
)


PRICE_PER_ACCOUNT = 599
POINTS_PER_ACCOUNT = 12300
POINT_PRICE = PRICE_PER_ACCOUNT / POINTS_PER_ACCOUNT
WORK_HOURS_PER_DAY = 8
WORK_DAYS_PER_MONTH = 22

MODELS = [
    ("seedance 2.0 fast", 30, 3.50),
    ("seedance 2.0", 45, 4.20),
    ("seedance 2.0 mini", 90, 8.50),
    ("seedance 2.0 fast vip", 135, 10.50),
    ("seedance 2.0 vip", 210, 18.50),
]

MIXES = [
    ("低成本混合", "80% fast + 20% 普通", 33, 3.60),
    ("均衡混合", "50% fast + 30% 普通 + 15% mini + 5% fast vip", 48.75, 4.50),
    ("质量偏高混合", "30% 普通 + 30% mini + 25% fast vip + 15% vip", 105.75, 10.50),
]


def money(value: float) -> str:
    return f"{round(value):,}"


def money2(value: float) -> str:
    return f"{value:,.2f}"


def pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def cost_per_video(points: float) -> float:
    return points * POINT_PRICE


def account_count(video_count: int, points_per_video: float) -> int:
    return int((video_count * points_per_video + POINTS_PER_ACCOUNT - 1) // POINTS_PER_ACCOUNT)


def register_fonts() -> tuple[str, str, str]:
    candidates = [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\Deng.ttf",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\simsun.ttc",
    ]
    bold_candidates = [
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\Dengb.ttf",
        r"C:\Windows\Fonts\simhei.ttf",
    ]
    regular = next((p for p in candidates if Path(p).exists()), None)
    bold = next((p for p in bold_candidates if Path(p).exists()), regular)
    if regular:
        pdfmetrics.registerFont(TTFont("CN", regular))
    if bold:
        pdfmetrics.registerFont(TTFont("CN-Bold", bold))
    # Use the same face for mono-like text so Chinese remains safe.
    if regular:
        pdfmetrics.registerFont(TTFont("CN-Mono", regular))
    return ("CN", "CN-Bold", "CN-Mono")


FONT, FONT_BOLD, FONT_MONO = register_fonts()


def make_styles():
    styles = getSampleStyleSheet()
    base = dict(fontName=FONT)
    styles.add(
        ParagraphStyle(
            name="ReportTitle",
            fontName=FONT_BOLD,
            fontSize=24,
            leading=32,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#111827"),
            spaceAfter=10,
        )
    )
    styles.add(
        ParagraphStyle(
            name="SubtitleCN",
            **base,
            fontSize=10.5,
            leading=16,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#4B5563"),
            spaceAfter=16,
        )
    )
    styles.add(
        ParagraphStyle(
            name="H1CN",
            fontName=FONT_BOLD,
            fontSize=17,
            leading=23,
            textColor=colors.HexColor("#111827"),
            spaceBefore=10,
            spaceAfter=8,
        )
    )
    styles.add(
        ParagraphStyle(
            name="H2CN",
            fontName=FONT_BOLD,
            fontSize=13,
            leading=18,
            textColor=colors.HexColor("#111827"),
            spaceBefore=8,
            spaceAfter=6,
        )
    )
    styles.add(
        ParagraphStyle(
            name="BodyCN",
            **base,
            fontSize=9.5,
            leading=15,
            alignment=TA_LEFT,
            spaceAfter=5,
        )
    )
    styles.add(
        ParagraphStyle(
            name="SmallCN",
            **base,
            fontSize=8.3,
            leading=12,
            textColor=colors.HexColor("#4B5563"),
            spaceAfter=3,
        )
    )
    styles.add(
        ParagraphStyle(
            name="NoteCN",
            fontName=FONT,
            fontSize=8.5,
            leading=13,
            leftIndent=6,
            rightIndent=6,
            borderPadding=7,
            borderWidth=0.5,
            borderColor=colors.HexColor("#F59E0B"),
            backColor=colors.HexColor("#FFFBEB"),
            textColor=colors.HexColor("#374151"),
            spaceBefore=4,
            spaceAfter=8,
        )
    )
    styles.add(
        ParagraphStyle(
            name="QuoteCN",
            fontName=FONT,
            fontSize=8.7,
            leading=13,
            leftIndent=8,
            rightIndent=8,
            borderPadding=7,
            borderWidth=0.4,
            borderColor=colors.HexColor("#CBD5E1"),
            backColor=colors.HexColor("#F8FAFC"),
            textColor=colors.HexColor("#334155"),
            spaceBefore=4,
            spaceAfter=8,
        )
    )
    styles.add(
        ParagraphStyle(
            name="TableHeader",
            fontName=FONT_BOLD,
            fontSize=7.5,
            leading=10,
            alignment=TA_CENTER,
            textColor=colors.white,
        )
    )
    styles.add(
        ParagraphStyle(
            name="TableCell",
            fontName=FONT,
            fontSize=7.2,
            leading=9.5,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#111827"),
        )
    )
    styles.add(
        ParagraphStyle(
            name="TableCellLeft",
            fontName=FONT,
            fontSize=7.2,
            leading=9.5,
            alignment=TA_LEFT,
            textColor=colors.HexColor("#111827"),
        )
    )
    styles.add(
        ParagraphStyle(
            name="TableCellRight",
            fontName=FONT,
            fontSize=7.2,
            leading=9.5,
            alignment=TA_RIGHT,
            textColor=colors.HexColor("#111827"),
        )
    )
    return styles


STYLES = make_styles()


def p(text: str, style: str = "BodyCN"):
    return Paragraph(text, STYLES[style])


def bullets(items: list[str]):
    return ListFlowable(
        [ListItem(p(item, "BodyCN"), leftIndent=10) for item in items],
        bulletType="bullet",
        start="circle",
        leftIndent=14,
        bulletFontName=FONT,
        bulletFontSize=7,
    )


def table(data, col_widths, align_left_cols=None, small=False):
    align_left_cols = set(align_left_cols or [])
    wrapped = []
    for r, row in enumerate(data):
        wrapped_row = []
        for c, cell in enumerate(row):
            if r == 0:
                wrapped_row.append(p(str(cell), "TableHeader"))
            else:
                style = "TableCellLeft" if c in align_left_cols else "TableCell"
                if isinstance(cell, (int, float)):
                    wrapped_row.append(p(str(cell), style))
                else:
                    wrapped_row.append(p(str(cell), style))
        wrapped.append(wrapped_row)
    t = Table(wrapped, colWidths=col_widths, repeatRows=1, hAlign="LEFT")
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F2937")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
                ("FONTNAME", (0, 1), (-1, -1), FONT),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
            ]
        )
    )
    return t


class ReportDoc(BaseDocTemplate):
    def __init__(self, filename: str):
        super().__init__(
            filename,
            pagesize=A4,
            leftMargin=16 * mm,
            rightMargin=16 * mm,
            topMargin=18 * mm,
            bottomMargin=16 * mm,
            title="即梦额度业务成本、利润与风险综合分析报告",
            author="Codex",
        )
        frame = Frame(
            self.leftMargin,
            self.bottomMargin,
            self.width,
            self.height,
            id="normal",
        )
        self.addPageTemplates(
            [
                PageTemplate(id="normal", frames=[frame], onPage=self._page),
            ]
        )

    def _page(self, canvas, doc):
        canvas.saveState()
        w, h = A4
        canvas.setStrokeColor(colors.HexColor("#E5E7EB"))
        canvas.line(16 * mm, h - 13 * mm, w - 16 * mm, h - 13 * mm)
        canvas.setFont(FONT, 7.5)
        canvas.setFillColor(colors.HexColor("#6B7280"))
        canvas.drawString(16 * mm, h - 10 * mm, "即梦额度业务成本、利润与风险综合分析")
        canvas.drawRightString(w - 16 * mm, h - 10 * mm, f"第 {doc.page} 页")
        canvas.line(16 * mm, 12 * mm, w - 16 * mm, 12 * mm)
        canvas.drawString(16 * mm, 8 * mm, "内部测算稿 - 非法律意见书")
        canvas.drawRightString(w - 16 * mm, 8 * mm, str(date.today()))
        canvas.restoreState()


def build_story():
    story = []
    story.append(Spacer(1, 10 * mm))
    story.append(p("即梦额度业务成本、利润与风险综合分析报告", "ReportTitle"))
    story.append(
        p(
            "测算对象：200 人试用与 2000 人企业客户群体；假设每名员工每小时产出 1 条 15 秒视频，每天 8 小时。",
            "SubtitleCN",
        )
    )
    story.append(
        p(
            "重要边界：本报告基于用户提供的会员价格、积分消耗截图、用户服务协议摘录及前期测算。报告用于商业测算和风险识别，不构成正式法律意见。若进入企业交付或销售环节，应由律师复核合同、授权、数据处理和合规方案。",
            "NoteCN",
        )
    )
    if IMAGE_PATH.exists():
        img = Image(str(IMAGE_PATH))
        max_w = 160 * mm
        ratio = max_w / img.imageWidth
        img.drawWidth = max_w
        img.drawHeight = img.imageHeight * ratio
        story.append(img)
        story.append(p("图：用户提供的单条 15 秒视频不同模型积分成本对比。图中单价疑似按 12400 积分计算；本报告统一按 599 元 / 12300 积分计算。", "SmallCN"))
    story.append(PageBreak())

    story.append(p("一、核心结论", "H1CN"))
    story.append(
        bullets(
            [
                "在 599 元 / 12300 积分下，积分单价为 0.04870 元/积分。低成本 fast 模型约 1.46 元/条，普通 seedance 2.0 约 2.19 元/条，vip 模型约 10.23 元/条。",
                "按每人每天 8 条视频计算，200 人试用每天 1600 条；2000 人正式客户每天 16000 条。若使用均衡混合模型，200 人每日账号成本约 4193 元，2000 人每日账号成本约 38336 元。",
                "采用建议售价后，均衡混合模型售价 4.50 元/条；200 人试用日毛利约 3007 元，22 个工作日月毛利约 66154 元；2000 人正式客户日毛利约 33664 元，22 个工作日月毛利约 740608 元。",
                "并发保障不能包含在单条视频价内。若 2000 人全员同时提交，理论上需 200 个账号并发位，账号资金占用约 119800 元。应作为独立并发包或 SLA 包收费。",
                "业务最大风险不是单条成本，而是未授权号池、多人共用、账号租售、反代转售、数据安全和客户赔付。用户协议中对账号本人使用、禁止出租/转让/售卖/许可他人使用有明确约束。",
            ]
        )
    )

    story.append(p("二、基础假设与计算口径", "H1CN"))
    assumption_data = [
        ["项目", "口径"],
        ["高级会员账号", "599 元 / 12300 积分"],
        ["积分单价", f"{POINT_PRICE:.5f} 元/积分"],
        ["视频规格", "单条 15 秒视频"],
        ["员工产出", "每人每小时 1 条视频"],
        ["每日工作时长", f"{WORK_HOURS_PER_DAY} 小时"],
        ["月度口径", f"{WORK_DAYS_PER_MONTH} 个工作日"],
        ["并发限制", "每个账号最多 10 个并发任务"],
    ]
    story.append(table(assumption_data, [45 * mm, 120 * mm], align_left_cols={0, 1}))
    story.append(
        p(
            "注意：账号成本按整号购买折算，可能出现少量积分余量，因此实际账号采购成本会略高于名义积分成本。",
            "SmallCN",
        )
    )

    story.append(p("三、单条视频成本与建议售价", "H1CN"))
    price_rows = [["模型/方案", "积分/条", "成本/条", "建议售价/条", "单条毛利", "毛利率"]]
    for name, pts, price in MODELS:
        c = cost_per_video(pts)
        price_rows.append([name, f"{pts:g}", money2(c), money2(price), money2(price - c), pct((price - c) / price)])
    for name, desc, pts, price in MIXES:
        c = cost_per_video(pts)
        price_rows.append([f"{name}<br/>{desc}", f"{pts:g}", money2(c), money2(price), money2(price - c), pct((price - c) / price)])
    story.append(table(price_rows, [42 * mm, 20 * mm, 24 * mm, 26 * mm, 24 * mm, 24 * mm], align_left_cols={0}))

    story.append(p("四、200 人试用阶段：日成本与利润", "H1CN"))
    story.append(p("场景：200 人，每人每天 8 条，共 1600 条/天。", "BodyCN"))
    rows_200 = [["模型/方案", "账号数/天", "日收入", "账号成本", "日毛利", "月毛利(22天)"]]
    for name, pts, price in MODELS:
        videos = 200 * WORK_HOURS_PER_DAY
        accts = account_count(videos, pts)
        revenue = videos * price
        account_cost = accts * PRICE_PER_ACCOUNT
        profit = revenue - account_cost
        rows_200.append([name, str(accts), money(revenue), money(account_cost), money(profit), money(profit * WORK_DAYS_PER_MONTH)])
    for name, desc, pts, price in MIXES:
        videos = 200 * WORK_HOURS_PER_DAY
        accts = account_count(videos, pts)
        revenue = videos * price
        account_cost = accts * PRICE_PER_ACCOUNT
        profit = revenue - account_cost
        rows_200.append([name, str(accts), money(revenue), money(account_cost), money(profit), money(profit * WORK_DAYS_PER_MONTH)])
    story.append(table(rows_200, [42 * mm, 20 * mm, 25 * mm, 25 * mm, 25 * mm, 30 * mm], align_left_cols={0}))

    story.append(p("五、2000 人正式客户：日成本与利润", "H1CN"))
    story.append(p("场景：2000 人，每人每天 8 条，共 16000 条/天。", "BodyCN"))
    rows_2000 = [["模型/方案", "账号数/天", "日收入", "账号成本", "日毛利", "月毛利(22天)"]]
    for name, pts, price in MODELS:
        videos = 2000 * WORK_HOURS_PER_DAY
        accts = account_count(videos, pts)
        revenue = videos * price
        account_cost = accts * PRICE_PER_ACCOUNT
        profit = revenue - account_cost
        rows_2000.append([name, str(accts), money(revenue), money(account_cost), money(profit), money(profit * WORK_DAYS_PER_MONTH)])
    for name, desc, pts, price in MIXES:
        videos = 2000 * WORK_HOURS_PER_DAY
        accts = account_count(videos, pts)
        revenue = videos * price
        account_cost = accts * PRICE_PER_ACCOUNT
        profit = revenue - account_cost
        rows_2000.append([name, str(accts), money(revenue), money(account_cost), money(profit), money(profit * WORK_DAYS_PER_MONTH)])
    story.append(table(rows_2000, [42 * mm, 20 * mm, 25 * mm, 25 * mm, 25 * mm, 30 * mm], align_left_cols={0}))

    story.append(PageBreak())
    story.append(p("六、均衡混合模型的运营损耗敏感性", "H1CN"))
    story.append(
        p(
            "均衡混合模型是本报告建议的主推报价：平均 48.75 积分/条，成本约 2.37 元/条，售价 4.50 元/条。下表展示在不同运营损耗率下的净利变化。运营损耗可包括失败重试、客服、开票税费、退款、账号损耗、人工值守、内容审核等。",
            "BodyCN",
        )
    )
    sens_rows = [["规模", "日收入", "账号成本", "毛利", "5%损耗后", "10%损耗后", "20%损耗后", "30%损耗后"]]
    for pop in [200, 2000]:
        videos = pop * WORK_HOURS_PER_DAY
        pts = 48.75
        price = 4.50
        accts = account_count(videos, pts)
        revenue = videos * price
        account_cost = accts * PRICE_PER_ACCOUNT
        gross = revenue - account_cost
        sens_rows.append(
            [
                f"{pop} 人",
                money(revenue),
                money(account_cost),
                money(gross),
                money(gross - revenue * 0.05),
                money(gross - revenue * 0.10),
                money(gross - revenue * 0.20),
                money(gross - revenue * 0.30),
            ]
        )
    story.append(table(sens_rows, [20 * mm, 22 * mm, 22 * mm, 22 * mm, 22 * mm, 22 * mm, 22 * mm, 22 * mm]))

    story.append(p("七、并发与交付能力分析", "H1CN"))
    concurrent_rows = [
        ["团队规模", "全员同时提交所需账号", "账号资金占用", "说明"],
        ["200 人", "20 个", money(20 * PRICE_PER_ACCOUNT), "若只按积分消耗，均衡模型约 7 个号/天；若全员同时提交，至少需 20 个并发账号位。"],
        ["2000 人", "200 个", money(200 * PRICE_PER_ACCOUNT), "若只按积分消耗，均衡模型约 64 个号/天；若全员同时提交，至少需 200 个并发账号位。"],
    ]
    story.append(table(concurrent_rows, [25 * mm, 35 * mm, 30 * mm, 75 * mm], align_left_cols={3}))
    story.append(
        bullets(
            [
                "建议把并发保障拆成独立收费项，避免在单条视频价格中隐性承担高峰备货成本。",
                "基础版可采用排队制；企业版可按同时任务数购买并发包，例如 100、300、500、1000 并发位。",
                "大型客户应设置每日额度、单人限速、部门配额、失败重试规则和峰值预约机制。",
            ]
        )
    )

    story.append(p("八、业务风险：协议、法律法规与商业后果", "H1CN"))
    story.append(
        p(
            "以下风险基于用户提供的《即梦AI用户服务协议》文本与常见平台型服务合规框架整理。风险并非意味着一定发生，但在“号池 + 多人共用 + 企业转售 + 反代入口”的模式下，触发概率显著上升。",
            "BodyCN",
        )
    )
    risk_rows = [
        ["风险类型", "现实后果", "风险等级"],
        ["账号多人共用/租售", "协议第 3.5 条明确账号仅限本人使用，禁止赠与、借用、出租、转让、售卖或以其他方式许可他人使用。可能导致封号、额度冻结、余额损失、拉黑关联账号。", "高"],
        ["反代/包装转售", "协议未直接出现“反代”字样，但第 2.5、5.1、5.3 条覆盖未经授权使用、镜像、第三方工具接入、向第三方提供或允许第三方使用等。可能被认定为未授权商业接入。", "高"],
        ["客户赔付", "2000 人企业客户若集中无法使用，可能要求退款、赔偿、终止合同或追究 SLA 责任。", "高"],
        ["不正当竞争/平台索赔", "若以低价转售、包装成自身服务、混淆与官方关系、导流或影响平台正常运营，可能引发律师函、民事诉讼或赔偿要求。", "中高"],
        ["数据安全与个人信息", "企业员工可能上传商业素材、客户资料、人物肖像、内部信息。若经由非官方号池或中间系统处理，需面对数据处理授权、保密、泄露和审计压力。", "中高"],
        ["行政或刑事升级", "若伴随批量注册、接码实名、盗号、绕风控、非法获取接口数据、盗刷支付、倒卖 token/session 等行为，风险可能从普通违约升级为行政处罚或刑事案件。", "条件触发但严重"],
    ]
    story.append(table(risk_rows, [34 * mm, 102 * mm, 28 * mm], align_left_cols={0, 1}))

    story.append(p("关键协议摘录", "H2CN"))
    story.append(
        p(
            "第 3.5 条：您的即梦AI账号仅限您本人使用，禁止以任何形式赠与、借用、出租、转让、售卖或以其他方式许可他人使用该账号。如果平台有合理理由认为使用者并非账号注册者，有权暂停或终止服务。",
            "QuoteCN",
        )
    )
    story.append(
        p(
            "第 2.5 条：除非得到事先明示的书面授权，不得以任何未经授权的形式使用即梦AI，包括但不限于改编、复制、传播、爬虫、垂直搜索、镜像或交易等。",
            "QuoteCN",
        )
    )
    story.append(
        p(
            "第 5.1、5.3 条：不得使用插件、外挂、系统或第三方工具干扰、破坏、修改或施加影响；未经书面许可，不得以不正当方式盗取、监视、复制、传播、展示、镜像、上传、下载、使用相关信息或内容，也不得在授权范围外销售、商业使用，或以任何形式向第三方提供或允许第三方使用。",
            "QuoteCN",
        )
    )

    story.append(p("九、建议的商业化方案", "H1CN"))
    story.append(
        bullets(
            [
                "不要把“号池租售”作为正式企业交付形态。若要服务 2000 人客户，应优先争取官方商业授权、API、企业采购或合法代理模式。",
                "报价结构建议拆为：生成单价 + 并发包 + 月度最低消费 + 高质量模型加价 + 数据安全/私有部署或专属通道服务费。",
                "试用阶段建议控制在 200 人、2 周、每日额度上限、排队制，重点观测真实活跃率、峰值并发、失败率、退款率和模型选择分布。",
                "企业合同中必须写明：服务来源、可用性边界、失败重试规则、内容合规责任、数据处理责任、不可抗力及第三方平台限制导致不可用的处理机制。",
                "若继续采用非官方号池，应设置高额风险准备金，并避免承诺企业级 SLA；否则账面利润可能被封号、退款和赔偿快速吞掉。",
            ]
        )
    )

    story.append(p("十、推荐落地报价", "H1CN"))
    offer_rows = [
        ["套餐", "建议价格", "适用场景", "备注"],
        ["基础生成包", "3.60 - 4.50 元/条", "fast / 普通模型为主", "适合试用和大规模日常生产，建议排队制。"],
        ["均衡生成包", "4.50 元/条", "fast + 普通 + 少量高阶", "本报告主推口径，2000 人日毛利约 33664 元。"],
        ["高清/高质量包", "8.50 - 10.50 元/条", "mini / fast vip 为主", "适合广告、电商、品牌素材。"],
        ["VIP 顶配包", "18.50 元/条起", "vip 模型", "单条利润高，但绝对售价高，应限制使用场景。"],
        ["并发保障包", "单独报价", "全员同时提交或活动峰值", "按同时任务数或专属账号池容量收费。"],
    ]
    story.append(table(offer_rows, [31 * mm, 32 * mm, 45 * mm, 58 * mm], align_left_cols={0, 2, 3}))

    story.append(p("附录：关键公式", "H1CN"))
    story.append(
        bullets(
            [
                "积分单价 = 599 / 12300 = 0.04870 元/积分。",
                "单条成本 = 模型积分消耗 × 0.04870。",
                "每日视频量 = 员工人数 × 每日工作小时数 × 每小时产出条数。",
                "账号数 = 向上取整(每日视频量 × 单条积分消耗 / 12300)。",
                "日收入 = 每日视频量 × 售价。",
                "日毛利 = 日收入 - 账号数 × 599。",
                "全员同时提交所需账号 = 向上取整(员工人数 / 10)。",
            ]
        )
    )
    story.append(Spacer(1, 8 * mm))
    story.append(p("报告完。", "SmallCN"))
    return story


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    doc = ReportDoc(str(REPORT_PATH))
    story = build_story()
    doc.build(story)
    print(REPORT_PATH)


if __name__ == "__main__":
    main()
