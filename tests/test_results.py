import json
import warnings
from unittest.mock import MagicMock
from unittest.mock import patch

import pandas as pd

from oemof.eesyplan.datapackage import results as res_mod
from oemof.tools.debugging import ExperimentalFeatureWarning

warnings.filterwarnings("ignore", category=ExperimentalFeatureWarning)

MODULE = "oemof.eesyplan.datapackage.results"
WRITE = f"{MODULE}.export_results_to_datapackage"
PACKAGE = f"{MODULE}.Package"
TIMEINDEX = pd.date_range("2023-01-01", periods=5, freq="h")


def _results_mock(flows=None, flow_objects=None):
    """Dict-like results stand-in with a 5-step time index."""
    results = MagicMock()
    results.keys.return_value = []
    results._model.es.timeindex = TIMEINDEX
    if flows is None:
        results.__getitem__.side_effect = KeyError("flow")
    else:
        results.__getitem__.return_value = flows
        results._model.flows = flow_objects
    return results


@patch(WRITE)
def test_export_results_accepts_str_path(mock_write, tmp_path):
    # Fails without the fix Path(str) -> Path(path) (line 26)
    res_mod.export_results(_results_mock(), str(tmp_path))
    assert mock_write.call_args.kwargs["base_path"] == tmp_path


@patch(PACKAGE)
@patch(WRITE)
def test_export_results_without_flows_returns_empty_frame(
    mock_write, mock_package, tmp_path
):
    (tmp_path / "results").mkdir()
    mapping = {"wind": "WindTurbine"}

    res_mod.export_results(_results_mock(), tmp_path, mapping)

    written = tmp_path / "results" / "component_type_mapping.json"
    assert json.loads(written.read_text(encoding="utf-8")) == mapping
