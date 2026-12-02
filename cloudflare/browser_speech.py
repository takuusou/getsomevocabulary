"""Prepare the browser's Cori model and local WebAssembly files for deployment."""
import argparse
import gzip
import shutil
import tempfile
from hashlib import file_digest
from pathlib import Path

ONNX_RUNTIME = (
    "ort.wasm.min.mjs", "ort-wasm-simd-threaded.mjs", "ort-wasm-simd-threaded.wasm",
)
PHONEMIZER = ("piper_phonemize.mjs", "piper_phonemize.wasm", "piper_phonemize.data.gz")
BROWSER_SPEECH_FILES = (*ONNX_RUNTIME, *PHONEMIZER, "cori.onnx", "cori.json", "LICENSES.txt")


def browser_voice_directory(model):
    with model.open("rb") as file:
        digest = file_digest(file, "sha256")
    digest.update(model.with_suffix(".onnx.json").read_bytes())
    return model.parent / f"browser-{digest.hexdigest()[:16]}"


def reduce_model(model, destination):
    import numpy as np
    import onnx
    from onnx import helper, numpy_helper

    network = onnx.load(model)
    weights = []
    decoders = []
    for weight in network.graph.initializer:
        if weight.data_type != onnx.TensorProto.FLOAT or np.prod(weight.dims) < 4096:
            weights.append(weight)
            continue
        values = numpy_helper.to_array(weight)
        scale = np.float32(np.abs(values).max() / 127 or 1)
        name = weight.name
        quantized = np.clip(np.rint(values / scale), -127, 127).astype(np.int8)
        weights += [numpy_helper.from_array(quantized, name + ".int8"),
                    numpy_helper.from_array(np.array(scale), name + ".scale")]
        decoders.append(helper.make_node("DequantizeLinear", [name + ".int8", name + ".scale"], [name]))

    del network.graph.initializer[:]
    network.graph.initializer.extend(weights)
    nodes = [*decoders, *network.graph.node]
    del network.graph.node[:]
    network.graph.node.extend(nodes)
    onnx.checker.check_model(network)
    onnx.save(network, destination)


def write_assets(destination, model, ort_dist, piper_build, licenses):
    reduce_model(model, destination / "cori.onnx")
    shutil.copyfile(model.with_suffix(".onnx.json"), destination / "cori.json")
    for name in ONNX_RUNTIME:
        shutil.copyfile(ort_dist / name, destination / name)
    shutil.copyfile(piper_build / "piper_phonemize.wasm", destination / "piper_phonemize.wasm")
    wrapper = (piper_build / "piper_phonemize.js").read_text(encoding="utf-8")
    (destination / "piper_phonemize.mjs").write_text(
        wrapper + "\nexport default createPiperPhonemize;\n", encoding="utf-8",
    )
    (destination / "piper_phonemize.data.gz").write_bytes(
        gzip.compress((piper_build / "piper_phonemize.data").read_bytes(), mtime=0),
    )
    shutil.copyfile(licenses, destination / "LICENSES.txt")


def prepare_browser_speech(model, ort_dist, piper_build, licenses):
    destination = browser_voice_directory(model)
    if all((destination / name).is_file() for name in BROWSER_SPEECH_FILES):
        return
    with tempfile.TemporaryDirectory(dir=model.parent) as work:
        staged = Path(work) / "browser"
        staged.mkdir()
        write_assets(staged, model, ort_dist, piper_build, licenses)
        staged.rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("ort_dist", type=Path)
    parser.add_argument("piper_build", type=Path)
    parser.add_argument("licenses", type=Path)
    args = parser.parse_args()
    prepare_browser_speech(args.model, args.ort_dist, args.piper_build, args.licenses)
