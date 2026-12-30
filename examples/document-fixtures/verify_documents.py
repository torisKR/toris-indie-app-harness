"""Independent checks of regenerated synthetic document examples. Requires openpyxl, python-docx, python-pptx, pypdf."""
from pathlib import Path
import argparse, json, math, hashlib, zipfile
from openpyxl import load_workbook
from docx import Document
from pptx import Presentation
from pypdf import PdfReader

NAMES = ["01_견적서_합성예시.xlsx", "02_월별손익_정산대사_합성예시.xlsx", "03_모바일게임_제작제안서_합성예시.docx", "04_사업계획_3슬라이드_합성예시.pptx", "05_사업운영_요약_합성예시.pdf", "06_production-contract_game.example.json", "07_production-contract_app.example.json"]
EXPECTED = [
    {"F8":1680000,"F9":2100000,"F10":1200000,"F11":800000,"F13":5780000,"F14":289000,"F15":5491000,"F16":549100,"F17":6040100,"F18":2416040,"F19":3624060,"F20":0},
    {"F8":6000000,"F9":160000,"F10":5840000,"F11":658500,"F12":5181500,"F13":2665000,"F14":2516500,"F15":2516500/5840000,"F18":0,"F19":5181500,"F20":5160000,"F21":21500,"F23":5160000,"F24":0,"F25":0,"C21":20000,"D21":30000,"E21":21500,"C24":0,"D24":0,"E24":0},
]
def verify(root: Path):
    report = {}
    for i, n in enumerate(NAMES):
        p = root/n
        assert p.is_file(), f"missing {p}"
        sha = hashlib.sha256(p.read_bytes()).hexdigest()
        entry = {"sha256":sha,"bytes":p.stat().st_size}
        if p.suffix in (".xlsx",".docx",".pptx"):
            with zipfile.ZipFile(p) as z:
                assert z.testzip() is None
            entry["zip_crc"]="pass"
        if p.suffix == ".xlsx":
            wb=load_workbook(p, data_only=False)
            cached=load_workbook(p, data_only=True)
            ws=wb.active; v=cached.active
            forms=sum(c.data_type=="f" for s in wb for row in s for c in row)
            for key,exp in EXPECTED[i].items():
                assert isinstance(v[key].value,(int,float)) and math.isclose(v[key].value,exp,rel_tol=1e-10,abs_tol=1e-8), (n,key,v[key].value,exp)
            for s in cached:
                assert not [(c.coordinate,c.value) for row in s for c in row if c.data_type=='e']
            entry.update(formulas=forms,independent_expected_checks=len(EXPECTED[i]))
        elif p.suffix == ".docx":
            doc=Document(p)
            assert "합성" in " ".join(x.text for x in doc.paragraphs)
            assert len(doc.tables)==2
            entry["native_tables"]=2
        elif p.suffix == ".pptx":
            d=Presentation(p)
            assert len(d.slides)==3
            assert all(s.has_notes_slide for s in d.slides)
            entry.update(slides=3,speaker_notes=True)
        elif p.suffix == ".pdf":
            d=PdfReader(p)
            assert len(d.pages)==1
            entry["pages"]=1
        else:
            d=json.loads(p.read_text()); assert d["synthetic"] is True
            assert d["verification"]["overall"]=="incomplete"
            assert all(a["sha256"] is None for a in d["assets"])
            assert d["verification"]["native_device"]["status"]=="not_run"
            if d["product"]["kind"]=="game":
                assert d["reward_qa"]["mode"]=="synthetic_only"
                cases=d["reward_qa"]["cases"]
                assert len(cases)==10
                results=[]
                for case in cases:
                    events,grants=case["events"],case["observed_grants"]
                    if grants is None or not any(e in events for e in ("closed","load_failed")):
                        outcome="incomplete"
                    else:
                        outcome="pass" if grants==int("earned" in events) else "fail"
                    assert outcome==case["expected_outcome"], case
                    results.append(outcome)
                assert [results.count(x) for x in ("pass","fail","incomplete")]==[6,3,1]
                entry["synthetic_reward_cases"]={"pass":6,"fail":3,"incomplete":1}
            else:
                assert d["reward_qa"]["mode"]=="not_applicable"
            entry["contract_expectations"]="pass"
        report[n]=entry
    return report
if __name__=="__main__":
    ap=argparse.ArgumentParser(); ap.add_argument("root",type=Path,nargs="?",default=Path(__file__).parent); args=ap.parse_args()
    print(json.dumps(verify(args.root),indent=2,ensure_ascii=False))
