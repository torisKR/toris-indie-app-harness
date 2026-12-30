"""Rebuild synthetic Korean documents and contract examples; no actual business data."""
import json, argparse
from pathlib import Path
from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont

def docx(out):
    d=Document(); sec=d.sections[0]; sec.page_width=Cm(21);sec.page_height=Cm(29.7)
    sec.top_margin=Cm(1.7);sec.bottom_margin=Cm(1.5);sec.left_margin=Cm(2);sec.right_margin=Cm(2)
    for s in ['Normal','Title','Heading 1']:
        st=d.styles[s];st.font.name='Noto Sans CJK KR';st.font.size=Pt(10 if s=='Normal' else 16 if s=='Title' else 12)
        st.font.color.rgb=RGBColor.from_string('223B50')
        st.element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'),'Noto Sans CJK KR')
        st.paragraph_format.space_after=Pt(5);st.paragraph_format.line_spacing=1.08
    for x in d.styles["Title"].element.xpath("./w:pPr/w:pBdr/w:bottom"):x.set(qn("w:val"),"nil")
    d.add_heading('모바일 게임 MVP 제작 제안서',0)
    d.add_paragraph('SYNTHETIC / 가상의 계약 및 검토용 합성 예시')
    d.add_heading('목표 및 범위',1)
    d.add_paragraph('가상의 퍼즐 게임 「별빛 정원」의 핵심 플레이, 첫 실행 안내, 접근성 및 오프라인 저장을 한 개의 MVP로 검증합니다. 실제 프로젝트, 고객사 및 거래 정보는 포함하지 않습니다.')
    def table(headers, rows):
        t=d.add_table(rows=1,cols=len(headers));t.style='Light Shading Accent 1'
        for c,v in zip(t.rows[0].cells,headers): c.text=v
        trpr=t.rows[0]._tr.get_or_add_trPr();trpr.append(OxmlElement('w:tblHeader'))
        for r in rows:
            for c,v in zip(t.add_row().cells,r):c.text=v
        for row in t.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    p.paragraph_format.space_after=Pt(3)
        return t
    table(['구간','산출물','인수 조건'],[
        ['1주','기획 및 화면 설계','핵심 루프와 화면 흐름 합의'],
        ['2–3주','핵심 기능, UI, 에셋 통합','단위 테스트와 원본 에셋 출처 기록'],
        ['4주','QA 및 인수인계','합성 광고 계약, 빌드/기기 검증 기록']])
    d.add_heading('비용 및 지급 가정',1)
    table(['구분','금액 (원)'],[['소계','5,780,000'],['할인 후 공급가','5,491,000'],['VAT 예시 (10%)','549,100'],['총계','6,040,100'],['계약금 / 잔금','2,416,040 / 3,624,060']])
    d.add_heading('검수 및 변경 관리',1)
    d.add_paragraph('원본 또는 권리 확인된 에셋만 사용합니다. 보상 테스트에서는 실제 광고 호출이나 구매 없이 중복·취소·오류를 재현합니다. 실제 기기 테스트, 스토어 심사, 배포는 별도 승인과 증빙이 필요합니다.')
    d.add_paragraph('본 문서는 제안 초안입니다. 일정, 금액, 세금, 외부 라이선스 및 추가 작업은 실제 계약 전 확인하며, 양 당사자 합의 없이는 확정하지 않습니다.')
    d.core_properties.title='모바일 게임 MVP 제작 제안서 (합성 예시)'
    d.core_properties.author='Synthetic example'
    # Avoid shipping the template's inherited preview image.
    for rid, rel in list(d.part.package.rels.items()):
        if rel.reltype.endswith('/metadata/thumbnail'):
            del d.part.package.rels[rid]
    d.save(out/'03_모바일게임_제작제안서_합성예시.docx')
def pdf(out):
    # Korean CID font is the packaged ReportLab Korean font; verify actual render on current viewer.
    pdfmetrics.registerFont(UnicodeCIDFont('HYSMyeongJo-Medium'))
    c=canvas.Canvas(str(out/'05_사업운영_요약_합성예시.pdf'),pagesize=A4)
    W,H=A4; c.setTitle('사업 운영 요약 - 합성 예시');c.setAuthor('Synthetic example')
    dark='#233B50'; teal='#336B87'; pale='#EAF2F6'
    def txt(x,y,t,size=11,color=dark):
        c.setFillColor(color);c.setFont('HYSMyeongJo-Medium',size);c.drawString(x,y,t)
    def rule(y):c.setStrokeColor('#A5BBC8');c.line(48,y,W-48,y)
    c.setFillColor(dark);c.rect(0,H-130,W,130,fill=1,stroke=0)
    txt(48,H-42,'SYNTHETIC / 검토용 예시',11,'#FFFFFF')
    txt(48,H-85,'인디 모바일 게임 사업 운영 요약',23,'#FFFFFF')
    txt(48,H-112,'2027년 1~3월 | 가상 프로젝트 별빛 정원',12,'#FFFFFF')
    txt(48,H-170,'01  세 가지 핵심 숫자',15)
    for i,(k,v) in enumerate([('순매출','5,840,000원'),('영업이익 예시','2,516,500원'),('기말 정산채권','21,500원')]):
        x=48+i*168;c.setFillColor(pale);c.roundRect(x,H-252,158,65,7,fill=1,stroke=0)
        txt(x+9,H-207,k,10);txt(x+9,H-232,v,15,teal)
    txt(48,H-288,'02  비용 및 정산 대사',15);rule(H-301)
    for i,(a,b) in enumerate([('총판매액 및 환불','6,000,000원 / 160,000원'),('플랫폼 수수료','658,500원'),('정산 발생액 / 현금 입금','5,181,500원 / 5,160,000원'),('별도 운영비','2,665,000원'),('현금 및 채권 대사 차액','0원 (가상 독립 자료 대사)')]):
        y=H-326-i*25;txt(48,y,a,11);txt(306,y,b,11)
    rule(H-447)
    txt(48,H-482,'03  실행 및 출시 검수',15)
    for i,t in enumerate(['핵심 플레이와 첫 실행 흐름의 수용 테스트를 기록합니다.',
         '에셋 권리 확인, 해시, 크기, 프레임 및 성능을 검사합니다.',
         '실제 광고 없이 합성 보상 이벤트로 중복 지급을 확인합니다.',
         '기기 / 스토어 검증 미수행은 불완전 상태로 남깁니다.']):
        txt(48,H-509-i*23,'- '+t,11)
    rule(135);txt(48,111,'가상 데이터만 사용했습니다. 신고용 장부나 세무 자문이 아닙니다.',10)
    txt(48,92,'판매액, 플랫폼 정산, 입금 및 과세 기준은 실제 자료에서 별도 확인합니다.',10)
    txt(48,48,'검토용 초안',10,teal);c.showPage();c.save()
def contract(kind):
    game=kind=='game'
    cases=[
      ('complete_once',['shown','earned','closed'],1,'pass'),('reward_before_close',['shown','earned','closed'],1,'pass'),
      ('reward_after_close',['shown','closed','earned'],1,'pass'),('cancel',['shown','closed'],0,'pass'),
      ('load_fail',['load_failed'],0,'pass'),('duplicate_callback',['shown','earned','earned','closed'],1,'pass'),
      ('bad_double_credit',['shown','earned','earned','closed'],2,'fail'),('bad_cancel_credit',['shown','closed'],1,'fail'),
      ('bad_earned_missing_credit',['shown','earned','closed'],0,'fail'),('no_terminal_evidence',['shown'],None,'incomplete')]
    return {
      "schema_version":1,"synthetic":True,
      "product":{"id":"example.starlight_garden" if game else "example.daily_notes","kind":kind,"name":"별빛 정원" if game else "하루 메모","stack":"godot" if game else "react-native","targets":["android","ios"],"locales":["ko","en"]},
      "design_brief":{"target_user":"가상의 캐주얼 퍼즐 이용자" if game else "가상의 오프라인 메모 이용자","problem":"짧은 시간에 쉬운 플레이" if game else "인터넷 없이 빠른 메모 작성","primary_journey":["onboard","play","resume"] if game else ["onboard","create","save","restore"],"acceptance":["first-run flow","offline recovery","contrast and text scaling","no crash on invalid input"],"non_goals":["production SDK calls","live payments","store upload"]},
      "assets":[{"id":"synthetic-placeholder","path":"assets/placeholder.png","provenance":{"kind":"original_planned","rights_verified":False,"license":None,"source":None},"sha256":None,"expected":{"width":64,"height":64,"format":"PNG","frames":4 if game else 1,"transparent":True},"status":"not_created"}],
      "reward_qa":{"mode":"synthetic_only" if game else "not_applicable","live_ads":False,"reward_unit":"test_coin" if game else None,"idempotency_key":"synthetic_transaction_id" if game else None,
        "cases":[{"case_id":a,"events":ev,"observed_grants":n,"expected_outcome":status,"note":"fixture expectation, not device QA"} for a,ev,n,status in cases] if game else []},
      "verification":{"overall":"incomplete","artifact_identity":{"status":"not_run","sha256":None},"lint":{"status":"not_run","evidence":None},"unit_tests":{"status":"not_run","evidence":None},"native_build":{"status":"not_run","evidence":None},"native_device":{"status":"not_run","evidence":None},"store_submission":{"status":"not_run","evidence":None},"reviewer":None},
      "gate":{"pass":0,"fail":1,"incomplete":2,"unknown_rights":"incomplete","missing_evidence":"incomplete"}}
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('out',type=Path,nargs='?',default=Path(__file__).parent);o=ap.parse_args().out;o.mkdir(parents=True,exist_ok=True)
    docx(o);pdf(o)
    for n,k in [(6,'game'),(7,'app')]:
        (o/f'{n:02d}_production-contract_{k}.example.json').write_text(json.dumps(contract(k),ensure_ascii=False,indent=2)+'\n')
