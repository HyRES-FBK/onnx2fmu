#ifndef config_h
#define config_h

// Some ONNX Runtime headers (for example 1.21) use the SAL macro
// _Return_type_success_ whenever _WIN32 is defined, but define the SAL macros
// only when _MSC_VER is not defined, and leave out this one. A Windows compiler
// that is not MSVC (MinGW-w64) then fails on the header itself. Newer releases
// test _MSC_VER for it. The macro is a hint for static analysis only, so an
// empty one is correct. This must come before the ONNX Runtime header.
#if defined(_WIN32) && !defined(_MSC_VER) && !defined(_Return_type_success_)
#define _Return_type_success_(expr)
#endif

#include "onnxruntime_c_api.h"

// define class name and unique id
#define MODEL_IDENTIFIER {{ name }}
#define INSTANTIATION_TOKEN "{{ GUID }}"

{%- if coSimulation %}
#define CO_SIMULATION
{%- endif %}
{%- if modelExchange %}
#define MODEL_EXCHANGE
{%- endif %}

#define GET_FLOAT64
#define SET_FLOAT64
#if FMI_VERSION > 2
#define GET_FLOAT32
#define SET_FLOAT32
#endif

// Step of the internal time grid: Co-Simulation runs the network once per
// internal step (see doFixedStep)
#define FIXED_SOLVER_STEP ((double){{ fixedInternalStepSize }})
#define DEFAULT_STOP_TIME {{ stopTime }}

{%- if continuousStates %}
#define HAS_CONTINUOUS_STATES
#define NX {{ continuousStates|length }}
{%- endif %}

typedef enum {
    // Always include time
    vr_time,
    {%- for input in inputs %}
    {%- for scalar in input.scalarValues %}
    vr_{{ scalar.name }},
    {%- endfor %}
    {%- endfor %}
    {%- for output in outputs %}
    {%- for scalar in output.scalarValues %}
    vr_{{ scalar.name }},
    {%- endfor %}
    {%- endfor %}
    {%- for feedbackState in feedbackStates %}
    {%- for scalar in feedbackState.scalarValues %}
    vr_{{ scalar.name }},
    {%- endfor %}
    {%- endfor %}
} ValueReference;

typedef struct {
    // Always include time
    double time;
    {%- for input in inputs %}
    {%- for scalar in input.scalarValues %}
    {{ input.vType.CType }} {{ scalar.name }};
    {%- endfor %}
    {%- endfor %}
    {%- for output in outputs %}
    {%- for scalar in output.scalarValues %}
    {{ output.vType.CType }} {{ scalar.name }};
    {%- endfor %}
    {%- endfor %}
    {%- for feedbackState in feedbackStates %}
    {%- for scalar in feedbackState.scalarValues %}
    {{ feedbackState.vType.CType }} {{ scalar.name }};
    {%- endfor %}
    {%- endfor %}
    // Co-Simulation: the inputs as they were when the pending internal step
    // started, which that step runs the network on (see recordStepInputs).
    // Kept here so that it is part of the FMU state.
    double inputsAtStepStart[{{ [numberOfStepInputs, 1]|max }}];
} ModelData;

typedef struct {
    OrtMemoryInfo* memory_info;
    {%- for input in inputs %}
    float* {{ input.name }}_float;
    OrtValue* {{ input.name }}_tensor;
    {%- endfor %}
    {%- for feedbackState in feedbackStates %}
    float* {{ feedbackState.nameIn }}_float;
    OrtValue* {{ feedbackState.nameIn }}_tensor;
    {%- endfor %}
} ModelBuffers;

#endif /* config_h */

