"""Import, export and access oemof.solph results."""

import json
import logging
import tempfile
from pathlib import Path
from typing import Any
from zipfile import ZIP_DEFLATED
from zipfile import ZipFile

import numpy as np
import pandas as pd
from datapackage import Package

from oemof.datapackage.resultpackage.read import ImportResults

_SKIP_KEYS = {"Solver", "Problem", "Solution"}


def export_results(results, path, component_type_mapping=None, zip=False):
    """Export results and optionally add component type information.

    Args:
        results: An oemof.solph Results object.
        path: Destination directory or ZIP file path.
        component_type_mapping: Optional mapping of component names to types.
            The mapping is added to a directory-based result package.
        zip: Whether to write the result package as a ZIP file.

    Returns:
        An empty DataFrame if flow results are unavailable while adding the
        component type mapping; otherwise None.
    """
    # Remove unavailable variables that raise KeyError when accessed.
    for key in results.keys():
        if key in ["Solver", "Problem", "Solution"]:
            continue
        try:
            results[key]
        except KeyError:
            results._variables.pop(key, None)

    if isinstance(path, str):
        path = Path(path)

    export_results_to_datapackage(results=results, base_path=path, zip=zip)
    logging.info(f"Exported results to {path.resolve()}")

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

        # Calculate variable costs for each flow.
        df_opex = pd.DataFrame(index=results._model.es.timeindex[:-1])

        try:
            flow_values = results["flow"]
        except KeyError:
            return pd.DataFrame()

        for i, o in flow_values.columns:
            variable_costs = results._model.flows[i, o].variable_costs

            if isinstance(variable_costs, np.ndarray):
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

        package.save(path / "datapackage.json")


def import_results(path, es):
    """Import results and map column labels to energy system components.

    Args:
        path: Result package directory or ZIP file.
        es: Energy system whose groups map labels to components.

    Returns:
        EesyResults: Imported results with renamed DataFrame columns.
    """
    results = import_results_from_resultpackage(path)
    groups = es.groups
    for key in results.keys():
        if isinstance(results[key], pd.DataFrame):
            results[key].rename(columns=groups, inplace=True)
    logging.info(f"Results were importe from: {path}")
    return results


def _stringify_labels(index: pd.Index) -> pd.Index:
    """Convert column labels to strings.

    For a MultiIndex, each element of each label is converted separately.

    Args:
        index: Index or MultiIndex whose labels should be converted.

    Returns:
        pd.Index: An index with string labels and the original names.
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


class EesyResults(ImportResults):
    """Provide access to imported or directly converted solph results.

    Args:
        base_path: Optional directory containing a result package. If omitted,
            an empty object is created.

    Attributes:
        base_path: Result package directory, or None for an in-memory object.
        solver: Solver information, when available.
    """

    def __init__(self, base_path: str | Path | None = None) -> None:
        """Initialise the object and load a package if a path is supplied."""
        self.base_path = base_path
        self.solver = None
        self._data: dict[str, Any] = {}
        self._timeindex: pd.Index | None = None
        if self.base_path is not None:
            self._load()

    @classmethod
    def from_solph_results(
        cls,
        results: Any,
        stringify_labels: bool = False,
    ) -> "EesyResults":
        """Create an in-memory object from solph results.

        Convertible, non-empty results are stored as DataFrames. An objective
        value is stored as a float when it can be converted.

        Args:
            results: An oemof.solph Results object.
            stringify_labels: Whether to convert DataFrame column labels to
                strings. If False, the original labels are retained.

        Returns:
            EesyResults: The converted results.
        """
        obj = cls()

        for key in results.keys():
            if key in _SKIP_KEYS:
                continue

            value = results.get(key)

            if key == "objective":
                try:
                    obj._data[key] = float(value)
                except (TypeError, ValueError):
                    obj._data[key] = None
                continue

            df = _to_dataframe(value)
            if df is None:
                continue

            df = _normalize_df_for_csv(df, key)

            if stringify_labels:
                df.columns = _stringify_labels(df.columns)
            if df.index.name is None:
                df.index.name = "index"
            if df.size != 0:
                obj._data[key] = df
            else:
                continue

        solver_info = getattr(results, "solver", None)
        if solver_info is not None:
            solver_df = _to_dataframe(solver_info)
            if solver_df is not None:
                obj._data["solver"] = solver_df

        obj._finalize()
        return obj

    def get(self, key: str, default: Any = None) -> Any:
        """Return a result or a default value if the key is absent.

        Args:
            key: Name of the result, for example ``"flow"``.
            default: Value returned if the key is absent.

        Returns:
            The stored result or the default value.
        """
        return self._data.get(key, default)

    def _finalize(self) -> None:
        """Extract solver information and identify a datetime index."""
        for key in list(self._data.keys()):
            if key.lower() == "solver":
                value = self._data.pop(key)
                if isinstance(value, pd.DataFrame):
                    value = value.squeeze()
                self.solver = value
                break

        for v in self._data.values():
            if isinstance(v, pd.DataFrame) and isinstance(
                v.index, pd.DatetimeIndex
            ):
                self._timeindex = v.index
                break


def import_results_from_resultpackage(path: str | Path) -> EesyResults:
    """Load results from a result package directory or ZIP file.

    A directory or ZIP archive must contain ``datapackage.json`` and the
    resources referenced by it.

    Args:
        path: Result package directory or ZIP file.

    Returns:
        EesyResults: The loaded results.

    Raises:
        FileNotFoundError: If the path is neither a file nor a directory.
    """
    path = Path(path)

    if path.is_file():
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_root = Path(tmpdir)
            with ZipFile(path, "r") as zf:
                zf.extractall(tmp_root)
            return EesyResults(tmp_root)

    if path.is_dir():
        return EesyResults(path)

    raise FileNotFoundError(f"{path} ist weder Verzeichnis noch ZIP-Datei.")


def _normalize_df_for_csv(df: pd.DataFrame, key: str) -> pd.DataFrame:
    """Normalise a DataFrame for result export and in-memory access.

    An unnamed row index is named ``"index"``. For cost results whose columns
    are exclusively two-element tuples, columns are converted to a MultiIndex.

    Args:
        df: DataFrame to normalise.
        key: Result key associated with the DataFrame.

    Returns:
        pd.DataFrame: A normalised copy of the DataFrame.

    Raises:
        ValueError: If cost columns mix flow tuples and individual components.
    """
    df = df.copy()

    if df.index.name is None:
        df.index.name = "index"

    if (
        key in {"variable_costs", "investment_costs"}
        and not isinstance(df.columns, pd.MultiIndex)
        and len(df.columns) > 0
    ):
        is_edge = [
            isinstance(column, tuple) and len(column) == 2
            for column in df.columns
        ]

        if all(is_edge):
            names = ["from", "to"] if key == "variable_costs" else [None, None]
            df.columns = pd.MultiIndex.from_tuples(df.columns, names=names)
        elif any(is_edge):
            raise ValueError(
                f"{key}: Gemischte Spalten aus Fluss-Tupeln und einzelnen "
                "Komponenten können nicht verlustfrei als MultiIndex "
                "exportiert werden."
            )

    return df


def _export_df_resource(
    df: pd.DataFrame,
    key: str,
    results_root: Path,
    resources: list[dict[str, Any]],
) -> None:
    """Write a DataFrame as CSV and append its resource descriptor.

    DataFrames with a DatetimeIndex are written as sequences; all others are
    written as elements. MultiIndex columns use multiple header rows.

    Args:
        df: DataFrame to export.
        key: Result key used as the resource name and CSV filename.
        results_root: Directory containing the result subdirectories.
        resources: Resource descriptors to which the new descriptor is added.
    """
    df = _normalize_df_for_csv(df, key)

    if isinstance(df.index, pd.DatetimeIndex):
        subdir = results_root / "sequences"
        kind = "sequence"
        rel_prefix = "results/sequences"
    else:
        subdir = results_root / "elements"
        kind = "element"
        rel_prefix = "results/elements"

    subdir.mkdir(parents=True, exist_ok=True)

    fname = f"{key}.csv"
    fpath = subdir / fname

    df.to_csv(fpath)

    if isinstance(df.columns, pd.MultiIndex):
        header_rows = list(range(df.columns.nlevels))
    else:
        header_rows = [0]

    resources.append(
        {
            "name": key,
            "path": f"{rel_prefix}/{fname}",
            "kind": kind,
            "format": "csv",
            "dialect": {
                "header": True,
                "headerRows": header_rows,
            },
        }
    )


def _to_dataframe(value: Any) -> pd.DataFrame | None:
    """Convert a value to a DataFrame if possible.

    Args:
        value: Value to convert.

    Returns:
        A DataFrame, or None if conversion fails.
    """
    if isinstance(value, pd.DataFrame):
        return value.copy()
    if isinstance(value, pd.Series):
        return value.to_frame()
    try:
        return pd.DataFrame(value)
    except Exception:
        return None


def _zip_dir(src_dir: Path, zip_path: Path) -> None:
    """Write the contents of a directory to a ZIP archive.

    Args:
        src_dir: Directory whose contents are archived.
        zip_path: Destination ZIP file.
    """
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(zip_path, "w", compression=ZIP_DEFLATED) as zf:
        for file_path in src_dir.rglob("*"):
            if file_path.is_file():
                arcname = file_path.relative_to(src_dir)
                zf.write(file_path, arcname)


def export_results_to_datapackage(
    results: Any, base_path: str | Path, zip: bool = False
) -> None:
    """Export results to a data package directory or ZIP file.

    Solver information is exported when it can be converted to a DataFrame.
    Result keys in ``_SKIP_KEYS`` are omitted. Datetime-indexed DataFrames are
    stored as sequences; other DataFrames are stored as elements.

    Args:
        results: Results object providing ``keys()``, ``get()`` and optionally
            a ``solver`` attribute.
        base_path: Destination directory, or ZIP file path when ``zip`` is True.
        zip: Whether to write the package to a ZIP file.
    """
    base_path = Path(base_path)

    if zip:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_root = Path(tmpdir)
            _export_results_to_dir(results, tmp_root)
            _zip_dir(tmp_root, base_path)
    else:
        base_path.mkdir(parents=True, exist_ok=True)
        _export_results_to_dir(results, base_path)


def _export_results_to_dir(results: Any, base_path: Path) -> None:
    """Write result resources and their package descriptor to a directory.

    Args:
        results: Results object to export.
        base_path: Destination directory.
    """
    results_root = base_path / "results"
    (results_root / "elements").mkdir(parents=True, exist_ok=True)
    (results_root / "sequences").mkdir(parents=True, exist_ok=True)

    resources: list[dict[str, Any]] = []

    if hasattr(results, "solver"):
        df = _to_dataframe(results.solver)
        if df is None:
            pass
        else:
            _export_df_resource(df, "solver", results_root, resources)

    for key in results.keys():
        if key in ["Solver", "Problem", "Solution"]:
            continue

        value = results.get(key, pd.DataFrame())

        if key == "objective":
            try:
                val = float(value)
                df = pd.DataFrame({"objective": [val]})
            except Exception:
                fname = "objective.csv"
                fpath = results_root / "elements" / fname
                fpath.touch()
                resources.append(
                    {
                        "name": "objective",
                        "path": "results/elements/objective.csv",
                        "kind": "element",
                        "format": "csv",
                        "dialect": {
                            "header": True,
                            "headerRows": [0],
                        },
                    }
                )
                continue

            _export_df_resource(df, "objective", results_root, resources)
            continue

        df = _to_dataframe(value)

        if df is None:
            fname = f"{key}.csv"
            fpath = results_root / "elements" / fname
            fpath.touch()
            resources.append(
                {
                    "name": key,
                    "path": f"results/elements/{fname}",
                    "kind": "element",
                    "format": "csv",
                    "dialect": {
                        "header": False,
                    },
                }
            )
            continue

        _export_df_resource(df, key, results_root, resources)

    datapackage = {
        "name": "oemof_solph_results",
        "profile": "tabular-data-package",
        "resources": resources,
    }

    with Path(base_path, "datapackage.json").open("w", encoding="utf-8") as f:
        json.dump(datapackage, f, indent=2)
