import pytest

from app.agent.analyst import SqlRejected, validate_sql

P = "munshi-ai-516211"


@pytest.mark.parametrize("sql", [
    f"SELECT vendor FROM `{P}.munshi.grns`",
    f"WITH x AS (SELECT * FROM `{P}.munshi.v_vendor_scorecard`) SELECT * FROM x LIMIT 5",
    "SELECT 'please delete this' AS note FROM `munshi.grns`",  # keyword inside a string literal is fine
])
def test_allowed(sql: str) -> None:
    out = validate_sql(sql, P)
    assert out.lower().rstrip().split()[-2] == "limit" or "limit 5" in out.lower()


@pytest.mark.parametrize(("sql", "why"), [
    (f"DELETE FROM `{P}.munshi.grns` WHERE TRUE", "only SELECT"),
    (f"SELECT 1; DROP TABLE `{P}.munshi.grns`", "one statement"),
    (f"SELECT * FROM `{P}.munshi_raw.events`", "munshi_raw"),
    (f"SELECT * FROM `{P}.munshi_bench.ledger_part`", "munshi_bench"),
    (f"SELECT * FROM `other-project.munshi.grns`", "only the munshi dataset"),
    (f"SELECT * FROM `{P}.munshi.INFORMATION_SCHEMA.TABLES`", "information_schema"),
    (f"WITH a AS (SELECT 1) INSERT INTO `{P}.munshi.grns` SELECT * FROM a", "write"),
])
def test_rejected(sql: str, why: str) -> None:
    with pytest.raises(SqlRejected) as e:
        validate_sql(sql, P)
    assert why.split()[0].lower() in str(e.value).lower() or why in str(e.value)


def test_limit_added() -> None:
    assert validate_sql(f"SELECT vendor FROM `{P}.munshi.grns`", P).endswith("LIMIT 200")
