"""Physical units of FMI variables.

Mirrors the FMI `<UnitDefinitions>` element: FMI 2.0.4, section 2.2.2
"Definition of Units (UnitDefinitions)", and FMI 3.0.2, section 2.4.3
"Physical Units".

A model description declares units in two places:

- per variable, with `unit` and `displayUnit`: a string applied to every
  element of the tensor, or a list with one entry per element, where
  `null` (`None`) means that the element has no unit;
- optionally, at the top level, with `unitDefinitions`: the conversion of a
  unit to SI base units (`baseUnit`) and its display units (`displayUnits`).

A unit referenced by a variable but missing from `unitDefinitions` is
emitted as a bare `<Unit name="..."/>`, which the standard allows: no
mapping to a `BaseUnit` is defined. The FMI independent variable `time` is
always in seconds.
"""
import math
import warnings
from typing import Optional, Union


UNIT_DEFINITIONS = "unitDefinitions"
UNIT_KEYS = ["name", "baseUnit", "displayUnits"]
# The seven SI base units, plus the SI derived unit "rad".
BASE_UNIT_EXPONENTS = ["kg", "m", "s", "A", "K", "mol", "cd", "rad"]
BASE_UNIT_KEYS = BASE_UNIT_EXPONENTS + ["factor", "offset"]
DISPLAY_UNIT_KEYS = ["name", "factor", "offset", "inverse"]
# FMI 3.0 only: `fmi2Unit.xsd` defines no `inverse` attribute.
INVERSE = "inverse"
# FMI types that may carry a unit: `fmi2RealAttributes` (FMI 2.0) and
# `fmi3RealBaseAttributes` (FMI 3.0) are the only attribute groups that
# define `unit` and `displayUnit`.
UNIT_FMI_TYPES = ("Real", "Float32", "Float64")
TIME_UNIT = "s"
TIME_UNIT_DEFINITION = {"name": TIME_UNIT, "baseUnit": {"s": 1}}

UnitValue = Union[None, str, list]


def _isNumber(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) \
        and math.isfinite(value)


def _isInteger(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _formatNumber(value: Union[int, float]) -> str:
    """Format a number as an XML Schema `xs:double` or `xs:int` literal."""
    return str(value) if _isInteger(value) else repr(float(value))


def expandUnits(value: UnitValue, size: int, key: str,
                variable: str) -> list[Optional[str]]:
    """Expand a `unit` or `displayUnit` value to one entry per element.

    A string applies to every element; a list must have exactly one entry
    per element, a string or `None` (no unit). An empty string is rejected:
    FMI 2.0.4, section 2.2.3, says that "Giving an empty string as a unit
    attribute specifies a valid unit", which is almost certainly a mistake
    in a model description.
    """
    if value is None:
        return [None] * size
    if isinstance(value, str):
        values = [value] * size
    elif isinstance(value, list):
        if len(value) != size:
            raise ValueError(
                f"'{key}' of '{variable}' has {len(value)} entries, but the "
                f"variable has {size} elements. Give a single string, or a "
                f"list with one entry per element (null for no {key})."
            )
        values = value
    else:
        raise TypeError(
            f"'{key}' of '{variable}' must be a string or a list, not "
            f"{type(value).__name__}."
        )
    for v in values:
        if v is not None and not isinstance(v, str):
            raise TypeError(
                f"'{key}' entries of '{variable}' must be strings or null, "
                f"not {type(v).__name__}."
            )
        if v == "":
            raise ValueError(
                f"'{key}' of '{variable}' is an empty string. Omit it, or "
                "use null, for an element without a unit."
            )
    return list(values)


class UnitDefinitions:
    """The `unitDefinitions` of a model description.

    Validates the declared units against the FMI schema of `fmiVersion`, and
    renders the `<UnitDefinitions>` context from the units the variables
    reference.
    """

    def __init__(self,
                 definitions: Optional[list] = None,
                 fmiVersion: str = "2.0"
                 ) -> None:
        self.fmiVersion = fmiVersion
        if definitions is None:
            definitions = []
        if not isinstance(definitions, list):
            raise ValueError(
                f"'{UNIT_DEFINITIONS}' must be a list of units, not "
                f"{type(definitions).__name__}."
            )
        self.units = {}
        for unit in definitions:
            self._addUnit(unit)

    def _addUnit(self, unit) -> None:
        if not isinstance(unit, dict):
            raise ValueError(
                f"Each '{UNIT_DEFINITIONS}' entry must be an object with "
                f"any of the keys {UNIT_KEYS}, not {unit!r}."
            )
        name = unit.get("name")
        if not isinstance(name, str) or name == "":
            raise ValueError(
                f"Each '{UNIT_DEFINITIONS}' entry needs a nonempty 'name' "
                f"string, got {unit!r}."
            )
        label = f"{UNIT_DEFINITIONS} '{name}'"
        self._checkKeys(unit, UNIT_KEYS, label)
        # FMI 2.0.4, section 2.2.2: the name "must be unique with respect
        # to all other defined elements of the UnitDefinitions list".
        if name in self.units:
            raise ValueError(
                f"Unit '{name}' is declared twice in '{UNIT_DEFINITIONS}'."
            )
        base_unit = unit.get("baseUnit")
        if base_unit is not None:
            self._checkBaseUnit(base_unit, label)
        display_units = unit.get("displayUnits", [])
        self._checkDisplayUnits(display_units, label)
        self.units[name] = {
            "name": name,
            "baseUnit": base_unit,
            "displayUnits": display_units,
        }

    def _checkKeys(self, entry: dict, admissible: list, label: str) -> None:
        for key in entry:
            if key not in admissible:
                raise ValueError(
                    f"'{key}' is not a key of {label}. Admissible keys are "
                    f"{admissible}."
                )

    def _checkBaseUnit(self, base_unit, label: str) -> None:
        if not isinstance(base_unit, dict):
            raise ValueError(
                f"'baseUnit' of {label} must be an object with any of the "
                f"keys {BASE_UNIT_KEYS}."
            )
        self._checkKeys(base_unit, BASE_UNIT_KEYS, f"'baseUnit' of {label}")
        for key, value in base_unit.items():
            if key in BASE_UNIT_EXPONENTS and not _isInteger(value):
                raise ValueError(
                    f"Exponent '{key}' in 'baseUnit' of {label} must be an "
                    f"integer, not {value!r}."
                )
            if key not in BASE_UNIT_EXPONENTS and not _isNumber(value):
                raise ValueError(
                    f"'{key}' in 'baseUnit' of {label} must be a number, "
                    f"not {value!r}."
                )

    def _checkDisplayUnits(self, display_units, label: str) -> None:
        if not isinstance(display_units, list):
            raise ValueError(
                f"'displayUnits' of {label} must be a list, not "
                f"{type(display_units).__name__}."
            )
        names = set()
        for display_unit in display_units:
            if not isinstance(display_unit, dict) or \
                    not isinstance(display_unit.get("name"), str) or \
                    display_unit["name"] == "":
                raise ValueError(
                    f"Each 'displayUnits' entry of {label} must be an object "
                    f"with a nonempty 'name' string, got {display_unit!r}."
                )
            name = display_unit["name"]
            display_label = f"display unit '{name}' of {label}"
            self._checkKeys(display_unit, DISPLAY_UNIT_KEYS, display_label)
            # "The attribute name must be unique with respect to all other
            # names of the DisplayUnit definitions of the same Unit".
            if name in names:
                raise ValueError(
                    f"Display unit '{name}' is declared twice in {label}."
                )
            names.add(name)
            for key in ["factor", "offset"]:
                if key in display_unit and not _isNumber(display_unit[key]):
                    raise ValueError(
                        f"'{key}' of {display_label} must be a number, not "
                        f"{display_unit[key]!r}."
                    )
            if INVERSE in display_unit:
                self._checkInverse(display_unit, display_label)

    def _checkInverse(self, display_unit: dict, label: str) -> None:
        if self.fmiVersion != "3.0":
            raise ValueError(
                f"'{INVERSE}' of {label} is an FMI 3.0 attribute and cannot "
                "be used in an FMI 2.0 model description."
            )
        if not isinstance(display_unit[INVERSE], bool):
            raise ValueError(
                f"'{INVERSE}' of {label} must be true or false, not "
                f"{display_unit[INVERSE]!r}."
            )
        # FMI 3.0.2, section 2.4.3: "inverse = true is only allowed if
        # offset = 0."
        if display_unit[INVERSE] and display_unit.get("offset", 0) != 0:
            raise ValueError(
                f"{label} declares inverse=true with offset="
                f"{display_unit['offset']}; FMI 3.0 allows inverse = true "
                "only if offset = 0."
            )

    def checkVariableUnits(self, units: list[Optional[str]],
                           displayUnits: list[Optional[str]],
                           variable: str) -> None:
        """Check one variable's per-element `unit` and `displayUnit`.

        A display unit needs a unit, FMI 2.0.4, section 2.2.3: "It is an
        error if displayUnit is defined in element Real, but unit is not".
        It must also be declared under that unit: FMI 3.0.2 (table 21)
        requires a `<DisplayUnit>` "which must exist under
        `<UnitDefinitions><Unit>` with the name of unit". FMI 2.0 would
        only ignore an undeclared one, so it is an error for both versions.
        """
        for unit, display_unit in zip(units, displayUnits):
            if display_unit is None:
                continue
            if unit is None:
                raise ValueError(
                    f"'{variable}' declares displayUnit '{display_unit}' on "
                    "an element without a unit. A displayUnit requires a "
                    "unit."
                )
            declared = self.units.get(unit)
            names = [] if declared is None else \
                [d["name"] for d in declared["displayUnits"]]
            if display_unit not in names:
                raise ValueError(
                    f"'{variable}' declares displayUnit '{display_unit}', "
                    f"which is not declared under unit '{unit}' in "
                    f"'{UNIT_DEFINITIONS}'. Add it to the unit's "
                    "'displayUnits'."
                )

    def generateContext(self, referenced: list[Optional[str]]) -> list[dict]:
        """Render the `<Unit>` elements for the referenced units.

        `referenced` lists the units of every scalar variable, in order;
        `time` is in seconds and comes first. Declared units come first, in
        the declared order, then the bare units in the order they are first
        referenced. A declared unit that no variable references is dropped
        with a warning: it is often a misspelt unit name.
        """
        referenced_names = list(dict.fromkeys(
            u for u in [TIME_UNIT] + referenced if u is not None))
        units = dict(self.units)
        if TIME_UNIT not in units:
            # Not declared: emitted with its base unit rather than bare.
            units[TIME_UNIT] = TIME_UNIT_DEFINITION
        unused = [name for name in self.units
                  if name not in referenced_names]
        if unused:
            warnings.warn(
                f"Units {unused} are declared in '{UNIT_DEFINITIONS}' but "
                "no variable uses them, so they are left out of the FMU. "
                "Check that each variable's 'unit' matches a declared name.",
                UserWarning,
                stacklevel=2,
            )
        declared_order = [name for name in units if name in referenced_names]
        bare_order = [name for name in referenced_names if name not in units]
        context = [self._unitContext(units[name]) for name in declared_order]
        context += [self._unitContext({"name": name})
                    for name in bare_order]
        return context

    def _unitContext(self, unit: dict) -> dict:
        base_unit = unit.get("baseUnit")
        return {
            "name": unit["name"],
            # None: no <BaseUnit>; {}: a dimensionless <BaseUnit/>.
            "baseUnit": None if base_unit is None else {
                key: _formatNumber(base_unit[key])
                for key in BASE_UNIT_KEYS if key in base_unit
            },
            "displayUnits": [
                {
                    "name": d["name"],
                    "attributes": {
                        key: (str(d[key]).lower() if key == INVERSE
                              else _formatNumber(d[key]))
                        for key in DISPLAY_UNIT_KEYS[1:] if key in d
                    },
                }
                for d in unit.get("displayUnits", [])
            ],
        }


if __name__ == "__main__":
    pass
