import shutil
from pathlib import Path

import pandas as pd
import pytest

from oemof.eesyplan import CarrierBus
from oemof.eesyplan import DsoElectricity
from oemof.eesyplan import ElectricalStorage
from oemof.eesyplan import ElectricityDemand
from oemof.eesyplan import EnergySystem
from oemof.eesyplan import Project
from oemof.eesyplan import PvPlant
from oemof.eesyplan import export_results
from oemof.eesyplan import import_results
from oemof.eesyplan import optimise
from oemof.eesyplan.datapackage.results import EesyResults


def create_energy_system():
    """Create a small electricity system with five time steps."""
    project = Project(
        name="test",
        economic_period=20,
        tax=0,
        discount_factor=0,
    )

    energy_system = EnergySystem(2023, number=5)
    bus = CarrierBus(name="electricity")
    energy_system.add(bus)

    energy_system.add(
        DsoElectricity(
            name="grid",
            bus_electricity=bus,
            energy_price=0.1,
            feedin_tariff=0.04,
        )
    )

    energy_system.add(
        PvPlant(
            name="pv",
            bus_out_electricity=bus,
            project_data=project,
            installed_capacity=5.0,
            input_timeseries=pd.Series([0.0, 0.2, 0.8, 0.4, 0.0]),
        )
    )

    energy_system.add(
        ElectricalStorage(
            name="battery",
            bus_in_electricity=bus,
            age_installed=0,
            installed_capacity=10,
            capex_spec=3.0,
            opex_spec=5.0,
            variable_costs=0.0,
            lifetime=10.0,
            soc_max=1,
            soc_min=0,
            c_rate_charge=1.0,
            efficiency_charge=0.95,
            project_data=project,
            loss_rate=0.0,
        )
    )

    energy_system.add(
        ElectricityDemand(
            name="demand",
            bus_in_electricity=bus,
            input_timeseries=pd.Series([1.0, 1.2, 1.5, 1.1, 0.8]),
        )
    )

    return energy_system


def test_result_package_matches_direct_results(tmp_path: Path):
    """Compare file-based and in-memory results."""
    energy_system = create_energy_system()
    solph_results = optimise(energy_system)

    assert len(solph_results["flow"]) == 5

    package_path = tmp_path / "results"
    export_results(solph_results, package_path)

    from_file = import_results(package_path, energy_system)
    direct = EesyResults.from_solph_results(solph_results)

    assert from_file.keys() == direct.keys()

    for key in from_file.keys():
        expected = from_file[key]
        actual = direct[key]

        if isinstance(expected, pd.DataFrame):
            pd.testing.assert_frame_equal(
                expected,
                actual,
                check_dtype=False,
                check_index_type=False,
                check_freq=False,
                rtol=1e-9,
            )
        elif isinstance(expected, pd.Series):
            pd.testing.assert_series_equal(
                expected,
                actual,
                check_dtype=False,
                check_index_type=False,
                check_freq=False,
                rtol=1e-9,
            )
        elif isinstance(expected, float):
            assert actual == pytest.approx(expected, rel=1e-9)
        else:
            assert actual == expected

    default = object()
    assert direct.get("missing_key", default) is default
    assert direct.get("flow") is direct["flow"]

    with pytest.raises(KeyError):
        direct["missing_key"]

    shutil.rmtree(package_path)
