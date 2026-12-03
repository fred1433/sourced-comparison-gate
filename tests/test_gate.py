"""Gate verdicts on the fictional run, and the cases that must break."""
import json

from conftest import gate_of, load_run


def statuses(report):
    return {k: (v["status"], v["code"]) for k, v in report["verdicts"].items()}


def test_clean_run(example):
    _, rep = gate_of(example)
    s = statuses(rep)
    assert s["lf_ratio_2026"] == ("accepted", "ok")
    assert s["lf_ratio_2022"] == ("excluded", "superseded")
    assert s["cv_groups_body"] == ("held", "conflict") and s["cv_groups_faq"] == ("held", "conflict")
    assert s["cv_price_estimate"] == ("excluded", "third_party_price")
    assert s["lf_no_price"] == ("accepted", "ok")


def test_excluded_price_reason_never_carries_the_figure(example):
    _, rep = gate_of(example)
    assert "900" not in rep["verdicts"]["cv_price_estimate"]["reason"]


def test_superseded_reason_names_the_newer_document(example):
    _, rep = gate_of(example)
    assert "Handbook (2026)" in rep["verdicts"]["lf_ratio_2022"]["reason"] and "9.4x" in rep["verdicts"]["lf_ratio_2022"]["reason"]


def test_source_modified_after_freeze_is_held(example):
    index = json.loads((example / "cache" / "index.json").read_text())
    rec = index["https://corvid.example/guides/complete-guide-to-ratings"]
    p = example / "cache" / rec["file"]
    p.write_bytes(p.read_bytes().replace(b"200 to 800", b"250 to 800"))
    _, rep = gate_of(example)
    assert rep["verdicts"]["cv_scale"]["code"] == "changed_after_freeze"
    assert rep["verdicts"]["cv_cadence"]["code"] == "changed_after_freeze"


def test_source_without_any_date_is_held(example):
    run = load_run(example)
    run["sources"].append({"id": "undated", "url": "https://lanternfish.example/docs/never-frozen", "publisher": "lf", "title": "Undated"})
    run["facts"].append({"id": "lf_x", "vendor": "lf", "attribute": "x", "value": "daily", "quote": "daily", "source": "undated"})
    _, rep = gate_of(example, run)
    assert rep["verdicts"]["lf_x"]["code"] == "no_date"


def test_published_date_needs_its_evidence_in_the_source(example):
    run = load_run(example)
    run["sources"][3]["updated_evidence"] = "Updated: June 9, 2026"
    _, rep = gate_of(example, run)
    assert "updated" not in rep["sources"]["cvguide"]["dates"]
    assert rep["sources"]["cvguide"]["updated_unverified"] == "2026-05-04"


def test_dates_kept_apart_by_kind(example):
    _, rep = gate_of(example)
    d = rep["sources"]["cvguide"]["dates"]
    assert d["updated"] == "2026-05-04" and "published" not in d and d["saved"] == "2026-12-01" and "imported" in d
    assert set(rep["sources"]["lfplans"]["dates"]) == {"saved", "imported"}
    assert rep["sources"]["lf26"]["dates"]["document_year"] == "2026" and "published" not in rep["sources"]["lf26"]["dates"]


def test_copyright_year_does_not_clear_the_recheck_flag(example):
    run = load_run(example)
    run["facts"].append({"id": "lf_feature", "vendor": "lf", "attribute": "cadence (handbook)", "value": "refreshed daily",
                         "quote": "Ratings are refreshed daily for monitored organizations.", "source": "lf26", "kind": "feature"})
    _, rep = gate_of(example, run)
    assert rep["verdicts"]["lf_feature"]["status"] == "accepted" and rep["verdicts"]["lf_feature"]["recheck_before_publishing"] is True
    assert rep["verdicts"]["cv_cadence"]["recheck_before_publishing"] is False  # the guide shows an update date


def test_version_without_its_evidence_cannot_supersede(example):
    run = load_run(example)
    for f in run["facts"]:
        if f["id"] == "lf_ratio_2026":
            f["version_evidence"] = "Handbook, fourth edition"
    _, rep = gate_of(example, run)
    assert rep["verdicts"]["lf_ratio_2022"]["code"] == "conflict" and rep["verdicts"]["lf_ratio_2026"]["code"] == "conflict"


def test_quote_not_verbatim_is_held(example):
    run = load_run(example)
    run["facts"][0]["quote"] = "Lanternfish reports every rating on a scale of 0 to 100."
    _, rep = gate_of(example, run)
    assert rep["verdicts"]["lf_scale"]["code"] == "quote_missing"


def test_value_must_be_in_the_quote(example):
    run = load_run(example)
    run["facts"][0]["value"] = "0 to 1000"
    _, rep = gate_of(example, run)
    assert rep["verdicts"]["lf_scale"]["code"] == "value_not_in_quote"


def test_third_party_feature_claim_is_excluded(example):
    run = load_run(example)
    run["facts"].append({"id": "lf_by_mc", "vendor": "lf", "attribute": "list price", "value": "public pricing is not listed", "quote": "Lanternfish: public pricing is not listed.", "source": "mc"})
    _, rep = gate_of(example, run)
    assert rep["verdicts"]["lf_by_mc"]["code"] == "third_party"


def test_absence_fact_fails_when_a_price_appears(example):
    index = json.loads((example / "cache" / "index.json").read_text())
    p = example / "cache" / index["https://lanternfish.example/plans/"]["file"]
    p.write_bytes(p.read_bytes().replace(b"for a quote.", b"for a quote. From $99 a month."))
    index["https://lanternfish.example/plans/"]["sha256"] = __import__("hashlib").sha256(p.read_bytes()).hexdigest()
    (example / "cache" / "index.json").write_text(json.dumps(index))
    _, rep = gate_of(example)
    assert rep["verdicts"]["lf_no_price"]["code"] == "absence_contradicted"


def test_refused_domain_holds_every_fact_on_it(example):
    index = json.loads((example / "cache" / "index.json").read_text())
    del index["https://corvid.example/guides/complete-guide-to-ratings"]  # refused, so never frozen
    (example / "cache" / "index.json").write_text(json.dumps(index))
    _, rep = gate_of(example, stopped={"corvid.example": {"status": 403}})
    assert all(rep["verdicts"][k]["code"] == "not_collected" for k in ("cv_scale", "cv_cadence", "cv_categories"))
    assert "HTTP 403" in rep["verdicts"]["cv_scale"]["reason"]


def test_same_value_twice_is_not_a_conflict(example):
    run = load_run(example)
    run["facts"].append(dict(run["facts"][9], id="cv_cadence_2"))
    _, rep = gate_of(example, run)
    assert rep["verdicts"]["cv_cadence_2"]["status"] == "accepted"


def test_supersession_holds_when_the_newer_value_is_repeated_without_version(example):
    run = load_run(example)
    run["facts"].append({"id": "lf_ratio_again", "vendor": "lf", "attribute": "F vs A incident likelihood", "value": "9.4x",
                         "quote": "Organizations graded F show a 9.4x higher likelihood", "source": "lf26", "kind": "methodology"})
    _, rep = gate_of(example, run)
    assert rep["verdicts"]["lf_ratio_2022"]["code"] == "superseded"
    assert rep["verdicts"]["lf_ratio_again"]["status"] == "accepted"


def test_unversioned_disagreement_is_a_conflict_not_a_supersession(example):
    run = load_run(example)
    for f in run["facts"]:
        f.pop("version", None)
    _, rep = gate_of(example, run)
    assert rep["verdicts"]["lf_ratio_2022"]["code"] == "conflict" and rep["verdicts"]["lf_ratio_2026"]["code"] == "conflict"


def test_excerpt_keeps_the_quote_and_stops_at_sentence_ends():
    from claimgate.sources import excerpt

    text = "Intro line here. Corvid Assure ratings run from 200 to 800 and are recalculated every day. Next sentence follows."
    ex = excerpt(text, "run from 200 to 800")
    assert ex == "Corvid Assure ratings run from 200 to 800 and are recalculated every day."
    import pytest
    with pytest.raises(ValueError):
        excerpt(text, "run from 250 to 800")
