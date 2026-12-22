from numpy.typing import ArrayLike

from oemof.eesyplan import Project
from oemof.network import Node
from oemof.solph import Bus
from oemof.solph import Flow
from oemof.solph.components import Converter


class ElectricAirCooler(Node):
    """
    Device to cool down a heat flow using electricity.

    Long Discription

    Args:
        name: |name|
        bus_in_electricity: |bus_in_electricity|
        bus_in_heat: |bus_in_heat|
        power_demand_per_heat_unit: |power_demand_per_heat_unit|
        project_data: |project_data|
        age_installed: (optional) -- |age_installed|
        installed_electric_capacity: (optional) -- |installed_electric_capacity|
        maximum_electric_capacity: (optional) -- |maximum_electric_capacity|
        capex_spec: (optional) -- |capex_spec|
        opex_spec: (optional) -- |opex_spec|
        variable_costs_heat: (optional) -- |variable_costs_heat|
        lifetime: (optional) -- |lifetime|

    Examples:
        >>> from oemof.eesyplan import CarrierBus
        >>> ebus = CarrierBus(name="electricity_bus")
        >>> hbus = CarrierBus(name="heat_bus")
        >>> ElectricAirCooler(
        ...     name="Electric dry air cooler",
        ...     bus_in_electricity=ebus,
        ...     bus_in_heat=hbus,
        ...     power_demand_per_heat_unit=0.2,
        ...     project_data=Project(
        ...         name="Project_X", economic_period=20, tax=0,
        ...         discount_factor=0.01,
        ...     ),
        ...     installed_electric_capacity=100,
        ... )
        "<air_cooler.ElectricAirCooler: 'Electric dry air cooler'>"
    """

    def __init__(
        self,
        name: str,
        bus_in_electricity: Bus,
        bus_in_heat: Bus,
        power_demand_per_heat_unit: float | int | ArrayLike,
        project_data: Project,
        age_installed: float | int = 0,
        installed_electric_capacity: float | int | None = None,
        maximum_electric_capacity: float | int | None = None,
        capex_spec: float | int = 1000,
        opex_spec: float | int | ArrayLike = 10,  # CHECK
        variable_costs_heat: float | int | ArrayLike = 0,
        lifetime: float | int = 20,
    ):
        nv = project_data.create_invest_if_wanted(
            capex_spec=capex_spec,
            opex_spec=opex_spec,
            lifetime=lifetime,
            installed_capacity=installed_electric_capacity,
            maximum_capacity=maximum_electric_capacity,
        )

        self.name = name
        self.bus_in_electricity = bus_in_electricity
        self.bus_in_heat = bus_in_heat
        self.power_demand_per_heat_unit = power_demand_per_heat_unit
        self.age_installed = age_installed
        self.installed_electric_capacity = installed_electric_capacity
        self.capex_spec = capex_spec
        self.opex_spec = opex_spec
        self.variable_costs_heat = variable_costs_heat
        self.lifetime = lifetime
        self.maximum_electric_capacity = maximum_electric_capacity
        super().__init__(label=self.name)

        self.internal_bus = self.subnode(Bus, "heat_sink", balanced=False)

        self.subnode(
            Converter,
            "air_cooler_converter",
            inputs={
                bus_in_electricity: Flow(nominal_capacity=nv),
                bus_in_heat: Flow(variable_costs=variable_costs_heat),
            },
            outputs={self.internal_bus: Flow()},
            conversion_factors={
                bus_in_electricity: power_demand_per_heat_unit
            },
        )
