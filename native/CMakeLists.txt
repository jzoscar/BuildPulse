cmake_minimum_required(VERSION 3.23)
# MSVC: put debug info in the object files (/Z7) instead of a shared PDB (/Zi) so that
# sccache/ccache can cache them. Needs policy CMP0141 (CMake >= 3.25).
if(POLICY CMP0141)
  cmake_policy(SET CMP0141 NEW)
  set(CMAKE_MSVC_DEBUG_INFORMATION_FORMAT "$<$<CONFIG:Debug,RelWithDebInfo>:Embedded>")
endif()
project(pulse VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

option(PULSE_BUILD_TESTS "Build GTest unit tests" ON)
# Warnings are errors on GCC/Clang so warning regressions fail CI (MSVC: /W4 only, see README).
option(PULSE_WERROR "Treat compiler warnings as errors (GCC/Clang)" ON)
# Extra GTest sources compiled into an extra test binary (used by `buildpulse eval` hidden tests).
set(PULSE_EXTRA_TESTS_DIR "" CACHE PATH "Directory of extra *.cpp GTest files")

if(MSVC)
  set(PULSE_WARNINGS /W4 /permissive-)
else()
  set(PULSE_WARNINGS -Wall -Wextra -Wpedantic)
  if(PULSE_WERROR)
    list(APPEND PULSE_WARNINGS -Werror)
  endif()
endif()

# Three layers, each depending only on the one below (like a platform API -> SDK -> tools stack):
#   pulse_core  : status codes, byte buffers, CRC-32, logging      (platform layer)
#   pulse_sdk   : sensor wire protocol, profiles, Sensor client      (SDK)
#   pulse_tools : measurements on profiles                           (tools)
#   pulse       : command-line app
add_library(pulse_core
  src/core/status.cpp
  src/core/buffer.cpp
  src/core/checksum.cpp
  src/core/log.cpp)
target_include_directories(pulse_core PUBLIC include)
target_compile_options(pulse_core PRIVATE ${PULSE_WARNINGS})

add_library(pulse_sdk
  src/sdk/message.cpp
  src/sdk/profile.cpp
  src/sdk/sensor.cpp)
target_link_libraries(pulse_sdk PUBLIC pulse_core)
target_compile_options(pulse_sdk PRIVATE ${PULSE_WARNINGS})

add_library(pulse_tools src/tools/measure.cpp)
target_link_libraries(pulse_tools PUBLIC pulse_sdk)
target_compile_options(pulse_tools PRIVATE ${PULSE_WARNINGS})

add_executable(pulse src/app/main.cpp)
target_link_libraries(pulse PRIVATE pulse_tools)
target_compile_options(pulse PRIVATE ${PULSE_WARNINGS})

if(PULSE_BUILD_TESTS)
  enable_testing()
  # Prefer a prebuilt GTest (from Conan, see conanfile.py); fall back to building it from source.
  find_package(GTest CONFIG QUIET)
  if(GTest_FOUND)
    message(STATUS "GTest: using package from ${GTest_DIR}")
  else()
    message(STATUS "GTest: not found as a package, fetching and building from source")
    include(FetchContent)
    FetchContent_Declare(
      googletest
      URL https://github.com/google/googletest/archive/refs/tags/v1.15.2.tar.gz
      DOWNLOAD_EXTRACT_TIMESTAMP TRUE
    )
    set(gtest_force_shared_crt ON CACHE BOOL "" FORCE)
    set(INSTALL_GTEST OFF CACHE BOOL "" FORCE)
    FetchContent_MakeAvailable(googletest)
  endif()

  include(GoogleTest)
  function(pulse_add_tests name lib)
    add_executable(${name} ${ARGN})
    target_link_libraries(${name} PRIVATE ${lib} GTest::gtest_main)
    target_compile_options(${name} PRIVATE ${PULSE_WARNINGS})
    gtest_discover_tests(${name} DISCOVERY_MODE PRE_TEST)
  endfunction()

  pulse_add_tests(pulse_core_tests pulse_core
    tests/core/test_checksum.cpp tests/core/test_buffer.cpp)
  pulse_add_tests(pulse_sdk_tests pulse_sdk
    tests/sdk/test_message.cpp tests/sdk/test_profile.cpp tests/sdk/test_sensor.cpp)
  pulse_add_tests(pulse_tools_tests pulse_tools tests/tools/test_measure.cpp)

  if(PULSE_EXTRA_TESTS_DIR)
    file(GLOB PULSE_EXTRA_TEST_SOURCES CONFIGURE_DEPENDS "${PULSE_EXTRA_TESTS_DIR}/*.cpp")
    if(PULSE_EXTRA_TEST_SOURCES)
      pulse_add_tests(pulse_extra_tests pulse_tools ${PULSE_EXTRA_TEST_SOURCES})
    endif()
  endif()
endif()
