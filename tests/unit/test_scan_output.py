import json

import pytest
from typer.testing import CliRunner

from ldi.cli import app
from ldi.intake import Intake

ACCEPTED = [{"state": "accepted", "document_id": "synthetic"}]
DEFERRED = [{"state": "deferred"}]


class Finished(Exception):
    pass


def scan(env, monkeypatch, results, *options):
    cfg, sessions = env
    cfg.scan_interval = 0
    pending = iter([[], *results])  # Der erste Durchlauf merkt sich nur die Dateien.

    def step(self):
        try:
            return next(pending)
        except StopIteration:
            raise Finished from None

    monkeypatch.setattr("ldi.cli.connect", lambda: (cfg, None, sessions))
    monkeypatch.setattr(Intake, "scan", step)
    result = CliRunner().invoke(app, ["scan", *options])
    return [json.loads(line) for line in result.output.splitlines()]


def test_watch_reports_only_work_and_new_errors(env, monkeypatch):
    results = [[], [], ACCEPTED, [], DEFERRED, DEFERRED, [], DEFERRED]
    assert scan(env, monkeypatch, results, "--watch") == [ACCEPTED, DEFERRED, DEFERRED]


@pytest.mark.parametrize("result", [[], ACCEPTED])
def test_single_scan_always_prints_json(env, monkeypatch, result):
    assert scan(env, monkeypatch, [result]) == [result]
