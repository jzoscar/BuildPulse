# Native Linux x86_64 build image for CI systems that run every step inside a container
# (Bitbucket Pipelines, GitLab CI): GCC, CMake, Ninja, ccache, Python for buildpulse, Conan.
#
# Build:  docker build -t buildpulse/ci-x64 -f docker/ci-x64.Dockerfile .

FROM debian:bookworm-slim

ARG CONAN_VERSION=2.34.0

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential cmake ninja-build ccache git curl ca-certificates file python3-venv \
 && rm -rf /var/lib/apt/lists/*

RUN python3 -m venv /opt/conan \
 && /opt/conan/bin/pip install --no-cache-dir "conan==${CONAN_VERSION}" \
 && ln -s /opt/conan/bin/conan /usr/local/bin/conan
