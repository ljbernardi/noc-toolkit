import pytest

from noc_toolkit.commands.parser import build_parser


@pytest.mark.parametrize("argv", [
    ["-v", "--settings", "s.yaml", "--inventory", "i.yaml", "bgp"],
    ["bgp", "-v", "--settings", "s.yaml", "--inventory", "i.yaml"],
    ["-v", "bgp", "--settings", "s.yaml", "--inventory", "i.yaml"],
    ["--settings", "s.yaml", "bgp", "-d", "X", "--inventory", "i.yaml", "--verbose"],
])
def test_global_options_any_position(argv):
    a = build_parser().parse_args(argv)
    assert (a.verbose, a.settings, a.inventory) == (True, "s.yaml", "i.yaml")


def test_defaults_preserved_when_not_given_after_command():
    a = build_parser().parse_args(["--inventory", "antes.yaml", "bgp"])
    assert a.inventory == "antes.yaml" and a.settings is None and a.verbose is False


def test_value_after_command_wins():
    a = build_parser().parse_args(["--inventory", "antes.yaml", "bgp", "--inventory", "depois.yaml"])
    assert a.inventory == "depois.yaml"


@pytest.mark.parametrize("cmd", [["bgp-discover", "--all"], ["check-config"], ["list-modules"],
                                 ["keyring-set", "default"]])
def test_all_subcommands_accept_globals(cmd):
    a = build_parser().parse_args(cmd + ["-v", "--inventory", "x.yaml"])
    assert a.verbose and a.inventory == "x.yaml"
