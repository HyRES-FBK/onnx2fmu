cmake_minimum_required (VERSION 3.22)

set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")

FUNCTION(cat IN_FILE OUT_FILE)
  file(READ ${IN_FILE} CONTENTS)
  file(APPEND ${OUT_FILE} "${CONTENTS}")
ENDFUNCTION()

# Every source file is C. Enabling only C also means that a toolchain without a
# working C++ compiler (for example a minimal MinGW-w64 install) still builds.
project (ONNX2FMU C)

# Set default FMI version to 2
set(FMI_VERSION 2 CACHE STRING "FMI Version")
set_property(CACHE FMI_VERSION PROPERTY STRINGS 1 2 3)

set(FMI_ARCHITECTURE "" CACHE STRING "FMI Architecture")
set_property(CACHE FMI_ARCHITECTURE PROPERTY STRINGS "" "aarch64" "x86" "x86_64")

if (NOT FMI_ARCHITECTURE)
  if (${CMAKE_HOST_SYSTEM_PROCESSOR} MATCHES "AMD64|x86_64")
    set(FMI_ARCHITECTURE "x86_64")
  elseif (${CMAKE_HOST_SYSTEM_PROCESSOR} MATCHES "aarch64|arm64")
    set(FMI_ARCHITECTURE "aarch64")
  else ()
    message(FATAL_ERROR "Unknown System Architecture: ${CMAKE_SYSTEM_PROCESSOR}")
  endif ()
endif ()

# MinGW has no equivalent of the Visual Studio "-A" flag: the installed compiler
# alone decides the bit size of the binary. Stop early if it disagrees with the
# requested FMI architecture, instead of packaging a 64-bit DLL in a "win32" FMU
# (or the other way round), which an FMI importer then fails to load without a
# clear reason.
if (MINGW)
  if ("${FMI_ARCHITECTURE}" STREQUAL "x86")
    set(EXPECTED_POINTER_SIZE 4)
  else ()
    set(EXPECTED_POINTER_SIZE 8)
  endif ()
  if (NOT CMAKE_SIZEOF_VOID_P EQUAL EXPECTED_POINTER_SIZE)
    math(EXPR EXPECTED_BITS "${EXPECTED_POINTER_SIZE} * 8")
    math(EXPR COMPILER_BITS "${CMAKE_SIZEOF_VOID_P} * 8")
    message(FATAL_ERROR
      "FMI architecture ${FMI_ARCHITECTURE} needs a ${EXPECTED_BITS}-bit "
      "compiler, but ${CMAKE_C_COMPILER} is ${COMPILER_BITS}-bit. Use a "
      "${EXPECTED_BITS}-bit MinGW-w64 toolchain, or choose another FMI platform."
    )
  endif ()
endif ()

if (MSVC)
  add_compile_definitions(_CRT_SECURE_NO_WARNINGS)
  # Minimum supported MSVC version is 1800 = Visual Studio 12.0/2013
  # See also https://cmake.org/cmake/help/latest/variable/MSVC_VERSION.html
  if (MSVC_VERSION VERSION_LESS 1800)
    message (SEND_ERROR "MSVC_VERSION ${MSVC_VERSION} is not a supported Visual Studio compiler version. Please use Visual Studio 2013 or any later version.")
  endif ()
endif ()

# hide internal functions
if (UNIX AND CMAKE_C_COMPILER_ID MATCHES "GNU|Clang|AppleClang")
  set(CMAKE_C_FLAGS "${CMAKE_C_FLAGS} -fvisibility=hidden")
endif()

# FMI platforms names differ between FMI 3, and FMI 2 and 1
if (${FMI_VERSION} GREATER 2)

  if (WIN32)
    set(FMI_PLATFORM "${FMI_ARCHITECTURE}-windows")
  elseif (APPLE)
    set(FMI_PLATFORM "${FMI_ARCHITECTURE}-darwin")
  else ()
    set(FMI_PLATFORM "${FMI_ARCHITECTURE}-linux")
  endif ()
# FMI 2 and 1
else ()

  if (WIN32)
    set(FMI_PLATFORM win)
  elseif (APPLE)
    set(FMI_PLATFORM darwin)
  else ()
    set(FMI_PLATFORM linux)
  endif ()

  if ("${FMI_ARCHITECTURE}" STREQUAL "x86_64" OR "${FMI_ARCHITECTURE}" STREQUAL "aarch64")
    set (FMI_PLATFORM ${FMI_PLATFORM}64)
  elseif ("${FMI_ARCHITECTURE}" STREQUAL "x86")
    set (FMI_PLATFORM ${FMI_PLATFORM}32)
  else ()
    message(FATAL_ERROR "Unsupported architecture for FMI version < 3.0: ${FMI_ARCHITECTURE}")
  endif ()

endif ()

if (APPLE)

  if ("${FMI_ARCHITECTURE}" STREQUAL "x86_64")
    set(CMAKE_OSX_ARCHITECTURES "x86_64")
  elseif ("${FMI_ARCHITECTURE}" STREQUAL "aarch64")
    set(CMAKE_OSX_ARCHITECTURES "arm64")
  else ()
    message(FATAL_ERROR "Unsupported architecture darwin: ${FMI_ARCHITECTURE}")
  endif ()

endif ()

if (${FMI_VERSION} LESS 3)
  file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/all.c" "#define FMI_VERSION ${FMI_VERSION}

#include \"fmi${FMI_VERSION}Functions.c\"
#include \"model.c\"
#include \"cosimulation.c\"
")
endif ()

set(TARGET_NAME ${MODEL_NAME})

SET(HEADERS
    ${MODEL_NAME}/config.h
    include/cosimulation.h
    include/model.h
    include/ortUtils.h
)

if (${FMI_VERSION} EQUAL 2)
  SET(HEADERS
    ${HEADERS}
    include/fmi2Functions.h
    include/fmi2FunctionTypes.h
    include/fmi2TypesPlatform.h
  )
elseif (${FMI_VERSION} EQUAL 3)
  SET(HEADERS
    ${HEADERS}
    include/fmi3Functions.h
    include/fmi3FunctionTypes.h
    include/fmi3PlatformTypes.h
  )
endif()

SET(SOURCES
  ${MODEL_NAME}/model.c
  src/fmi${FMI_VERSION}Functions.c
  src/cosimulation.c
  src/ortUtils.c
)

# The ONNX Runtime release to download. Empty means the default release for the
# target platform, chosen below. The model description's "onnxRuntimeVersion"
# sets it explicitly.
set (LATEST_RELEASE_TAG "" CACHE STRING "ONNX Runtime release tag to download (empty: the default for the target platform)")

# The release pinned by ONNX2FMU.
set (ONNXRUNTIME_DEFAULT_RELEASE_TAG "1.32.0")
# ONNX Runtime stopped publishing prebuilt archives for some platforms. These
# are the last releases that have one, used as their default instead.
set (ONNXRUNTIME_WIN_X86_RELEASE_TAG "1.22.1")
set (ONNXRUNTIME_OSX_X86_64_RELEASE_TAG "1.23.2")

# Detect the operating system for onnxruntime download
if (WIN32)
  set(ONNXRUNTIME_OS "win")
  if (${FMI_ARCHITECTURE} MATCHES "AMD64|x86_64")
    set(FMI_ARCHITECTURE "x64")
  endif ()
elseif (APPLE)
  set(ONNXRUNTIME_OS "osx")
  if (${FMI_ARCHITECTURE} MATCHES "aarch64")
    set(FMI_ARCHITECTURE "arm64")
  endif ()
elseif (UNIX)
  set(ONNXRUNTIME_OS "linux")
  if (${FMI_ARCHITECTURE} MATCHES "AMD64|x86_64")
    set(FMI_ARCHITECTURE "x64")
  endif ()
else ()
  message(FATAL_ERROR "Unknown operating system")
endif ()

if (NOT LATEST_RELEASE_TAG)
  if ("${ONNXRUNTIME_OS}-${FMI_ARCHITECTURE}" STREQUAL "win-x86")
    set(LATEST_RELEASE_TAG ${ONNXRUNTIME_WIN_X86_RELEASE_TAG})
  elseif ("${ONNXRUNTIME_OS}-${FMI_ARCHITECTURE}" STREQUAL "osx-x86_64")
    set(LATEST_RELEASE_TAG ${ONNXRUNTIME_OSX_X86_64_RELEASE_TAG})
  else ()
    set(LATEST_RELEASE_TAG ${ONNXRUNTIME_DEFAULT_RELEASE_TAG})
  endif ()
endif ()
message(STATUS "ONNX Runtime release: ${LATEST_RELEASE_TAG}")

# Set the onnxruntime directory name
set(ONNXRUNTIME onnxruntime-${ONNXRUNTIME_OS}-${FMI_ARCHITECTURE}-${LATEST_RELEASE_TAG})

if (WIN32)
    set(ONNXRUNTIME_ARCHIVE ${ONNXRUNTIME}.zip)
else ()
    set(ONNXRUNTIME_ARCHIVE ${ONNXRUNTIME}.tgz)
endif ()

# Set the URL to download ONNX Runtime
set(ONNXRUNTIME_URL "https://github.com/microsoft/onnxruntime/releases/download/v${LATEST_RELEASE_TAG}/${ONNXRUNTIME_ARCHIVE}")

# Set a directory to cache the ONNX runtime archive
if (WIN32)
    set(ONNXRUNTIME_CACHE_DIR "$ENV{LOCALAPPDATA}/onnxruntime")
    file(MAKE_DIRECTORY ${ONNXRUNTIME_CACHE_DIR})
else ()
    set(ONNXRUNTIME_CACHE_DIR "/tmp/onnxruntime")
    file(MAKE_DIRECTORY ${ONNXRUNTIME_CACHE_DIR})
endif ()

# Path to the downloaded ONNX Runtime archive
set(ONNXRUNTIME_ARCHIVE_PATH "${ONNXRUNTIME_CACHE_DIR}/${ONNXRUNTIME_ARCHIVE}")

# Serialize concurrent configures that share the cache directory so two builds
# cannot download into / read the same archive at the same time. The lock is
# released automatically when this CMake process ends.
file(LOCK "${ONNXRUNTIME_CACHE_DIR}/download.lock" GUARD PROCESS TIMEOUT 600)

# Download the ONNX Runtime release only if the file does not exist. Download to
# a temporary path first and rename into place so that a failed/interrupted
# download (or a concurrent reader) never sees a half-written archive. The
# download is bounded by TIMEOUT/INACTIVITY_TIMEOUT so a stalled network fails
# fast instead of hanging the build indefinitely.
if (NOT EXISTS ${ONNXRUNTIME_ARCHIVE_PATH})
    message(STATUS "Downloading ONNX Runtime from ${ONNXRUNTIME_URL}")
    set(ONNXRUNTIME_ARCHIVE_TMP "${ONNXRUNTIME_ARCHIVE_PATH}.tmp")
    file(DOWNLOAD ${ONNXRUNTIME_URL} ${ONNXRUNTIME_ARCHIVE_TMP}
        TIMEOUT 300
        INACTIVITY_TIMEOUT 60
        STATUS ONNXRUNTIME_DOWNLOAD_STATUS
        SHOW_PROGRESS
    )
    list(GET ONNXRUNTIME_DOWNLOAD_STATUS 0 ONNXRUNTIME_DOWNLOAD_CODE)
    list(GET ONNXRUNTIME_DOWNLOAD_STATUS 1 ONNXRUNTIME_DOWNLOAD_MSG)
    if (NOT ONNXRUNTIME_DOWNLOAD_CODE EQUAL 0)
        file(REMOVE ${ONNXRUNTIME_ARCHIVE_TMP})
        message(FATAL_ERROR "ONNX Runtime download failed (${ONNXRUNTIME_DOWNLOAD_CODE}): ${ONNXRUNTIME_DOWNLOAD_MSG}")
    endif ()
    file(RENAME ${ONNXRUNTIME_ARCHIVE_TMP} ${ONNXRUNTIME_ARCHIVE_PATH})
else ()
    message(STATUS "ONNX Runtime archive already exists at ${ONNXRUNTIME_ARCHIVE_PATH}")
endif ()

# A firewall or proxy may silently produce a zero-byte file instead of the real archive.
# Detect this early, remove the empty file (so the next run re-downloads), and give
# the user actionable instructions.
file(SIZE ${ONNXRUNTIME_ARCHIVE_PATH} ONNXRUNTIME_ARCHIVE_SIZE)
if (ONNXRUNTIME_ARCHIVE_SIZE EQUAL 0)
    file(REMOVE ${ONNXRUNTIME_ARCHIVE_PATH})
    message(FATAL_ERROR
        "ONNX Runtime archive is empty (0 bytes): ${ONNXRUNTIME_ARCHIVE_PATH}\n"
        "This is usually caused by a firewall or proxy blocking the download.\n"
        "Please download the archive manually from:\n"
        "  ${ONNXRUNTIME_URL}\n"
        "save it to:\n"
        "  ${ONNXRUNTIME_ARCHIVE_PATH}\n"
        "and re-run CMake."
    )
endif ()

# Extract the ONNX Runtime release
execute_process(
    COMMAND ${CMAKE_COMMAND} -E tar xzf ${ONNXRUNTIME_ARCHIVE_PATH}
    WORKING_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}
)

# Check if the extraction was successful by verifying the existence of a known file or directory
if (EXISTS "${CMAKE_CURRENT_BINARY_DIR}/${ONNXRUNTIME}/include/onnxruntime_c_api.h")
  message(STATUS "ONNX Runtime extraction successful.")
else ()
  message(FATAL_ERROR
      "ONNX Runtime extraction failed — "
      "${CMAKE_CURRENT_BINARY_DIR}/${ONNXRUNTIME}/include/onnxruntime_c_api.h not found.\n"
      "The archive at ${ONNXRUNTIME_ARCHIVE_PATH} may be corrupt or incomplete.\n"
      "Delete it and re-run CMake, or download manually from:\n"
      "  ${ONNXRUNTIME_URL}\n"
      "and save to:\n"
      "  ${ONNXRUNTIME_ARCHIVE_PATH}"
  )
endif ()

# Include the onnxruntime directory like in https://github.com/microsoft/onnxruntime-inference-examples/blob/main/c_cxx/CMakeLists.txt
# Only the headers are needed at build time: the ONNX Runtime library itself
# is not linked (see below) but loaded explicitly at runtime by ortUtils.c,
# from a private, per-model-renamed copy shipped inside the FMU. This keeps
# the generic "onnxruntime" library name out of this binary's dependency
# metadata, so it can never collide with another copy of ONNX Runtime already
# loaded by the FMI importer or another FMU in the same process.
# See https://github.com/HyRES-FBK/onnx2fmu/issues/53.
# The headers are a SYSTEM include so that the strict warning flags below do not
# apply to code we do not own (older ONNX Runtime headers trigger -Wpedantic).
include_directories(SYSTEM ${CMAKE_CURRENT_BINARY_DIR}/${ONNXRUNTIME}/include)

# Add only the library
add_library(${TARGET_NAME} SHARED
  ${HEADERS}
  ${SOURCES}
  ${MODEL_NAME}/FMI${FMI_VERSION}${FMI_TYPE}.xml
  ${MODEL_NAME}/buildDescription.xml
)

file(MAKE_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/fmus)

target_compile_definitions(${TARGET_NAME} PRIVATE
  FMI_VERSION=${FMI_VERSION}
  DISABLE_PREFIX
)

if (MSVC)
  target_compile_options(${TARGET_NAME} PRIVATE /W4 /WX)
elseif (MINGW)
  # No -Werror here: users bring their own MinGW-w64 toolchain, and a newer GCC
  # must not turn a new warning into a failed build.
  target_compile_options(${TARGET_NAME} PRIVATE -Wall -Wextra -Wpedantic)
else()
  target_compile_options(${TARGET_NAME} PRIVATE -Wall -Wextra -Wpedantic -Werror)
endif()

# model.c and ortUtils.c use the shlwapi path functions. MSVC links it through
# a #pragma comment, which GCC ignores, so link it explicitly on Windows.
if (WIN32)
  target_link_libraries(${TARGET_NAME} PRIVATE shlwapi)
endif()

if (CMAKE_C_COMPILER_ID STREQUAL "GNU")
  target_link_options(${TARGET_NAME} PRIVATE "-static-libgcc")
endif()

if (CMAKE_C_COMPILER_ID STREQUAL "Intel")
  target_link_options(${TARGET_NAME} PRIVATE "-static-intel" "-static-libgcc")
endif()

if (${FMI_VERSION} EQUAL 1 AND "${FMI_TYPE}" STREQUAL CS)
  target_compile_definitions(${TARGET_NAME} PRIVATE FMI_COSIMULATION)
endif()

target_include_directories(${TARGET_NAME} PRIVATE
  include
  ${MODEL_NAME}
)

set(FMU_BUILD_DIR temp/${MODEL_NAME})

set_target_properties(${TARGET_NAME} PROPERTIES
    INSTALL_RPATH "$ORIGIN:$ORIGIN"
    BUILD_WITH_INSTALL_RPATH TRUE
)

# MinGW-w64 writes an import library (lib<model>.dll.a) next to the DLL. Nothing
# links against it, so keep it out of the FMU by sending it to a separate folder.
if (MINGW)
  set(ARCHIVE_DIR "${CMAKE_CURRENT_BINARY_DIR}/implib")
else ()
  set(ARCHIVE_DIR "${FMU_BUILD_DIR}/binaries/${FMI_PLATFORM}")
endif ()

set_target_properties(${TARGET_NAME} PROPERTIES
    RUNTIME_OUTPUT_DIRECTORY         "${FMU_BUILD_DIR}/binaries/${FMI_PLATFORM}"
    RUNTIME_OUTPUT_DIRECTORY_DEBUG   "${FMU_BUILD_DIR}/binaries/${FMI_PLATFORM}"
    RUNTIME_OUTPUT_DIRECTORY_RELEASE "${FMU_BUILD_DIR}/binaries/${FMI_PLATFORM}"
    LIBRARY_OUTPUT_DIRECTORY         "${FMU_BUILD_DIR}/binaries/${FMI_PLATFORM}"
    LIBRARY_OUTPUT_DIRECTORY_DEBUG   "${FMU_BUILD_DIR}/binaries/${FMI_PLATFORM}"
    LIBRARY_OUTPUT_DIRECTORY_RELEASE "${FMU_BUILD_DIR}/binaries/${FMI_PLATFORM}"
    ARCHIVE_OUTPUT_DIRECTORY         "${ARCHIVE_DIR}"
    ARCHIVE_OUTPUT_DIRECTORY_DEBUG   "${ARCHIVE_DIR}"
    ARCHIVE_OUTPUT_DIRECTORY_RELEASE "${ARCHIVE_DIR}"
)

set_target_properties(${TARGET_NAME} PROPERTIES PREFIX "")
set_target_properties(${TARGET_NAME} PROPERTIES OUTPUT_NAME ${MODEL_NAME})

set(CMAKE_LIBRARY_OUTPUT_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}/lib)

# modelDescription.xml
add_custom_command(TARGET ${TARGET_NAME} POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy
  ${CMAKE_CURRENT_SOURCE_DIR}/${MODEL_NAME}/FMI${FMI_VERSION}${FMI_TYPE}.xml
  "${FMU_BUILD_DIR}/modelDescription.xml"
)

# model specific header and source
foreach (SOURCE_FILE config.h model.c)
  add_custom_command(TARGET ${TARGET_NAME} POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy
    "${CMAKE_CURRENT_SOURCE_DIR}/${MODEL_NAME}/${SOURCE_FILE}"
    "${FMU_BUILD_DIR}/sources/${SOURCE_FILE}"
  )
endforeach(SOURCE_FILE)

# common headers
foreach (SOURCE_FILE model.h cosimulation.h)
  add_custom_command(TARGET ${TARGET_NAME} POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy
    "${CMAKE_CURRENT_SOURCE_DIR}/include/${SOURCE_FILE}"
    "${FMU_BUILD_DIR}/sources/${SOURCE_FILE}"
  )
endforeach(SOURCE_FILE)

# common sources
foreach (SOURCE_FILE fmi${FMI_VERSION}Functions.c cosimulation.c)
  add_custom_command(TARGET ${TARGET_NAME} POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy
    "${CMAKE_CURRENT_SOURCE_DIR}/src/${SOURCE_FILE}"
    "${FMU_BUILD_DIR}/sources/${SOURCE_FILE}"
  )
endforeach(SOURCE_FILE)

# all.c / buildDescription.xml
if (${FMI_VERSION} LESS 3)
  add_custom_command(TARGET ${TARGET_NAME} POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy
    "${CMAKE_CURRENT_BINARY_DIR}/all.c"
    "${FMU_BUILD_DIR}/sources/all.c"
  )
else()
  add_custom_command(TARGET ${TARGET_NAME} POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy
    "${CMAKE_CURRENT_SOURCE_DIR}/${MODEL_NAME}/buildDescription.xml"
    "${FMU_BUILD_DIR}/sources/buildDescription.xml"
  )
endif()

# onnxruntime include files
add_custom_command(TARGET ${TARGET_NAME} POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy
  ${CMAKE_CURRENT_BINARY_DIR}/${ONNXRUNTIME}/include/onnxruntime_c_api.h
  "${FMU_BUILD_DIR}/sources/onnxruntime_c_api.h"
)

# ortUtils
add_custom_command(TARGET ${TARGET_NAME} POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy
  "${CMAKE_CURRENT_SOURCE_DIR}/include/ortUtils.h"
  "${FMU_BUILD_DIR}/sources/ortUtils.h"
)

# Copy the ONNX Runtime library into the FMU, renamed to embed the model
# name (e.g. libMyModel_onnxruntime.so), so that this FMU's private copy can
# never collide with a same-named copy loaded by the FMI importer or another
# FMU built by onnx2fmu in the same process (see ortUtils.c, which loads this
# renamed file explicitly by path via dlopen/LoadLibraryEx rather than
# through the linker). See https://github.com/HyRES-FBK/onnx2fmu/issues/53.
#
# The official release ships the library as one real file plus version
# symlinks (e.g. libonnxruntime.so and libonnxruntime.so.1 ->
# libonnxruntime.so.1.32.0 on Linux). Copying every match while dereferencing
# the symlinks would bundle the ~34 MB library three times, so we ship it
# exactly once, under its new private name.
set (TEMP_LIB ${CMAKE_CURRENT_BINARY_DIR}/${ONNXRUNTIME}/lib)

if (WIN32)
  # DLLs are not symlinked; ship the main runtime DLL renamed, and drop the
  # import library (.lib) and debug symbols (.pdb), which are not needed in
  # the FMU (nothing links against the DLL anymore).
  add_custom_command(TARGET ${TARGET_NAME} POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy
    "${TEMP_LIB}/onnxruntime.dll"
    "${FMU_BUILD_DIR}/binaries/${FMI_PLATFORM}/${MODEL_NAME}_onnxruntime.dll"
  )
  # Copy any additional runtime DLLs (e.g. execution provider plugins) as-is;
  # only the main entry-point library needs the private name since it's the
  # only one this FMU's binary loads directly by name.
  file(GLOB ONNXRUNTIME_EXTRA_LIBS ${TEMP_LIB}/onnxruntime_*.dll)
  foreach (ONNXRUNTIME_LIB ${ONNXRUNTIME_EXTRA_LIBS})
    add_custom_command(TARGET ${TARGET_NAME} POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy
      ${ONNXRUNTIME_LIB}
      "${FMU_BUILD_DIR}/binaries/${FMI_PLATFORM}"
    )
  endforeach(ONNXRUNTIME_LIB)
elseif (APPLE)
  add_custom_command(TARGET ${TARGET_NAME} POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy
    "${TEMP_LIB}/libonnxruntime.dylib"
    "${FMU_BUILD_DIR}/binaries/${FMI_PLATFORM}/lib${MODEL_NAME}_onnxruntime.dylib"
  )
  # Copy any additional real provider libraries as-is, skipping symlinks.
  file(GLOB ONNXRUNTIME_EXTRA_LIBS ${TEMP_LIB}/libonnxruntime_*.dylib)
  foreach (ONNXRUNTIME_LIB ${ONNXRUNTIME_EXTRA_LIBS})
    if (NOT IS_SYMLINK ${ONNXRUNTIME_LIB})
      add_custom_command(TARGET ${TARGET_NAME} POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy
        ${ONNXRUNTIME_LIB}
        "${FMU_BUILD_DIR}/binaries/${FMI_PLATFORM}"
      )
    endif ()
  endforeach(ONNXRUNTIME_LIB)
else ()
  # Linux / UNIX: ship the real library once, renamed (no SONAME dance
  # needed: this file is no longer resolved by the dynamic linker via
  # DT_NEEDED, only opened explicitly by path).
  add_custom_command(TARGET ${TARGET_NAME} POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy
    "${TEMP_LIB}/libonnxruntime.so.${LATEST_RELEASE_TAG}"
    "${FMU_BUILD_DIR}/binaries/${FMI_PLATFORM}/lib${MODEL_NAME}_onnxruntime.so"
  )
  # Copy any additional real provider libraries (e.g.
  # libonnxruntime_providers_shared.so), skipping symlinks.
  file(GLOB ONNXRUNTIME_EXTRA_LIBS ${TEMP_LIB}/libonnxruntime_*.so)
  foreach (ONNXRUNTIME_LIB ${ONNXRUNTIME_EXTRA_LIBS})
    if (NOT IS_SYMLINK ${ONNXRUNTIME_LIB})
      add_custom_command(TARGET ${TARGET_NAME} POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy
        ${ONNXRUNTIME_LIB}
        "${FMU_BUILD_DIR}/binaries/${FMI_PLATFORM}"
      )
    endif ()
  endforeach(ONNXRUNTIME_LIB)
endif ()

set(ARCHIVE_FILES "modelDescription.xml" "binaries" "sources")

if (EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/${MODEL_NAME}/resources")
  add_custom_command(TARGET ${TARGET_NAME} POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy_directory
    "${CMAKE_CURRENT_SOURCE_DIR}/${MODEL_NAME}/resources"
    "${FMU_BUILD_DIR}/resources/"
  )
  set(ARCHIVE_FILES ${ARCHIVE_FILES} "resources")
endif()

# delete unintended files from binaries (Release configuration only)
if (MSVC)
  add_custom_command(TARGET ${TARGET_NAME} POST_BUILD COMMAND if $<CONFIG:Release> neq 0 (
      ${CMAKE_COMMAND} -E rm -f
      "${FMU_BUILD_DIR}/binaries/${FMI_PLATFORM}/${MODEL_NAME}.exp"
      "${FMU_BUILD_DIR}/binaries/${FMI_PLATFORM}/${MODEL_NAME}.lib"
    )
  )
endif()

# create ZIP archive
add_custom_command(TARGET ${TARGET_NAME} POST_BUILD
  COMMAND ${CMAKE_COMMAND} -E tar
  "cfv"
  ${CMAKE_CURRENT_BINARY_DIR}/fmus/${MODEL_NAME}.fmu --format=zip
  ${ARCHIVE_FILES}
  WORKING_DIRECTORY ${FMU_BUILD_DIR}
)

install(FILES ${CMAKE_CURRENT_BINARY_DIR}/fmus/${MODEL_NAME}.fmu DESTINATION ${CMAKE_INSTALL_PREFIX})
