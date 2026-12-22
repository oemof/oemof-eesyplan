import numpy as np
import pytest

from oemof.eesyplan import CarrierBus
from oemof.eesyplan import EnergySystem
from oemof.eesyplan import FlowPricing
from oemof.eesyplan import optimise


def test_pricing_error():
    bus_in = CarrierBus(name="bus_in")
    bus_out = CarrierBus(name="bus_out")
    msg = "full_load_time_limit cannot be set to infinity"
    with pytest.raises(ValueError, match=msg):
        FlowPricing(
            name="extra_pricing_node",
            bus_in=bus_in,
            bus_out=bus_out,
            cost_unlimited=0.1,
            cost_limited=0.2,
            virtual_flow_capacity=None,
            full_load_time_limit=3000,
        )


@pytest.mark.parametrize("limit", [[1000, 2000], np.array([1000, 2000])])
def test_pricing_non_scalar_full_load_time_limit(limit):
    bus_in = CarrierBus(name="bus_in")
    bus_out = CarrierBus(name="bus_out")
    with pytest.raises(ValueError, match="must be a scalar"):
        FlowPricing(
            name="extra_pricing_node",
            bus_in=bus_in,
            bus_out=bus_out,
            cost_unlimited=0.1,
            cost_limited=0.2,
            virtual_flow_capacity=500,
            full_load_time_limit=limit,
        )


def test_flow_price_with_two_internal_pathes():
    number = 6
    es = EnergySystem(2023, number=number)
    bus_in = CarrierBus(name="bus_in", balanced=False)
    bus_out = CarrierBus(name="bus_out", balanced=False)
    es.add(bus_in, bus_out)
    fp = FlowPricing(
        name="extra_pricing_node",
        bus_in=bus_in,
        bus_out=bus_out,
        cost_unlimited=-0.1,
        cost_limited=-0.2,
        virtual_flow_capacity=50,
        full_load_time_limit=4,
    )
    es.add(fp)
    results = optimise(es)
    sn = {s.label: s for s in fp.subnodes}
    flows = results["flow"].sum()
    assert (
        flows[bus_in][sn["flow_price_converter", "extra_pricing_node"]] == 100
    )
    assert (
        flows[bus_in][sn["flow_price_converter_flh", "extra_pricing_node"]]
        == 200
    )
    assert (
        flows[sn["flow_price_converter_limit", "extra_pricing_node"], bus_out]
        == 300
    )
    vc = results["variable_costs"].sum()
    limited_flow = next(
        i
        for i in vc.index
        if i[0].label == "bus_in" and "flh" in str(i[1].label)
    )
    unlimited_flow = next(
        i
        for i in vc.index
        if i[0].label == "bus_in" and "flh" not in str(i[1].label)
    )
    assert vc[limited_flow] == -40
    assert vc[unlimited_flow] == -10


def test_regression_wrong_out_bus():
    number = 5
    es = EnergySystem(2023, number=number)
    bus_in = CarrierBus(name="bus_in", balanced=False)
    bus_out = CarrierBus(name="bus_out", balanced=False)
    es.add(bus_in, bus_out)
    fp = FlowPricing(
        name="extra_pricing_node",
        bus_in=bus_in,
        bus_out=bus_out,
        cost_unlimited=-0.1,
        virtual_flow_capacity=30,
    )
    es.add(fp)
    sn = list(fp.subnodes)
    results = optimise(es)
    assert len(sn) == 1
    flows = results["flow"].sum()
    assert flows[bus_in, sn[0]] == 150
    assert flows[sn[0], bus_out] == 150
    assert (
        results["variable_costs"].sum()[
            next(i for i in flows.index if i[0].label == "bus_in")
        ]
        == -15
    )
