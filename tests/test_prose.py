"""Prose check: the clean draft passes; plausible false sentences are blocked, wherever they sit."""
import copy

import pytest

from claimgate.prose import check_prose, check_sentence
from conftest import gate_of, load_run, prose_of


@pytest.fixture
def ctx(example):
    run, rep = gate_of(example)
    return {f["id"]: f for f in run["facts"]}, rep["verdicts"], run["vendors"], prose_of(example)


def one(ctx, text, refs=(), editorial=False):
    facts, verdicts, vendors, _ = ctx
    return check_sentence("t", {"text": text, "refs": list(refs), "editorial": editorial}, facts, verdicts, vendors)


def codes(problems):
    return sorted({p["code"] for p in problems})


def test_clean_draft_passes(ctx):
    facts, verdicts, vendors, prose = ctx
    assert check_prose(prose, facts, verdicts, vendors) == []


def test_number_changed_after_expansion_is_blocked(ctx):
    assert codes(one(ctx, "Organizations graded F at Lanternfish show a 9.8x higher likelihood.", ["lf_ratio_2026"])) == ["numbers"]


def test_invented_product_name_is_blocked(ctx):
    p = one(ctx, "Lanternfish Vendor Shield gives a letter grade from {{f:lf_grades}}.", ["lf_grades"])
    assert codes(p) == ["names"] and p[0]["detail"].startswith("Vendor Shield is not a vendor name")


def test_real_product_name_from_the_quote_passes(ctx):
    assert one(ctx, "The Free Forever plan gives {{f:lf_free}}.", ["lf_free"]) == []


def test_figures_swapped_between_vendors_are_blocked(ctx):
    p = one(ctx, "Lanternfish ratings run from {{f:cv_scale}}, while Corvid Assure uses {{f:lf_scale}}.", ["cv_scale", "lf_scale"])
    assert codes(p) == ["owner"]


def test_two_facts_summed_are_blocked(ctx):
    assert "numbers" in codes(one(ctx, "Corvid Assure uses 11 signal categories and families in all.", ["cv_categories", "lf_families"]))


def test_citing_a_superseded_fact_is_blocked(ctx):
    assert "refs" in codes(one(ctx, "Organizations graded F were {{f:lf_ratio_2022}} more likely.", ["lf_ratio_2022"]))


def test_citing_a_held_conflict_is_blocked(ctx):
    assert "refs" in codes(one(ctx, "Corvid Assure uses 18 signal groups.", ["cv_groups_body"]))


def test_claim_without_a_source_is_blocked(ctx):
    assert codes(one(ctx, "Corvid Assure updates its algorithm once per year.")) == ["unsourced"]


def test_editorial_text_cannot_carry_numbers_or_names(ctx):
    assert codes(one(ctx, "Ask for the last 3 audits.", editorial=True)) == ["numbers"]
    assert codes(one(ctx, "Ask whether Gartner reviewed the model.", editorial=True)) == ["names"]


def test_unknown_placeholder_is_blocked(ctx):
    assert codes(one(ctx, "Corvid Assure has {{f:cv_customers}} customers.", ["cv_scale"])) == ["refs"]


@pytest.mark.parametrize("path", ["title", "meta", "caption", "faq_q", "faq_heading", "table_label", "table_ask"])
def test_every_place_on_the_page_is_checked(ctx, path):
    facts, verdicts, vendors, prose = ctx
    p = copy.deepcopy(prose)
    b = {x["id"]: x for x in p["blocks"]}
    if path == "title":
        b["title"]["text"] += " in 2027"
    elif path == "meta":
        b["meta"]["text"] += " Rated by 7 analysts."
    elif path == "caption":
        b["t1"]["caption"] += " (12 rows)"
    elif path == "faq_q":
        b["faq"]["items"][0]["q"] = "Is the Pulse score updated daily?"
    elif path == "faq_heading":
        b["faq"]["heading"] = "Top 10 questions"
    elif path == "table_label":
        b["t1"]["rows"][0]["label"] = "Rating scale (Atlas engine)"
    elif path == "table_ask":
        b["t1"]["rows"][0]["ask"] = "Ask for 2 references."
    assert check_prose(p, facts, verdicts, vendors) != []


def test_two_cited_ranges_recombined_are_blocked(ctx):
    p = one(ctx, "Lanternfish ratings run from 0 to 60.", ["lf_scale", "lf_grades"])
    assert codes(p) == ["numbers"] and "outside its value" in p[0]["detail"]


def test_value_without_a_number_given_to_the_wrong_vendor_is_blocked(ctx):
    p = one(ctx, "Corvid Assure gives {{f:lf_free}}.", ["lf_free"])
    assert "owner" in codes(p) and any("lf_free" in x["detail"] for x in p)


def test_names_from_one_quote_glued_into_a_new_name_are_blocked(ctx):
    p = one(ctx, "The Forever Free plan gives {{f:lf_free}}.", ["lf_free"])
    assert codes(p) == ["names"] and "as written" in p[0]["detail"]


# the three sentences a reviewer wrote against the real run, rebuilt on fictional vendors
def test_comparative_with_a_vendor_no_cited_fact_is_about_is_blocked(ctx):
    p = one(ctx, "{{v:lf}} is {{f:lf_ratio_2026}} more accurate than {{v:cv}}.", ["lf_ratio_2026"])
    assert codes(p) == ["names"] and "Corvid Assure is named, but no cited fact is about Corvid Assure" in p[0]["detail"]


def test_a_name_from_one_vendors_quote_given_to_another_is_blocked(ctx):
    p = one(ctx, "{{v:lf}} is checked by the Halden Risk Institute.", ["cv_verifier"])
    found = {(x["code"], x["detail"]) for x in p}
    assert ("names", "Lanternfish is named, but no cited fact is about Lanternfish") in found
    assert ("owner", "Halden Risk Institute comes from a quote about Corvid Assure, but the sentence gives it to Lanternfish") in found


def test_a_name_at_the_start_of_a_sentence_is_checked(ctx):
    assert codes(one(ctx, "Halvorsen ranks {{v:cv}} first.", editorial=True)) == ["names"]
    assert codes(one(ctx, "Halvorsen ranks {{v:cv}} ratings from {{f:cv_scale}}.", ["cv_scale"])) == ["names"]
    # an ordinary word opening a sentence stays allowed
    assert one(ctx, "Ratings at {{v:cv}} run from {{f:cv_scale}}.", ["cv_scale"]) == []


def test_relation_between_two_true_facts_is_not_seen(ctx):
    """Documented limit: each figure is cited and sits in its value; the relation drawn between them is not checked."""
    assert one(ctx, "{{v:lf}} gives a letter grade from {{f:lf_grades}}, set by its {{f:lf_ratio_2026}} incident ratio.", ["lf_grades", "lf_ratio_2026"]) == []
