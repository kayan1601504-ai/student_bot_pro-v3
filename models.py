"""هياكل البيانات المشتركة بين البحث وبناء الملفات."""
import json
from dataclasses import asdict, dataclass, field


@dataclass
class ProjectSpec:
    subject: str
    topic: str
    package: str = "basic"
    names: str = ""
    lang: str = "ar"  # لغة البحث
    theme: str = "navy"  # ألوان الملفات


@dataclass
class Source:
    title: str
    url: str


@dataclass
class Section:
    title: str
    body: str


@dataclass
class QA:
    q: str
    a: str


@dataclass
class Slide:
    title: str
    bullets: list[str]
    notes: str = ""


@dataclass
class PosterBlock:
    heading: str
    text: str


@dataclass
class Poster:
    title: str
    subtitle: str
    blocks: list[PosterBlock]


@dataclass
class ResearchResult:
    title: str
    sections: list[Section]
    sources: list[Source] = field(default_factory=list)
    qa: list[QA] = field(default_factory=list)
    slides: list[Slide] = field(default_factory=list)
    script: str = ""
    poster: Poster | None = None


def result_to_json(res: "ResearchResult") -> str:
    return json.dumps(asdict(res), ensure_ascii=False)


def result_from_json(text: str) -> "ResearchResult":
    """بيرجّع ResearchResult من JSON المحفوظ. بيرمي ValueError/KeyError لو الملف بايظ."""
    d = json.loads(text)
    poster = d.get("poster")
    return ResearchResult(
        title=d["title"],
        sections=[Section(**x) for x in d["sections"]],
        sources=[Source(**x) for x in d.get("sources", [])],
        qa=[QA(**x) for x in d.get("qa", [])],
        slides=[Slide(**x) for x in d.get("slides", [])],
        script=d.get("script", ""),
        poster=Poster(poster["title"], poster["subtitle"], [PosterBlock(**b) for b in poster["blocks"]]) if poster else None,
    )
