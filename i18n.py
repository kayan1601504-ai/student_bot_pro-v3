"""لغات البحث والعناوين الثابتة اللي بتتكتب جوه الملفات."""

LANGS = {"ar": "العربية", "en": "الإنجليزية", "fr": "الفرنسية", "de": "الألمانية", "it": "الإيطالية"}
LANG_BUTTONS = {"en": "🇬🇧 English", "fr": "🇫🇷 Français", "de": "🇩🇪 Deutsch", "it": "🇮🇹 Italiano"}
LOCALES = {"ar": "ar-EG", "en": "en-US", "fr": "fr-FR", "de": "de-DE", "it": "it-IT"}
FOREIGN_SUBJECTS = {"اللغة الأجنبية الأولى", "اللغة الأجنبية الثانية"}

_L = {
    "ar": dict(
        grade="الصف الثاني الثانوي — نظام البكالوريا المصرية", subject="مادة: {}", research="بحث",
        by="إعداد: {}", supervisor="إشراف: ..............................", year="العام الدراسي {}",
        school="المدرسة: ..............................", page="صفحة", page_of="من",
        key_idea="الفكرة الأساسية", agenda="محتوى العرض",
        toc="فهرس المحتويات", refs="المراجع", capsule="كبسولة المناقشة", q="س", script="سكريبت العرض الختامي",
        duration="مدة تقريبية 3 دقائق", thanks="شكراً لحسن استماعكم", questions="هل لديكم أي أسئلة؟",
        intro="مقدمة", conclusion="الخاتمة والتوصيات",
    ),
    "en": dict(
        grade="Second Year Secondary — Egyptian Baccalaureate", subject="Subject: {}", research="Research Project",
        by="Prepared by: {}", supervisor="Supervisor: ..............................", year="Academic year {}",
        school="School: ..............................", page="Page", page_of="of",
        key_idea="Key idea", agenda="Contents",
        toc="Table of Contents", refs="References", capsule="Discussion Capsule", q="Q", script="Presentation Script",
        duration="about 3 minutes", thanks="Thank you for listening", questions="Any questions?",
        intro="Introduction", conclusion="Conclusion and Recommendations",
        default_sections=["Introduction", "Key Concepts", "Background", "Main Ideas", "Applications and Examples",
                          "Benefits and Challenges", "Conclusion and Recommendations"],
    ),
    "fr": dict(
        grade="Deuxième année secondaire — Baccalauréat égyptien", subject="Matière : {}", research="Projet de recherche",
        by="Réalisé par : {}", supervisor="Encadré par : ..............................", year="Année scolaire {}",
        school="Établissement : ..............................", page="Page", page_of="sur",
        key_idea="Idée clé", agenda="Sommaire",
        toc="Sommaire", refs="Références", capsule="Préparation à la soutenance", q="Q", script="Texte de la présentation",
        duration="environ 3 minutes", thanks="Merci de votre attention", questions="Avez-vous des questions ?",
        intro="Introduction", conclusion="Conclusion et recommandations",
        default_sections=["Introduction", "Notions clés", "Contexte", "Idées principales", "Applications et exemples",
                          "Avantages et défis", "Conclusion et recommandations"],
    ),
    "de": dict(
        grade="Zweites Sekundarschuljahr — Ägyptisches Bakkalaureat", subject="Fach: {}", research="Forschungsprojekt",
        by="Erstellt von: {}", supervisor="Betreuung: ..............................", year="Schuljahr {}",
        school="Schule: ..............................", page="Seite", page_of="von",
        key_idea="Kernaussage", agenda="Inhalt",
        toc="Inhaltsverzeichnis", refs="Quellen", capsule="Vorbereitung auf die Diskussion", q="F",
        script="Vortragstext", duration="etwa 3 Minuten", thanks="Vielen Dank für Ihre Aufmerksamkeit",
        questions="Haben Sie Fragen?", intro="Einleitung", conclusion="Fazit und Empfehlungen",
        default_sections=["Einleitung", "Grundbegriffe", "Hintergrund", "Hauptgedanken", "Anwendungen und Beispiele",
                          "Chancen und Herausforderungen", "Fazit und Empfehlungen"],
    ),
    "it": dict(
        grade="Secondo anno di scuola secondaria — Baccalaureato egiziano", subject="Materia: {}",
        research="Progetto di ricerca", by="A cura di: {}", supervisor="Relatore: ..............................",
        year="Anno scolastico {}",
        school="Scuola: ..............................", page="Pagina", page_of="di",
        key_idea="Idea chiave", agenda="Indice", toc="Indice", refs="Riferimenti", capsule="Preparazione alla discussione", q="D",
        script="Testo della presentazione", duration="circa 3 minuti", thanks="Grazie per l'attenzione",
        questions="Ci sono domande?", intro="Introduzione", conclusion="Conclusioni e raccomandazioni",
        default_sections=["Introduzione", "Concetti chiave", "Contesto", "Idee principali", "Applicazioni ed esempi",
                          "Vantaggi e sfide", "Conclusioni e raccomandazioni"],
    ),
}


_FOREIGN_NAMES = {
    "en": ("First Foreign Language", "Second Foreign Language"),
    "fr": ("Première langue étrangère", "Deuxième langue étrangère"),
    "de": ("Erste Fremdsprache", "Zweite Fremdsprache"),
    "it": ("Prima lingua straniera", "Seconda lingua straniera"),
}


def subject_name(subject: str, lang: str) -> str:
    """اسم المادة زي ما يتكتب جوه الملفات."""
    if lang in _FOREIGN_NAMES and subject in FOREIGN_SUBJECTS:
        return _FOREIGN_NAMES[lang][0 if subject.endswith("الأولى") else 1]
    return subject


def labels(lang: str) -> dict:
    return _L.get(lang, _L["ar"])
