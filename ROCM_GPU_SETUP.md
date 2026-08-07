# AMD ROCm Training Setup

This machine uses an AMD Radeon RX 6700 (`gfx1031`). ROCm is installed and the
GPU is available to PyTorch through the ROCm build, with one compatibility
setting:

```bash
conda activate sgtp-racer
export HSA_OVERRIDE_GFX_VERSION=10.3.0
```

The dashboard sets this automatically before it launches simulations and
training subprocesses. Use the export when running `train.py` directly.

## Verify GPU Execution

```bash
HSA_OVERRIDE_GFX_VERSION=10.3.0 python -c "import torch; x=torch.randn((1024,1024),device='cuda'); y=x@x; torch.cuda.synchronize(); print(torch.cuda.get_device_name(0), y.device)"
```

Expected output includes `AMD Radeon RX 6700` and `cuda:0`. ROCm PyTorch uses
the `torch.cuda` API name even though the backend is HIP/ROCm.

## Wheel Executable-Stack Repair

The ROCm PyTorch 2.3.0 wheel bundled HIP libraries that requested an executable
stack, which this Linux policy rejects. The environment-local copies were
repaired with:

```bash
conda activate sgtp-racer
patchelf --clear-execstack "$CONDA_PREFIX/lib/python3.10/site-packages/torch/lib/libamdhip64.so"
patchelf --clear-execstack "$CONDA_PREFIX/lib/python3.10/site-packages/torch/lib/libhiprtc.so"
patchelf --clear-execstack "$CONDA_PREFIX/lib/python3.10/site-packages/triton/third_party/hip/lib/libamdhip64.so"
```

Repeat those commands after reinstalling or upgrading the ROCm PyTorch wheel.
