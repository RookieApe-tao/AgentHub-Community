"""Read bounded OOXML parts in memory without extracting paths or following links."""
from io import BytesIO
from zipfile import ZipFile
from xml.etree import ElementTree
from fastapi import HTTPException


def office(data, ext):
    try:
        with ZipFile(BytesIO(data)) as archive:
            files = archive.infolist()
            if len(files) > 1024 or sum(f.file_size for f in files) > 8*1024*1024:
                raise ValueError()
            names = set(archive.namelist())
            if len(names) != len(files) or any(n.lower().endswith((".bin",".exe")) for n in names):
                raise ValueError()

            def xml(name):
                raw = archive.read(name)
                if b"\0" in raw or b"<!" in raw:
                    raise ValueError()
                return ElementTree.fromstring(raw.decode("utf-8-sig"))

            xml("[Content_Types].xml")
            def runs(node):
                return "".join(t.text or "" for t in node.iterfind(".//{*}t"))

            if ext == "docx":
                root = xml("word/document.xml")
                if root.find("{*}body") is None:
                    raise ValueError()
                return "\n".join(runs(p) for p in root.iterfind(".//{*}p"))

            xml("xl/workbook.xml")
            strings = [runs(n) for n in xml("xl/sharedStrings.xml")] if "xl/sharedStrings.xml" in names else []
            sheets = sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            if not sheets:
                raise ValueError()
            lines = []
            size = 0
            for name in sheets:
                lines.append(name.split("/")[-1])
                for row in xml(name).iterfind(".//{*}row"):
                    cells = []
                    for cell in row.iterfind("{*}c"):
                        value = cell.findtext("{*}v") or runs(cell)
                        if cell.get("t") == "s":
                            value = strings[int(value)]
                        size += len(value)+1
                        if size > 2_000_000:
                            raise ValueError()
                        cells.append(value)
                    lines.append("\t".join(cells))
            return "\n".join(lines)
    except Exception:
        raise HTTPException(422, "文档损坏、含宏或超出安全解析范围，请另存为普通 DOCX / XLSX 后重试")


TEXT_EXT = ("txt", "md", "markdown", "log", "csv", "tsv", "json", "xml", "yaml", "yml",
            "ini", "conf", "cfg", "html", "htm")


def extract(file):
    ext = file.name.rsplit(".", 1)[-1].lower()
    if ext in TEXT_EXT:
        return file.content.decode("utf-8-sig")
    if ext in ("docx", "xlsx"):
        return office(file.content, ext)
    raise HTTPException(422, "仅支持 TXT、MD、CSV、JSON、XML、YAML、HTML 等文本及 DOCX、XLSX")
