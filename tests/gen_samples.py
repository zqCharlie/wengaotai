# -*- coding: utf-8 -*-
"""生成/刷新回归样稿。

样稿分两类：
  01–03 取工程里现成的示例（下行文、上行文、格式极乱）
  04–10 现场造边界稿：超长标题、带表格、带附件、无结构、四级标题、中英数字混排、空段与图片

用法：python gen_samples.py
"""
import os
import shutil

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, Cm

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "样稿")
SRC = os.path.join(os.path.dirname(HERE), "samples")

BODY = "仿宋"
TITLE = "宋体"


def _new():
    d = docx.Document()
    st = d.styles["Normal"]
    st.font.name = BODY
    st.font.size = Pt(12)          # 故意用五号，逼引擎归一化
    return d


def _p(d, text, size=12, font=BODY, bold=False, align=None, indent=True):
    p = d.add_paragraph()
    if align is not None:
        p.alignment = align
    if indent:
        p.paragraph_format.first_line_indent = Pt(size * 2)
    r = p.add_run(text)
    r.font.name = font
    r.font.size = Pt(size)
    r.bold = bold
    return p


def make_long_title():
    """04 超长标题：60 余字，跨两行，考验标题折行与居中"""
    d = _new()
    t = ("关于印发《关于进一步加强全市固定资产投资项目全生命周期管理服务工作的"
         "若干措施（试行）》和《配套实施细则》的通知")
    _p(d, t, size=18, font=TITLE, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    _p(d, "各区人民政府，市政府各部门、各直属机构：", indent=False)
    _p(d, "现将《关于进一步加强全市固定资产投资项目全生命周期管理服务工作的若干措施（试行）》"
          "印发给你们，请结合实际认真贯彻执行。")
    _p(d, "执行中遇到的问题，请径向市发展改革委反映。")
    _p(d, "深圳市人民政府办公厅", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    _p(d, "2026年12月14日", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    return d


def make_table():
    """05 带表格：表头 + 合并单元格 + 数字列"""
    d = _new()
    _p(d, "关于2026年重点项目推进情况的通报", size=18, font=TITLE, bold=True,
       align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    _p(d, "各部门：", indent=False)
    _p(d, "现将有关情况通报如下。")
    _p(d, "一、项目总体进展")
    _p(d, "截至11月底，全市重点项目完成投资情况见下表。")
    tb = d.add_table(rows=4, cols=4)
    tb.style = "Table Grid"
    head = ["序号", "项目名称", "年度投资（亿元）", "完成率"]
    for i, h in enumerate(head):
        cell = tb.cell(0, i)
        cell.text = ""
        r = cell.paragraphs[0].add_run(h)
        r.bold = True
        r.font.size = Pt(10.5)
    rows = [("1", "轨道交通三期", "128.5", "96.2%"),
            ("2", "人民医院改扩建", "36.0", "88.7%"),
            ("3", "智慧城市中枢", "12.4", "91.0%")]
    for ri, row in enumerate(rows, start=1):
        for ci, val in enumerate(row):
            c = tb.cell(ri, ci)
            c.text = ""
            r = c.paragraphs[0].add_run(val)
            r.font.size = Pt(10.5)
    _p(d, "二、存在问题")
    _p(d, "部分项目前期手续办理偏慢，需进一步压缩审批时限。")
    _p(d, "特此通报。")
    _p(d, "深圳市发展和改革委员会", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    _p(d, "2026年12月14日", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    return d


def make_attachment():
    """06 带附件：附件说明两行、正文多段、落款"""
    d = _new()
    _p(d, "关于开展2026年度公文格式自查工作的通知", size=18, font=TITLE, bold=True,
       align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    _p(d, "各处室、各所属单位：", indent=False)
    _p(d, "为进一步规范公文处理工作，提升机关运行效能，决定开展年度公文格式自查。")
    _p(d, "一、自查范围")
    _p(d, "2026年1月1日至11月30日期间印发的全部正式公文。")
    _p(d, "二、时间安排")
    _p(d, "请于12月20日前完成自查并报送台账。")
    _p(d, "附件：1.公文格式自查表", indent=False)
    _p(d, "2.整改落实情况表", indent=False)
    _p(d, "XX集团有限公司办公室", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    _p(d, "2026年12月14日", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    return d


def make_plain():
    """07 无结构纯文本：没有任何编号与层级线索"""
    d = _new()
    lines = [
        "关于近期工作安排的情况说明",
        "各位同事",
        "近期部门人员调整较大，为保证工作连续，现将有关事项说明如下。",
        "首先是资料交接，请各位于本周内完成手头资料的整理与移交。",
        "其次是进度对齐，每周五下班前把本周进展发到组内邮箱。",
        "第三是外部对接，涉及第三方的沟通请提前报备。",
        "如有疑问随时沟通。",
        "综合部",
        "2026年12月14日",
    ]
    for ln in lines:
        _p(d, ln, indent=(ln not in ("各位同事", "综合部", "2026年12月14日")))
    return d


def make_four_levels():
    """08 四级标题：一、（一）1.（1）混排 + 段落里的自动感编号"""
    d = _new()
    _p(d, "关于加强内部管理的实施意见", size=18, font=TITLE, bold=True,
       align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    _p(d, "各部门：", indent=False)
    _p(d, "一、总体要求")
    _p(d, "坚持问题导向，健全制度体系。")
    _p(d, "（一）明确责任")
    _p(d, "主要负责人为第一责任人。")
    _p(d, "1.建立台账")
    _p(d, "对现有制度逐项登记。")
    _p(d, "（1）登记内容")
    _p(d, "包括制度名称、发布文号、执行时间。")
    _p(d, "（2）登记时限")
    _p(d, "本月底前完成。")
    _p(d, "2.开展评估")
    _p(d, "每年至少评估一次。")
    _p(d, "（二）强化督导")
    _p(d, "纳入年度考核。")
    _p(d, "二、保障措施")
    _p(d, "加强培训与经费保障。")
    _p(d, "XX市财政局", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    _p(d, "2026年12月14日", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    return d


def make_mixed():
    """09 中英数字混排：半角标点、英文缩写、百分号、括号混用"""
    d = _new()
    _p(d, "关于2026年信息化项目验收情况的报告", size=18, font=TITLE, bold=True,
       align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    _p(d, "市数据局:", indent=False)
    _p(d, "2026年共验收项目17个,总投资2.35亿元,平均完成率97.8%。其中AI中台项目"
          "采用GPU集群(8卡),接口响应时间<200ms。")
    _p(d, "一、验收结论")
    _p(d, "17个项目全部通过验收,3个项目被评为优秀(A级)。")
    _p(d, "二、存在问题")
    _p(d, "部分系统与OA、ERP对接不畅,数据口径不一致。")
    _p(d, "XX市大数据管理中心", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    _p(d, "2026年12月14日", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    return d


def make_blank_image():
    """10 空段落与图片：连续空行 + 一张图 + 图文混排段"""
    from PIL import Image, ImageDraw
    d = _new()
    _p(d, "关于办公场所改造的请示", size=18, font=TITLE, bold=True,
       align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    _p(d, "市机关事务管理局：", indent=False)
    for _ in range(4):
        d.add_paragraph()
    _p(d, "现有办公区建于2008年，设施老化，拟进行局部改造。")
    png = os.path.join(OUT, "_tmp_plan.png")
    im = Image.new("RGB", (320, 160), "#F2F2F2")
    dr = ImageDraw.Draw(im)
    dr.rectangle([10, 10, 310, 150], outline="#999999")
    dr.text((20, 70), "PLAN", fill="#666666")
    im.save(png)
    d.add_picture(png, width=Cm(8))
    d.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    _p(d, "改造范围示意图")
    for _ in range(3):
        d.add_paragraph()
    _p(d, "妥否，请批示。")
    _p(d, "XX市统计局", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    _p(d, "2026年12月14日", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    return d


def make_note_attach():
    """11 带附注与附件正文：日期下方一句圆括号附注 + 附件另起一页 + 附件标题"""
    d = _new()
    _p(d, "关于印发《公文格式自查工作方案》的通知", size=18, font=TITLE, bold=True,
       align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    _p(d, "各处室、各所属单位：", indent=False)
    _p(d, "为落实公文格式标准化要求，现将《公文格式自查工作方案》印发给你们，请认真执行。")
    _p(d, "一、自查重点")
    _p(d, "版头、主体、版记三段要素是否齐全，字体字号是否统一。")
    _p(d, "二、报送要求")
    _p(d, "请于12月25日前报送自查台账。")
    _p(d, "附件：公文格式自查工作方案", indent=False)
    _p(d, "XX集团有限公司办公室", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    _p(d, "2026年12月14日", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    _p(d, "（此件公开发布）", indent=False)
    _p(d, "附件", indent=False)
    _p(d, "公文格式自查工作方案", size=18, font=TITLE, bold=True,
       align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    _p(d, "一、工作目标")
    _p(d, "用一个月时间完成全系统公文格式自查，问题整改率不低于 95%。")
    _p(d, "二、组织分工")
    _p(d, "由办公室牵头，各处室指定一名联络员。")
    return d


def make_wenhao_bracket():
    """12 方括号文号：原文把年份写成半角方括号，用来验「六角括号」部件"""
    d = _new()
    _p(d, "深府[2026]18号", indent=False, align=WD_ALIGN_PARAGRAPH.CENTER)
    _p(d, "关于开展公文格式专项检查的通知", size=18, font=TITLE, bold=True,
       align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    _p(d, "各部门、各单位：", indent=False)
    _p(d, "为进一步规范公文处理工作，现就专项检查有关事项通知如下。")
    _p(d, "一、检查范围")
    _p(d, "2026 年以来印发的各类通知、通报、请示。")
    _p(d, "附件[1]所列表格请一并填报。")
    _p(d, "XX市人民政府办公室", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    _p(d, "2026年12月15日", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    return d


def make_qingshi():
    """13 请示：上行文，单一主送、分级标题、「以上请示」收尾、末段圆括号附注"""
    d = _new()
    _p(d, "关于申请追加2026年度信息化建设经费的请示", size=18, font=TITLE, bold=True,
       align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    _p(d, "市财政局：", indent=False)
    _p(d, "根据《××市政务信息化建设三年行动方案》部署，我局2026年度信息化建设任务"
          "较年初计划有所增加，现申请追加专项经费。")
    _p(d, "一、追加理由")
    _p(d, "（一）系统上线时间提前")
    _p(d, "市一体化政务服务平台要求各区各部门于三季度前完成对接，原计划四季度实施。")
    _p(d, "（二）安全等保测评范围扩大")
    _p(d, "新增3个业务系统须在年内完成三级等保测评。")
    _p(d, "二、经费需求")
    _p(d, "共需追加经费286万元，其中平台对接168万元，等保测评118万元。")
    _p(d, "以上请示，妥否，请批示。")
    _p(d, "××市统计局", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    _p(d, "2026年12月14日", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    _p(d, "（联系人：王××，电话：0755-8812××××）", indent=False)
    return d


def make_han():
    """14 函：平行文，商请事项，正文以「请予支持」收尾，无签发人"""
    d = _new()
    _p(d, "关于商请提供2026年度就业统计基础数据的函", size=18, font=TITLE, bold=True,
       align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    _p(d, "市人力资源和社会保障局：", indent=False)
    _p(d, "为编制2027年度统计年鉴，我局需使用2026年度就业统计基础数据，"
          "现商请贵局协助提供。")
    _p(d, "一、数据范围")
    _p(d, "城镇新增就业人数、城镇登记失业率、分行业从业人员数，按月汇总。")
    _p(d, "二、报送方式")
    _p(d, "请于2026年12月31日前通过市政务数据共享平台推送，格式为Excel。")
    _p(d, "请予支持为盼。")
    _p(d, "××市统计局办公室", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    _p(d, "2026年12月14日", indent=False, align=WD_ALIGN_PARAGRAPH.RIGHT)
    return d


def make_jiyao():
    """15 纪要：无主送、无发文机关署名、无成文日期，末尾是出席/请假/列席名单"""
    d = _new()
    _p(d, "××市统计工作会议纪要", size=18, font=TITLE, bold=True,
       align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    _p(d, "2026年12月12日下午，市统计局召开统计工作会议，研究部署年报工作。"
          "现将会议议定事项纪要如下。")
    _p(d, "一、关于年报时间安排")
    _p(d, "各专业年报于2027年1月10日前完成初审，1月20日前完成汇总上报。")
    _p(d, "二、关于数据质量")
    _p(d, "（一）落实审核责任")
    _p(d, "各专业负责人对本专业数据质量负总责，实行「谁审核、谁签字、谁负责」。")
    _p(d, "（二）加强比对核验")
    _p(d, "与税务、市场监管部门数据逐季比对，差异超过5%的须书面说明。")
    _p(d, "三、关于人员保障")
    _p(d, "年报期间各专业原则上不安排外出，确有需要的报分管领导审批。")
    _p(d, "出席：李××、张××、王××、陈××", indent=False)
    _p(d, "请假：赵××（出差）", indent=False)
    _p(d, "列席：周××、吴××", indent=False)
    _p(d, "分送：局领导，各处室，各区统计局。", indent=False)
    return d


def main():
    os.makedirs(OUT, exist_ok=True)
    copies = [("示例-下行文.docx", "01-下行文.docx"),
              ("示例-上行文.docx", "02-上行文.docx"),
              ("示例-格式混乱.docx", "03-格式混乱.docx")]
    for src, dst in copies:
        sp = os.path.join(SRC, src)
        if os.path.exists(sp):
            shutil.copyfile(sp, os.path.join(OUT, dst))

    makers = [(make_long_title, "04-超长标题.docx"),
              (make_table, "05-带表格.docx"),
              (make_attachment, "06-带附件.docx"),
              (make_plain, "07-无结构纯文本.docx"),
              (make_four_levels, "08-四级标题.docx"),
              (make_mixed, "09-中英数字混排.docx"),
              (make_blank_image, "10-空段落与图片.docx"),
              (make_note_attach, "11-带附注与附件正文.docx"),
              (make_wenhao_bracket, "12-方括号文号.docx"),
              (make_qingshi, "13-请示.docx"),
              (make_han, "14-函.docx"),
              (make_jiyao, "15-纪要.docx")]
    for fn, name in makers:
        d = fn()
        d.save(os.path.join(OUT, name))
        print("生成", name)
    tmp = os.path.join(OUT, "_tmp_plan.png")
    if os.path.exists(tmp):
        os.remove(tmp)
    print("样稿目录：", OUT)
    for f in sorted(os.listdir(OUT)):
        print("  ", f, os.path.getsize(os.path.join(OUT, f)), "B")


if __name__ == "__main__":
    main()
