"""OSC packet encoding/decoding and XR12 fader <-> dB math."""

import pytest

from app.devices.xr12.osc import (
    build_osc_message,
    db_to_fader,
    fader_to_db,
    format_db,
    parse_osc_message,
)


def test_osc_fader_message():
    addr, args = parse_osc_message(build_osc_message("/ch/01/mix/fader", 0.75))
    assert addr == "/ch/01/mix/fader"
    assert len(args) == 1
    assert args[0] == pytest.approx(0.75, abs=5e-5)


def test_osc_mute_message():
    addr, args = parse_osc_message(build_osc_message("/ch/02/mix/on", 0))
    assert addr == "/ch/02/mix/on"
    assert args[0] == 0


def test_osc_name_message():
    addr, args = parse_osc_message(build_osc_message("/ch/05/config/name", "Acoustic Gtr"))
    assert addr == "/ch/05/config/name"
    assert args[0] == "Acoustic Gtr"


def test_db_conversion():
    # Unity gain
    assert fader_to_db(0.75) == pytest.approx(0.0, abs=0.05)
    assert db_to_fader(0.0) == pytest.approx(0.75, abs=0.005)

    # Max (+10 dB)
    assert fader_to_db(1.0) == pytest.approx(10.0, abs=0.05)
    assert db_to_fader(10.0) == pytest.approx(1.0, abs=0.005)

    # -10 dB
    assert fader_to_db(0.50) == pytest.approx(-10.0, abs=0.05)
    assert db_to_fader(-10.0) == pytest.approx(0.50, abs=0.005)

    # -inf dB
    assert format_db(fader_to_db(0.0)) == "-∞ dB"
