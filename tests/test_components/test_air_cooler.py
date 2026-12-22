from pytest import raises

from oemof.eesyplan import CarrierBus
from oemof.eesyplan import EnergySystem
from oemof.eesyplan import Project
from oemof.eesyplan import optimise
from oemof.eesyplan.components.demand.air_cooler import ElectricAirCooler
from oemof.eesyplan.components.production.source import Source

TIME_SERIES = [1, 8, 5]


def _build_system(
    source_capacity, power_demand_fraction, **electric_capacity_kwargs
):
    """Erstellt Projekt, Energiesystem, Busse, Wärmequelle und Luftkühler."""
    project = Project(
        name="Project_X",
        economic_period=20,
        tax=0,
        discount_factor=0.01,
    )
    es = EnergySystem(2023, number=3)
    ebus = CarrierBus(name="electricity_bus", balanced=False)
    hbus = CarrierBus(name="heat_bus")
    es.add(ebus, hbus)
    es.add(
        Source(
            "Heat source",
            bus_out=hbus,
            fix=TIME_SERIES,
            project_data=project,
            installed_capacity=source_capacity,
        ),
        ElectricAirCooler(
            name="Electric dry air cooler",
            bus_in_electricity=ebus,
            bus_in_heat=hbus,
            power_demand_per_heat_unit=power_demand_fraction,
            project_data=project,
            **electric_capacity_kwargs,
        ),
    )
    return es, ebus, hbus


def _assert_flows(results, ebus, hbus, capacity, power_demand_fraction):
    """Prüft die Wärme- und Stromflüsse gegen die erwarteten Summen."""
    expected_heat = capacity * sum(TIME_SERIES)
    assert results["flow"][hbus].sum().iloc[0] == expected_heat
    assert results["flow"][ebus].sum().iloc[0] == round(
        expected_heat * power_demand_fraction, 14
    )


def test_air_cooler_dispatch():
    capacity = 10
    power_demand_fraction = 0.02
    es, ebus, hbus = _build_system(
        capacity, power_demand_fraction, installed_electric_capacity=100
    )

    results = optimise(es)

    _assert_flows(results, ebus, hbus, capacity, power_demand_fraction)


def test_air_cooler_invest():
    capacity = 100
    power_demand_fraction = 0.03
    es, ebus, hbus = _build_system(
        capacity, power_demand_fraction, maximum_electric_capacity=25
    )

    results = optimise(es)

    _assert_flows(results, ebus, hbus, capacity, power_demand_fraction)
    assert (
        results["invest"].squeeze()
        == max(TIME_SERIES) * capacity * power_demand_fraction
    )


def test_air_cooler_invest_infeasible():
    es, _, _ = _build_system(
        source_capacity=100,
        power_demand_fraction=0.03,
        maximum_electric_capacity=23,
    )

    with raises(RuntimeError, match="infeasible"):
        optimise(es)
