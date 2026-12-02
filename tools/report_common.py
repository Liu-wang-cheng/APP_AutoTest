# -*- coding: utf-8 -*-
"""测试报告 Excel 公共样式/写入工具(续航/循环清扫/重定位共用)。

原先 endurance_report / loop_report / relocation_report 各自复制一份
put/header/section/kv/autofit; 现集中到这里, 保证三份报告版式一致。
"""
from openpyxl.styles import Alignment, Font, PatternFill

from core.excel_report import ExcelReport as ER

FONT_NAME = "Microsoft YaHei"


def put(ws, r, c, v, *, bold=False, fill=None, color=None, align="left",
        size=10, numfmt=None, merge_to=None, wrap=False, border=True):
    if merge_to:
        ws.merge_cells(start_row=r, start_column=c, end_row=r,
                       end_column=merge_to)
    cell = ws.cell(row=r, column=c, value=v)
    cell.font = Font(name=FONT_NAME, size=size, bold=bold,
                     color=color or "000000")
    if fill:
        cell.fill = PatternFill(start_color=fill, end_color=fill,
                                fill_type="solid")
    cell.alignment = Alignment(horizontal=align, vertical="center",
                               wrap_text=wrap)
    if numfmt:
        # 分钟列统一四舍五入成整数, 避免 12.499999 这类浮点尾巴
        if numfmt == '0" 分钟"' and isinstance(v, (int, float)):
            cell.value = int(float(v) + 0.5)
        cell.number_format = numfmt
    if border:
        for cc in range(c, (merge_to or c) + 1):
            ws.cell(row=r, column=cc).border = ER.BORDER
    return cell


def border_row(ws, r, ncols):
    for c in range(1, ncols + 1):
        ws.cell(row=r, column=c).border = ER.BORDER


def header(ws, r, labels):
    for i, h in enumerate(labels, 1):
        put(ws, r, i, h, bold=True, fill="4472C4", color="FFFFFF",
            align="center", size=11)
    border_row(ws, r, len(labels))
    return r + 1


def section(ws, r, text, ncols):
    put(ws, r, 1, text, bold=True, color="1F4E79", size=12, merge_to=ncols)
    border_row(ws, r, ncols)
    return r + 1


def kv(ws, r, k, v, ncols, numfmt=None):
    put(ws, r, 1, k, bold=True)
    put(ws, r, 2, v, merge_to=ncols, numfmt=numfmt)
    border_row(ws, r, ncols)
    return r + 1


def text_units(text):
    """按中文字符占 2 个宽度单位估算显示宽度。"""
    return sum(2 if ord(ch) > 127 else 1 for ch in str(text))


def autofit(ws, letters, min_w=6, max_w=50):
    """按内容自适应列宽; 合并单元格不参与计算(避免合并行把列撑大)。"""
    from openpyxl.utils import get_column_letter
    merged = set()
    for rng in ws.merged_cells.ranges:
        for row in ws[rng.coord]:
            for cell in row:
                merged.add(cell.coordinate)
    for idx, col in enumerate(
            ws.iter_cols(min_col=1, max_col=ws.max_column), 1):
        letter = get_column_letter(idx)
        if letter not in letters:
            continue
        longest = 0
        for cell in col:
            if cell.value is None or cell.coordinate in merged:
                continue
            longest = max(longest, text_units(cell.value))
        ws.column_dimensions[letter].width = min(
            max(min_w, longest + 4), max_w)
