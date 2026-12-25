# pyright: reportTypedDictNotRequiredAccess=false

import os
import re
import sys
import unittest
from unittest import mock
from urllib.parse import quote, uses_netloc

import dj_database_url

POSTGIS_URL = "postgis://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com:5431/d8r82722r2kuvn"


class DatabaseTestSuite(unittest.TestCase):
    def test_postgres_parsing(self) -> None:
        url = dj_database_url.parse(
            "postgres://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com:5431/d8r82722r2kuvn"
        )

        assert url["ENGINE"] == "django.db.backends.postgresql"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "uf07k1i6d8ia0v"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == 5431

    def test_postgres_unix_socket_parsing(self) -> None:
        url = dj_database_url.parse(
            "postgres://%2Fvar%2Frun%2Fpostgresql/d8r82722r2kuvn"
        )

        assert url["ENGINE"] == "django.db.backends.postgresql"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "/var/run/postgresql"
        assert url["USER"] == ""
        assert url["PASSWORD"] == ""
        assert url["PORT"] == ""

        url = dj_database_url.parse(
            "postgres://%2FUsers%2Fpostgres%2FRuN/d8r82722r2kuvn"
        )

        assert url["ENGINE"] == "django.db.backends.postgresql"
        assert url["HOST"] == "/Users/postgres/RuN"
        assert url["USER"] == ""
        assert url["PASSWORD"] == ""
        assert url["PORT"] == ""

    def test_postgres_google_cloud_parsing(self) -> None:
        url = dj_database_url.parse(
            "postgres://uf07k1i6d8ia0v:wegauwhgeuioweg@%2Fcloudsql%2Fproject_id%3Aregion%3Ainstance_id/d8r82722r2kuvn"
        )

        assert url["ENGINE"] == "django.db.backends.postgresql"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "/cloudsql/project_id:region:instance_id"
        assert url["USER"] == "uf07k1i6d8ia0v"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == ""

    def test_ipv6_parsing(self) -> None:
        url = dj_database_url.parse(
            "postgres://ieRaekei9wilaim7:wegauwhgeuioweg@[2001:db8:1234::1234:5678:90af]:5431/d8r82722r2kuvn"
        )

        assert url["ENGINE"] == "django.db.backends.postgresql"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "2001:db8:1234::1234:5678:90af"
        assert url["USER"] == "ieRaekei9wilaim7"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == 5431

    def test_postgres_search_path_parsing(self) -> None:
        url = dj_database_url.parse(
            "postgres://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com:5431/d8r82722r2kuvn?currentSchema=otherschema"
        )
        assert url["ENGINE"] == "django.db.backends.postgresql"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "uf07k1i6d8ia0v"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == 5431
        assert url["OPTIONS"]["options"] == "-c search_path=otherschema"
        assert "currentSchema" not in url["OPTIONS"]

    def test_postgres_search_path_escapes_spaces(self) -> None:
        # libpq splits the `options` string on unescaped spaces, so a schema
        # name containing one must not be emitted as further arguments.
        url = dj_database_url.parse(
            "postgres://u:p@host:5431/db?currentSchema=my%20schema"
        )
        assert url["OPTIONS"]["options"] == "-c search_path=my\\ schema"

    def test_postgres_search_path_escapes_backslashes(self) -> None:
        url = dj_database_url.parse(
            "postgres://u:p@host:5431/db?currentSchema=my%5Cschema"
        )
        assert url["OPTIONS"]["options"] == "-c search_path=my\\\\schema"

    def test_postgres_search_path_accepts_non_string_values(self) -> None:
        # digit-only query values are coerced to int before this hook runs
        url = dj_database_url.parse("postgres://u:p@host:5431/db?currentSchema=123")
        assert url["OPTIONS"]["options"] == "-c search_path=123"

    def test_postgres_search_path_escapes_every_libpq_separator(self) -> None:
        # `pg_split_opts` terminates an argument on isspace(), not on the space
        # character alone, so every one of these must be escaped or it splits
        # the options string and the rest is read as further arguments.
        for encoded, raw in (
            ("%20", " "),
            ("%09", "\t"),
            ("%0A", "\n"),
            ("%0B", "\v"),
            ("%0C", "\f"),
            ("%0D", "\r"),
        ):
            with self.subTest(separator=repr(raw)):
                url = dj_database_url.parse(
                    f"postgres://u:p@host:5431/db?currentSchema=a{encoded}b"
                )
                assert url["OPTIONS"]["options"] == f"-c search_path=a\\{raw}b"

    def test_postgres_search_path_survives_the_libpq_splitter(self) -> None:
        # Round-trip against the rule `pg_split_opts` implements: whatever the
        # schema name contains, the escaped string must come back out as
        # exactly two arguments with the name intact.
        separators = " \t\n\v\f\r"

        def split_opts(optstr: str) -> list[str]:
            # Port of `pg_split_opts`: arguments are separated by isspace(),
            # which in the C locale is exactly `separators`, and a backslash
            # escapes the character that follows it.
            argv, index, length = [], 0, len(optstr)
            while index < length:
                while index < length and optstr[index] in separators:
                    index += 1
                if index >= length:
                    break
                current, escaped = [], False
                while index < length:
                    char = optstr[index]
                    if char in separators and not escaped:
                        break
                    if not escaped and char == "\\":
                        escaped = True
                    else:
                        escaped = False
                        current.append(char)
                    index += 1
                argv.append("".join(current))
            return argv

        # the port reproduces pg_split_opts on inputs with known results
        assert split_opts("") == []
        assert split_opts("  -c  foo  ") == ["-c", "foo"]
        assert split_opts("a\\ b") == ["a b"]

        base = "postgres://u:p@host:5431/db?currentSchema="
        for schema in (
            "public",
            "a b",
            "a\tb",
            "a\nb",
            "a\vb",
            "a\fb",
            "a\rb",
            "a\\b",
            "a\\\tb",
            "public,other",
        ):
            with self.subTest(schema=repr(schema)):
                url = base + quote(schema, safe="")
                options = dj_database_url.parse(url)["OPTIONS"]["options"]
                assert split_opts(options) == ["-c", f"search_path={schema}"]

    def test_postgres_parsing_with_special_characters(self) -> None:
        url = dj_database_url.parse(
            "postgres://%23user:%23password@ec2-107-21-253-135.compute-1.amazonaws.com:5431/%23database"
        )

        assert url["ENGINE"] == "django.db.backends.postgresql"
        assert url["NAME"] == "#database"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "#user"
        assert url["PASSWORD"] == "#password"
        assert url["PORT"] == 5431

    def test_postgres_parsing_with_int_bool_str_query_string(self) -> None:
        url = dj_database_url.parse(
            "postgres://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com:5431/d8r82722r2kuvn?server_side_binding=true&timeout=20&service=my_service&passfile=.my_pgpass"
        )

        assert url["ENGINE"] == "django.db.backends.postgresql"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "uf07k1i6d8ia0v"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == 5431
        assert url["OPTIONS"]["server_side_binding"] is True
        assert url["OPTIONS"]["timeout"] == 20
        assert url["OPTIONS"]["service"] == "my_service"
        assert url["OPTIONS"]["passfile"] == ".my_pgpass"

    def test_options_string_overrides_keep_zero_padded_values(self) -> None:
        url = dj_database_url.parse(
            "postgres://u:p@h:5432/db?passfile=0001&application_name=007"
        )

        assert url["OPTIONS"]["passfile"] == "0001"
        assert url["OPTIONS"]["application_name"] == "007"

    def test_options_string_overrides_are_case_insensitive(self) -> None:
        url = dj_database_url.parse("postgres://u:p@h:5432/db?PASSFILE=0001")

        assert url["OPTIONS"]["PASSFILE"] == "0001"

    def test_options_int_fallback_requires_round_trip(self) -> None:
        # Unlisted options keep the autodetect fallback, but only when the
        # int conversion preserves the value's representation.
        url = dj_database_url.parse(
            "postgres://u:p@h:5432/db?connect_timeout=3&statement_timeout=03"
        )

        assert url["OPTIONS"]["connect_timeout"] == 3
        assert url["OPTIONS"]["statement_timeout"] == "03"

    def test_options_non_ascii_digits_stay_strings(self) -> None:
        # "٣٣" (Arabic-Indic digits) passes isdigit() but must not become 33.
        url = dj_database_url.parse(
            "postgres://u:p@h:5432/db?connect_timeout=%D9%A3%D9%A3"
        )

        assert url["OPTIONS"]["connect_timeout"] == "٣٣"

    @unittest.skipUnless(
        hasattr(sys, "set_int_max_str_digits"), "requires an integer conversion limit"
    )
    def test_options_exceeding_integer_conversion_limit_stay_strings(self) -> None:
        previous_limit = sys.get_int_max_str_digits()
        try:
            sys.set_int_max_str_digits(640)
            for value in ("1" * 641, "0" * 641):
                with self.subTest(value=value[:1]):
                    url = dj_database_url.parse("postgres://u:p@h/db?custom=" + value)
                    assert url["OPTIONS"]["custom"] == value

            url = dj_database_url.parse("postgres://u:p@h/db?custom=" + "1" * 640)
            assert url["OPTIONS"]["custom"] == int("1" * 640)
        finally:
            sys.set_int_max_str_digits(previous_limit)

    def test_options_bool_values_unchanged(self) -> None:
        url = dj_database_url.parse(
            "postgres://u:p@h:5432/db?server_side_binding=true&keepalives=false"
        )

        assert url["OPTIONS"]["server_side_binding"] is True
        assert url["OPTIONS"]["keepalives"] is False

    def test_postgis_parsing(self) -> None:
        url = dj_database_url.parse(
            "postgis://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com:5431/d8r82722r2kuvn"
        )

        assert url["ENGINE"] == "django.contrib.gis.db.backends.postgis"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "uf07k1i6d8ia0v"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == 5431

    def test_postgis_search_path_parsing(self) -> None:
        url = dj_database_url.parse(
            "postgis://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com:5431/d8r82722r2kuvn?currentSchema=otherschema"
        )
        assert url["ENGINE"] == "django.contrib.gis.db.backends.postgis"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "uf07k1i6d8ia0v"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == 5431
        assert url["OPTIONS"]["options"] == "-c search_path=otherschema"
        assert "currentSchema" not in url["OPTIONS"]

    def test_mysql_gis_parsing(self) -> None:
        url = dj_database_url.parse(
            "mysqlgis://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com:5431/d8r82722r2kuvn"
        )

        assert url["ENGINE"] == "django.contrib.gis.db.backends.mysql"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "uf07k1i6d8ia0v"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == 5431

    def test_mysql_connector_parsing(self) -> None:
        url = dj_database_url.parse(
            "mysql-connector://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com:5431/d8r82722r2kuvn"
        )

        assert url["ENGINE"] == "mysql.connector.django"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "uf07k1i6d8ia0v"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == 5431

    def test_config_test_options(self) -> None:
        with mock.patch.dict(
            os.environ,
            {
                "DATABASE_URL": "postgres://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com:5431/d8r82722r2kuvn?"
            },
        ):
            test_db_config = {
                'NAME': 'mytestdatabase',
            }
            url = dj_database_url.config(test_options=test_db_config)

        assert url['TEST']['NAME'] == 'mytestdatabase'

    def test_cleardb_parsing(self) -> None:
        url = dj_database_url.parse(
            "mysql://bea6eb025ca0d8:69772142@us-cdbr-east.cleardb.com/heroku_97681db3eff7580?reconnect=true"
        )

        assert url["ENGINE"] == "django.db.backends.mysql"
        assert url["NAME"] == "heroku_97681db3eff7580"
        assert url["HOST"] == "us-cdbr-east.cleardb.com"
        assert url["USER"] == "bea6eb025ca0d8"
        assert url["PASSWORD"] == "69772142"
        assert url["PORT"] == ""

    def test_database_url(self) -> None:
        with mock.patch.dict(os.environ, clear=True):
            a = dj_database_url.config()
        assert not a

        with mock.patch.dict(
            os.environ,
            {
                "DATABASE_URL": "postgres://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com:5431/d8r82722r2kuvn"
            },
        ):
            url = dj_database_url.config()

        assert url["ENGINE"] == "django.db.backends.postgresql"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "uf07k1i6d8ia0v"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == 5431

    def test_empty_sqlite_url(self) -> None:
        url = dj_database_url.parse("sqlite://")

        assert url["ENGINE"] == "django.db.backends.sqlite3"
        assert url["NAME"] == ":memory:"

    def test_memory_sqlite_url(self) -> None:
        url = dj_database_url.parse("sqlite://:memory:")

        assert url["ENGINE"] == "django.db.backends.sqlite3"
        assert url["NAME"] == ":memory:"

    def test_sqlite_relative_url(self) -> None:
        url = "sqlite:///db.sqlite3"
        config = dj_database_url.parse(url)

        assert config["ENGINE"] == "django.db.backends.sqlite3"
        assert config["NAME"] == "db.sqlite3"

    def test_sqlite_absolute_url(self) -> None:
        # 4 slashes are needed:
        # two are part of scheme
        # one separates host:port from path
        # and the fourth goes to "NAME" value
        url = "sqlite:////db.sqlite3"
        config = dj_database_url.parse(url)

        assert config["ENGINE"] == "django.db.backends.sqlite3"
        assert config["NAME"] == "/db.sqlite3"

    def test_parse_engine_setting(self) -> None:
        engine = "django_mysqlpool.backends.mysqlpool"
        url = dj_database_url.parse(
            "mysql://bea6eb025ca0d8:69772142@us-cdbr-east.cleardb.com/heroku_97681db3eff7580?reconnect=true",
            engine,
        )

        assert url["ENGINE"] == engine

    def test_config_engine_setting(self) -> None:
        engine = "django_mysqlpool.backends.mysqlpool"
        with mock.patch.dict(
            os.environ,
            {
                "DATABASE_URL": "mysql://bea6eb025ca0d8:69772142@us-cdbr-east.cleardb.com/heroku_97681db3eff7580?reconnect=true"
            },
        ):
            url = dj_database_url.config(engine=engine)

        assert url["ENGINE"] == engine

    def test_parse_conn_max_age_setting(self) -> None:
        conn_max_age = 600
        url = dj_database_url.parse(
            "mysql://bea6eb025ca0d8:69772142@us-cdbr-east.cleardb.com/heroku_97681db3eff7580?reconnect=true",
            conn_max_age=conn_max_age,
        )

        assert url["CONN_MAX_AGE"] == conn_max_age

    def test_config_conn_max_age_setting_none(self) -> None:
        conn_max_age = None
        with mock.patch.dict(
            os.environ,
            {
                "DATABASE_URL": "mysql://bea6eb025ca0d8:69772142@us-cdbr-east.cleardb.com/heroku_97681db3eff7580?reconnect=true"
            },
        ):
            url = dj_database_url.config(conn_max_age=conn_max_age)

        assert url["CONN_MAX_AGE"] == conn_max_age

    def test_database_url_with_options(self) -> None:
        # Test full options
        with mock.patch.dict(
            os.environ,
            {
                "DATABASE_URL": "postgres://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com:5431/d8r82722r2kuvn?sslrootcert=rds-combined-ca-bundle.pem&sslmode=verify-full"
            },
        ):
            url = dj_database_url.config()

        assert url["ENGINE"] == "django.db.backends.postgresql"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "uf07k1i6d8ia0v"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == 5431
        assert url["OPTIONS"] == {
            "sslrootcert": "rds-combined-ca-bundle.pem",
            "sslmode": "verify-full",
        }

        # Test empty options
        with mock.patch.dict(
            os.environ,
            {
                "DATABASE_URL": "postgres://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com:5431/d8r82722r2kuvn?"
            },
        ):
            url = dj_database_url.config()
        assert "OPTIONS" not in url

    def test_mysql_database_url_with_sslca_options(self) -> None:
        with mock.patch.dict(
            os.environ,
            {
                "DATABASE_URL": "mysql://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com:3306/d8r82722r2kuvn?ssl-ca=rds-combined-ca-bundle.pem"
            },
        ):
            url = dj_database_url.config()

        assert url["ENGINE"] == "django.db.backends.mysql"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "uf07k1i6d8ia0v"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == 3306
        assert url["OPTIONS"] == {"ssl": {"ca": "rds-combined-ca-bundle.pem"}}

        # Test empty options
        with mock.patch.dict(
            os.environ,
            {
                "DATABASE_URL": "mysql://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com:3306/d8r82722r2kuvn?"
            },
        ):
            url = dj_database_url.config()
        assert "OPTIONS" not in url

    def test_oracle_parsing(self) -> None:
        url = dj_database_url.parse("oracle://scott:tiger@oraclehost:1521/hr")

        assert url["ENGINE"] == "django.db.backends.oracle"
        assert url["NAME"] == "hr"
        assert url["HOST"] == "oraclehost"
        assert url["USER"] == "scott"
        assert url["PASSWORD"] == "tiger"
        assert url["PORT"] == "1521"

    def test_oracle_gis_parsing(self) -> None:
        url = dj_database_url.parse("oraclegis://scott:tiger@oraclehost:1521/hr")

        assert url["ENGINE"] == "django.contrib.gis.db.backends.oracle"
        assert url["NAME"] == "hr"
        assert url["HOST"] == "oraclehost"
        assert url["USER"] == "scott"
        assert url["PASSWORD"] == "tiger"
        assert url["PORT"] == 1521

    def test_oracle_dsn_parsing(self) -> None:
        url = dj_database_url.parse(
            "oracle://scott:tiger@/"
            "(DESCRIPTION=(ADDRESS_LIST=(ADDRESS=(PROTOCOL=TCP)"
            "(HOST=oraclehost)(PORT=1521)))"
            "(CONNECT_DATA=(SID=hr)))"
        )

        assert url["ENGINE"] == "django.db.backends.oracle"
        assert url["USER"] == "scott"
        assert url["PASSWORD"] == "tiger"
        assert url["HOST"] == ""
        assert url["PORT"] == ""

        dsn = (
            "(DESCRIPTION=(ADDRESS_LIST=(ADDRESS=(PROTOCOL=TCP)"
            "(HOST=oraclehost)(PORT=1521)))"
            "(CONNECT_DATA=(SID=hr)))"
        )

        assert url["NAME"] == dsn

    def test_oracle_tns_parsing(self) -> None:
        url = dj_database_url.parse("oracle://scott:tiger@/tnsname")

        assert url["ENGINE"] == "django.db.backends.oracle"
        assert url["USER"] == "scott"
        assert url["PASSWORD"] == "tiger"
        assert url["NAME"] == "tnsname"
        assert url["HOST"] == ""
        assert url["PORT"] == ""

    def test_redshift_parsing(self) -> None:
        url = dj_database_url.parse(
            "redshift://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com:5439/d8r82722r2kuvn?currentSchema=otherschema"
        )

        assert url["ENGINE"] == "django_redshift_backend"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "uf07k1i6d8ia0v"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == 5439
        assert url["OPTIONS"]["options"] == "-c search_path=otherschema"
        assert "currentSchema" not in url["OPTIONS"]

    def test_mssql_parsing(self) -> None:
        url = dj_database_url.parse(
            "mssql://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com/d8r82722r2kuvn?driver=ODBC Driver 13 for SQL Server"
        )

        assert url["ENGINE"] == "sql_server.pyodbc"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "uf07k1i6d8ia0v"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == ""
        assert url["OPTIONS"]["driver"] == "ODBC Driver 13 for SQL Server"
        assert "currentSchema" not in url["OPTIONS"]

    def test_mssql_instance_port_parsing(self) -> None:
        url = dj_database_url.parse(
            "mssql://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com\\insnsnss:12345/d8r82722r2kuvn?driver=ODBC Driver 13 for SQL Server"
        )

        assert url["ENGINE"] == "sql_server.pyodbc"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com\\insnsnss"
        assert url["USER"] == "uf07k1i6d8ia0v"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == "12345"
        assert url["OPTIONS"]["driver"] == "ODBC Driver 13 for SQL Server"
        assert "currentSchema" not in url["OPTIONS"]

    def test_cockroach(self) -> None:
        url = dj_database_url.parse(
            "cockroach://testuser:testpass@testhost:26257/cockroach?sslmode=verify-full&sslrootcert=/certs/ca.crt&sslcert=/certs/client.myprojectuser.crt&sslkey=/certs/client.myprojectuser.key"
        )
        assert url['ENGINE'] == 'django_cockroachdb'
        assert url['NAME'] == 'cockroach'
        assert url['HOST'] == 'testhost'
        assert url['USER'] == 'testuser'
        assert url['PASSWORD'] == 'testpass'
        assert url['PORT'] == 26257
        assert url['OPTIONS']['sslmode'] == 'verify-full'
        assert url['OPTIONS']['sslrootcert'] == '/certs/ca.crt'
        assert url['OPTIONS']['sslcert'] == '/certs/client.myprojectuser.crt'
        assert url['OPTIONS']['sslkey'] == '/certs/client.myprojectuser.key'

    def test_mssqlms_parsing(self) -> None:
        url = dj_database_url.parse(
            "mssqlms://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com/d8r82722r2kuvn?driver=ODBC Driver 13 for SQL Server"
        )

        assert url["ENGINE"] == "mssql"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "uf07k1i6d8ia0v"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == ""
        assert url["OPTIONS"]["driver"] == "ODBC Driver 13 for SQL Server"
        assert "currentSchema" not in url["OPTIONS"]

    def test_timescale_parsing(self) -> None:
        url = dj_database_url.parse(
            "timescale://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com:5431/d8r82722r2kuvn"
        )

        assert url["ENGINE"] == "timescale.db.backends.postgresql"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "uf07k1i6d8ia0v"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == 5431

    def test_timescale_unix_socket_parsing(self) -> None:
        url = dj_database_url.parse(
            "timescale://%2Fvar%2Frun%2Fpostgresql/d8r82722r2kuvn"
        )

        assert url["ENGINE"] == "timescale.db.backends.postgresql"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "/var/run/postgresql"
        assert url["USER"] == ""
        assert url["PASSWORD"] == ""
        assert url["PORT"] == ""

        url = dj_database_url.parse(
            "timescale://%2FUsers%2Fpostgres%2FRuN/d8r82722r2kuvn"
        )

        assert url["ENGINE"] == "timescale.db.backends.postgresql"
        assert url["HOST"] == "/Users/postgres/RuN"
        assert url["USER"] == ""
        assert url["PASSWORD"] == ""
        assert url["PORT"] == ""

    def test_timescale_ipv6_parsing(self) -> None:
        url = dj_database_url.parse(
            "timescale://ieRaekei9wilaim7:wegauwhgeuioweg@[2001:db8:1234::1234:5678:90af]:5431/d8r82722r2kuvn"
        )

        assert url["ENGINE"] == "timescale.db.backends.postgresql"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "2001:db8:1234::1234:5678:90af"
        assert url["USER"] == "ieRaekei9wilaim7"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == 5431

    def test_timescale_search_path_parsing(self) -> None:
        url = dj_database_url.parse(
            "timescale://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com:5431/d8r82722r2kuvn?currentSchema=otherschema"
        )
        assert url["ENGINE"] == "timescale.db.backends.postgresql"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "uf07k1i6d8ia0v"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == 5431
        assert url["OPTIONS"]["options"] == "-c search_path=otherschema"
        assert "currentSchema" not in url["OPTIONS"]

    def test_timescale_parsing_with_special_characters(self) -> None:
        url = dj_database_url.parse(
            "timescale://%23user:%23password@ec2-107-21-253-135.compute-1.amazonaws.com:5431/%23database"
        )

        assert url["ENGINE"] == "timescale.db.backends.postgresql"
        assert url["NAME"] == "#database"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "#user"
        assert url["PASSWORD"] == "#password"
        assert url["PORT"] == 5431

    def test_timescalegis_parsing(self) -> None:
        url = dj_database_url.parse(
            "timescalegis://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com:5431/d8r82722r2kuvn"
        )

        assert url["ENGINE"] == "timescale.db.backends.postgis"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "uf07k1i6d8ia0v"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == 5431

    def test_timescalegis_unix_socket_parsing(self) -> None:
        url = dj_database_url.parse(
            "timescalegis://%2Fvar%2Frun%2Fpostgresql/d8r82722r2kuvn"
        )

        assert url["ENGINE"] == "timescale.db.backends.postgis"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "/var/run/postgresql"
        assert url["USER"] == ""
        assert url["PASSWORD"] == ""
        assert url["PORT"] == ""

        url = dj_database_url.parse(
            "timescalegis://%2FUsers%2Fpostgres%2FRuN/d8r82722r2kuvn"
        )

        assert url["ENGINE"] == "timescale.db.backends.postgis"
        assert url["HOST"] == "/Users/postgres/RuN"
        assert url["USER"] == ""
        assert url["PASSWORD"] == ""
        assert url["PORT"] == ""

    def test_timescalegis_ipv6_parsing(self) -> None:
        url = dj_database_url.parse(
            "timescalegis://ieRaekei9wilaim7:wegauwhgeuioweg@[2001:db8:1234::1234:5678:90af]:5431/d8r82722r2kuvn"
        )

        assert url["ENGINE"] == "timescale.db.backends.postgis"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "2001:db8:1234::1234:5678:90af"
        assert url["USER"] == "ieRaekei9wilaim7"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == 5431

    def test_timescalegis_search_path_parsing(self) -> None:
        url = dj_database_url.parse(
            "timescalegis://uf07k1i6d8ia0v:wegauwhgeuioweg@ec2-107-21-253-135.compute-1.amazonaws.com:5431/d8r82722r2kuvn?currentSchema=otherschema"
        )
        assert url["ENGINE"] == "timescale.db.backends.postgis"
        assert url["NAME"] == "d8r82722r2kuvn"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "uf07k1i6d8ia0v"
        assert url["PASSWORD"] == "wegauwhgeuioweg"
        assert url["PORT"] == 5431
        assert url["OPTIONS"]["options"] == "-c search_path=otherschema"
        assert "currentSchema" not in url["OPTIONS"]

    def test_timescalegis_parsing_with_special_characters(self) -> None:
        url = dj_database_url.parse(
            "timescalegis://%23user:%23password@ec2-107-21-253-135.compute-1.amazonaws.com:5431/%23database"
        )

        assert url["ENGINE"] == "timescale.db.backends.postgis"
        assert url["NAME"] == "#database"
        assert url["HOST"] == "ec2-107-21-253-135.compute-1.amazonaws.com"
        assert url["USER"] == "#user"
        assert url["PASSWORD"] == "#password"
        assert url["PORT"] == 5431

    def test_persistent_connection_variables(self) -> None:
        url = dj_database_url.parse(
            "sqlite://myfile.db", conn_max_age=600, conn_health_checks=True
        )

        assert url["CONN_MAX_AGE"] == 600
        assert url["CONN_HEALTH_CHECKS"] is True

    def test_sqlite_memory_persistent_connection_variables(self) -> None:
        # memory sqlite ignores connection.close(), so persistent connection
        # variables aren’t required
        url = dj_database_url.parse(
            "sqlite://:memory:", conn_max_age=600, conn_health_checks=True
        )

        assert "CONN_MAX_AGE" not in url
        assert "CONN_HEALTH_CHECKS" not in url

    @mock.patch.dict(
        os.environ,
        {"DATABASE_URL": "postgres://user:password@instance.amazonaws.com:5431/d8r8?"},
    )
    def test_persistent_connection_variables_config(self) -> None:
        url = dj_database_url.config(conn_max_age=600, conn_health_checks=True)

        assert url["CONN_MAX_AGE"] == 600
        assert url["CONN_HEALTH_CHECKS"] is True

    def test_no_env_variable(self) -> None:
        with self.assertLogs() as cm:
            with mock.patch.dict(os.environ, clear=True):
                url = dj_database_url.config()
            assert url == {}, url
        assert cm.output == [
            'WARNING:dj_database_url:No DATABASE_URL environment variable set, and so no databases setup'
        ], cm.output

    def test_credentials_unquoted__raise_value_error(self) -> None:
        expected_message = (
            "This string is not a valid url, possibly because some of its parts "
            r"is not properly urllib.parse.quote()'ed."
        )
        with self.assertRaisesRegex(ValueError, re.escape(expected_message)):
            dj_database_url.parse("postgres://user:passw#ord!@localhost/foobar")

    def test_credentials_quoted__ok(self) -> None:
        url = "postgres://user%40domain:p%23ssword!@localhost/foobar"
        config = dj_database_url.parse(url)
        assert config["USER"] == "user@domain"
        assert config["PASSWORD"] == "p#ssword!"

    def test_unknown_scheme__raise_value_error(self) -> None:
        expected_message = (
            "Scheme 'unknown-scheme://' is unknown. "
            "Did you forget to register custom backend? Following schemes have registered backends:"
        )
        with self.assertRaisesRegex(ValueError, re.escape(expected_message)):
            dj_database_url.parse("unknown-scheme://user:password@localhost/foobar")

    def test_database_url_error_hierarchy(self) -> None:
        assert issubclass(dj_database_url.DatabaseURLError, ValueError)
        assert issubclass(dj_database_url.ParseError, dj_database_url.DatabaseURLError)
        assert issubclass(dj_database_url.ParseError, ValueError)
        assert issubclass(
            dj_database_url.UnknownSchemeError, dj_database_url.DatabaseURLError
        )
        assert issubclass(dj_database_url.UnknownSchemeError, ValueError)

        with self.assertRaises(dj_database_url.DatabaseURLError) as cm_parse:
            dj_database_url.parse("postgres://user:passw#ord!@localhost/foobar")
        assert isinstance(cm_parse.exception, dj_database_url.ParseError)

        with self.assertRaises(dj_database_url.DatabaseURLError) as cm_scheme:
            dj_database_url.parse("unknown-scheme://user:password@localhost/foobar")
        assert isinstance(cm_scheme.exception, dj_database_url.UnknownSchemeError)

    def test_register_multiple_times__no_duplicates_in_uses_netloc(self) -> None:
        # make sure that when register() function is misused,
        # it won't pollute urllib.parse.uses_netloc list with duplicates.
        # Otherwise, it might cause performance issue if some code assumes that
        # that list is short and performs linear search on it.
        dj_database_url.register("django.contrib.db.backends.bag_end", "bag-end")
        dj_database_url.register("django.contrib.db.backends.bag_end", "bag-end")
        assert len(uses_netloc) == len(set(uses_netloc))

    @mock.patch.dict(
        os.environ,
        {"DATABASE_URL": "postgres://user:password@instance.amazonaws.com:5431/d8r8?"},
    )
    def test_ssl_require_postgres(self) -> None:
        url = dj_database_url.config(ssl_require=True)
        assert url["OPTIONS"] == {'sslmode': 'require'}

    @mock.patch.dict(
        os.environ,
        {"DATABASE_URL": "mysql://user:password@instance.amazonaws.com:3306/dbname"},
    )
    def test_ssl_require_mysql(self) -> None:
        url = dj_database_url.config(ssl_require=True)
        assert url["OPTIONS"] == {"ssl_mode": "REQUIRED"}

    @mock.patch.dict(
        os.environ,
        {"DATABASE_URL": "mssqlms://user:password@instance.amazonaws.com:1234/dbname"},
    )
    def test_ssl_require_mssql(self) -> None:
        url = dj_database_url.config(ssl_require=True)
        assert url["OPTIONS"] == {"extra_params": "Encrypt=yes"}

    @mock.patch.dict(
        os.environ,
        {
            "DATABASE_URL": (
                "mssql://user:password@instance.amazonaws.com:1234/dbname"
                "?extra_params=TrustServerCertificate=yes"
            )
        },
    )
    def test_ssl_require_mssql_existing_extra_params(self) -> None:
        url = dj_database_url.config(ssl_require=True)
        assert url["OPTIONS"] == {
            "extra_params": "TrustServerCertificate=yes;Encrypt=yes"
        }

    @mock.patch.dict(
        os.environ,
        {
            "DATABASE_URL": (
                "mssql://user:password@instance.amazonaws.com:1234/dbname"
                "?extra_params=Encrypt=yes"
            )
        },
    )
    def test_ssl_require_mssql_already_encrypted(self) -> None:
        url = dj_database_url.config(ssl_require=True)
        # Should NOT append Encrypt=yes again
        assert url["OPTIONS"] == {"extra_params": "Encrypt=yes"}

    @mock.patch.dict(
        os.environ,
        {"DATABASE_URL": "sqlite://foo.db"},
    )
    def test_ssl_require_sqlite(self) -> None:
        url = dj_database_url.config(ssl_require=True)
        assert url['ENGINE'] == 'django.db.backends.sqlite3'
        assert url['HOST'] == 'foo.db'

    def test_options_int_values(self) -> None:
        """Ensure that options with integer values are parsed correctly."""
        url = dj_database_url.parse(
            "mysql://user:pw@127.0.0.1:15036/db?connect_timeout=3"
        )
        assert url["OPTIONS"] == {'connect_timeout': 3}

    @mock.patch.dict(
        os.environ,
        {"DATABASE_URL": "postgres://user:password@instance.amazonaws.com:5431/d8r8?"},
    )
    def test_server_side_cursors__config(self) -> None:
        url = dj_database_url.config(disable_server_side_cursors=True)

        assert url["DISABLE_SERVER_SIDE_CURSORS"] is True

    def test_pool_option_bool(self) -> None:
        enabled = dj_database_url.parse(
            "postgres://user:password@localhost:5432/db", pool=True
        )
        assert enabled["OPTIONS"] == {"pool": True}

        disabled = dj_database_url.parse(
            "postgres://user:password@localhost:5432/db", pool=False
        )
        assert disabled["OPTIONS"] == {"pool": False}

    def test_pool_option_dict(self) -> None:
        parsed = dj_database_url.parse(
            "postgres://user:password@localhost:5432/db",
            pool={"min_size": 2, "max_size": 4},
        )
        assert parsed["OPTIONS"] == {"pool": {"min_size": 2, "max_size": 4}}

    def test_pool_option_config(self) -> None:
        with mock.patch.dict(
            os.environ,
            {"DATABASE_URL": "postgres://user:password@localhost:5432/db"},
        ):
            assert dj_database_url.config(pool=True)["OPTIONS"] == {"pool": True}
            assert dj_database_url.config(pool={"min_size": 2})["OPTIONS"] == {
                "pool": {"min_size": 2}
            }

    def test_pool_option_query_params(self) -> None:
        bool_parsed = dj_database_url.parse(
            "postgres://user:password@localhost:5432/db?pool=true"
        )
        assert bool_parsed["OPTIONS"] == {"pool": True}

        dict_parsed = dj_database_url.parse(
            "postgres://user:password@localhost:5432/db?pool__min_size=2&pool__max_size=4"
        )
        assert dict_parsed["OPTIONS"] == {"pool": {"min_size": 2, "max_size": 4}}

    def test_pool_option_query_and_kwarg_merge(self) -> None:
        merged = dj_database_url.parse(
            "postgres://user:password@localhost:5432/db?pool__min_size=2&pool__max_size=4",
            pool={"max_size": 8, "timeout": 10},
        )
        assert merged["OPTIONS"] == {
            "pool": {"min_size": 2, "max_size": 8, "timeout": 10}
        }

        overridden = dj_database_url.parse(
            "postgres://user:password@localhost:5432/db?pool__min_size=2",
            pool=False,
        )
        assert overridden["OPTIONS"] == {"pool": False}

    def test_pool_option_default_none_omits_options(self) -> None:
        parsed = dj_database_url.parse("postgres://user:password@localhost:5432/db")
        assert "OPTIONS" not in parsed


if __name__ == "__main__":
    unittest.main()
