import json
from collections import Counter

from scripts import fetch_study_catalogue as catalogue
from scripts.seed_db import SEED_PATH


def test_clean_title_normalises_whitespace_and_soft_hyphens():
    assert catalogue.clean_title("  Master of Engineering  in Crisis\u00ad Leadership\xa0 ") == "Master of Engineering in Crisis Leadership"
    assert catalogue.clean_title("Research &amp; Innovation") == "Research & Innovation"


def test_html_to_text_strips_markup_and_decodes_entities():
    html = "<h4>What will you learn?</h4><p>A <strong>practical</strong> degree&nbsp;in IT &amp; business.</p><p></p><ul><li>AI</li><li>Cloud</li></ul>"
    assert catalogue.html_to_text(html) == "What will you learn? A practical degree in IT & business. AI Cloud"
    assert catalogue.html_to_text(None) == ""


def test_summarize_keeps_short_text_verbatim():
    assert catalogue.summarize_description("<p>Short official description.</p>", 280) == "Short official description."


def test_summarize_prefers_complete_sentences_and_truncates_long_text():
    text = (
        "This programme prepares students for international careers in sustainable business. "
        "You will study marketing, finance and strategy through real company projects and teamwork. "
        "Graduates work as analysts, project managers and entrepreneurs across Europe and beyond."
    )
    summary = catalogue.summarize_description(text, 180)
    assert summary.endswith("\u2026")
    assert len(summary) <= 181
    assert summary.startswith("This programme prepares students")
    # The summary stops at a sentence boundary rather than in the middle of a sentence.
    assert summary[:-1].endswith("projects and teamwork.") or summary[:-1].endswith("sustainable business.")
    assert text.startswith(summary[:-1])


def test_summarize_cuts_at_word_boundary_when_single_sentence_is_too_long():
    text = "word " * 100
    summary = catalogue.summarize_description(text, 50)
    assert len(summary) <= 51
    assert summary.endswith("\u2026")
    assert summary[:-1] == summary[:-1].rstrip()
    assert "  " not in summary


def test_english_teaching_language_is_detected_from_official_code():
    english = {"metadata": {"opetus": {"opetuskieli": [{"koodiUri": "oppilaitoksenopetuskieli_4#2"}]}}}
    finnish_only = {"metadata": {"opetus": {"opetuskieli": [{"koodiUri": "oppilaitoksenopetuskieli_1#2"}]}}}
    assert catalogue.is_english_taught(english) is True
    assert catalogue.is_english_taught(finnish_only) is False
    assert catalogue.is_english_taught({}) is False


def test_duration_is_converted_to_months():
    def detail(years, months):
        return {"metadata": {"opetus": {"suunniteltuKestoVuodet": years, "suunniteltuKestoKuukaudet": months}}}

    assert catalogue.duration_in_months(detail(3, 6)) == 42
    assert catalogue.duration_in_months(detail(2, None)) == 24
    assert catalogue.duration_in_months(detail(None, None)) is None
    assert catalogue.duration_in_months({}) is None


LONG_ENGLISH = (
    "This official English paragraph explains what students learn in the programme, how it is taught "
    "and which careers graduates pursue after completing their degree at the institution."
)


def _detail(oid="1.2.246.562.17.1", kuvaus=None, goals=None, lisatiedot=None):
    return {
        "oid": oid,
        "metadata": {
            "kuvaus": {"en": kuvaus} if kuvaus is not None else {},
            "osaamistavoitteet": {"en": goals} if goals is not None else {},
            "opetus": {"lisatiedot": lisatiedot or []},
        },
    }


def test_description_prefers_the_implementations_own_english_text():
    detail = _detail(kuvaus="<p>Programme-specific official description with plenty of useful detail for students.</p>")
    parent = {"kuvaus": {"en": "<p>Generic parent description that is also long enough to be used as a fallback.</p>"}}
    result = catalogue.build_description(detail, parent, "Title", "master", "Test University")
    assert result == "Programme-specific official description with plenty of useful detail for students."


def test_description_falls_back_to_goals_then_parent_then_structured_sections():
    parent = {"kuvaus": {"en": f"<p>{LONG_ENGLISH}</p>"}}
    goals_only = _detail(kuvaus="", goals=f"<p>{LONG_ENGLISH}</p>")
    assert catalogue.build_description(goals_only, parent, "T", "master", "U") == LONG_ENGLISH

    parent_only = _detail(kuvaus="<p>.</p>")
    assert catalogue.build_description(parent_only, parent, "T", "master", "U") == LONG_ENGLISH

    structured = _detail(lisatiedot=[{"otsikko": {"nimi": {"en": "Content"}}, "teksti": {"en": f"<p>{LONG_ENGLISH}</p>"}}])
    assert catalogue.build_description(structured, {"kuvaus": {}}, "T", "master", "U") == LONG_ENGLISH


def test_description_uses_curated_override_or_factual_fallback_when_no_english_prose_exists():
    override_oid = "1.2.246.562.17.00000000000000040104"
    result = catalogue.build_description(_detail(oid=override_oid), {}, "AISS", "master", "Tampere University")
    assert result.startswith("Two-year Erasmus Mundus Joint Master's programme")
    assert len(result) <= 281

    fallback = catalogue.build_description(_detail(oid="unknown"), {}, "Test Programme", "bachelor", "Test UAS")
    assert fallback.startswith("English-taught Bachelor's degree programme at Test UAS.")
    assert "official Studyinfo page" in fallback


def test_build_catalogue_maps_types_providers_descriptions_and_links():
    provider_oid = "1.2.246.562.10.56753942459"
    implementation_oid = "1.2.246.562.17.00000000000000000001"
    hit = {
        "oid": "1.2.246.562.13.00000000000000000001",
        "opintojenLaajuusNumero": 120.0,
        "kuvaus": {"en": "<p>Parent description that is long enough to be a useful fallback text for testing.</p>"},
        "toteutukset": [
            {
                "toteutusOid": implementation_oid,
                "toteutusNimi": {"en": "Test Master's Programme"},
                "oppilaitosOid": provider_oid,
            },
            {"toteutusOid": "1.2.246.562.17.2", "toteutusNimi": {"fi": "Ei englanniksi"}, "oppilaitosOid": provider_oid},
        ],
    }
    details = {
        implementation_oid: _detail(
            oid=implementation_oid,
            kuvaus="<p>A focused master's programme teaching responsible computing and applied research skills.</p>",
        )
    }
    # English code comes from _detail's absent opetus, so add it explicitly.
    details[implementation_oid]["metadata"]["opetus"]["opetuskieli"] = [{"koodiUri": "oppilaitoksenopetuskieli_4#2"}]
    details[implementation_oid]["metadata"]["opetus"]["suunniteltuKestoVuodet"] = 2
    details[implementation_oid]["metadata"]["opetus"]["suunniteltuKestoKuukaudet"] = 0
    details[implementation_oid]["tila"] = "julkaistu"
    details[implementation_oid]["nimi"] = {"en": "Test  Master's Programme"}
    # Only include the real provider record needed by this one mapping; other institutions are skipped via a real snapshot fixture below.
    from scripts.fetch_study_catalogue import INSTITUTIONS

    raw_institution = {
        "oppilaitostyyppi": {"koodiUri": "oppilaitostyyppi_42"},
        "nimi": {"en": "Aalto University"},
        "oppilaitos": {"metadata": {"wwwSivu": {"url": {"en": "http://www.aalto.fi/en/"}}}},
    }
    records = {}
    for org_oid, extra in INSTITUTIONS.items():
        records[org_oid] = {
            "oppilaitostyyppi": {"koodiUri": "oppilaitostyyppi_42" if extra["type"] == "university" else "oppilaitostyyppi_41"},
            "nimi": {"en": raw_institution["nimi"]["en"] if org_oid == provider_oid else f"Institution {extra['id']}"},
            "oppilaitos": {"metadata": {"wwwSivu": {"url": {"en": f"https://example.test/{extra['id']}" if org_oid != provider_oid else "http://www.aalto.fi/en/"}}}},
        }

    institutions, programmes = catalogue.build_catalogue({"maisteri": [hit]}, details, records, "2026-12-27")

    assert len(institutions) == 36
    aalto = next(i for i in institutions if i["id"] == 5)
    assert aalto["name"] == "Aalto University"
    assert aalto["website_url"] == "https://www.aalto.fi/en/"
    assert len(programmes) == 1
    programme = programmes[0]
    assert programme == {
        "oid": implementation_oid,
        "university_id": 5,
        "title": "Test Master's Programme",
        "degree_level": "master",
        "credits": 120,
        "duration_months": 24,
        "description": "A focused master's programme teaching responsible computing and applied research skills.",
        "details": {
            "overview": ["A focused master's programme teaching responsible computing and applied research skills."],
            "learning_outcomes": [],
            "sections": [],
            "study_modes": [],
            "study_times": [],
            "tuition": [],
            "scholarships": [],
            "career_titles": [],
            "keywords": [],
            "record_updated": "",
        },
        "source_url": f"https://opintopolku.fi/konfo/en/toteutus/{implementation_oid}",
        "last_verified": "2026-12-27",
    }


def test_html_to_blocks_preserves_paragraphs_and_list_items():
    html = "<p>First paragraph.</p><p></p><h3>Structure</h3><ul><li>Core studies 60 ECTS</li><li>Thesis 30 ECTS</li></ul><p>Final&nbsp;note.</p>"
    assert catalogue.html_to_blocks(html) == [
        "First paragraph.",
        "Structure",
        "\u2022 Core studies 60 ECTS",
        "\u2022 Thesis 30 ECTS",
        "Final note.",
    ]
    assert catalogue.html_to_blocks("<p>.</p>") == []


def test_build_details_extracts_only_english_structured_information():
    detail = _detail(
        oid="1.2.246.562.17.42",
        kuvaus="<p>Overview first paragraph with enough detail for students.</p><p>Second paragraph.</p>",
        goals="<p>Graduates can analyse and design sustainable systems.</p>",
        lisatiedot=[
            {"otsikko": {"nimi": {"en": "Structure of studies"}}, "teksti": {"en": "<p>Core studies and thesis.</p><ul><li>30 ECTS thesis</li></ul>"}},
            {"otsikko": {"nimi": {"en": "Career opportunities"}}, "teksti": {"en": "<p>Many opportunities.</p>"}},
            {"otsikko": {"nimi": {"en": "Only Finnish"}}, "teksti": {"fi": "<p>Vain suomeksi.</p>"}},
        ],
    )
    opetus = detail["metadata"]["opetus"]
    opetus["opetustapa"] = [{"nimi": {"en": "Contact teaching"}}, {"nimi": {"en": "Online teaching"}}]
    opetus["opetusaika"] = [{"nimi": {"en": "Day time teaching"}}]
    opetus["maksullisuusKuvaus"] = {"en": "<p>A tuition fee may apply.</p>", "fi": "<p>Lukuvuosimaksu.</p>"}
    opetus["apuraha"] = {"kuvaus": {"en": "<p>Scholarships are available.</p>"}}
    detail["metadata"]["ammattinimikkeet"] = [{"kieli": "en", "arvo": "analyst"}, {"kieli": "fi", "arvo": "analyytikko"}]
    detail["metadata"]["asiasanat"] = [{"kieli": "en", "arvo": "sustainability"}, {"kieli": "fi", "arvo": "kestävyys"}]
    detail["modified"] = "2026-12-01T10:00:00"

    result = catalogue.build_details(detail, {}, "Test Programme", "master", "Test University")

    assert result["overview"] == ["Overview first paragraph with enough detail for students.", "Second paragraph."]
    assert result["learning_outcomes"] == ["Graduates can analyse and design sustainable systems."]
    assert result["sections"] == [
        {"title": "Structure of studies", "paragraphs": ["Core studies and thesis.", "\u2022 30 ECTS thesis"]},
        {"title": "Career opportunities", "paragraphs": ["Many opportunities."]},
    ]
    assert result["study_modes"] == ["Contact teaching", "Online teaching"]
    assert result["study_times"] == ["Day time teaching"]
    assert result["tuition"] == ["A tuition fee may apply."]
    assert result["scholarships"] == ["Scholarships are available."]
    assert result["career_titles"] == ["analyst"]
    assert result["keywords"] == ["sustainability"]
    assert result["record_updated"] == "2026-12-01"


def test_build_details_uses_goals_or_parent_text_as_overview_without_duplication():
    parent = {"kuvaus": {"en": f"<p>{LONG_ENGLISH}</p>"}}
    goals_detail = _detail(kuvaus="", goals=f"<p>{LONG_ENGLISH}</p>")
    goals_result = catalogue.build_details(goals_detail, parent, "T", "master", "U")
    assert goals_result["overview"] == [LONG_ENGLISH]
    assert goals_result["learning_outcomes"] == []

    parent_result = catalogue.build_details(_detail(kuvaus=""), parent, "T", "master", "U")
    assert parent_result["overview"] == [LONG_ENGLISH]


def test_build_details_promotes_structured_section_when_no_main_description_exists():
    detail = _detail(
        oid="1.2.246.562.17.7",
        lisatiedot=[
            {"otsikko": {"nimi": {"en": "Co-operation with other parties"}}, "teksti": {"en": "<p>Students work with partner organisations on real projects.</p><p>These projects form an important part of the programme.</p>"}},
            {"otsikko": {"nimi": {"en": "Career opportunities"}}, "teksti": {"en": "<p>Career text.</p>"}},
        ],
    )
    result = catalogue.build_details(detail, {}, "T", "master", "U")
    assert result["overview"] == [
        "Students work with partner organisations on real projects.",
        "These projects form an important part of the programme.",
    ]
    # The promoted section is not shown twice.
    assert [section["title"] for section in result["sections"]] == ["Career opportunities"]


def test_checked_in_snapshot_is_complete_and_consistent():
    payload = json.loads(SEED_PATH.read_text(encoding="utf-8-sig"))
    universities = payload["universities"]
    programmes = payload["programmes"]

    assert len(universities) == 36
    assert len(programmes) == 931
    assert Counter(u["institution_type"] for u in universities) == {"uas": 23, "university": 13}
    assert [u["id"] for u in universities] == list(range(1, 37))
    assert len({u["name"] for u in universities}) == 36
    assert all(u["website_url"].startswith("https://") for u in universities)

    assert len({p["oid"] for p in programmes}) == 931
    assert all(p["oid"].startswith("1.2.246.562.17.") for p in programmes)
    assert Counter(p["degree_level"] for p in programmes) == {"bachelor": 294, "master": 573, "bachelor_master": 64}
    assert all(p["title"] == catalogue.clean_title(p["title"]) and p["title"] for p in programmes)
    assert all(p["description"] == catalogue.html_to_text(p["description"]) for p in programmes)
    assert all(40 <= len(p["description"]) <= 281 for p in programmes)
    assert all("<" not in p["description"] and ">" not in p["description"] for p in programmes)
    assert all(p["source_url"] == f"https://opintopolku.fi/konfo/en/toteutus/{p['oid']}" for p in programmes)
    assert all(p["credits"] is None or isinstance(p["credits"], int) and p["credits"] > 0 for p in programmes)
    assert all(p["duration_months"] is None or isinstance(p["duration_months"], int) and p["duration_months"] > 0 for p in programmes)
    assert all(p["last_verified"] == "2026-12-26" for p in programmes)
    assert all(p["university_id"] in {u["id"] for u in universities} for p in programmes)

    counts = Counter(p["university_id"] for p in programmes)
    assert len(counts) == 36 and all(count > 0 for count in counts.values())
    assert counts[1] == 20 and counts[5] == 120 and counts[26] == 1

    by_oid = {p["oid"]: p for p in programmes}
    assert by_oid["1.2.246.562.17.00000000000000010027"]["title"] == "Bachelor of Business Administration, Aviation Business"
    # The four curated descriptions cover records with no English prose in the API.
    for oid in catalogue.DESCRIPTION_OVERRIDES:
        assert oid in by_oid and by_oid[oid]["description"]


def test_catalogue_metadata_manifest_matches_the_checked_in_snapshot():
    payload = json.loads(SEED_PATH.read_text(encoding="utf-8-sig"))
    meta_path = SEED_PATH.with_name("catalogue_meta.json")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))

    expected = catalogue.build_catalogue_meta(payload["universities"], payload["programmes"], "2026-12-26")
    assert meta == expected
    assert meta["schema_version"] == 1
    assert meta["snapshot_date"] == "2026-12-26"
    assert meta["institutions"] == 36 and meta["programmes"] == 931
    assert meta["by_institution_type"] == {"uas": 23, "university": 13}
    assert meta["by_degree_level"] == {"bachelor": 294, "master": 573, "bachelor_master": 64}
    assert len(meta["checksum_sha256"]) == 64
    assert meta["source_url"] == "https://opintopolku.fi/konfo/en/"
