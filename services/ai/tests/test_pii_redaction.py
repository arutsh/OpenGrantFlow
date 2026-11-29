"""Table tests for app.services.pii_redaction (specs/site-assistant-feedback, redaction)."""

import pytest

from app.services.pii_redaction import REDACTION_TYPES, redact


@pytest.mark.parametrize(
    ("question", "expected", "kind"),
    [
        ("Can jane.doe@example.org get a demo?", "Can [email] get a demo?", "email"),
        ("Call me on +44 20 7946 0958 please", "Call me on [phone] please", "phone"),
        ("My number is (020) 7946-0958", "My number is [phone]", "phone"),
        ("IBAN GB82 WEST 1234 5698 7654 32 ok?", "IBAN [iban] ok?", "iban"),
        ("IBAN DE89370400440532013000.", "IBAN [iban].", "iban"),
        ("Card 4111-1111-1111-1111 failed", "Card [card] failed", "card"),
        ("Card 4111 1111 1111 1111 failed", "Card [card] failed", "card"),
        ("From 192.168.10.4 it fails", "From [ip] it fails", "ip"),
        ("From 2001:db8:85a3::8a2e:370:7334 too", "From [ip] too", "ip"),
        ("Full fe80:0:0:0:202:b3ff:fe1e:8329 here", "Full [ip] here", "ip"),
        ("See https://x.org/p?token=abc now", "See https://x.org/p?[query] now", "url_query"),
        (
            "Open https://x.org/a/b?u=1&k=2#top",
            "Open https://x.org/a/b?[query]#top",
            "url_query",
        ),
    ],
)
def test_each_type_is_replaced(question, expected, kind):
    result = redact(question)
    assert result.text == expected
    assert result.counts[kind] == 1
    assert sum(result.counts.values()) == 1


@pytest.mark.parametrize(
    "question",
    [
        "Can I add 3 currencies?",
        "Can I track a 1,000,000 budget?",
        "Will this work in 2026?",
        "Is the meeting at 10:30:45 recorded?",
        "Does it use std::vector internally?",
        "How do I export a report from https://opengrantflow.com/reports?",
        "Budget 2026-11-29 for 12 lines",
    ],
)
def test_ordinary_text_is_unchanged(question):
    result = redact(question)
    assert result.text == question
    assert all(count == 0 for count in result.counts.values())


def test_question_without_personal_details_is_unchanged():
    question = "How do funders see grantee budgets?"
    assert redact(question).text == question


def test_counts_cover_every_type_and_add_up():
    result = redact("a@b.co, c@d.org and +44 20 7946 0958")
    assert set(result.counts) == set(REDACTION_TYPES)
    assert result.counts["email"] == 2
    assert result.counts["phone"] == 1
    assert result.text == "[email], [email] and [phone]"


def test_query_with_email_counts_both():
    result = redact("https://x.org/p?to=a@b.co")
    assert result.text == "https://x.org/p?[query]"
    assert result.counts["email"] == 1
    assert result.counts["url_query"] == 1
