# Cross-compile image for 32-bit Arm Linux (armv7-a, hard float; LMI's linux_arm7 class of
# targets). Uses Debian's g++-arm-linux-gnueabihf and its target libraries, so no separate
# sysroot is needed; QEMU runs the unit and system tests of the arm binaries.
#
# Build:  docker build -t buildpulse/cross-armhf -f docker/cross-armhf.Dockerfile .
# Use:    buildpulse build --preset linux-arm7

FROM debian:bookworm-slim

ARG CONAN_VERSION=2.34.0

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      g++-arm-linux-gnueabihf qemu-user cmake ninja-build ccache git curl ca-certificates \
      file python3-venv \
 && rm -rf /var/lib/apt/lists/*

RUN python3 -m venv /opt/conan \
 && /opt/conan/bin/pip install --no-cache-dir "conan==${CONAN_VERSION}" \
 && ln -s /opt/conan/bin/conan /usr/local/bin/conan

COPY toolchains/arm-linux-gnueabihf.cmake /opt/buildpulse/toolchains/arm-linux-gnueabihf.cmake
COPY toolchains/conan/ /opt/buildpulse/conan/
# SYSROOT set but empty: the toolchain file uses the compiler's own /usr/arm-linux-gnueabihf.
ENV SYSROOT= \
    CONAN_DEFAULT_PROFILE=/opt/buildpulse/conan/linux-armv7hf \
    CONAN_DEFAULT_BUILD_PROFILE=/opt/buildpulse/conan/linux-x86_64
