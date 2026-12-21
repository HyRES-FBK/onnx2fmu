# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Workflow rule

Any new feature or debugging issue must be developed on a new branch (the `master` branch is the PR target).

## Commands

Dependencies are managed with `uv`. Install everything (including dev deps: `torch`, `fmpy`, `pandas`, etc.) with:

```bash
uv sync --all-extras   # or: pip install ".[extra]"
```

Tests use the stdlib `unittest` runner. Run the full suite or a single test:

```bash
python -m unittest tests.test_app                          # one module
python -m unittest tests.test_app.TestExample1             # one test class
python -m unittest tests.test_app.TestExample1.test_compile  # one test
```

`test_variables`, `test_model`, `test_model_description`, and `test_cmake_args` are pure-Python unit tests (fast, no compiler). `test_units` is fast too: it renders model descriptions and validates them with `fmpy`, without compiling.
`test_app` is heavier: its `test_compile*` / `test_compile_and_simulate` cases invoke CMake + a C compiler to build a real FMU and validate/simulate it with `fmpy`, so they require a working C toolchain and download ONNX Runtime on first run.
`test_mingw` builds FMUs on Windows with MinGW-w64 (`--generator "MinGW Makefiles"`) and skips unless a 64-bit MinGW-w64 `gcc` and `mingw32-make` are on `PATH` (put them at the *end* of `PATH` so the Python environment's `cmake` wins). Set `ONNX2FMU_TEST_ORT_VERSION` to build with another ONNX Runtime release than the default, e.g. when the default cannot be downloaded and the matching archive is already in the cache.

Build an FMU from the CLI (the package installs an `onnx2fmu` entry point):

```bash
onnx2fmu build <model.onnx> <modelDescription.json> <target_folder> [--fmi-platform ...] [--cmake-config Debug|Release] [--generator ...]
onnx2fmu generate <model.onnx> <modelDescription.json> [target_folder]   # code only, no compile
onnx2fmu compile <target_folder> <modelDescription.json> [--fmi-platform ...] [--generator ...]
onnx2fmu version
```

## Documentation

The documentation is a Jupyter Book 2 (MyST) site configured in `docs/myst.yml` and published to GitHub Pages by `.github/workflows/docs.yml` on every push to `master`. The hand-written pages live in `docs/`; the tutorials are the example notebooks themselves (`examples/exampleN/exampleN.ipynb`), rendered with their **committed outputs** — the docs build never executes them. After changing a notebook, re-run it and commit the outputs. Re-running rewrites the `.onnx`, `.fmu`, JSON and CSV files next to it, which the tests read: do not commit those unless the change is intended.

Build locally (needs Node.js):

```bash
uv sync --all-extras
cd docs && uv run jupyter book start   # live preview
cd docs && uv run jupyter book build --html
```

## Architecture

ONNX2FMU turns an ONNX model + a JSON model description into a co-simulation FMU. The pipeline has a **Python code-generation half** and a **C runtime half**.

### Python: parse → context → render (`onnx2fmu/`)

The whole Python side exists to produce a single `context` dict that gets rendered into templates. The data flow:

1. **`app.py`** — Typer CLI. `generate` loads the ONNX model and JSON description, builds the context, scaffolds the FMU folder, and renders every template in `template/` through Jinja2. `compile` shells out to `cmake` (configure + build, with the configure arguments built by `_cmake_configure_args`) and zips the result into a `.fmu`; on Windows it uses the Visual Studio 2022 generator unless `--generator` (e.g. `"MinGW Makefiles"`) says otherwise. `build` = `generate` then `compile`. `build()` can also be imported and called directly from a training script.
2. **`model_description.py`** — `ModelDescription` validates the JSON against the actual ONNX graph: every declared input/output `name` and feedback state `nameIn`/`nameOut` must match a graph node, and feedback state `nameIn`/`nameOut` node shapes must agree. The deprecated `locals` key is accepted as an alias of `feedbackStates` (with a `FutureWarning`). It reads node shapes from the ONNX graph and instantiates `Input`/`Output`/`FeedbackState` variable objects, injecting the shape and FMI version into each.
3. **`variables.py`** — `VariableFactory` and its `Input`/`Output`/`FeedbackState` subclasses. Each variable expands its tensor `shape` into a flat list of FMI **scalar** variables (`scalarValues`), one per tensor element, with per-element names, optional `labels`, and broadcast `start` values. `causality` is derived from the class name for `Input`/`Output`. `FeedbackState` is special: it wires an output node back into an input node on the next step, carries both `nameIn`/`nameOut`, and is emitted with FMI `causality="local"`. Terminology: "feedback state" (this mechanism) and "continuous state" (a Model Exchange state, an input targeted by an output's `derivativeOf`) are ONNX2FMU/FMI concepts; "local" only ever means the FMI causality attribute.
4. **`model.py`** — `Model` aggregates the variable contexts, assigns sequential FMI `valueReference`s to every scalar, generates the GUID/timestamps, and emits the final context dict consumed by the templates.
5. **`units.py`** — `UnitDefinitions` validates the top-level `unitDefinitions` (FMI `<UnitDefinitions>`; `inverse` is FMI 3.0 only) and renders the `<Unit>` list from the units the scalars reference: `time` is always `s`, undeclared units are emitted bare, unreferenced declared units are dropped with a `UserWarning`. `expandUnits` broadcasts a variable's `unit`/`displayUnit` per element; `VariableFactory` rejects units on non-float FMI types, `ModelDescription._checkUnits` checks each `displayUnit` is declared under its unit.
6. **`config.py`** — Maps `onnx.TensorProto` dtypes to FMI 2.0 (`Real`/`Integer`/...) and FMI 3.0 (`Float32`/`Int32`/...) type names plus C types. Note: in FMI 2.0, ONNX `FLOAT`/`DOUBLE` both map to `Real`/`double`; FMI 3.0 distinguishes `Float32`/`Float64`. ONNX runtime requires float32, so doubles are downcast at the C boundary.

### Code generation templates (`onnx2fmu/template/`)

Jinja2 templates rendered with the model context: `model.c` (the generated model logic), `config.h`, `buildDescription.xml`, and one of `FMI2.xml`/`FMI3.xml` (selected by `FMIVersion`). The `FMI{2,3}.xml` becomes the FMU's `modelDescription.xml`.

### C runtime (`onnx2fmu/src/`, `onnx2fmu/include/`, `onnx2fmu/CMakeLists.txt`)

These are static C sources (derived from the Modelica Reference-FMUs project) copied verbatim into each generated project. `ortUtils.c` drives ONNX Runtime inference; `cosimulation.c` and the `fmi{1,2,3}Functions.c` files implement the FMI co-simulation interface. Co-Simulation runs the network only inside `doStep` (`doFixedStep` → `evaluateNetwork`), once per internal step (`FIXED_SOLVER_STEP`), on the time and inputs recorded at the step's start; `calculateValues`, which `get`/`exitInitializationMode` call, evaluates only for Model Exchange instances. `tests/test_cosimulation.py` pins these semantics (issue #59). `CMakeLists.txt` downloads/caches a pinned ONNX Runtime release (`LATEST_RELEASE_TAG`), compiles the generated `model.c` against it, and packages the `.fmu` zip. The generated `model.onnx` is bundled in the FMU's `resources/` folder and loaded at runtime — the network is *not* compiled into C.

### Model description JSON

Top-level keys: `name` (also the FMU name), `description`, `FMIVersion` (`"2.0"` or `"3.0"`), `inputs`, `outputs`, and optional `feedbackStates`, `FMUType`, `defaultExperiment` (its `stepSize` is the internal step) and `fixedInternalStepSize` (FMI 3.0 only: keys mirroring an FMI attribute are accepted only for the FMI version that defines it). Each input/output entry needs a `name` matching an ONNX graph node, plus optional `labels`, `description`, `variability` (`continuous` default, or `discrete`), `start`, and `unit`/`displayUnit` (string, or per-element list with `null`; definitions in the optional top-level `unitDefinitions`). `feedbackStates` entries use `nameIn`/`nameOut` to define output→input feedback (used for RNN-style stateful models). See `README.md` and `examples/example1`–`example5` for worked cases, including PyTorch model declarations in the `exampleN.ipynb` notebooks.
