import copy
import json
import shutil
import tempfile
import unittest
import warnings
import xml.etree.ElementTree as ET
from pathlib import Path

from fmpy import read_model_description
from onnx import TensorProto, save as onnx_save

from onnx2fmu.app import generate
from onnx2fmu.model import Model
from onnx2fmu.model_description import ModelDescription
from onnx2fmu.units import UnitDefinitions, expandUnits
from onnx2fmu.variables import Input, Output, FeedbackState, VariableFactory
from tests.test_model_description import _build_test_onnx_model


def _units_description():
    """A description declaring units on every kind of variable of
    `_build_test_onnx_model`."""
    return {
        "name": "units",
        "description": "test",
        "FMIVersion": "2.0",
        "unitDefinitions": [
            {"name": "K", "baseUnit": {"K": 1},
             "displayUnits": [{"name": "degC", "offset": -273.15}]},
            {"name": "m", "baseUnit": {"m": 1}},
        ],
        "inputs": [
            {"name": "x", "start": [2.0, 0.0], "unit": "m"},
            {"name": "u", "unit": ["K", None, "kg/s"],
             "displayUnit": ["degC", None, None]},
        ],
        "outputs": [
            {"name": "dx", "derivativeOf": "x", "unit": "m/s"},
            {"name": "y", "start": 0.0, "unit": "K", "displayUnit": "degC"},
        ],
    }


class TestExpandUnits(unittest.TestCase):

    def test_none_is_no_unit(self):
        self.assertEqual(expandUnits(None, 3, "unit", "x"), [None] * 3)

    def test_string_is_broadcast(self):
        self.assertEqual(expandUnits("K", 2, "unit", "x"), ["K", "K"])

    def test_list_with_null(self):
        self.assertEqual(expandUnits(["K", None], 2, "unit", "x"),
                         ["K", None])

    def test_list_of_wrong_length_raises(self):
        with self.assertRaises(ValueError):
            expandUnits(["K"], 2, "unit", "x")

    def test_empty_string_raises(self):
        with self.assertRaises(ValueError):
            expandUnits("", 1, "unit", "x")
        with self.assertRaises(ValueError):
            expandUnits(["K", ""], 2, "unit", "x")

    def test_non_string_raises(self):
        with self.assertRaises(TypeError):
            expandUnits(1, 1, "unit", "x")
        with self.assertRaises(TypeError):
            expandUnits([1], 1, "unit", "x")


class TestUnitDefinitions(unittest.TestCase):

    def test_must_be_a_list(self):
        with self.assertRaises(ValueError):
            UnitDefinitions({"name": "K"})

    def test_name_required(self):
        with self.assertRaises(ValueError):
            UnitDefinitions([{"baseUnit": {"K": 1}}])
        with self.assertRaises(ValueError):
            UnitDefinitions([{"name": ""}])

    def test_unknown_key_raises(self):
        with self.assertRaises(ValueError):
            UnitDefinitions([{"name": "K", "base": {"K": 1}}])
        with self.assertRaises(ValueError):
            UnitDefinitions([{"name": "K", "baseUnit": {"Kg": 1}}])
        with self.assertRaises(ValueError):
            UnitDefinitions([{"name": "K", "displayUnits": [
                {"name": "degC", "scale": 1}]}])

    def test_duplicate_unit_raises(self):
        with self.assertRaises(ValueError):
            UnitDefinitions([{"name": "K"}, {"name": "K"}])

    def test_duplicate_display_unit_raises(self):
        with self.assertRaises(ValueError):
            UnitDefinitions([{"name": "K", "displayUnits": [
                {"name": "degC"}, {"name": "degC"}]}])

    def test_same_display_unit_in_two_units(self):
        UnitDefinitions([
            {"name": "rad/s", "displayUnits": [{"name": "Hz"}]},
            {"name": "1/s", "displayUnits": [{"name": "Hz"}]},
        ])

    def test_exponents_must_be_integers(self):
        for value in [1.5, "1", True]:
            with self.assertRaises(ValueError):
                UnitDefinitions([{"name": "K", "baseUnit": {"K": value}}])

    def test_factor_and_offset_must_be_numbers(self):
        with self.assertRaises(ValueError):
            UnitDefinitions([{"name": "bar", "baseUnit": {"factor": "1e5"}}])
        with self.assertRaises(ValueError):
            UnitDefinitions([{"name": "K", "displayUnits": [
                {"name": "degC", "offset": float("nan")}]}])

    def test_inverse_is_fmi3_only(self):
        definition = [{"name": "s", "displayUnits": [
            {"name": "Hz", "inverse": True}]}]
        with self.assertRaises(ValueError):
            UnitDefinitions(copy.deepcopy(definition), fmiVersion="2.0")
        UnitDefinitions(copy.deepcopy(definition), fmiVersion="3.0")

    def test_inverse_requires_zero_offset(self):
        with self.assertRaises(ValueError):
            UnitDefinitions([{"name": "s", "displayUnits": [
                {"name": "Hz", "inverse": True, "offset": 1.0}]}],
                fmiVersion="3.0")
        UnitDefinitions([{"name": "s", "displayUnits": [
            {"name": "Hz", "inverse": True, "offset": 0}]}],
            fmiVersion="3.0")

    def test_inverse_must_be_boolean(self):
        with self.assertRaises(ValueError):
            UnitDefinitions([{"name": "s", "displayUnits": [
                {"name": "Hz", "inverse": "true"}]}], fmiVersion="3.0")

    def test_display_unit_requires_unit(self):
        units = UnitDefinitions([{"name": "K", "displayUnits": [
            {"name": "degC", "offset": -273.15}]}])
        with self.assertRaises(ValueError):
            units.checkVariableUnits([None], ["degC"], "x")

    def test_display_unit_must_be_declared(self):
        units = UnitDefinitions([{"name": "K", "displayUnits": [
            {"name": "degC", "offset": -273.15}]}])
        units.checkVariableUnits(["K"], ["degC"], "x")
        with self.assertRaises(ValueError):
            units.checkVariableUnits(["K"], ["degF"], "x")
        # A unit without a definition has no display units.
        with self.assertRaises(ValueError):
            units.checkVariableUnits(["m"], ["km"], "x")

    def test_time_unit_is_always_present(self):
        context = UnitDefinitions().generateContext([])
        self.assertEqual(context, [{
            "name": "s", "baseUnit": {"s": "1"}, "displayUnits": []}])

    def test_order_and_bare_units(self):
        units = UnitDefinitions([
            {"name": "bar", "baseUnit": {"kg": 1, "m": -1, "s": -2,
                                         "factor": 1e5}},
            {"name": "K", "baseUnit": {"K": 1}},
        ])
        context = units.generateContext(["kg/s", "K", "bar", "kg/s", "Re"])
        self.assertEqual([u["name"] for u in context],
                         ["bar", "K", "s", "kg/s", "Re"])
        self.assertEqual(context[0]["baseUnit"],
                         {"kg": "1", "m": "-1", "s": "-2",
                          "factor": "100000.0"})
        self.assertIsNone(context[3]["baseUnit"])
        self.assertEqual(context[3]["displayUnits"], [])

    def test_user_time_unit_wins(self):
        units = UnitDefinitions([{"name": "s", "baseUnit": {"s": 1},
                                  "displayUnits": [
                                      {"name": "h", "factor": 1 / 3600}]}])
        context = units.generateContext([])
        self.assertEqual(len(context), 1)
        self.assertEqual(context[0]["displayUnits"][0]["name"], "h")

    def test_dimensionless_base_unit(self):
        context = UnitDefinitions([{"name": "1", "baseUnit": {}}]) \
            .generateContext(["1"])
        self.assertEqual(context[0]["baseUnit"], {})

    def test_unused_unit_is_dropped_with_warning(self):
        units = UnitDefinitions([{"name": "degc"}, {"name": "K"}])
        with self.assertWarns(UserWarning) as caught:
            context = units.generateContext(["K", "degC"])
        self.assertIn("degc", str(caught.warning))
        self.assertEqual([u["name"] for u in context], ["K", "s", "degC"])

    def test_no_warning_when_every_unit_is_used(self):
        units = UnitDefinitions([{"name": "K"}])
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            units.generateContext(["K"])


class TestVariableUnits(unittest.TestCase):

    def test_scalar_values_carry_units(self):
        v = Input(name="x", shape=(3,), unit=["K", None, "kg/s"],
                  displayUnit=["degC", None, None])
        self.assertEqual([s["unit"] for s in v.scalarValues],
                         ["K", "", "kg/s"])
        self.assertEqual([s["displayUnit"] for s in v.scalarValues],
                         ["degC", "", ""])

    def test_string_unit_is_broadcast(self):
        v = Output(name="y", shape=(1, 2), unit="m")
        self.assertEqual([s["unit"] for s in v.scalarValues], ["m", "m"])

    def test_feedback_state_and_derivative_units(self):
        f = FeedbackState(nameIn="X", nameOut="X1", shape=(2,), unit="K")
        self.assertEqual([s["unit"] for s in f.scalarValues], ["K", "K"])
        d = Output(name="dx", shape=(1,), derivativeOf="x",
                   fmiVersion="3.0", unit="m/s")
        self.assertEqual(d.scalarValues[0]["unit"], "m/s")

    def test_wrong_length_raises(self):
        with self.assertRaises(ValueError):
            Input(name="x", shape=(3,), unit=["K", "K"])

    def test_units_only_on_float_variables(self):
        for fmi_version in ["2.0", "3.0"]:
            for v_type in [TensorProto.INT32, TensorProto.BOOL]:
                with self.assertRaises(ValueError):
                    VariableFactory(name="x", fmiVersion=fmi_version,
                                    vType=v_type, unit="K")
                with self.assertRaises(ValueError):
                    VariableFactory(name="x", fmiVersion=fmi_version,
                                    vType=v_type, displayUnit="degC")
                VariableFactory(name="x", fmiVersion=fmi_version,
                                vType=v_type)
            VariableFactory(name="x", fmiVersion=fmi_version,
                            vType=TensorProto.DOUBLE, unit="K")

    def test_model_without_unit_definitions(self):
        model = Model(name="m")
        model.addVariable(Input(name="u", unit="V"))
        model.addVariable(Output(name="y", unit="A"))
        context = model.generateContext()
        self.assertEqual([u["name"] for u in context["unitDefinitions"]],
                         ["s", "V", "A"])


class TestModelDescriptionUnits(unittest.TestCase):
    """Validation of the units of a model description (see
    `_build_test_onnx_model` for the node shapes)."""

    def setUp(self) -> None:
        self.onnx_model = _build_test_onnx_model()
        self.description = _units_description()

    def _context(self, description):
        return ModelDescription(self.onnx_model, description) \
            .generateContext()

    def test_context(self):
        context = self._context(copy.deepcopy(self.description))
        self.assertEqual([u["name"] for u in context["unitDefinitions"]],
                         ["K", "m", "s", "kg/s", "m/s"])
        u = next(i for i in context["inputs"] if i["name"] == "u")
        self.assertEqual([s["unit"] for s in u["scalarValues"]],
                         ["K", "", "kg/s"])

    def test_list_of_wrong_length_raises(self):
        description = copy.deepcopy(self.description)
        description["inputs"][1]["unit"] = ["K", "K"]
        with self.assertRaises(ValueError):
            ModelDescription(self.onnx_model, description)

    def test_undeclared_display_unit_raises(self):
        description = copy.deepcopy(self.description)
        description["outputs"][1]["displayUnit"] = "degF"
        with self.assertRaises(ValueError):
            ModelDescription(self.onnx_model, description)

    def test_display_unit_of_bare_unit_raises(self):
        description = copy.deepcopy(self.description)
        description["outputs"][0]["displayUnit"] = "km/h"
        with self.assertRaises(ValueError):
            ModelDescription(self.onnx_model, description)

    def test_display_unit_without_unit_raises(self):
        description = copy.deepcopy(self.description)
        del description["outputs"][1]["unit"]
        with self.assertRaises(ValueError):
            ModelDescription(self.onnx_model, description)

    def test_inverse_in_fmi2_raises(self):
        description = copy.deepcopy(self.description)
        description["unitDefinitions"][0]["displayUnits"][0]["inverse"] = \
            False
        with self.assertRaises(ValueError):
            ModelDescription(self.onnx_model, description)

    def test_time_input_unit_raises(self):
        description = copy.deepcopy(self.description)
        description["inputs"].append({"name": "t", "time": True, "unit": "s"})
        with self.assertRaises(ValueError):
            ModelDescription(self.onnx_model, description)

    def test_unused_definition_warns(self):
        description = copy.deepcopy(self.description)
        description["unitDefinitions"].append({"name": "bar"})
        with self.assertWarns(UserWarning):
            context = self._context(description)
        self.assertNotIn("bar",
                         [u["name"] for u in context["unitDefinitions"]])


class TestGeneratedUnits(unittest.TestCase):
    """Render the model description and validate it against the FMI
    schema, without compiling the FMU."""

    def setUp(self) -> None:
        self.tmpdir = Path(tempfile.mkdtemp(prefix="onnx2fmu_test_units_"))
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)
        self.model_path = self.tmpdir / "model.onnx"
        onnx_save(_build_test_onnx_model(), self.model_path)
        self.description = _units_description()

    def _generate(self, description) -> Path:
        description_path = self.tmpdir / "description.json"
        description_path.write_text(json.dumps(description))
        target = self.tmpdir / f"target{description['FMIVersion']}"
        generate(model_path=self.model_path,
                 model_description_path=description_path,
                 target_folder=target)
        version = int(float(description["FMIVersion"]))
        return target / description["name"] / f"FMI{version}.xml"

    def _check(self, fmi_version):
        description = copy.deepcopy(self.description)
        description["FMIVersion"] = fmi_version
        if fmi_version == "3.0":
            description["unitDefinitions"].append(
                {"name": "1/s", "baseUnit": {"s": -1}, "displayUnits": [
                    {"name": "s", "inverse": True}]})
            description["outputs"][0]["unit"] = "1/s"
            description["outputs"][0]["displayUnit"] = "s"
        xml_path = self._generate(description)
        # Validates the XML against the FMI schema.
        md = read_model_description(str(xml_path), validate=True)
        units = {u.name: u for u in md.unitDefinitions}
        # Declared units first, then time's "s", then the bare units.
        expected = ["K", "m", "1/s", "s", "kg/s"] if fmi_version == "3.0" \
            else ["K", "m", "s", "kg/s", "m/s"]
        self.assertEqual(list(units), expected)
        self.assertEqual(units["K"].baseUnit.K, 1)
        self.assertEqual(units["K"].displayUnits[0].name, "degC")
        self.assertAlmostEqual(units["K"].displayUnits[0].offset, -273.15)
        self.assertIsNone(units["kg/s"].baseUnit)
        variables = {v.name: v for v in md.modelVariables}
        self.assertEqual(variables["time"].unit, "s")
        self.assertEqual(variables["u_0"].unit, "K")
        self.assertEqual(variables["u_0"].displayUnit, "degC")
        self.assertIsNone(variables["u_1"].unit)
        self.assertEqual(variables["u_2"].unit, "kg/s")
        self.assertEqual(variables["y_0"].displayUnit, "degC")
        # UnitDefinitions precedes LogCategories.
        tags = [child.tag for child in ET.parse(xml_path).getroot()]
        self.assertLess(tags.index("UnitDefinitions"),
                        tags.index("LogCategories"))
        return xml_path, units

    def test_fmi2(self):
        self._check("2.0")

    def test_fmi3(self):
        xml_path, _ = self._check("3.0")
        # fmpy does not read `inverse`.
        display_unit = ET.parse(xml_path).getroot().find(
            "UnitDefinitions/Unit[@name='1/s']/DisplayUnit")
        self.assertEqual(display_unit.get("inverse"), "true")

    def test_unit_names_are_escaped(self):
        description = copy.deepcopy(self.description)
        description["outputs"][1] = {"name": "y", "start": 0.0,
                                     "unit": 'a<b&"c"'}
        xml_path = self._generate(description)
        md = read_model_description(str(xml_path), validate=True)
        variables = {v.name: v for v in md.modelVariables}
        self.assertEqual(variables["y_0"].unit, 'a<b&"c"')


if __name__ == "__main__":
    unittest.main()
