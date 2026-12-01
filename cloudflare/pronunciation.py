"""Build same-origin pronunciation clips from the public vocabulary fields."""
import io
import json
import shutil
import subprocess
import tempfile
import wave
from concurrent.futures import ProcessPoolExecutor
from hashlib import file_digest
from importlib.metadata import version
from pathlib import Path

LENGTH_SCALE = 0.98
BITRATE = "40k"


def clip_key(text):
    # FNV-1a over UTF-8. The frontend derives the same key from saved word snapshots.
    value = 0xCBF29CE484222325
    for byte in text.encode("utf-8"):
        value = (value ^ byte) * 0x100000001B3 & 0xFFFFFFFFFFFFFFFF
    return f"{value:016x}"


def load_voice(model):
    import onnxruntime
    from piper import PiperVoice, SynthesisConfig
    from piper.config import PiperConfig

    global voice, synthesis
    onnxruntime.disable_telemetry_events()
    config = PiperConfig.from_dict(json.loads(model.with_suffix(".onnx.json").read_text()))
    session_options = onnxruntime.SessionOptions()
    session_options.intra_op_num_threads = 1
    session_options.inter_op_num_threads = 1
    session = onnxruntime.InferenceSession(str(model), session_options, providers=["CPUExecutionProvider"])
    voice = PiperVoice(session=session, config=config)
    synthesis = SynthesisConfig(length_scale=LENGTH_SCALE)


def write_clip(task):
    text, destination = task
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        voice.synthesize_wav(text, wav, syn_config=synthesis)
    with tempfile.NamedTemporaryFile(dir=destination.parent, suffix=".tmp", delete=False) as file:
        temporary = Path(file.name)
    try:
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", "pipe:0", "-codec:a",
             "libmp3lame", "-b:a", BITRATE, "-f", "mp3", str(temporary)],
            input=buffer.getvalue(), check=True,
        )
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def cache_directory(model):
    with model.open("rb") as file:
        digest = file_digest(file, "sha256")
    digest.update(model.with_suffix(".onnx.json").read_bytes())
    digest.update(f"{version('piper-tts')}:{LENGTH_SCALE}:{BITRATE}".encode())
    return model.parent / f"cori-clips-{digest.hexdigest()[:16]}"


def write_pronunciation(assets, words, model):
    if (model.name != "en_GB-cori-medium.onnx" or not model.is_file()
            or not model.with_suffix(".onnx.json").is_file()):
        raise SystemExit("请提供 en_GB-cori-medium.onnx 及相邻的 .onnx.json 配置。")
    clips = {}
    for _, word, _, _, _, example, *_ in words:
        for original in (word, example):
            if not original.strip():
                continue
            key = clip_key(original)
            if clips.setdefault(key, original) != original:
                raise ValueError(f"重复的朗读音频索引 {key}")

    cache = cache_directory(model)
    cache.mkdir(exist_ok=True)
    pending = [(content, cache / f"{key}.mp3") for key, content in clips.items()
               if not (cache / f"{key}.mp3").is_file()]
    if pending:
        if not shutil.which("ffmpeg"):
            raise SystemExit("请先安装带 libmp3lame 的 FFmpeg。")
        print(f"正在用 Cori 女声生成 {len(pending)} 段朗读音频。", flush=True)
        with ProcessPoolExecutor(max_workers=6, initializer=load_voice, initargs=(model,)) as pool:
            for index, _ in enumerate(pool.map(write_clip, pending, chunksize=8), 1):
                if index % 1000 == 0:
                    print(f"已生成 {index}/{len(pending)} 段朗读音频。", flush=True)

    destination = assets / "pronunciation" / "cori"
    destination.mkdir(parents=True)
    for key in clips:
        shutil.copyfile(cache / f"{key}.mp3", destination / f"{key}.mp3")
    index = assets / "index.html"
    html = index.read_text(encoding="utf-8")
    markup = '<script type="text/plain" id="pronunciation-clips">' + " ".join(clips) + "</script>"
    index.write_text(html.replace("</body>", markup + "\n</body>"), encoding="utf-8")
    print(f"已打包 {len(clips)} 段朗读音频。")
