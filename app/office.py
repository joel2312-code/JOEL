"""
Excel and Word files: read, create, edit and format them (needs the openpyxl and python-docx packages).

Before every edit the file is backed up (data/office_backups), so "Joel, undo that" puts it back.
Spreadsheet formulas that reach the internet (WEBSERVICE, HYPERLINK, external links, DDE...) are refused,
so nothing JOEL writes can quietly send your data somewhere.
"""

import datetime
import re
import shutil
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent  # the JOEL folder (the code itself is in its app/ folder)
BACKUPS = BASE / "data" / "office_backups"
NETWORK_FORMULA = re.compile(r"(WEBSERVICE|FILTERXML|HYPERLINK|IMPORTXML|IMPORTDATA|IMPORTHTML|IMPORTRANGE|IMPORTFEED|"
                             r"RTD|DDE|CALL|REGISTER|EXEC|https?://|\\\\|\[[^\]]+\.(xls|csv)|file:|cmd\s*\|)", re.I)


def _need(package):
    raise RuntimeError(f"Excel and Word support needs the '{package}' package - run update_joel to install it.")


def _path(name, kinds):
    import files
    found = files.find(name)
    found = [p for p in found if p.suffix.lower() in kinds]
    if not found:
        raise FileNotFoundError(f"I couldn't find a {'/'.join(kinds)} file matching '{name}'.")
    return found[0]


def _backup(path):
    BACKUPS.mkdir(parents=True, exist_ok=True)
    copy = BACKUPS / f"{datetime.datetime.now():%Y%m%d-%H%M%S}_{path.name}"
    shutil.copy2(path, copy)
    for old in sorted(BACKUPS.glob("*"))[:-60]:  # keep the latest 60
        try:
            old.unlink()
        except OSError:
            pass
    import files
    files._record("office", path=str(path), backup=str(copy))


def restore_backup(step):
    shutil.copy2(step["backup"], step["path"])
    return f"Undone: {Path(step['path']).name} is back to how it was."


def safe_value(value):
    """Numbers stay numbers; formulas are checked for anything that goes online."""
    if isinstance(value, (int, float)) or value is None:
        return value
    text = str(value)
    if text.startswith(("=", "+", "-", "@")) and NETWORK_FORMULA.search(text):
        raise ValueError("That formula reaches the internet or another file, so I won't write it.")
    if re.fullmatch(r"-?\d+(\.\d+)?", text.strip()):
        return float(text) if "." in text else int(text)
    return text


# ===================================================================================== EXCEL
def excel_read(name, sheet=None, cells=None, limit=60):
    try:
        import openpyxl
    except ImportError:
        _need("openpyxl")
    try:
        path = Path(name) if Path(name).is_file() else _path(name, {".xlsx", ".xlsm"})
        book = openpyxl.load_workbook(path, data_only=True, read_only=not cells)
        ws = book[sheet] if sheet and sheet in book.sheetnames else book.active
        if cells:
            data = ws[cells]
            rows = data if isinstance(data, tuple) and data and isinstance(data[0], tuple) else \
                (data,) if isinstance(data, tuple) else ((data,),)
        else:
            rows = ws.iter_rows(max_row=limit)
        lines = []
        for row in rows:
            values = ["" if c.value is None else str(c.value) for c in row]
            if any(values):
                lines.append(f"{row[0].row}: " + " | ".join(values))
            if len(lines) >= limit:
                break
        book.close()
    except (FileNotFoundError, KeyError, ValueError) as error:
        return str(error)
    other = [s for s in book.sheetnames if s != ws.title]
    return (f"{path.name}, sheet '{ws.title}'" + (f" (other sheets: {', '.join(other)})" if other else "") + ":\n"
            + ("\n".join(lines) if lines else "(empty)"))


def excel_create(name, rows=None, folder="Documents", sheet="Sheet1"):
    try:
        import openpyxl
        from openpyxl.styles import Font
    except ImportError:
        _need("openpyxl")
    import files
    target = files._folder(folder)
    if target is None:
        return "I can only create files in your Desktop, Documents or Downloads."
    filename = files._clean_name(name)
    if not filename.lower().endswith(".xlsx"):
        filename += ".xlsx"
    path = files._unique(target / filename)
    book = openpyxl.Workbook()
    ws = book.active
    ws.title = str(sheet)[:31]
    try:
        for r, row in enumerate(rows or [], 1):
            for c, value in enumerate(row if isinstance(row, list) else [row], 1):
                ws.cell(r, c, safe_value(value))
        if rows:
            for cell in ws[1]:
                cell.font = Font(bold=True)
    except ValueError as error:
        return str(error)
    book.save(path)
    files._record("create", path=str(path))
    return f"Created {path.name} in {target.name}" + (f" with {len(rows)} rows." if rows else ".")


def excel_edit(name, cell=None, value=None, sheet=None, bold=None, fill=None, append_row=None, number_format=None):
    """Set a cell, append a row, or format a cell/range (bold, fill colour '#ffff00', number format)."""
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill
    except ImportError:
        _need("openpyxl")
    try:
        path = _path(name, {".xlsx", ".xlsm"})
        book = openpyxl.load_workbook(path, keep_vba=path.suffix.lower() == ".xlsm")
        ws = book[sheet] if sheet and sheet in book.sheetnames else book.active
        done = []
        if append_row:
            ws.append([safe_value(v) for v in (append_row if isinstance(append_row, list) else [append_row])])
            done.append(f"added a row at {ws.max_row}")
        if cell:
            targets = ws[cell]
            targets = [c for row in (targets if isinstance(targets, tuple) else ((targets,),))
                       for c in (row if isinstance(row, tuple) else (row,))]
            for c in targets:
                if value is not None:
                    c.value = safe_value(value)
                if bold is not None:
                    c.font = Font(bold=bool(bold), italic=c.font.italic, size=c.font.size, color=c.font.color)
                if fill:
                    colour = str(fill).lstrip("#").upper()
                    if re.fullmatch(r"[0-9A-F]{6}", colour):
                        c.fill = PatternFill("solid", fgColor=colour)
                if number_format:
                    c.number_format = str(number_format)
            done.append(f"updated {cell}")
        if not done:
            return "Tell me which cell to change, or a row to add."
        _backup(path)
        book.save(path)
    except (FileNotFoundError, ValueError, KeyError) as error:
        return str(error)
    except PermissionError:
        return f"{path.name} is open in another program - close it there and ask again."
    return f"In {path.name}: " + " and ".join(done) + ". Say 'undo' to put it back."


# ====================================================================================== WORD
def word_read(name, limit=8000):
    try:
        import docx
    except ImportError:
        _need("python-docx")
    try:
        path = _path(name, {".docx"})
    except FileNotFoundError as error:
        return str(error)
    document = docx.Document(path)
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    text = "\n".join(parts)
    return f"{path.name}:\n" + (text if len(text) <= limit else text[:limit] + "\n... (cut off)")


def word_create(name, text="", folder="Documents", title=None):
    try:
        import docx
    except ImportError:
        _need("python-docx")
    import files
    target = files._folder(folder) if not Path(str(folder)).is_dir() else Path(folder)
    if target is None or not files.inside_allowed(target):
        return "I can only create files in your Desktop, Documents or Downloads."
    filename = files._clean_name(name)
    if not filename.lower().endswith(".docx"):
        filename += ".docx"
    path = files._unique(target / filename)
    document = docx.Document()
    if title:
        document.add_heading(str(title), level=1)
    for paragraph in str(text or "").split("\n"):
        if paragraph.startswith("# "):
            document.add_heading(paragraph[2:], level=1)
        elif paragraph.startswith("## "):
            document.add_heading(paragraph[3:], level=2)
        elif paragraph.startswith(("- ", "* ")):
            document.add_paragraph(paragraph[2:], style="List Bullet")
        else:
            document.add_paragraph(paragraph)
    document.save(path)
    files._record("create", path=str(path))
    return f"Created {path.name} in {target.name}."


def word_edit(name, append=None, heading=None, find=None, replace=None, bold=None, font_size=None):
    """Add text or a heading at the end, replace words, or make matching text bold / a size."""
    try:
        import docx
        from docx.shared import Pt
    except ImportError:
        _need("python-docx")
    try:
        path = _path(name, {".docx"})
    except FileNotFoundError as error:
        return str(error)
    document = docx.Document(path)
    done = []
    if find:
        count = 0
        for paragraph in document.paragraphs:
            for run in paragraph.runs:
                if find in run.text:
                    if replace is not None:
                        run.text = run.text.replace(find, str(replace))
                    if bold is not None:
                        run.bold = bool(bold)
                    if font_size:
                        run.font.size = Pt(float(font_size))
                    count += 1
        done.append(f"changed {count} place{'s' if count != 1 else ''}" if count else f"didn't find '{find}'")
    if heading:
        document.add_heading(str(heading), level=2)
        done.append("added a heading")
    if append:
        for paragraph in str(append).split("\n"):
            document.add_paragraph(paragraph)
        done.append("added text at the end")
    if not done:
        return "Tell me what to add or change."
    _backup(path)
    try:
        document.save(path)
    except PermissionError:
        return f"{path.name} is open in Word - close it there and ask again."
    return f"In {path.name}: " + ", ".join(done) + ". Say 'undo' to put it back."
