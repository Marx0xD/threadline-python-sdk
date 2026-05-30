from threadline.integrations.db.config import DatabaseTelemetryConfig
from threadline.integrations.db.models import DatabaseOperation
from threadline.integrations.db.sql import (
    build_sql_observation,
    count_sql_parameters,
    fingerprint_sql,
    get_sql_operation,
    get_sql_table,
    normalize_sql,
    summarize_sql,
)


def test_normalize_sql_replaces_literals_and_collapses_whitespace():
    statement = """
        SELECT *
        FROM users
        WHERE id = 42 AND email = 'hello@example.com'
    """

    assert normalize_sql(statement) == "SELECT * FROM users WHERE id = ? AND email = ?"


def test_fingerprint_sql_is_stable_across_literal_values():
    first = "SELECT * FROM users WHERE id = 1"
    second = "SELECT * FROM users WHERE id = 99"

    assert fingerprint_sql(first) == fingerprint_sql(second)


def test_get_sql_operation_detects_common_operations():
    assert get_sql_operation("select * from users") == DatabaseOperation.SELECT
    assert (
        get_sql_operation("with active_users as (select * from users) select * from active_users")
        == DatabaseOperation.SELECT
    )
    assert get_sql_operation("insert into users (name) values ('Ada')") == DatabaseOperation.INSERT
    assert get_sql_operation("update users set name = 'Ada'") == DatabaseOperation.UPDATE
    assert get_sql_operation("delete from users where id = 1") == DatabaseOperation.DELETE
    assert get_sql_operation("create table users (id int)") == DatabaseOperation.OTHER


def test_get_sql_table_detects_primary_table():
    assert get_sql_table("select * from public.users where id = 1") == "public.users"
    assert get_sql_table("insert into users (name) values ('Ada')") == "users"
    assert get_sql_table("update users set name = 'Ada'") == "users"
    assert get_sql_table("delete from users where id = 1") == "users"


def test_summarize_sql_strips_comments_and_truncates():
    statement = "-- comment\nSELECT * FROM users WHERE name = 'Ada'"

    assert summarize_sql(statement, max_length=20) == "SELECT * FROM use..."


def test_count_sql_parameters_handles_common_parameter_shapes():
    assert count_sql_parameters(None) is None
    assert count_sql_parameters({"id": 1, "email": "a@example.com"}) == 2
    assert count_sql_parameters([1, "a@example.com"]) == 2
    assert count_sql_parameters("raw") == 1


def test_build_sql_observation_respects_capture_config():
    observation = build_sql_observation(
        statement="SELECT * FROM users WHERE id = :id",
        duration_ms=12.5,
        parameters={"id": 1},
        rowcount=1,
        system="postgresql",
        driver="psycopg",
        config=DatabaseTelemetryConfig(capture_normalized_sql=True),
    )

    assert observation.system == "postgresql"
    assert observation.driver == "psycopg"
    assert observation.operation == DatabaseOperation.SELECT
    assert observation.table == "users"
    assert observation.duration_ms == 12.5
    assert observation.rowcount == 1
    assert observation.parameter_count == 1
    assert observation.statement_summary == "SELECT * FROM users WHERE id = :id"
    assert observation.statement_normalized == "SELECT * FROM users WHERE id = ?"
    assert observation.fingerprint_id is not None
