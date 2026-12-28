"""生成只含虚构信息的 DOCX / XLSX（及一个 ASCII PDF 冒烟样本）。"""

from __future__ import annotations

import argparse
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import RGBColor
import fitz
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


APP_DIR = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = APP_DIR / "fixtures" / "demo"

FAKE_KEYWORDS = ("星海计划", "晨星科技")
FAKE_PHONES = ("13800138000", "13900139000")
FAKE_ID = "11010519491231002X"
FAKE_EMAILS = ("lin.xiaolan@example.test", "zhou.mingyuan@example.test")
FAKE_BANK_CARDS = ("6222 0212 3456 7894", "4111 1111 1111 1111")


def _set_cjk_font(style, name: str = "Microsoft YaHei") -> None:
    style.font.name = name
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), name)


def build_docx(path: Path) -> Path:
    document = Document()
    _set_cjk_font(document.styles["Normal"])
    _set_cjk_font(document.styles["Title"])

    title = document.add_paragraph(style="Title")
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.add_run("员工入职与薪酬核对表")
    subtitle = document.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = subtitle.add_run("虚构演示样本 · 不含任何真实个人或机构信息")
    run.font.color.rgb = RGBColor(0x5B, 0x64, 0x78)

    def body(text: str):
        paragraph = document.add_paragraph(text)
        paragraph.paragraph_format.space_after = 6
        return paragraph

    body("一、联系信息")
    body("联系人：林晓岚（虚构），手机：13800138000，备用电话：13900139000。")
    # 故意把邮箱和手机号拆到多个 run，验证跨 run 识别与替换。
    split_email = document.add_paragraph()
    split_email.add_run("电子邮箱：")
    split_email.add_run("lin.xiaolan@")
    split_email.add_run("example.test")
    split_email.add_run("。")
    split_phone = document.add_paragraph()
    split_phone.add_run("跨片段复核手机：1380013")
    split_phone.add_run("8000（与上方为同一虚构号码）。")

    body("二、证件与账户")
    body(f"身份证号：{FAKE_ID}。")
    body("工资卡号：6222 0212 3456 7894；备用卡号：4111 1111 1111 1111。")

    body("三、项目与关键词")
    body("所属项目：星海计划；合作单位：晨星科技（名称与机构均为虚构）。")
    body("复核提示：请核对 13900139000 的备用联系人信息，并抄送 zhou.mingyuan@example.test。")

    table = document.add_table(rows=1, cols=5)
    table.style = "Table Grid"
    headers = ("姓名", "部门", "联系电话", "电子邮箱", "身份证号")
    for index, header in enumerate(headers):
        table.rows[0].cells[index].text = header
    cells = table.add_row().cells
    for index, value in enumerate(
        ("林晓岚", "研发部", "13800138000", "lin.xiaolan@example.test", FAKE_ID)
    ):
        cells[index].text = value
    cells = table.add_row().cells
    for index, value in enumerate(
        ("周明远", "设计部", "13900139000", "zhou.mingyuan@example.test", "仅演示首行证件号")
    ):
        cells[index].text = value

    section = document.sections[0]
    section.header.paragraphs[0].text = "星海计划 · 内部演示（虚构）"
    section.footer.paragraphs[0].text = "仅供功能验证 · 虚构联系电话：13800138000"
    document.core_properties.title = "员工入职与薪酬核对表（虚构样本）"
    document.core_properties.author = "离线脱敏演示"
    document.save(path)
    return path


def build_xlsx(path: Path) -> Path:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "供应商结算清单"
    sheet.sheet_view.showGridLines = False
    sheet.merge_cells("A1:G1")
    sheet["A1"] = "供应商结算清单（虚构演示样本）"
    sheet["A1"].font = Font(name="Microsoft YaHei", size=16, bold=True, color="FFFFFF")
    sheet["A1"].fill = PatternFill("solid", fgColor="1E3A5F")
    sheet["A1"].alignment = Alignment(horizontal="center", vertical="center")
    sheet.row_dimensions[1].height = 32
    sheet.merge_cells("A2:G2")
    sheet["A2"] = "项目：星海计划（虚构）｜姓名、号码、邮箱与账户均为合成测试数据"
    sheet["A2"].font = Font(name="Microsoft YaHei", size=10, color="475569")
    sheet["A2"].alignment = Alignment(horizontal="left", vertical="center")

    headers = ("序号", "收款主体", "联系人", "手机号", "邮箱", "结算账号", "备注")
    thin = Side(style="thin", color="CBD5E1")
    for col, header in enumerate(headers, start=1):
        cell = sheet.cell(row=4, column=col, value=header)
        cell.font = Font(name="Microsoft YaHei", bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="2B6C7E")
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = Border(bottom=thin)
    rows = [
        (1, "晨星科技", "林晓岚", "13800138000", "lin.xiaolan@example.test", "6222 0212 3456 7894", "星海计划首期"),
        (2, "蓝湾设计工作室", "周明远", "13900139000", "zhou.mingyuan@example.test", "4111 1111 1111 1111", f"含证件复核：{FAKE_ID}"),
        (3, "晨星科技", "林晓岚", "13800138000", "lin.xiaolan@example.test", "6222 0212 3456 7894", "同一虚构实体的重复出现"),
    ]
    for row_index, row in enumerate(rows, start=5):
        for col_index, value in enumerate(row, start=1):
            cell = sheet.cell(row=row_index, column=col_index, value=value)
            cell.font = Font(name="Microsoft YaHei", size=10, color="1F2937")
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            cell.border = Border(bottom=Side(style="hair", color="E2E8F0"))
            if row_index % 2 == 0:
                cell.fill = PatternFill("solid", fgColor="F1F5F9")
        sheet.row_dimensions[row_index].height = 25
    for col, width in enumerate((7, 22, 12, 17, 34, 25, 42), start=1):
        sheet.column_dimensions[get_column_letter(col)].width = width
    sheet.freeze_panes = "A5"

    hidden = workbook.create_sheet("隐藏核对表")
    hidden["A1"] = "隐藏工作表 · 虚构联系方式"
    hidden["A3"] = "手机号"
    hidden["B3"] = "13800138000"
    hidden["A4"] = "邮箱"
    hidden["B4"] = "lin.xiaolan@example.test"
    hidden["A5"] = "关键词"
    hidden["B5"] = "晨星科技"
    hidden.sheet_state = "hidden"

    workbook.properties.creator = "离线脱敏演示"
    workbook.properties.title = "供应商结算清单（虚构样本）"
    workbook.save(path)
    return path


def build_pdf(path: Path) -> Path:
    """报告一个可选的 ASCII PDF 冒烟样本；主端到端样本仍为 DOCX + XLSX。"""
    pdf = fitz.open()
    page = pdf.new_page(width=595, height=842)
    lines = [
        ("SYNTHETIC DEMO - NO REAL PERSONAL DATA", 16, 70),
        ("Employee Contact Record (Fictional)", 13, 112),
        ("Contact: Lin Xiaolan (fictional)", 11, 160),
        ("Mobile: 13800138000", 11, 186),
        ("Backup mobile: 13900139000", 11, 212),
        ("Email: lin.xiaolan@example.test", 11, 238),
        ("ID: 11010519491231002X", 11, 264),
        ("Payroll card: 6222021234567894", 11, 290),
        ("Backup card: 4111111111111111", 11, 316),
        ("Project: Xinghai (fictional code name)", 11, 360),
        ("This PDF exists only for local redaction smoke testing.", 10, 400),
    ]
    for text, size, y in lines:
        page.insert_text((52, y), text, fontsize=size, fontname="helv", color=(0.12, 0.16, 0.22))
    pdf.set_metadata(
        {
            "title": "Synthetic Demo Record",
            "author": "Offline Redaction Demo",
            "subject": "Fictional data only",
        }
    )
    pdf.save(path, garbage=3, deflate=True)
    pdf.close()
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description="生成虚构敏感信息 DOCX / XLSX 演示样本")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    files = [
        build_docx(args.output / "员工入职与薪酬核对表_虚构.docx"),
        build_xlsx(args.output / "供应商结算清单_虚构.xlsx"),
        build_pdf(args.output / "contact_smoke_虚构.pdf"),
    ]
    for item in files:
        print(f"已生成：{item}（{item.stat().st_size} 字节）")
    print("全部姓名、机构、号码、邮箱、账户与项目名均为虚构，仅用于本地功能验证。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
