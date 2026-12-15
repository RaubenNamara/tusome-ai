import pytest

from app.integrations.tusome import ALLOWED_TABLES, Q_CURRICULUM, Q_PAGES, Q_TOPICS, _check, html_paragraphs


def test_import_queries_only_touch_content_tables():
    for q in (Q_TOPICS, Q_PAGES, Q_CURRICULUM):
        _check(q)  # does not raise
    for bad in ("SELECT * FROM users", "SELECT * FROM enote_topics JOIN students ON 1=1",
                "SELECT password FROM teachers", "DELETE FROM enote_topics"):
        with pytest.raises(PermissionError):
            _check(bad)
    assert not ALLOWED_TABLES & {"users", "students", "teachers", "hods", "report_cards", "assignment_submissions"}


def test_html_paragraphs():
    html = (
        "<p><strong>MONEY</strong></p><p>&nbsp;Money is anything generally acceptable as a medium of exchange.</p>"
        "<ul><li>It is portable</li><li>It is durable</li></ul>"
        "<table><tr><th>Type</th><th>Example</th></tr><tr><td>Coins</td><td>500 shillings</td></tr></table>"
        "<p><img src='x.png'></p><script>alert(1)</script>"
    )
    paras = html_paragraphs(html)
    assert paras[0] == "MONEY: Money is anything generally acceptable as a medium of exchange."
    assert "• It is portable" in paras and "• It is durable" in paras
    assert "Coins | 500 shillings" in paras[-1] or "Coins | 500 shillings" in " ".join(paras)
    assert not any("alert" in p for p in paras)
    assert html_paragraphs("") == []
