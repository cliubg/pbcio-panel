import shlex
import shutil
import sys
from pathlib import Path

import pytest

from app.data_providers.pbcio import choice
from app.data_providers.pbcio.choice import ChoiceProvider


@pytest.mark.parametrize(("frozen", "api_key"), [(False, ""), (True, "fixture-key")])
def test_choice_runs_in_a_separate_sdk_interpreter_without_the_workbench_installed(tmp_path, monkeypatch, frozen, api_key):
    sdk = tmp_path / "sdk"
    sdk.mkdir()
    expected = "ForceLogin=0,RecordLoginInfo=0" + (f",api_key={api_key}" if api_key else "")
    (sdk / "EmQuantAPI.py").write_text(
        f"""from types import SimpleNamespace as Result
class Client:
    def start(self, options, *callbacks):
        assert options == {expected!r}
        return Result(ErrorCode=0)

    def csd(self, code, fields, start, end, options):
        assert code == "000300.SH"
        assert start == end == "2026-12-03"
        return Result(ErrorCode=0, Codes=[code], Indicators=["CLOSE"], Dates=[start], Data={{code: [[4200.0]]}})

    def stop(self):
        pass
c = Client()
"""
    )
    python = tmp_path / "isolated-python"
    python.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} -I -S \"$@\"\n")
    python.chmod(0o700)
    monkeypatch.chdir(tmp_path)
    if frozen:
        workers = tmp_path / "pbcio-workers"
        workers.mkdir()
        shutil.copyfile(Path(choice.__file__).with_name("choice_worker.py"), workers / "choice_worker.py")
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    provider = ChoiceProvider({"sdk_path": str(sdk), "python_executable": str(python), "api_key": api_key})
    result = provider.fetch("daily", {
        "symbol": "000300.SH", "start_date": "2026-12-03", "end_date": "2026-12-03",
    })
    assert len(result.rows) == 1
    assert result.rows[0]["close"] == 4200.0
    assert result.rows[0]["date"] == "2026-12-03"
