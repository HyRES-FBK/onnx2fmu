import re
import numpy as np
from typing import Union
from onnx import TensorProto

from onnx2fmu.config import FMI2TYPES, FMI3TYPES, FMI_VERSIONS
from onnx2fmu.units import UNIT_FMI_TYPES, UnitValue, expandUnits


CONTINUOUS = "continuous"
DISCRETE = "discrete"
# Values of the FMI `initial` attribute.
EXACT = "exact"
CALCULATED = "calculated"

class VariableFactory:

    def __init__(self,
                 name: str,
                 shape: tuple = (1, ),
                 description: str = "",
                 variability: str = CONTINUOUS,
                 fmiVersion: str = "2.0",
                 vType: TensorProto.DataType = TensorProto.FLOAT,
                 labels: None | list[str] = None,
                 start: Union[str, int, float, list] = "1.0",
                 unit: UnitValue = None,
                 displayUnit: UnitValue = None
                 ) -> None:
        self._setName(name=name)
        self._setShape(shape=shape)
        self.description = description
        self.variability = variability
        self._setFmiVersion(fmiVersion=fmiVersion)
        self._setType(vType)
        self._setCausality()
        self._setStartValues(start=start)
        self._setLabels(labels=labels)
        self._setUnits(unit=unit, displayUnit=displayUnit)
        self._initializeScalarValues()

        self._context_variables = [
            "name",
            "nodeName",
            "shape",
            "description",
            "causality",
            "variability",
            "fmiVersion",
            "vType",
            "scalarValues",
        ]

    def __str__(self) -> str:
        return f"{self.__class__.__name__}" + \
            f"({self.name}, {self.variability})"

    def _setName(self, name: str) -> None:
        if not name:
            raise ValueError("Name is a required argument.")
        else:
            self.name = self._cleanName(name)
            self.nodeName = name

    def _cleanName(self, name: str):
        return re.sub(r'[^\w]', '', name)

    def _setShape(self, shape: tuple) -> None:
        if shape is None or shape == ():
            raise ValueError(f"Shape is empty. {shape}")
        self.shape = tuple(1 if dim == 0 else dim for dim in shape)

    def _setFmiVersion(self, fmiVersion: str) -> None:
        if fmiVersion not in FMI_VERSIONS:
            raise ValueError(f"{fmiVersion} is not an admissible FMI version.")
        self.fmiVersion = fmiVersion

    def _setType(self, vType: TensorProto.DataType) -> None:
        assert getattr(self, "fmiVersion") is not None
        if self.fmiVersion == "2.0":
            self.vType = FMI2TYPES[vType]
        elif self.fmiVersion == "3.0":
            self.vType = FMI3TYPES[vType]

    def _setCausality(self) -> None:
        if type(self) is VariableFactory:
            self.causality = None
        else:
            self.causality = self.__class__.__name__.lower()

    def _setStartValues(self, start: Union[str, int, float, list]) -> None:
        start_values = np.ones(shape=self.shape, dtype=np.float32)
        if isinstance(start, (str, int, float)):
            start_values *= float(start)
        elif type(start) is list:
            start_values *= np.array(start, dtype=np.float32)
        else:
            raise TypeError(f"Start values must be a string or a list, "
                            f"not {type(start)}.")
        self.startValues = start_values

    def _getStartValue(self, idx: tuple[int, ...]) -> str:
        return str(self.startValues[idx]) # type: ignore

    def _setLabels(self, labels: None | list[str] = None) -> None:
        if labels is None:
            self.labels = []
        elif isinstance(labels, list):
            self.labels = labels
        else:
            raise TypeError(f"Labels must be a list, not {type(labels)}.")

    def _setUnits(self, unit: UnitValue, displayUnit: UnitValue) -> None:
        """Expand `unit` and `displayUnit` to one entry per element.

        Only floating-point variables carry units: in FMI 2.0 `unit` and
        `displayUnit` belong to `fmi2RealAttributes` (`Real`), in FMI 3.0
        to `fmi3RealBaseAttributes` (`Float32`/`Float64`); no integer or
        Boolean type defines them.
        """
        size = int(np.prod(self.shape))
        self.units = expandUnits(unit, size, "unit", self.nodeName)
        self.displayUnits = expandUnits(displayUnit, size, "displayUnit",
                                        self.nodeName)
        has_units = any(u is not None for u in self.units + self.displayUnits)
        if has_units and self.vType["FMIType"] not in UNIT_FMI_TYPES:
            raise ValueError(
                f"'{self.nodeName}' is an FMI {self.vType['FMIType']} "
                f"variable and cannot have a unit: FMI {self.fmiVersion} "
                f"defines 'unit' and 'displayUnit' only on "
                f"{'Real' if self.fmiVersion == '2.0' else 'Float32/Float64'}"
                " variables."
            )

    def _initializeScalarValues(self) -> None:
        self.scalarValues = [
            {"name": self.name + "_" + "_".join([str(k) for k in idx]),
             "label": self.labels[i] if i < len(self.labels) else "",
             "start": self._getStartValue(idx=idx),
             "unit": self.units[i] or "",
             "displayUnit": self.displayUnits[i] or ""}
            for i, idx in enumerate(np.ndindex(self.shape))
        ]

    def generateContext(self) -> dict[str, str]:
        return {k: getattr(self, k) for k in self._context_variables}


class Input(VariableFactory):

    def __init__(self,
                 name: str,
                 shape: tuple = (1, ),
                 description: str = "",
                 variability: str = CONTINUOUS,
                 fmiVersion: str = "2.0",
                 vType: TensorProto.DataType = TensorProto.FLOAT,
                 labels: None | list[str] = None,
                 start: Union[str, int, float, list] = "1.0",
                 time: bool = False,
                 isContinuousState: bool = False,
                 unit: UnitValue = None,
                 displayUnit: UnitValue = None
                 ) -> None:
        self.isTime = bool(time)
        self.isContinuousState = bool(isContinuousState)
        if self.isContinuousState:
            # Continuous states must be Float64 in FMI 3.0 (the
            # fmi3{Get,Set}ContinuousStates API works on fmi3Float64).
            vType = TensorProto.DOUBLE
        super().__init__(name=name, shape=shape, description=description,
                         variability=variability, fmiVersion=fmiVersion,
                         vType=vType, labels=labels, start=start,
                         unit=unit, displayUnit=displayUnit)
        if self.isTime:
            # The node is fed with the FMI independent variable (time), so it
            # is not exposed as an FMI variable.
            self.scalarValues = []
        self.initial = ""
        if self.isContinuousState:
            # Van der Pol reference pattern: states are observable outputs
            # whose start value is the initial condition.
            self.causality = "output"
            self.initial = "exact"
        self._context_variables += ["isTime", "isContinuousState", "initial"]

    def __str__(self) -> str:
        return f"{self.__class__.__name__}" + \
            f"({self.name}, {self.variability})({self.startValues[0]})"


class Output(VariableFactory):

    def __init__(self,
                 name: str,
                 shape: tuple = (1, ),
                 description: str = "",
                 variability: str = CONTINUOUS,
                 fmiVersion: str = "2.0",
                 vType: TensorProto.DataType = TensorProto.FLOAT,
                 labels: None | list[str] = None,
                 # What a Co-Simulation FMU reports before its first step.
                 start: Union[str, int, float, list] = "0.0",
                 derivativeOf: None | str = None,
                 unit: UnitValue = None,
                 displayUnit: UnitValue = None
                 ) -> None:
        if derivativeOf:
            # State derivatives must be Float64 in FMI 3.0, see Input.
            vType = TensorProto.DOUBLE
        self.derivativeOf = \
            self._cleanName(derivativeOf) if derivativeOf else None
        self.nodeDerivativeOf = derivativeOf
        super().__init__(name=name, shape=shape, description=description,
                         variability=variability, fmiVersion=fmiVersion,
                         vType=vType, labels=labels, start=start,
                         unit=unit, displayUnit=displayUnit)
        self.initial = ""
        if self.derivativeOf:
            # Van der Pol reference pattern: derivatives are calculated
            # FMI `local`-causality variables carrying the FMI
            # `derivative` attribute.
            self.causality = "local"
            self.initial = "calculated"
        self._context_variables += ["derivativeOf", "initial"]


class FeedbackState(VariableFactory):
    """An output node fed back into an input node on the next step.

    Not to be confused with FMI `local` causality: a feedback state is
    *emitted* with `causality="local"`, but so are other variables (e.g.
    Model Exchange state derivatives, see `Output`).

    `initial` is the FMI attribute of the same name. With `"exact"` an
    importer may set the state before the end of initialization, so each run
    can start from its own state. With `"calculated"`, the default, the
    state is internal: it always starts from `start`, and no importer can
    write it. Use it for states without a physical meaning, such as the
    context vector of an RNN.
    """

    INITIAL_VALUES = (EXACT, CALCULATED)

    def __init__(self,
                 nameIn: str,
                 nameOut: str,
                 shape: tuple = (1, ),
                 description: str = "",
                 variability: str = CONTINUOUS,
                 fmiVersion: str = "2.0",
                 vType: TensorProto.DataType = TensorProto.FLOAT,
                 labels: None | list[str] = None,
                 initial: str = CALCULATED,
                 start: Union[str, int, float, list] = "1.0",
                 unit: UnitValue = None,
                 displayUnit: UnitValue = None
                 ) -> None:
        self.nameIn = self._cleanName(name=nameIn)
        self.nodeNameIn = nameIn
        self.nameOut = self._cleanName(name=nameOut)
        self.nodeNameOut = nameOut
        name = "_".join([self.nameIn, self.nameOut])
        super().__init__(name=name, shape=shape, description=description,
                         variability=variability, fmiVersion=fmiVersion,
                         vType=vType, labels=labels, start=start,
                         unit=unit, displayUnit=displayUnit)
        # Set explicitly: the default derives causality from the class name.
        self.causality = "local"
        if initial not in self.INITIAL_VALUES:
            raise ValueError(
                f"Feedback state '{self.name}' declares initial={initial!r}. "
                f"Admissible values are {list(self.INITIAL_VALUES)}: "
                f"'{EXACT}' lets an importer set the state before the end of "
                f"initialization, '{CALCULATED}' keeps it internal."
            )
        self.initial = initial
        self._context_variables += ["nameIn", "nameOut", "nodeNameIn",
                                    "nodeNameOut", "initial"]


if __name__ == "__main__":
    pass
