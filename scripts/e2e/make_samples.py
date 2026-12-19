"""Create one small sample file per format for scripts/e2e/run_cli.py."""
import sys, json, os
from pathlib import Path
d = Path(sys.argv[1]); d.mkdir(parents=True, exist_ok=True)
(d/"notes.md").write_text("# Notes\n\nRevenue grew 12%.\n")
(d/"data.json").write_text(json.dumps({"revenue": 12}))
(d/"arr.json").write_text("[1, 2, 3]")
(d/"app.py").write_text("def f():\n    return 1\n")
(d/"page.html").write_text("<html><head><title>t</title></head><body><p>hi</p></body></html>")
(d/"conf.yaml").write_text("a: 1\n")
(d/"rows.csv").write_text("a,b\n1,2\n")
import docx; doc = docx.Document(); doc.add_paragraph("Quarterly report"); doc.save(d/"report.docx")
import openpyxl; wb = openpyxl.Workbook(); wb.active["A1"] = 1; wb.save(d/"sheet.xlsx")
import pptx; p = pptx.Presentation(); p.slides.add_slide(p.slide_layouts[5]); p.save(d/"deck.pptx")
from PIL import Image; Image.new("RGB", (8, 8), "red").save(d/"img.png"); Image.new("RGB", (8, 8), "blue").save(d/"photo.jpg")
from fpdf import FPDF; pdf = FPDF(); pdf.add_page(); pdf.set_font("Helvetica", size=12); pdf.cell(40, 10, "Hello"); pdf.output(str(d/"doc.pdf"))
print("samples:", sorted(p.name for p in d.iterdir()))
