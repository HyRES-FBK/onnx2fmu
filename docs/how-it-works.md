---
title: How it works
description: A walk through the ONNX2FMU pipeline, from the model description to the compiled FMU.
---

You do not need this page to use ONNX2FMU. It is here for when you want to
understand an error message, customise the generated code, or contribute.

ONNX2FMU has two halves. A **Python code generator** reads your files and
writes a small C project. A **C runtime**, compiled by CMake, becomes the
binary inside the FMU and runs the network with ONNX Runtime.

```{figure} ../onnx2fmu_workflow.png
:alt: The ONNX model and the model description are validated, expanded into scalar variables, rendered into C and XML templates, then compiled and packaged into an FMU.
:width: 500px

The ONNX2FMU pipeline.
```

## The Python half: from two files to a C project

Everything on the Python side works towards one goal: a dictionary, called
the *context*, that holds all the facts the templates need. This is what
`onnx2fmu generate` does.

### 1. Validate

The model description is checked against the ONNX graph before anything is
written. ONNX2FMU verifies that:

- the required keys are present and there is at least one input and one
  output;
- every `name`, `nameIn` and `nameOut` is a real node of the graph, on the
  correct side (input or output);
- the two nodes of a feedback state have the same shape, and so do a state
  and its derivative;
- `FMUType`, time inputs and continuous states respect the rules described
  in [](concepts.md).

A mistake here stops the build with a message that names the offending entry,
which is much easier to act on than a compiler error later.

This step lives in `ModelDescription` (`onnx2fmu/model_description.py`).

### 2. Expand tensors into scalars

Each entry is turned into a variable object: `Input`, `Output` or
`FeedbackState` (`onnx2fmu/variables.py`). The object reads the node shape
and produces the flat list of scalar variables, one per tensor element, each
with its name, its label and its start value.

### 3. Build the context

`Model` (`onnx2fmu/model.py`) collects the variables and gives every scalar a
unique FMI *value reference*, the integer an importing tool uses to address
it. It pairs each continuous state with its derivative, generates a fresh
identifier for the FMU, and returns the context.

### 4. Render the templates

The context is rendered through the [Jinja2](https://jinja.palletsprojects.com/)
templates in `onnx2fmu/template/`:

| Template | Becomes |
|---|---|
| `model.c` | The model-specific C code: buffers, start values, the call to ONNX Runtime, getters and setters. |
| `config.h` | Compile-time settings such as the model identifier and which FMI interfaces are enabled. |
| `FMI2.xml` or `FMI3.xml` | The FMU's `modelDescription.xml`. |
| `buildDescription.xml` | Instructions for tools that compile the FMU from source. |

The rendered files are written to the target folder, next to a copy of the
static C sources, the CMake project and your ONNX model, renamed to
`resources/model.onnx`.

## The C half: from a C project to an FMU

This is what `onnx2fmu compile` does. It calls CMake twice, once to configure
and once to build.

(fetch-onnx-runtime)=
### 5. Fetch ONNX Runtime

During configuration, CMake downloads a pinned release of
[ONNX Runtime](https://onnxruntime.ai/) for the target platform: 1.32.0, or
the release that `onnxRuntimeVersion` in the model description names.
ONNX Runtime no longer publishes prebuilt archives for two of the
[target platforms](reference/cli.md#target-platforms), so by default they
get the last release that has one:

| Platform | Default release |
|---|---|
| `x86-windows` | 1.22.1 |
| `x86_64-darwin` | 1.23.2 |
| any other | 1.32.0 |

The configure output prints the release it uses. The archive
is cached (in `/tmp/onnxruntime` on Linux and macOS, in
`%LOCALAPPDATA%\onnxruntime` on Windows), so only the first build needs the
network.

If a firewall blocks the download, fetch the archive yourself and save it in
the cache folder under the name CMake reports
(`onnxruntime-win-x64-<version>.zip` on 64-bit Windows). CMake skips the
download when the file is there.

### 6. Compile and package

CMake compiles the generated `model.c` together with the static runtime:

- `ortUtils.c` opens an ONNX Runtime session and runs inference;
- `cosimulation.c` implements time stepping for Co-Simulation;
- `fmi2Functions.c` and `fmi3Functions.c` implement the functions of the FMI
  standard on top of the two.

The runtime is derived from the Modelica
[Reference FMUs](https://github.com/modelica/Reference-FMUs/).

The result is zipped into the `.fmu` archive, which contains:

```
modelDescription.xml      what the importing tool reads
binaries/<platform>/      the compiled model and the ONNX Runtime library
resources/model.onnx      your network
sources/                  the C sources, for tools that recompile
```

(mingw)=
## Build with MinGW-w64 on Windows

On Windows, `onnx2fmu` compiles with Visual Studio 2022 unless you choose
another CMake generator. If you cannot use Visual Studio, for example because
its licence is not allowed in your organisation, you can compile with
[MinGW-w64](https://www.mingw-w64.org/) instead:

1. Install a 64-bit MinGW-w64 toolchain that provides `gcc` and
   `mingw32-make`. For example, with [WinLibs](https://winlibs.com/):

   ```bat
   winget install BrechtSanders.WinLibs.POSIX.UCRT
   ```

2. Make sure the `bin` folder of the toolchain is at the **end** of `PATH`.
   Some distributions, WinLibs among them, ship their own `cmake.exe`. It must
   not hide the CMake that is installed with the Python package: the CMake
   bundled with WinLibs fails the ONNX Runtime download with an SSL
   certificate error. `where cmake` must list the Python environment first,
   and `where gcc` must list the MinGW-w64 `bin` folder.

3. Choose the MinGW generator when you build:

   ```bat
   onnx2fmu build model.onnx modelDescription.json target --generator "MinGW Makefiles"
   ```

   In Python, pass `generator="MinGW Makefiles"` to
   [`build`](#api-build) or [`compile`](#api-compile).

The FMU imports only Windows system libraries: Visual Studio is not needed to
build it or to run it. ONNX Runtime itself still needs the free
[Microsoft Visual C++ Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist)
on the machine that simulates the FMU.

Good to know:

- Only 64-bit Windows (`x86_64-windows`) is tested. With MinGW-w64 the
  compiler decides the bit size, so `--fmi-platform x86-windows` needs a
  32-bit toolchain. With a 64-bit one, CMake stops with an error instead of
  building an FMU that cannot be loaded.
- `--generator` accepts any CMake generator name, but only
  `"MinGW Makefiles"` is tested.
- Without `--generator`, the build is unchanged: Visual Studio 2022.

## What happens at simulation time

Two design choices are worth knowing about.

**The network is not translated to C.** The ONNX file travels inside the FMU
and is loaded by ONNX Runtime when the FMU is instantiated. Any operator
supported by the pinned ONNX Runtime release works, and the FMU computes
exactly what the ONNX model computes.

**Each FMU brings its own ONNX Runtime.** The library is shipped in the
`binaries` folder and loaded privately, so two FMUs built with different
ONNX Runtime versions can run in the same simulation without clashing.

Every time the model is evaluated, the FMU:

1. copies the FMI input variables, and the feedback states, into 32-bit
   float buffers;
2. fills the time input, if there is one, with the simulation time;
3. runs the ONNX Runtime session;
4. copies the results into the FMI output variables, and stores the feedback
   outputs for the next step.

In Co-Simulation this happens once per internal step, inside `doStep`
(`doFixedStep` in `cosimulation.c` calls `evaluateNetwork` in `model.c`), and
nowhere else. The inputs and the time are those at the start of the internal
step: the FMU records the inputs when a step starts, so a step that ends in a
later `doStep` still uses them. Reading an output returns the result of the
last internal step. In Model Exchange the evaluation happens whenever the
solver asks for the derivatives, or reads an output after changing an input,
on the current values.

## Customising the generated code

Because generation and compilation are separate commands, you can stop in
between:

```bash
onnx2fmu generate model.onnx modelDescription.json my_project
# edit my_project/<name>/model.c, add resources, ...
onnx2fmu compile my_project modelDescription.json
```

See the [CLI reference](reference/cli.md) for the details of each command.
