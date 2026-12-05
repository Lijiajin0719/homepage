"""一次性迁移：content.json v1 + js/i18n.js → content.json v2。

英文优先复用 js/i18n.js 里已有的译文；中文以 content.json 为准。
运行前会先把 v1 备份为 content.v1.json。

迁移不可重跑：content.v1.json 已存在（说明已迁移过）或 js/i18n.js 已不存在时，
脚本直接拒绝运行并说明原因，避免用 v1 备份覆写 content.json、丢弃其后的手工编辑。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sitekit.content import CJK_RE, validate  # noqa: E402

# ---------- 徽章中英对照（i18n.js 未覆盖的部分在此补齐） ----------
BADGE_EN = {
    "中科院一区Top": "CAS Q1 Top",
    "中科院一区": "CAS Q1",
    "中科院二区": "CAS Q2",
    "中科院二区Top": "CAS Q2 Top",
    "JCR Q1": "JCR Q1",
    "口头汇报": "Oral Presentation",
    "IF=10": "IF=10",
    "IF=5.6": "IF=5.6",
    "IF=6.1": "IF=6.1",
    "IF=6.8": "IF=6.8",
    "IEEE UFFC-JS 2024": "IEEE UFFC-JS 2024",
    "IEEE IUS 2025": "IEEE IUS 2025",
    "Student Travel Grant": "Student Travel Grant",
    "Major Revision": "Major Revision",
    "中科院一区Top · JCR Q1": "CAS Q1 Top · JCR Q1",
    "中科院一区 · IF 6.8": "CAS Q1 · IF 6.8",
    "中科院二区 · JCR Q1": "CAS Q2 · JCR Q1",
    "中科院二区Top · JCR Q1": "CAS Q2 Top · JCR Q1",
    "共一作者 (W. Sun†, J. Li†)": "Co-first authors (W. Sun†, J. Li†)",
    "博士研究计划": "PhD Research Plan",
    "光声成像": "Photoacoustic Imaging",
    "物理先验约束": "Physics-Informed Constraint",
    "深度学习去噪": "Deep Learning Denoising",
    "发明专利 ZL202510901918.1": "Invention Patent ZL202510901918.1",
    "软著×3": "Software Copyrights ×3",
    "国赛一等奖 (2025)": "National First Prize (2025)",
    "国赛二等奖 (2024)": "National Second Prize (2024)",
    "BME2025 口头汇报": "BME2025 Oral Presentation",
    "Mamba · 状态空间模型": "Mamba · State Space Model",
    "单角度平面波重建": "Single-Angle Plane Wave",
    "双路径自适应融合": "Dual-Path Adaptive Fusion",
    "域自适应": "Domain Adaptation",
    "Laser & Photonics Reviews 2025 · IF=10": "Laser & Photonics Reviews 2025 · IF=10",
    "Advanced Intelligent Systems 2026 · IF 6.1": "Advanced Intelligent Systems 2026 · IF 6.1",
    "Measurement 2026 · IF=5.6": "Measurement 2026 · IF=5.6",
    "IEEE JBHI · Major Revision": "IEEE JBHI · Major Revision",
}

LABEL_EN = {
    "背景：": "Background:",
    "数据集：": "Dataset:",
    "方法：": "Method:",
    "应用落地：": "Application:",
    "结果：": "Results:",
    "痛点一：": "Challenge 1:",
    "痛点二：": "Challenge 2:",
    "解决方案：": "Solution:",
    "预期贡献：": "Expected Contribution:",
}

# research 条目 → i18n.js 键前缀（按内容匹配，不按下标）
RESEARCH_I18N = {
    "WM-FPM": "research.wmfp",
    "MTCA-Net": "research.mtca",
    "HOPE-Net": "research.hope",
    "U2-Net": "research.u2net",
    "DP-HAFNet": "research.dphaf",
    "LADA Net": "research.lada",
    "融合物理先验知识": "research.photo",
}

# research 段落标签 → i18n 键后缀
PARA_SUFFIX = {
    "背景：": "background", "数据集：": "dataset", "方法：": "method",
    "应用落地：": "deploy", "结果：": "result", "痛点一：": "pain1",
    "痛点二：": "pain2", "解决方案：": "solution", "预期贡献：": "contribution",
}

RESEARCH_IDS = {
    "WM-FPM": "wmfp", "MTCA-Net": "mtca", "HOPE-Net": "hope",
    "U2-Net": "u2net", "DP-HAFNet": "dphaf", "LADA Net": "lada",
    "融合物理先验知识": "photo",
}

PUB_IDS = ["lpor2025", "mtca2025", "dphaf2026", "u2net2024", "lada2025", "ulm2025", "hope2026"]

NEWS_EN = {
    "被南京大学计算机学院电子信息专业拟录取为博士研究生":
        "Admitted as a PhD candidate in Electronic Information, School of Computer Science, Nanjing University",
    "DP-HAFNet论文已被Measurement (中科院二区Top, IF=5.6) 接收": None,   # 用 i18n home.news.item1
    "MTCA-Net论文被Advanced Intelligent Systems (IF=6.1, 中科院二区) 接收": None,
    "HOPE-Net论文投稿至IEEE JBHI (中科院一区, IF=6.8)，审稿中": None,
    "获第十届全国大学生生物医学工程创新设计竞赛国赛一等奖": None,
}
NEWS_I18N = ["home.news.item1", "home.news.item2", "home.news.item3", "home.news.item4"]

# news 中文原文 → (i18n 键, v1 home.news_en 下标)。
# 已逐条核对：i18n.zh[键] 与 v1 的 zh 完全一致，且 i18n.en[键] 与 v1 的 news_en[下标] 完全一致，
# 因此两条来源等价；此处按语义显式映射，不按数组下标盲配。
NEWS_MAP = {
    "DP-HAFNet论文已被Measurement (中科院二区Top, IF=5.6) 接收": ("home.news.item1", 0),
    "MTCA-Net论文被Advanced Intelligent Systems (IF=6.1, 中科院二区) 接收": ("home.news.item2", 1),
    "HOPE-Net论文投稿至IEEE JBHI (中科院一区, IF=6.8)，审稿中": ("home.news.item3", 2),
    "获第十届全国大学生生物医学工程创新设计竞赛国赛一等奖": ("home.news.item4", 3),
}

YEAR_RE = re.compile(r"(20\d{2})")

# journal 字段里没有年份的论文，按 venue 与上下文判定（validate() 要求 year 为整数）。
# hope2026 = HOPE-Net，2026-05 提交至 IEEE JBHI、目前 Major Revision，投稿年份为 2026。
YEAR_FALLBACK = {"hope2026": 2026}

# 简报的前缀过滤覆盖不到的 ui 键（模板会引用），在此显式补入。
# `about.basic` 是精确键（不是 `about.basic.` 前缀）：同前缀下的
# `about.basic.hometown/ethnicity/status` 已被裁定删除（未被模板引用且数据有误），
# 因此不能再用前缀过滤生成它们。
UI_EXTRA_KEYS = ("achieve.competition", "achieve.patent", "achieve.software",
                 "achieve.conference", "achieve.patent.number", "achieve.soft.reg_label",
                 "about.basic")

# 后续模板会用到的 ui 键，迁移后必须全部存在
REQUIRED_UI_KEYS = (
    "nav.home", "nav.publications", "nav.research", "nav.achievements", "nav.about",
    "lang.switch", "footer.text", "pub.title",
    "pub.filter.all", "pub.filter.published", "pub.filter.conference", "pub.filter.revision",
    "research.title", "research.subtitle", "achieve.title", "achieve.competition",
    "achieve.patent", "achieve.software", "achieve.conference", "achieve.patent.number",
    "achieve.soft.reg_label", "achieve.comp.gold", "achieve.comp.silver",
    "achieve.soft.count", "cv.download",
    "home.intro.title", "home.research.title", "home.news.title",
    "about.title", "about.education", "about.research", "about.funding", "about.contact",
)


def dump_i18n() -> dict:
    """用 node 把 js/i18n.js 里的 i18n 对象导出为 JSON。"""
    script = (
        "const fs=require('fs');"
        "const src=fs.readFileSync(process.argv[1],'utf8');"
        "const start=src.indexOf('const i18n = ')+'const i18n = '.length;"
        "const end=src.indexOf('\\n};',start)+2;"
        "const obj=eval('('+src.slice(start,end)+')');"
        "process.stdout.write(JSON.stringify(obj));"
    )
    out = subprocess.run(
        ["node", "-e", script, str(ROOT / "js" / "i18n.js")],
        check=True, capture_output=True, text=True, encoding="utf-8",
    )
    return json.loads(out.stdout)


def bi(zh: str, en: str) -> dict:
    return {"zh": zh or "", "en": en or ""}


def badge(text_zh: str, cls: str, en_hint: str = "") -> dict:
    tone = cls.replace("badge-", "") if cls.startswith("badge-") else "gray"
    return {"tone": tone, "text": bi(text_zh, en_hint or BADGE_EN.get(text_zh, ""))}


def has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text or ""))


def main() -> None:
    v1_path = ROOT / "content.json"
    backup = ROOT / "content.v1.json"
    i18n_path = ROOT / "js" / "i18n.js"

    # 守卫 1：迁移是一次性的。content.v1.json 存在说明 v1 → v2 已经跑过，
    # 再跑会用 v1 备份重新生成并整体覆写 content.json，静默丢弃其后的所有手工编辑。
    if backup.exists():
        raise SystemExit(
            f"拒绝运行：{backup} 已存在，迁移是一次性的。\n"
            f"重跑会用 v1 备份重新生成并覆写 {v1_path}，丢弃其后的手工编辑。\n"
            "如需增删 ui 键或改数据，请直接编辑 content.json。"
        )
    # 守卫 2：英文译文来自 js/i18n.js；该文件被删除后脚本无法工作。
    if not i18n_path.exists():
        raise SystemExit(
            f"拒绝运行：{i18n_path} 不存在，脚本需要从它读取英文译文。\n"
            "迁移已过期，请直接编辑 content.json。"
        )

    shutil.copy2(v1_path, backup)

    v1 = json.loads(backup.read_text(encoding="utf-8"))
    i18n = dump_i18n()
    en = i18n["en"]

    home = v1["home"]
    profile = {
        "name": bi(home["name"], home["name_en"]),
        "title": bi(home["title"], home["title_en"].replace("PhD. Candidate", "PhD Candidate")),
        "affiliation": bi("南京大学 计算机学院", "Nanjing University · School of Computer Science"),
        "avatar": home["avatar"],
        "statement": bi(
            "用深度学习解决光学与医学图像中的实时性与保真度难题。",
            "Using deep learning to solve real-time and fidelity bottlenecks in optical and medical imaging.",
        ),
        "email": home["contact"]["email"],
        "phone": home["contact"]["phone"],
        "basic": bi(
            f"{home['basic']['hometown']} · {home['basic']['age']}",
            f"{home['basic_en']['hometown_en']} · {home['basic_en']['age_en']}",
        ),
        "links": [
            {"id": "github", "label": "GitHub", "url": home["links"]["github"], "icon": "github"},
            {"id": "orcid", "label": "ORCID", "url": home["links"]["orcid"], "icon": "orcid"},
            {"id": "wos", "label": "Web of Science", "url": home["links"]["wos"], "icon": "wos"},
            {"id": "scopus", "label": "Scopus", "url": home["links"]["scopus"], "icon": "scopus"},
        ],
        "stats": [{"value": s["value"], "label": bi(s["label"], s["label_en"])} for s in home["stats"]],
    }

    education = [{
        "date": bi(e["date"], e["date_en"]),
        "school": bi(e["title"], e["title_en"]),
        "dept": bi(e["desc"], e["desc_en"]),
        "note": bi("", ""),
    } for e in home["education"]]

    if {key for key, _ in NEWS_MAP.values()} != set(NEWS_I18N):
        raise SystemExit("news 对齐失败：NEWS_MAP 与 NEWS_I18N 的键集合不一致")

    news = []
    for item in home["news"]:
        zh = item["zh"]
        en_text = NEWS_EN.get(zh)
        if en_text is None:
            key, idx = NEWS_MAP[zh]
            if i18n["zh"].get(key) != zh:
                raise SystemExit(f"news 对齐失败：{key} 的中文与 v1 不一致")
            en_text = home["news_en"][idx]
            if en.get(key) != en_text:
                raise SystemExit(f"news 对齐失败：{key} 的英文与 v1 news_en[{idx}] 不一致")
        news.append({"date": "", "text": bi(zh, en_text)})

    interests = [bi(z, e) for z, e in zip(home["tags"], home["tags_en"])]

    publications = []
    for i, pub in enumerate(v1["publications"]):
        year = None
        match = YEAR_RE.search(pub["journal"])
        if match:
            year = int(match.group(1))
        pid = PUB_IDS[i]
        if year is None:
            year = YEAR_FALLBACK.get(pid)
        publications.append({
            "id": pid,
            "year": year,
            "category": pub["category"],
            "title": bi("", pub["title"]),
            "authors": pub["authors"],
            "venue": bi(pub["journal"], pub["journal"]),
            "doi": "", "pdf": "", "code": "", "arxiv": "", "bibtex": "",
            "badges": [badge(b["zh"], b["class"], b.get("en", "")) for b in pub["badges"]],
        })

    research = []
    for item in v1["research"]:
        prefix = next((v for k, v in RESEARCH_I18N.items() if item["title"].startswith(k)), None)
        rid = next((v for k, v in RESEARCH_IDS.items() if item["title"].startswith(k)), f"res{len(research)}")
        paragraphs = []
        for para in item["paragraphs"]:
            suffix = PARA_SUFFIX.get(para["label"])
            en_text = en.get(f"{prefix}.{suffix}", "") if prefix and suffix else ""
            para_en = para.get("en", "") or ""
            if has_cjk(para_en):
                # v1 里 research[].paragraphs[].en 有两段只是 zh 的中文副本，不是译文
                para_en = ""
            paragraphs.append({"label": bi(para["label"], LABEL_EN.get(para["label"], "")),
                               "text": bi(para["zh"], para_en or en_text)})
        research.append({
            "id": rid,
            "section": item["section"],
            "section_title": bi(item["section_heading"], item.get("section_heading_en", "")),
            "title": bi(item["title"], en.get(f"{prefix}.title", "") if prefix else ""),
            "image": item.get("image") or "",
            "paragraphs": paragraphs,
            "badges": [badge(b["zh"], b["class"], "") for b in item["badges"]],
        })

    ach = v1["achievements"]
    competitions = (
        [{"level": "gold", "text": bi(c["zh"], en[f"achieve.comp.item{i+1}"])}
         for i, c in enumerate(ach["competitions"]["gold"])]
        + [{"level": "silver", "text": bi(c["zh"], en[f"achieve.comp.item{i+3}"])}
           for i, c in enumerate(ach["competitions"]["silver"])]
        + [{"level": "other", "text": bi(ach["competitions"]["others"]["zh"], en["achieve.comp.others"])}]
    )
    achievements = {
        "competitions": competitions,
        "patent": {
            "title": bi(ach["patent"]["title"], en["achieve.patent.desc"]),
            "number": ach["patent"]["number"],
            "inventors": bi(ach["patent"]["inventors"], en["achieve.patent.inventors"]),
        },
        "software": [{"name": bi(s["zh"], en[f"achieve.soft.item{i+1}"]), "number": s["number"]}
                     for i, s in enumerate(ach["software"])],
        "conference": {
            "desc": bi(ach["conference"]["description"], en["achieve.conf.desc"]),
            "report": bi(ach["conference"]["report"], en["achieve.conf.report"]),
            "extra": bi(ach["conference"]["extra"], en["achieve.conf.extra"]),
        },
    }

    ui_keys = {k: bi(v, i18n["en"].get(k, "")) for k, v in i18n["zh"].items()
               if k.startswith(("nav.", "footer.", "pub.filter.", "pub.title",
                                "research.title", "research.subtitle", "achieve.title",
                                "about.title", "about.education", "about.research",
                                "about.funding", "about.contact",
                                "home.intro.title", "home.research.title", "home.news.title",
                                "stat.", "lang.switch")) or k in UI_EXTRA_KEYS}

    missing_ui = [k for k in REQUIRED_UI_KEYS if k not in ui_keys]
    if missing_ui:
        raise SystemExit("ui 键缺失：\n" + "\n".join(missing_ui))

    content = {
        "site": {
            "url": "https://lijiajin0719.github.io/homepage/",
            "counter": {"provider": "goatcounter", "endpoint": "", "show_total": True},
        },
        "ui": ui_keys,
        "profile": profile,
        "education": education,
        "news": news,
        "interests": interests,
        "publications": publications,
        "research": research,
        "achievements": achievements,
        "funding": [bi("安徽省转化医学研究院科研基金", en["about.funding.item1"]),
                    bi("安徽省自然科学基金", en["about.funding.item2"]),
                    bi("法医遗传学公安部重点实验室开放课题", en["about.funding.item3"])],
        "opensource": [],
    }

    errors = validate(content)
    if errors:
        raise SystemExit("迁移结果未通过校验：\n" + "\n".join(errors))

    v1_path.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"迁移完成：{v1_path}")
    print(f"备份：{backup}")


if __name__ == "__main__":
    main()
