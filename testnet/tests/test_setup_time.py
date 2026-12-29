"""setup-time.sh: extra servers are asked over IPv4, and a silent one is reported."""

import os
import subprocess
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "setup-time.sh"

NTPQ = """#!/bin/bash
case "$1 $2" in
  "-pn "*)
    printf 'remote refid st t when poll reach delay offset jitter\\n====\\n'
    [ -e "$FAKE/unselected" ] || echo '*192.0.2.9 .GPS. 1 u 1 64 377 9.3 -0.14 0.04' ;;
  "-c associations") printf 'ind assid status\\n====\\n  1 101 8011\\n  2 102 363a\\n' ;;
  "-c rv 101 "*)
    [ ! -e "$FAKE/slow" ] || /bin/sleep 1
    [ ! -e "$FAKE/mute" ] || exit 1
    printf 'srcadr=192.0.2.1, reach=%s,\\nsrchost="near.example"\\n' "$(cat "$FAKE/reach")" ;;
  "-c rv 102 "*) printf 'srcadr=192.0.2.9, reach=377\\n' ;;
  *) exit 1 ;;
esac
"""


@pytest.fixture
def host(tmp_path):
    """The script against a temporary /etc, with the host's commands faked."""
    etc, tools = tmp_path / "etc", tmp_path / "bin"
    (etc / "default").mkdir(parents=True)
    (etc / "ntpsec").mkdir()
    tools.mkdir()
    (etc / "default/ntpsec").write_text('NTPD_OPTS="-g -N"\n')
    (tmp_path / "reach").write_text("377")
    fakes = {"ntpq": NTPQ, "id": "#!/bin/sh\necho 0\n", "systemctl": '#!/bin/sh\n[ "$1" != is-enabled ] && [ "$1" != is-active ]\n'}
    fakes |= {"ntpd": "#!/bin/sh\n", "sleep": "#!/bin/sh\nexec /bin/sleep 0.2\n"}
    for name, text in fakes.items():
        (tools / name).write_text(text)
        (tools / name).chmod(0o755)
    script = tmp_path / "setup-time.sh"
    text = SCRIPT.read_text().replace("=/etc/", f"={etc}/")
    assert text.count("SECONDS + 90") == 1
    script.write_text(text.replace("SECONDS + 90", "SECONDS + 2"))
    conf = etc / "ntpsec/ntp.conf"

    def run(text, *servers):
        conf.write_text(text)
        env = os.environ | {"PATH": f"{tools}:{os.environ['PATH']}", "FAKE": str(tmp_path)}
        return subprocess.run(["bash", str(script), *servers], env=env, capture_output=True, text=True), conf.read_text()

    run.dir = tmp_path
    return run


def test_servers_are_looked_up_over_ipv4_and_a_second_run_changes_nothing(host):
    before = (
        "pool 0.example iburst\n#server commented.example\nserver old.example iburst\n"
        "server -6 six.example\nserver 2001:db8::1\n"
    )
    result, conf = host(before, "near.example")
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert conf.splitlines()[:5] == [
        "pool 0.example iburst",
        "#server commented.example",
        "server -4 old.example iburst",
        "server -6 six.example",
        "server 2001:db8::1",
    ]
    assert conf.count("server -4 near.example iburst\n") == 1
    assert host(conf, "near.example")[1] == conf


def test_a_line_an_earlier_version_added_is_corrected_not_duplicated(host):
    _, conf = host("server near.example iburst\n", "near.example")
    assert conf == "server -4 near.example iburst\n"


def test_a_name_that_only_begins_like_a_present_one_is_added(host):
    _, conf = host("server near.example.org iburst\n", "near.example")
    assert "server -4 near.example iburst\n" in conf


def test_a_silent_extra_server_is_named_and_the_run_still_succeeds(host):
    (host.dir / "reach").write_text("000")
    result, _ = host("", "near.example")
    assert result.returncode == 0
    assert "WARNING: no answer from near.example;" in result.stderr


def test_an_extra_server_that_ntpd_does_not_have_is_named(host):
    result, _ = host("", "near.example", "gone.example")
    assert result.returncode == 0
    assert "no answer from gone.example;" in result.stderr


def test_an_extra_server_given_by_address_is_recognized(host):
    result, conf = host("", "192.0.2.1")
    assert result.returncode == 0 and result.stderr == ""
    assert "server -4 192.0.2.1 iburst\n" in conf


@pytest.mark.parametrize("line", ["  server near.example iburst\n", '\tserver -4 "near.example" prefer\n'])
def test_an_indented_or_quoted_line_is_not_duplicated(host, line):
    _, conf = host(line, "near.example")
    assert conf.count("near.example") == 1 and "server -4 " in conf


def test_a_run_without_a_name_keeps_the_servers_an_earlier_run_added(host):
    _, conf = host("", "near.example")
    result, again = host(conf)
    assert again == conf and result.stderr == ""
    assert "ntp.nict.jp" in host("")[1]


def test_a_failed_query_is_not_reported_as_a_silent_server(host):
    (host.dir / "mute").touch()
    result, _ = host("", "near.example")
    assert result.returncode == 0
    assert "ntpd did not say whether near.example answered" in result.stderr
    assert "no answer from" not in result.stderr


def test_the_limit_counts_slow_queries(host):
    (host.dir / "slow").touch()
    (host.dir / "reach").write_text("000")
    started = time.monotonic()
    result, _ = host("", "near.example")
    assert result.returncode == 0 and "no answer from near.example;" in result.stderr
    assert time.monotonic() - started < 6


def test_no_selected_server_is_a_failure(host):
    (host.dir / "unselected").touch()
    result, _ = host("", "near.example")
    assert result.returncode == 1
    assert "selected no server within 90 s" in result.stderr
