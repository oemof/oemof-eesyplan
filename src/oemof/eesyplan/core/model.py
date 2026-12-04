import logging

import pandas as pd

from oemof.eesyplan.datapackage.results import EesyResults
from oemof.solph import Bus
from oemof.solph import EnergySystem as SolphES
from oemof.solph import Model
from oemof.solph import Results as SolphResults
from oemof.solph import create_time_index


class EnergySystem(SolphES):
    def __init__(
        self,
        year=None,
        interval=1,
        number=None,
        start=None,
        **kwargs,
    ):
        """
        Create an energy system with a datetime index for one year.

        It is also possible to specifiy different periods. See the paramter
        description below.

        Notes
        -----
        To create 8760 hourly intervals for a non leap year a datetime index
        with 8761 time points need to be created. So the number of time steps
        is always the number of intervals plus one.

        Parameters
        ----------
        year : int, datetime
            The year of the index.
            Used to automatically set start and number for the specific year.
        interval : float
            The time interval in hours e.g. 0.5 for 30min or 2 for a two hour
            interval (default: 1).
        number : int
            The number of time intervals. By default number is calculated to
            create an index of one year. For a shorter or longer period the
            number of intervals can be set by the user.
        start : datetime.datetime or datetime.date
            Optional start time. If start is not set, 00:00 of the first day of
            the given year is the start time.

        Examples
        --------
        >>> len(EnergySystem(2014).timeindex)
        8761
        >>> len(EnergySystem(2012).timeindex)  # leap year
        8785
        >>> len(EnergySystem(2014, interval=0.5).timeindex)
        17521
        >>> len(EnergySystem(2014, interval=0.5, number=10).timeindex)
        11
        >>> len(EnergySystem(2014, number=10).timeindex)
        11
        >>> str(EnergySystem(2014, interval=0.5, number=10).timeindex[-1])
        '2014-01-01 05:00:00'
        >>> es = EnergySystem(2014, interval=2, number=10)
        >>> str(es.timeindex[-1])
        '2014-01-01 20:00:00'
        >>> str(EnergySystem(timeindex=es.timeindex).timeindex[-1])
        '2014-01-01 20:00:00'
        """
        if kwargs.get("timeindex", None) is None:
            timeindex = create_time_index(
                year=year, interval=interval, number=number, start=start
            )
        else:
            timeindex = kwargs.get("timeindex")

        super().__init__(timeindex=timeindex, infer_last_interval=False)


class Results(SolphResults):
    def __init__(self, model):
        super().__init__(model)


def optimise(energy_system, solver="cbc", debug=False):
    """Optimise the energy system."""
    logging.info("Create model")

    optimization_model = Model(energysystem=energy_system)

    logging.info("Solve model")

    if debug:
        skwargs = {"tee": True, "keepfiles": False}
    else:
        skwargs = {}

    results = optimization_model.solve(solver=solver, solve_kwargs=skwargs)
    results = EesyResults.from_solph_results(results)
    results = filter_subnodes(results)
    return results


def filter_subnodes(data, *, delete_edges=True, replace_subnodes=True):
    """Process DataFrames and Series without modifying the originals."""
    if replace_subnodes and not delete_edges:
        raise ValueError(
            "Subnodes cannot be replaced without deleting edges first."
        )

    for key in data.keys():
        obj = data.get(key, None)
        if obj is None or obj.size == 0:
            continue

        if not isinstance(obj, (pd.DataFrame | pd.Series)):
            continue

        if delete_edges:
            obj = _filter_edges(obj, axis=0)
            if isinstance(obj, pd.DataFrame):
                obj = _filter_edges(obj, axis=1)

        if replace_subnodes:
            print(obj.index)
            data[key].columns = _replace_subnodes(data[key].columns)

    return data


def _parent_or_self(value):
    """Return the parent node if one exists."""
    parent = getattr(value, "parent", None)
    if isinstance(parent, Bus):
        parent = None
    return value if parent is None else parent


def _is_subnode(value):
    return getattr(value, "parent", None) is not None


def _filter_edges(obj, axis):
    """Remove edges whose endpoints are both subnodes."""
    labels = obj.index if axis == 0 else obj.columns

    if not isinstance(labels, pd.MultiIndex):
        return obj

    from_nodes = labels.get_level_values(0)
    to_nodes = labels.get_level_values(1)
    keep = [
        not (_is_subnode(start) and _is_subnode(end))
        for start, end in zip(from_nodes, to_nodes, strict=False)
    ]

    if axis == 0:
        return obj.iloc[keep]

    return obj.iloc[:, keep]


def _replace_subnodes(labels):
    """Replace subnodes and reject newly merged labels."""
    n = len(labels.unique())
    name = labels.name
    if isinstance(labels, pd.MultiIndex):
        labels = [
            tuple(_parent_or_self(value) for value in label)
            for label in labels
        ]
        labels = pd.MultiIndex.from_tuples(
            labels,
            names=name,
        )
    else:
        if isinstance(labels[0], tuple):
            labels = [
                tuple(_parent_or_self(value) for value in label)
                for label in labels
            ]
        else:
            labels = [_parent_or_self(value) for value in labels]
        labels = pd.Index(
            labels,
            name=name,
            tupleize_cols=False,
        )

    if n > len(set(labels)):
        raise ValueError("Replacing subnodes would merge labels.")

    return labels
