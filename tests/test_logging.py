"""Tests for the label-first log formatter and the ``center`` option."""

import logging
import re
import sys

import pytest

from semente.configs.logging_config import SementeFormatter
from semente.logging import (
    bind_run,
    current_context,
    log_debug,
    log_error,
    log_exception,
    log_info,
    log_warning,
    set_log_masker,
    short,
    stage,
)

def prefix_width(levelname: str) -> int:
    return len("HH:MM:SS") + 1 + len(levelname) + 2


def make_record(level: int, msg: str, **extra) -> logging.LogRecord:
    record = logging.LogRecord("semente", level, __file__, 10, msg, None, None)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


@pytest.fixture
def console() -> SementeFormatter:
    return SementeFormatter(color=False)


def test_first_line_has_time_and_level_label(console):
    line = console.format(make_record(logging.INFO, "hello"))

    assert re.match(r"^\d{2}:\d{2}:\d{2} INFO {2}hello$", line)


def test_message_starts_right_after_the_label(console):
    for level in (logging.INFO, logging.ERROR):
        line = console.format(make_record(level, "message"))

        assert line.index("message") == prefix_width(logging.getLevelName(level))


def test_continuation_lines_keep_the_label_gap(console):
    output = console.format(make_record(logging.WARNING, "first\nsecond\n\nfourth"))
    lines = output.splitlines()
    indent = " " * prefix_width("WARNING")

    assert lines[1] == indent + "second"
    assert lines[2] == ""  # blank lines stay blank, no trailing whitespace
    assert lines[3] == indent + "fourth"


def test_tracebacks_are_indented_under_the_label(console):
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        record = make_record(logging.ERROR, "failed")
        record.exc_info = sys.exc_info()

    lines = console.format(record).splitlines()

    assert lines[0].endswith("failed")
    assert "Traceback (most recent call last)" in lines[1]
    assert lines[1].startswith(" " * prefix_width("ERROR"))


def test_each_level_has_its_own_color():
    formatter = SementeFormatter(color=True)
    codes = {}

    for level in (logging.DEBUG, logging.INFO, logging.WARNING, logging.ERROR):
        output = formatter.format(make_record(level, "message"))
        match = re.search(r"\x1b\[1m(\x1b\[\d+m)", output)
        assert match, output
        assert "\x1b[0m" in output
        codes[logging.getLevelName(level)] = match.group(1)

    assert len(set(codes.values())) == len(codes)


def test_colorless_formatter_emits_no_ansi(console):
    output = console.format(make_record(logging.ERROR, "message"))

    assert "\x1b" not in output


def test_center_fills_the_remaining_width(monkeypatch, console):
    monkeypatch.setattr("semente.configs.logging_config._terminal_width", lambda: 60)

    output = console.format(make_record(logging.INFO, "Generating speech", center=True))
    line = output.splitlines()[0]
    centered = line[prefix_width("INFO"):]

    assert len(line) == 60
    assert centered.strip("= ") == "Generating speech"
    assert "=" in centered


def test_center_keeps_continuation_lines_indented(monkeypatch, console):
    monkeypatch.setattr("semente.configs.logging_config._terminal_width", lambda: 60)

    output = console.format(make_record(logging.DEBUG, "header\nbody", center=True))
    lines = output.splitlines()

    assert "header" in lines[0]
    assert lines[1] == " " * prefix_width("DEBUG") + "body"


def test_custom_center_symbol(monkeypatch, console):
    monkeypatch.setattr("semente.configs.logging_config._terminal_width", lambda: 60)

    output = console.format(
        make_record(logging.INFO, "header", center=True, symbol="-")
    )

    assert "=" not in output
    assert "-" in output


def test_file_formatter_has_full_date_and_no_color():
    output = SementeFormatter(color=False, with_date=True).format(
        make_record(logging.ERROR, "message")
    )

    assert re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} ERROR {2}message$", output)


def test_center_flag_reaches_the_record(caplog):
    with caplog.at_level(logging.WARNING, logger="semente"):
        log_warning("boom", center=True)

    record = caplog.records[-1]
    assert record.center is True
    assert record.symbol == "="


@pytest.mark.parametrize(
    "log_fn, level",
    [(log_debug, logging.DEBUG), (log_info, logging.INFO), (log_error, logging.ERROR)],
)
def test_every_level_accepts_center(caplog, log_fn, level):
    with caplog.at_level(level, logger="semente"):
        log_fn("boom", center=True, symbol="*")

    assert caplog.records[-1].symbol == "*"


def test_format_args_are_forwarded(caplog):
    with caplog.at_level(logging.INFO, logger="semente"):
        log_info("value %s", "x")

    record = caplog.records[-1]
    assert record.getMessage() == "value x"
    assert getattr(record, "center", False) is False


# ---------------------------------------------------------------------------
# Turn correlation, payload helpers, stage timing
# ---------------------------------------------------------------------------


def test_bind_run_sets_and_restores_context():
    assert current_context() == {}

    with bind_run("a1b2c3", "wa"):
        assert current_context() == {"run": "a1b2c3", "channel": "wa"}

    assert current_context() == {}


def test_bind_run_without_channel():
    with bind_run("a1b2c3"):
        assert current_context() == {"run": "a1b2c3"}


def test_formatter_renders_run_tag_and_aligns_continuation(console):
    record = make_record(logging.INFO, "first\nsecond")
    record.log_context = {"run": "a1b2c3", "channel": "wa"}

    lines = console.format(record).splitlines()

    assert "[wa a1b2c3] first" in lines[0]
    indent = len(lines[0]) - len("first")
    assert lines[1] == " " * indent + "second"


def test_formatter_has_no_tag_without_context(console):
    line = console.format(make_record(logging.INFO, "plain"))

    assert "[" not in line.split("plain")[0]


def test_short_masks_and_truncates():
    previous = None
    try:
        set_log_masker(lambda text: text.replace("secret", "[hidden]"))
        assert short("my secret value") == "my [hidden] value"

        truncated = short("x" * 300)
        assert truncated.endswith("(300c)")
        assert len(truncated) < 250
    finally:
        set_log_masker(previous)


def test_short_renders_structures_as_json():
    assert short({"b": 1, "a": [2]}) == '{"a": [2], "b": 1}'


def test_short_collapses_newlines():
    assert short("line1\nline2\n  line3") == "line1 line2 line3"


def test_stage_logs_start_and_success(caplog):
    @stage("demo")
    def work():
        return 42

    with caplog.at_level(logging.DEBUG, logger="semente"):
        assert work() == 42

    messages = [record.getMessage() for record in caplog.records]
    assert "stage=demo start" in messages
    assert any(message.startswith("stage=demo ok in") for message in messages)


def test_stage_logs_failure_with_traceback(caplog):
    @stage("boom")
    def work():
        raise ValueError("nope")

    with caplog.at_level(logging.DEBUG, logger="semente"):
        with pytest.raises(ValueError):
            work()

    record = caplog.records[-1]
    assert record.getMessage().startswith("stage=boom failed after")
    assert record.exc_info is not None


def test_log_exception_always_carries_traceback(caplog):
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        with caplog.at_level(logging.ERROR, logger="semente"):
            log_exception("operation failed")

    assert caplog.records[-1].exc_info is not None
