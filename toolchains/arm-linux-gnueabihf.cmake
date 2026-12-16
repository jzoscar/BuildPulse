# CMake toolchain file: cross-compile for 32-bit Arm Linux (armv7-a, hard float) with GCC.
#
# Expects arm-linux-gnueabihf-gcc/g++ on PATH and a target sysroot in $SYSROOT
# (default /opt/sysroot/arm-linux-gnueabihf), as provided by a cross-armhf image.
# SYSROOT set but empty: use the cross compiler's own target libraries (Debian/Ubuntu package
# g++-arm-linux-gnueabihf, which installs them under /usr/arm-linux-gnueabihf) - no Docker needed.

set(CMAKE_SYSTEM_NAME Linux)
set(CMAKE_SYSTEM_PROCESSOR armv7)

# Cortex-A9 class parts (LMI linux_arm7); NEON + VFPv3, hard-float ABI.
set(CMAKE_C_FLAGS_INIT "-march=armv7-a -mfpu=neon -mfloat-abi=hard")
set(CMAKE_CXX_FLAGS_INIT "-march=armv7-a -mfpu=neon -mfloat-abi=hard")

set(CMAKE_C_COMPILER arm-linux-gnueabihf-gcc)
set(CMAKE_CXX_COMPILER arm-linux-gnueabihf-g++)

if(DEFINED ENV{SYSROOT} AND "$ENV{SYSROOT}" STREQUAL "")
  set(_pulse_target_root /usr/arm-linux-gnueabihf)
elseif(DEFINED ENV{SYSROOT})
  set(CMAKE_SYSROOT "$ENV{SYSROOT}")
  set(_pulse_target_root "${CMAKE_SYSROOT}")
else()
  set(CMAKE_SYSROOT /opt/sysroot/arm-linux-gnueabihf)
  set(_pulse_target_root "${CMAKE_SYSROOT}")
endif()

# Look for headers/libraries/packages only in the target root, programs only on the host.
set(CMAKE_FIND_ROOT_PATH "${_pulse_target_root}")
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)

# Run target binaries (ctest, gtest_discover_tests) under user-mode QEMU.
find_program(QEMU_ARM qemu-arm)
if(QEMU_ARM)
  set(CMAKE_CROSSCOMPILING_EMULATOR "${QEMU_ARM};-L;${_pulse_target_root}")
endif()
