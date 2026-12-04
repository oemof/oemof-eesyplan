from unittest.mock import Mock
from unittest.mock import patch

import pandas as pd

from oemof.eesyplan.core import model


def test_results_init():
    with patch(
        "oemof.eesyplan.core.model.SolphResults.__init__", return_value=None
    ) as mock_base_init:
        instance = model.Results(object())
        assert isinstance(instance, model.Results)
        mock_base_init.assert_called_once()


def test_optimise_debug():
    with patch("oemof.eesyplan.core.model.Model") as mock_model_class:
        mock_model = mock_model_class.return_value
        mock_model.solve.return_value = {
            "solver": pd.Series({"objective": 1.0, "message": "ok"})
        }
        result = model.optimise(Mock(), solver="cbc", debug=True)
        assert isinstance(result, model.EesyResults)
        assert result.solver["objective"] == 1.0
        mock_model.solve.assert_called_once()
        _, kwargs = mock_model.solve.call_args
        assert kwargs["solve_kwargs"] == {"tee": True, "keepfiles": False}


def test_optimise_default():
    with patch("oemof.eesyplan.core.model.Model") as mock_model_class:
        mock_model = mock_model_class.return_value
        mock_model.solve.return_value = {
            "solver": pd.Series({"objective": 1.0, "message": "ok"})
        }
        result = model.optimise(Mock())
        assert result.solver["message"] == "ok"
        _, kwargs = mock_model.solve.call_args
        assert kwargs["solve_kwargs"] == {}
