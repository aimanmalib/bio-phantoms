# Firmware toolchain for the demo: zig (from PyPI, hash-checked) and a RISC-V
# objdump, the same tools bio-sim's sw/Dockerfile installs. Values come from
# config/demo.toml through --build-arg; tools/demo_stuck.py builds this image.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
ARG ZIGLANG_VERSION
ARG ZIGLANG_SHA256
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-pip binutils-riscv64-linux-gnu \
 && rm -rf /var/lib/apt/lists/* \
 && echo "ziglang==${ZIGLANG_VERSION} --hash=sha256:${ZIGLANG_SHA256}" > /tmp/req.txt \
 && pip3 install --break-system-packages --no-deps --require-hashes -r /tmp/req.txt \
 && rm /tmp/req.txt
WORKDIR /sw
ENTRYPOINT ["python3", "-m", "ziglang", "build"]
