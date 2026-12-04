import json
import logging
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from datapackage import Package
from oemof.datapackage import datapackage  # noqa
from oemof.datapackage.resultpackage import read
from oemof.datapackage.resultpackage import write

# Keys that are skipped during the import, as in write.py
_SKIP_KEYS = {"Solver", "Problem", "Solution"}



def export_results(results, path, component_type_mapping=None, zip=False):
    # ToDo The following lines are necessary until the bug is fixed in solph
    for key in results.keys():
        if key in ["Solver", "Problem", "Solution"]:
            continue
        try:
            results[key]
        except KeyError:
            results._variables.pop(key, None)  # not all keys are variables
    # ToDo End of temporary fix

    if isinstance(path, str):
        path = Path(path)

    write.export_results_to_datapackage(
        results=results, base_path=path, zip=zip
    )
    logging.info(f"Exported results to {path.resolve()}")

    # TODO add this as results key in the future (NB one need to modify
    #  export_results_to_datapackage
    #  to allow exporting json format
    if isinstance(component_type_mapping, dict):
        results_root = path / "results"
        key = "component_type_mapping"
        fname = f"{key}.json"
        fpath = results_root / fname
        fpath.touch()

        with fpath.open(
            "w",
            encoding="utf-8",
        ) as f:
            json.dump(
                component_type_mapping,
                f,
                indent=4,
            )

        package = Package(str(path / "datapackage.json"))
        package.add_resource(
            {
                "name": key,
                "path": f"results/{fname}",
                "format": "json",
                "kind": "typemap",
                "description": "Name of the components of the energy system "
                "mapped to their type",
            }
        )

        # TODO Start fix of variable_costs, remove when fixed in solph
        df_opex = pd.DataFrame(index=results._model.es.timeindex[:-1])

        try:
            flow_values = results["flow"]
        except KeyError:  # no flows
            return pd.DataFrame()

        for i, o in flow_values.columns:
            # access the variable costs of each flow
            variable_costs = results._model.flows[i, o].variable_costs

            if isinstance(variable_costs, np.ndarray):
                # map flows and variable costs and multiply
                df_opex[(i, o)] = flow_values[(i, o)] * variable_costs
            else:
                df_opex[(i, o)] = variable_costs * flow_values[(i, o)]

        df_opex = df_opex.reset_index(drop=True)
        df_opex.index.name = "index"
        df_opex.columns = pd.MultiIndex.from_tuples(
            df_opex.columns, names=["from", "to"]
        )

        res = package.get_resource("variable_costs")
        out_csv = path / res.descriptor["path"]
        df_opex.to_csv(out_csv)
        # TODO End fix of variable_costs, remove when fixed in solph

        package.save(path / "datapackage.json")


def import_results(path, es):
    results = read.import_results_from_resultpackage(path)
    groups = es.groups
    for key in results.keys():
        if isinstance(results[key], pd.DataFrame):
            results[key].rename(columns=groups, inplace=True)
    logging.info(f"Results were importe from: {path}")
    return results


def _stringify_labels(index: pd.Index) -> pd.Index:
    """Convert labels to strings, as they appear after a CSV round trip.

    Args:
        index: Index or MultiIndex whose labels should be converted.

    Returns:
        pd.Index: Index with string labels and the original names.
    """
    if isinstance(index, pd.MultiIndex):
        return pd.MultiIndex.from_tuples(
            [tuple(str(x) for x in t) for t in index],
            names=index.names,
        )
    return pd.Index(
        [str(x) for x in index],
        name=index.name,
        dtype=object,
    )


class EesyResults(read.ImportResults):
    """Import results directly from an oemof.solph Results object.

    This class extends ImportResults. It builds the same data structure
    without writing and reading a resultpackage. Column labels can
    optionally be converted to strings to mimic a CSV round trip.

    Attributes:
        solver: Solver information, as in ImportResults.
    """

    def __init__(self) -> None:
        """Create an empty object without loading a resultpackage.

        The __init__ of ImportResults is not called on purpose, because
        it requires a path and would read datapackage.json from it.
        """
        self.base_path = None
        self.solver = None
        self._data: dict[str, Any] = {}
        self._timeindex: pd.Index | None = None


    @classmethod
    def from_solph_results(
        cls,
        results: Any,
        stringify_labels: bool = False,
    ) -> "EesyResults":
        """Create an EasyResult object from an oemof.solph Results object.

        Args:
            results: The oemof.solph Results object.
            stringify_labels: If True, column labels are converted to
                strings, as they are after a CSV export and import.
                Defaults to False, which keeps the original objects.

        Returns:
            EasyResult: The newly created object.
        """
        obj = cls()

        for key in results.keys():
            if key in _SKIP_KEYS:
                continue

            value = results.get(key)

            # The objective is stored as a plain float.
            if key == "objective":
                try:
                    obj._data[key] = float(value)
                except (TypeError, ValueError):
                    obj._data[key] = None
                continue

            df = write._to_dataframe(value)
            if df is None:
                obj._data[key] = pd.DataFrame()
                continue

            # Optional: mimic the label types of a CSV round trip.
            if stringify_labels:
                df.columns = _stringify_labels(df.columns)

            obj._data[key] = df

        solver_info = getattr(results, "solver", None)
        if solver_info is not None:
            solver_df = write._to_dataframe(solver_info)
            if solver_df is not None:
                obj._data["solver"] = solver_df

        # Shared post-processing: solver and timeindex.
        obj._finalize()
        return obj

    def get(self, key: str, default: Any = None) -> Any:
        """Return the result for a key, or a default if it is missing.

        The signature mimics dict.get and oemof.solph Results.get.

        Args:
            key: Name of the result, e.g. 'flow'.
            default: Value returned if the key is not found.

        Returns:
            Any: The stored result, or default if the key is not found.
        """
        return self._data.get(key, default)

    def _finalize(self) -> None:
        """Gemeinsame Nachbearbeitung für Datei- und In-Memory-Import."""
        # Sonderfall: 'solver' (case-insensitive) → squeeze auf self.solver
        for key in list(self._data.keys()):
            if key.lower() == "solver":
                value = self._data.pop(key)
                if isinstance(value, pd.DataFrame):
                    value = value.squeeze()
                self.solver = value
                break

        # timeindex: Index des ersten DataFrames mit DatetimeIndex
        for v in self._data.values():
            if isinstance(v, pd.DataFrame) and isinstance(
                v.index, pd.DatetimeIndex
            ):
                self._timeindex = v.index
                break
