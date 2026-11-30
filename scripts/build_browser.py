#!/usr/bin/env python3
"""Assemble the single-file browser app.

    python build_browser.py            # writes ../index.html (the GitHub Pages app)
    python build_browser.py out.html --data 자료.xlsx   # app that opens with this workbook
    python build_browser.py out.html --fragment        # body only, for claude.ai Artifacts

Inlines browser/src/{app.css, engine.js, charts.js, app.js}, the IntCal20 and
Marine20 curves and the synthetic example workbook into one HTML file that
works offline (except SheetJS, loaded from cdnjs for Excel reading/writing).
"""

from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "browser", "src")
sys.path.insert(0, HERE)

SHEETJS = "https://cdnjs.cloudflare.com/ajax/libs/xlsx/0.18.5/xlsx.full.min.js"
SITE_URL = "https://rlawlsdn2456.github.io/dietmix/"
DESCRIPTION = ("dietmix: 안정동위원소(δ13C·δ15N·δ34S) 자료로 식단 기여도를 추정하는 베이지안 혼합모형(MixSIAR 구조). "
               "회원가입 없이 브라우저에서 무료로 쓰며 자료는 외부로 전송되지 않습니다. MIT 라이선스.")
HEAD_META = (f'<meta name="description" content="{DESCRIPTION}">\n'
             '<meta property="og:type" content="website">\n'
             '<meta property="og:title" content="dietmix — 동위원소 식단 기여도 분석">\n'
             f'<meta property="og:description" content="{DESCRIPTION}">\n'
             f'<meta property="og:url" content="{SITE_URL}">\n'
             f'<meta property="og:image" content="{SITE_URL}docs/qr-dietmix.png">\n'
             f'<link rel="canonical" href="{SITE_URL}">\n')


def curve_text(name: str) -> str:
    rows = []
    with open(os.path.join(HERE, "dietmix", "data", f"{name}.14c"), encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("#") or not line.strip():
                continue
            p = line.split(",")
            rows.append(f"{int(float(p[0]))},{int(float(p[1]))},{int(float(p[2]))}")
    return ";".join(rows)


def workbook_sheets(path: str) -> dict:
    """Workbook -> {sheet: [row dict]} with the same shape SheetJS produces."""
    from openpyxl import load_workbook
    wb = load_workbook(path, data_only=True)
    out = {}
    for ws in wb.worksheets:
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            out[ws.title] = []
            continue
        head = [str(h) if h is not None else f"__EMPTY_{i}" for i, h in enumerate(rows[0])]
        recs = []
        for r in rows[1:]:
            if all(v is None or str(v).strip() == "" for v in r):
                continue
            recs.append({h: ("" if v is None else v) for h, v in zip(head, r)})
        out[ws.title] = recs
    return out


def template_aoa(path: str) -> dict:
    """Template workbook -> {sheet: array of arrays} (keeps header-only sheets)."""
    from openpyxl import load_workbook
    wb = load_workbook(path)
    return {ws.title: [["" if v is None else v for v in r] for r in ws.iter_rows(values_only=True)] for ws in wb.worksheets}


def input_sheets(path: str) -> dict:
    """User workbook (.xlsx) or CSV -> sheets in the app's row-dict shape."""
    if path.lower().endswith((".csv", ".tsv", ".txt")):
        import csv
        with open(path, encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh, delimiter="\t" if path.lower().endswith(".tsv") else ","))
        return {"시료": rows}
    return workbook_sheets(path)


def data_js(data_path: str = None) -> str:
    example = workbook_sheets(os.path.join(ROOT, "assets", "diet_mixing_example.xlsx"))
    template = template_aoa(os.path.join(ROOT, "assets", "diet_mixing_template.xlsx"))
    payload = {
        "curves": {"intcal20": curve_text("intcal20"), "marine20": curve_text("marine20")},
        "example": example, "template": template,
    }
    with open(os.path.join(HERE, "dietmix", "data", "basemap_neasia.json"), encoding="utf-8") as fh:
        payload["basemap"] = json.load(fh)
    if data_path:
        payload["initial"] = {"name": os.path.basename(data_path), "sheets": input_sheets(data_path)}
    return "window.DIETMIX_DATA = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str) + ";"


def build(out_path: str = None, fragment: bool = False, data_path: str = None) -> str:
    """fragment=True writes body content only (claude.ai Artifact publishing adds the skeleton)."""
    out_path = out_path or os.path.join(ROOT, "index.html")
    def read(name):
        with open(os.path.join(SRC, name), encoding="utf-8") as fh:
            return fh.read()

    html = read("index.template.html")
    engine = read("engine.js")
    html = (html.replace("/*__CSS__*/", read("app.css"))
            .replace("__SHEETJS__", SHEETJS)
            .replace("/*__DATA__*/", data_js(data_path).replace("</", "<\\/"))
            .replace("/*__ENGINE__*/", engine)
            .replace("/*__ENGINE_SRC__*/", engine.replace("</script", "<\\/script"))
            .replace("/*__CHARTS__*/", read("charts.js"))
            .replace("/*__APP__*/", read("app.js")))
    if not fragment:
        cut = html.index("<header")  # title, fonts, styles and SheetJS belong in <head>
        html = ("<!doctype html>\n<html lang=\"ko\">\n<head>\n<meta charset=\"utf-8\">\n"
                "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1, viewport-fit=cover\">\n"
                + HEAD_META + html[:cut] + "</head>\n<body>\n" + html[cut:] + "\n</body>\n</html>\n")
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(html)
    return out_path


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", nargs="?", default=None)
    ap.add_argument("--fragment", action="store_true", help="body only (claude.ai Artifact publishing)")
    ap.add_argument("--data", default=None, help="workbook the app opens with instead of the example")
    a = ap.parse_args()
    print(build(a.out, fragment=a.fragment, data_path=a.data))
