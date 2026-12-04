import math
from pathlib import Path
from typing import Any

import pandas as pd

from oemof.eesyplan import CarrierBus
from oemof.eesyplan import DsoElectricity
from oemof.eesyplan import ElectricalStorage
from oemof.eesyplan import ElectricityDemand
from oemof.eesyplan import EnergySystem
from oemof.eesyplan import Project
from oemof.eesyplan import PvPlant
from oemof.eesyplan import WindTurbine
from oemof.eesyplan import export_results
from oemof.eesyplan import import_results
from oemof.eesyplan import optimise
from oemof.eesyplan.postprocessing.balance import nodes_io
from oemof.eesyplan.postprocessing.graphs import sankey
from oemof.tools.logger import define_logging


DATA_PATH = Path("data")

DATA_FILES = {
    "pv": Path("pv_profile.csv"),
    "demand_heat": Path("heat_demand.csv"),
    "wind": Path("wind_profile.csv"),
    "demand_elec": Path("electricity_demand.csv"),
}

_IGNORE_KEYS = {"Solver", "Problem", "Solution"}


def _assert_equal(expected: Any, actual: Any, rtol: float) -> None:
    """Raise AssertionError if two result values differ.

    Args:
        expected: Reference value.
        actual: Value to check.
        rtol: Relative tolerance for numerical values.

    Raises:
        AssertionError: If the values differ.
    """
    # Dtypes are ignored, because a CSV round trip changes them.
    if isinstance(expected, pd.DataFrame):
        pd.testing.assert_frame_equal(
            expected,
            actual,
            check_dtype=False,
            check_index_type=False,
            check_freq=False,
            rtol=rtol,
        )
    elif isinstance(expected, pd.Series):
        pd.testing.assert_series_equal(
            expected,
            actual,
            check_dtype=False,
            check_freq=False,
            rtol=rtol,
        )
    elif isinstance(expected, float):
        if not math.isclose(expected, actual, rel_tol=rtol):
            raise AssertionError(f"{expected} != {actual}")
    elif expected != actual:
        raise AssertionError(f"{expected!r} != {actual!r}")


def compare_results(
    expected: Any,
    actual: Any,
    rtol: float = 1e-9,
) -> dict[str, str]:
    """Compare two result objects key by key.

    Args:
        expected: Reference object, e.g. an ImportResults from a file.
        actual: Object to check, e.g. an EasyResult.
        rtol: Relative tolerance for numerical values.

    Returns:
        dict[str, str]: Mismatch message per key. Empty if all match.
    """
    expected_keys = set(expected.keys()) - _IGNORE_KEYS
    actual_keys = set(actual.keys()) - _IGNORE_KEYS
    problems: dict[str, str] = {}

    # Keys that exist on only one side
    for key in sorted(expected_keys ^ actual_keys):
        side = "actual" if key in expected_keys else "expected"
        problems[key] = f"missing in {side}"

    # Keys that exist on both sides
    for key in sorted(expected_keys & actual_keys):
        try:
            _assert_equal(expected[key], actual[key], rtol)
        except (AssertionError, TypeError, ValueError) as err:
            problems[key] = str(err).splitlines()[0]

    return problems


def simple_script():
    # Read data file
    data = {}
    for key, fn in DATA_FILES.items():
        path = Path(DATA_PATH, fn)
        data[key] = pd.read_csv(path, header=None).squeeze()

    project = Project(
        name="test", economic_period=20, tax=0, discount_factor=0
    )

    # ####################### initialize the energy system ####################
    energy_system = EnergySystem(2023, number=180)

    # ######################### create energysystem components ################

    # carrier
    bus_elec = CarrierBus(name="electricity")

    energy_system.add(bus_elec)

    energy_system.add(
        DsoElectricity(
            name="My_DSO",
            bus_electricity=bus_elec,
            energy_price=0.1,
            feedin_tariff=0.04,
        )
    )

    # sources
    energy_system.add(
        WindTurbine(
            name="wind",
            bus_out_electricity=bus_elec,
            input_timeseries=data["wind"],
            installed_capacity=6.63,
            project_data=project,
        )
    )

    energy_system.add(
        PvPlant(
            name="pv",
            bus_out_electricity=bus_elec,
            project_data=project,
            installed_capacity=5.0,
            input_timeseries=data["pv"],
        )
    )

    energy_system.add(
        ElectricalStorage(
            name="Batterie",
            bus_in_electricity=bus_elec,
            age_installed=0,
            installed_capacity=1000,
            capex_spec=3.0,
            opex_spec=5.0,
            variable_costs=0.0,
            lifetime=10.0,
            soc_max=1,
            soc_min=0,
            c_rate_charge=1.0,
            efficiency_charge=0.95,
            project_data=project,
            loss_rate=0.000,
        )
    )

    # demands (electricity/heat)
    energy_system.add(
        ElectricityDemand(
            name="demand_el",
            bus_in_electricity=bus_elec,
            input_timeseries=data["demand_elec"],
        )
    )
    return optimise(energy_system), energy_system


if __name__ == "__main__":
    define_logging()
    res, es = simple_script()
    export_results(res, Path("tester"))
    imres = import_results(Path("tester"), es)
    assert compare_results(imres, res) == {}
    print(imres["flow"].sum())
    print(imres.solver)
    print(nodes_io(res["flow"]).sum().sort_index())
    fig = sankey(res["flow"], es=es)
