import logging
import os
import urllib.parse as urlparse
from collections.abc import Callable
from typing import Any, TypedDict

DEFAULT_ENV = "DATABASE_URL"
ENGINE_SCHEMES: dict[str, "Engine"] = {}

logger = logging.getLogger(__name__)

MYSQL_BACKEND = "django.db.backends.mysql"
MYSQL_GIS_BACKEND = "django.contrib.gis.db.backends.mysql"
POSTGRESQL_BACKEND = "django.db.backends.postgresql"
POSTGIS_BACKEND = "django.contrib.gis.db.backends.postgis"
REDSHIFT_BACKEND = "django_redshift_backend"
COCKROACH_BACKEND = "django_cockroachdb"
TIMESCALE_BACKEND = "timescale.db.backends.postgresql"
TIMESCALE_GIS_BACKEND = "timescale.db.backends.postgis"
MSSQL_BACKEND = "mssql"
MSSQL_PYODBC_BACKEND = "sql_server.pyodbc"
SQLITE_BACKEND = "django.db.backends.sqlite3"
SPATIALITE_GIS_BACKEND = "django.contrib.gis.db.backends.spatialite"
ORACLE_BACKEND = "django.db.backends.oracle"
ORACLE_GIS_BACKEND = "django.contrib.gis.db.backends.oracle"
MYSQL_CONNECTOR_BACKEND = "mysql.connector.django"

MYSQL_BACKENDS = (
    MYSQL_BACKEND,
    MYSQL_GIS_BACKEND,
)
POSTGRES_BACKENDS = (
    POSTGRESQL_BACKEND,
    POSTGIS_BACKEND,
    REDSHIFT_BACKEND,
    COCKROACH_BACKEND,
    TIMESCALE_BACKEND,
    TIMESCALE_GIS_BACKEND,
)
MSSQL_BACKENDS = (
    MSSQL_BACKEND,
    MSSQL_PYODBC_BACKEND,
)


# From https://docs.djangoproject.com/en/stable/ref/settings/#databases
class DBConfig(TypedDict, total=False):
    ATOMIC_REQUESTS: bool
    AUTOCOMMIT: bool
    CONN_MAX_AGE: int | None
    CONN_HEALTH_CHECKS: bool
    DISABLE_SERVER_SIDE_CURSORS: bool
    ENGINE: str
    HOST: str
    NAME: str
    OPTIONS: dict[str, Any]
    PASSWORD: str
    PORT: str | int
    TEST: dict[str, Any]
    TIME_ZONE: str
    USER: str


PostprocessCallable = Callable[[DBConfig], None]
OptionType = int | str | bool


class DatabaseURLError(ValueError):
    """Base exception for all database URL parsing errors."""


class ParseError(DatabaseURLError):
    def __str__(self) -> str:
        return (
            "This string is not a valid url, possibly because some of its parts"
            " is not properly urllib.parse.quote()'ed."
        )


class UnknownSchemeError(DatabaseURLError):
    def __init__(self, scheme: str):
        self.scheme = scheme

    def __str__(self) -> str:
        schemes = ", ".join(sorted(ENGINE_SCHEMES.keys()))
        return (
            f"Scheme '{self.scheme}://' is unknown."
            " Did you forget to register custom backend?"
            f" Following schemes have registered backends: {schemes}."
        )


#: Characters that terminate an argument in the libpq ``options`` string.
#: PostgreSQL's ``pg_split_opts`` splits on ``isspace()``, which in the C
#: locale is these six characters, so escaping the space alone is not enough.
#: Non-ASCII whitespace needs no handling: ``isspace()`` is applied per byte,
#: and a character such as U+00A0 encodes to 0xC2 0xA0, neither of which it
#: matches.
_LIBPQ_OPTION_SEPARATORS = " \t\n\v\f\r"


#: libpq/psycopg connection options whose values are always strings, even
#: when the value looks numeric or boolean. Without this, shape-based
#: autodetection in ``_parse_value`` would silently change the value — e.g.
#: ``passfile=0001`` would reach the driver as the integer ``1``.
#: New driver options not listed here keep the autodetect fallback, so they
#: work without requiring a new release of this package.
_STRING_OPTIONS = frozenset(
    {
        "application_name",
        "client_encoding",
        "dbname",
        "fallback_application_name",
        "host",
        "hostaddr",
        "options",
        "passfile",
        "password",
        "service",
        "sslcert",
        "sslcrl",
        "sslkey",
        "sslmode",
        "sslrootcert",
        "target_session_attrs",
        "user",
    }
)


def _is_plain_int(value: str) -> bool:
    """True only for canonical ASCII decimal integers.

    The conversion is round-trip safe (``str(int(value)) == value``), so
    zero-padded strings such as ``"0001"`` are rejected. ``isascii()`` also
    rejects non-ASCII digits such as ``"٣"`` that ``isdigit()`` accepts but
    ``int()`` would transliterate.
    """
    if not value.isascii() or not value.isdigit():
        return False
    try:
        return str(int(value)) == value
    except ValueError:
        # Python can limit the number of decimal digits accepted by int().
        # Such a query value still belongs to a valid URL; keep it as text.
        return False


def _escape_libpq_option_value(value: str) -> str:
    """Escape a value for the libpq ``options`` connection parameter.

    libpq treats unescaped whitespace in ``options`` as separating
    command-line arguments, so a value containing whitespace would otherwise
    be read as further arguments rather than as part of this one. A backslash
    escapes the next character, and a doubled backslash is a literal one.
    """
    value = value.replace("\\", "\\\\")
    for separator in _LIBPQ_OPTION_SEPARATORS:
        value = value.replace(separator, "\\" + separator)
    return value


def default_postprocess(parsed_config: DBConfig) -> None:
    pass


class Engine:
    def __init__(
        self,
        backend: str,
        postprocess: PostprocessCallable = default_postprocess,
    ):
        self.backend = backend
        self.postprocess = postprocess


def register(
    scheme: str, backend: str
) -> Callable[[PostprocessCallable], PostprocessCallable]:
    engine = Engine(backend)
    if scheme not in ENGINE_SCHEMES:
        urlparse.uses_netloc.append(scheme)
    ENGINE_SCHEMES[scheme] = engine

    def inner(func: PostprocessCallable) -> PostprocessCallable:
        engine.postprocess = func
        return func

    return inner


register("spatialite", SPATIALITE_GIS_BACKEND)
register("mysql-connector", MYSQL_CONNECTOR_BACKEND)
register("mysqlgis", MYSQL_GIS_BACKEND)
register("oraclegis", ORACLE_GIS_BACKEND)
register("cockroach", COCKROACH_BACKEND)


@register("sqlite", SQLITE_BACKEND)
def default_to_in_memory_db(parsed_config: DBConfig) -> None:
    # mimic sqlalchemy behaviour
    if not parsed_config.get("NAME"):
        parsed_config["NAME"] = ":memory:"


@register("oracle", ORACLE_BACKEND)
@register("mssqlms", MSSQL_BACKEND)
@register("mssql", MSSQL_PYODBC_BACKEND)
def stringify_port(parsed_config: DBConfig) -> None:
    parsed_config["PORT"] = str(parsed_config.get("PORT", ""))


@register("mysql", MYSQL_BACKEND)
@register("mysql2", MYSQL_BACKEND)
def apply_ssl_ca(parsed_config: DBConfig) -> None:
    options = parsed_config.get("OPTIONS", {})
    ca = options.pop("ssl-ca", None)
    if ca:
        options["ssl"] = {"ca": ca}


@register("postgres", POSTGRESQL_BACKEND)
@register("postgresql", POSTGRESQL_BACKEND)
@register("pgsql", POSTGRESQL_BACKEND)
@register("postgis", POSTGIS_BACKEND)
@register("redshift", REDSHIFT_BACKEND)
@register("timescale", TIMESCALE_BACKEND)
@register("timescalegis", TIMESCALE_GIS_BACKEND)
def apply_current_schema(parsed_config: DBConfig) -> None:
    options = parsed_config.get("OPTIONS", {})
    schema = options.pop("currentSchema", None)
    if schema:
        escaped = _escape_libpq_option_value(str(schema))
        options["options"] = f"-c search_path={escaped}"


def config(
    env: str = DEFAULT_ENV,
    default: str | None = None,
    engine: str | None = None,
    conn_max_age: int | None = 0,
    conn_health_checks: bool = False,
    disable_server_side_cursors: bool = False,
    ssl_require: bool = False,
    test_options: dict[str, Any] | None = None,
) -> DBConfig:
    """Returns configured DATABASE dictionary from DATABASE_URL."""
    s = os.environ.get(env, default)

    if s is None:
        logger.warning("No %s environment variable set, and so no databases setup", env)

    if s:
        return parse(
            s,
            engine,
            conn_max_age,
            conn_health_checks,
            disable_server_side_cursors,
            ssl_require,
            test_options,
        )

    return {}


def parse(
    url: str,
    engine: str | None = None,
    conn_max_age: int | None = 0,
    conn_health_checks: bool = False,
    disable_server_side_cursors: bool = False,
    ssl_require: bool = False,
    test_options: dict[str, Any] | None = None,
) -> DBConfig:
    """Parses a database URL and returns configured DATABASE dictionary."""
    settings = _convert_to_settings(
        engine,
        conn_max_age,
        conn_health_checks,
        disable_server_side_cursors,
        test_options,
    )

    if url == "sqlite://:memory:":
        # this is a special case, because if we pass this URL into
        # urlparse, urlparse will choke trying to interpret "memory"
        # as a port number
        return {"ENGINE": ENGINE_SCHEMES["sqlite"].backend, "NAME": ":memory:"}
        # note: no other settings are required for sqlite

    try:
        split_result = urlparse.urlsplit(url)
        engine_obj = ENGINE_SCHEMES.get(split_result.scheme)
        if engine_obj is None:
            raise UnknownSchemeError(split_result.scheme)
        path = split_result.path[1:]
        query = urlparse.parse_qs(split_result.query)
        options = {k: _parse_option_values(k, v) for k, v in query.items()}
        parsed_config: DBConfig = {
            "ENGINE": engine_obj.backend,
            "USER": urlparse.unquote(split_result.username or ""),
            "PASSWORD": urlparse.unquote(split_result.password or ""),
            "HOST": urlparse.unquote(split_result.hostname or ""),
            "PORT": split_result.port or "",
            "NAME": urlparse.unquote(path),
            "OPTIONS": options,
        }
    except UnknownSchemeError:
        raise
    except ValueError:
        raise ParseError() from None

    # Guarantee that config has options, possibly empty, when postprocess() is called
    assert isinstance(parsed_config["OPTIONS"], dict)
    engine_obj.postprocess(parsed_config)

    # Update the final config with any settings passed in explicitly.
    parsed_config["OPTIONS"].update(settings.pop("OPTIONS", {}))
    parsed_config.update(settings)

    if ssl_require:
        _configure_ssl(parsed_config)

    if not parsed_config["OPTIONS"]:
        parsed_config.pop("OPTIONS")
    return parsed_config


def _parse_option_values(name: str, values: list[str]) -> OptionType | list[OptionType]:
    parsed_values = [_parse_value(name, v) for v in values]
    return parsed_values[0] if len(parsed_values) == 1 else parsed_values


def _parse_value(name: str, value: str) -> OptionType:
    if name.lower() in _STRING_OPTIONS:
        return value
    if _is_plain_int(value):
        return int(value)
    if value.lower() in ("true", "false"):
        return value.lower() == "true"
    return value


def _configure_ssl(parsed_config: DBConfig) -> None:
    assert "OPTIONS" in parsed_config
    options = parsed_config["OPTIONS"]
    assert "ENGINE" in parsed_config
    backend = parsed_config["ENGINE"]

    # ssl_require must not weaken an explicit mode that already requires
    # SSL (or verifies the certificate on top of that) back to plain
    # "require". An explicit weaker mode contradicts ssl_require, so that
    # combination is an error rather than silently overriding either side.
    if backend in MYSQL_BACKENDS:
        current_mode = options.get("ssl_mode")
        if isinstance(current_mode, str) and current_mode.upper() in (
            "DISABLED",
            "PREFERRED",
        ):
            raise ValueError(
                f"ssl_require=True conflicts with ssl_mode={current_mode!r} "
                "in the database URL"
            )
        if not (
            isinstance(current_mode, str)
            and current_mode.upper() in ("REQUIRED", "VERIFY_CA", "VERIFY_IDENTITY")
        ):
            options["ssl_mode"] = "REQUIRED"
    elif backend in POSTGRES_BACKENDS:
        current_mode = options.get("sslmode")
        if isinstance(current_mode, str) and current_mode.lower() in (
            "disable",
            "allow",
            "prefer",
        ):
            raise ValueError(
                f"ssl_require=True conflicts with sslmode={current_mode!r} "
                "in the database URL"
            )
        if not (
            isinstance(current_mode, str)
            and current_mode.lower() in ("require", "verify-ca", "verify-full")
        ):
            options["sslmode"] = "require"
    elif backend in MSSQL_BACKENDS:
        current_extra = options.get("extra_params", "")
        if not isinstance(current_extra, str):
            current_extra = ""
        parts = [part for part in current_extra.split(";") if part.strip()]
        for index, part in enumerate(parts):
            key, _, value = part.partition("=")
            if key.strip().lower() == "encrypt":
                if value.strip().lower() not in (
                    "yes",
                    "true",
                    "strict",
                    "mandatory",
                ):
                    raise ValueError(
                        "ssl_require=True conflicts with "
                        f"Encrypt={value.strip()!r} in the database URL"
                    )
                break
        else:
            parts.append("Encrypt=yes")
        options["extra_params"] = ";".join(parts)


def _convert_to_settings(
    engine: str | None,
    conn_max_age: int | None,
    conn_health_checks: bool,
    disable_server_side_cursors: bool,
    test_options: dict[str, Any] | None,
) -> DBConfig:
    settings: DBConfig = {
        "CONN_MAX_AGE": conn_max_age,
        "CONN_HEALTH_CHECKS": conn_health_checks,
        "DISABLE_SERVER_SIDE_CURSORS": disable_server_side_cursors,
    }
    if engine:
        settings["ENGINE"] = engine
    if test_options:
        settings["TEST"] = test_options
    return settings
