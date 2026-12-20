"""iOS declarations only: no capture, HID input or calibration is exercised."""

import argparse

import pytest

from agent_kit import mcp_server, script


def validate(source, target_os="ios"):
    program = script.expand(script.parse(source), {}.__getitem__, {})
    script.prevalidate(program, layout="us", target_os=target_os,
                       raw_points=False, profile_lock=False)


def test_ios_target_accepts_a_program_without_os_requirement():
    validate("WAIT 0")


@pytest.mark.parametrize("requirement", ["ios", "android|ios"])
def test_ios_requirement_accepts_ios_and_refuses_other_targets(requirement):
    source = f"REQUIRE os {requirement}\nWAIT 0"
    validate(source)
    with pytest.raises(script.ScriptError) as error:
        validate(source, target_os="windows")
    assert error.value.code == "requirement_failed"
    assert error.value.line == 1


def test_mcp_accepts_explicit_ios_target_without_starting_a_server():
    parser = argparse.ArgumentParser()
    mcp_server.add_arguments(parser)
    options = parser.parse_args(["--engine", "--target-os", "ios"])
    assert options.target_os == "ios"
    assert options._engine_options_used


