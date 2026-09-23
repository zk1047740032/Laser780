"""Excel 测试读取工具：仅用标准库读取工作表名称与单元格，验证监控生成的 xlsx 文件。"""

import posixpath
import re
from xml.etree import ElementTree
from zipfile import ZipFile


MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _workbook_sheets(archive):
    workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
    relationships = ElementTree.fromstring(
        archive.read("xl/_rels/workbook.xml.rels"))
    targets = {
        rel.attrib["Id"]: rel.attrib["Target"]
        for rel in relationships.findall(f"{{{PACKAGE_REL_NS}}}Relationship")
    }
    sheets = []
    for sheet in workbook.findall(f".//{{{MAIN_NS}}}sheet"):
        target = targets[sheet.attrib[f"{{{REL_NS}}}id"]]
        if target.startswith("/"):
            path = target.lstrip("/")
        else:
            path = posixpath.normpath(posixpath.join("xl", target))
        sheets.append((sheet.attrib["name"], path))
    return sheets


def sheet_names(path):
    with ZipFile(path) as archive:
        return [name for name, _ in _workbook_sheets(archive)]


def _shared_strings(archive):
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    root = ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))
    return ["".join(node.text or "" for node in item.iter(f"{{{MAIN_NS}}}t"))
            for item in root.findall(f"{{{MAIN_NS}}}si")]


def _column_index(reference):
    letters = re.match(r"[A-Z]+", reference).group()
    result = 0
    for letter in letters:
        result = result * 26 + ord(letter) - ord("A") + 1
    return result - 1


def read_sheet_rows(path, sheet_name="主站1"):
    with ZipFile(path) as archive:
        sheets = dict(_workbook_sheets(archive))
        root = ElementTree.fromstring(archive.read(sheets[sheet_name]))
        shared = _shared_strings(archive)
        rows = []
        width = 0
        for row_node in root.findall(f".//{{{MAIN_NS}}}row"):
            values = {}
            for cell in row_node.findall(f"{{{MAIN_NS}}}c"):
                column = _column_index(cell.attrib["r"])
                cell_type = cell.attrib.get("t")
                value_node = cell.find(f"{{{MAIN_NS}}}v")
                if cell_type == "inlineStr":
                    value = "".join(
                        node.text or "" for node in cell.iter(f"{{{MAIN_NS}}}t"))
                elif value_node is None:
                    value = ""
                elif cell_type == "s":
                    value = shared[int(value_node.text)]
                elif cell_type == "b":
                    value = "TRUE" if value_node.text == "1" else "FALSE"
                else:
                    number = float(value_node.text)
                    value = str(number)
                values[column] = value
                width = max(width, column + 1)
            rows.append([values.get(column, "") for column in range(width)])
        return [row + [""] * (width - len(row)) for row in rows]
