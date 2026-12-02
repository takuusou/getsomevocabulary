const assets = "/pronunciation/browser/";

type Tensor = { data: Float32Array; dispose(): void };
type Runtime = {
  env: { wasm: { wasmPaths: string; wasmBinary?: Uint8Array; numThreads: number } };
  Tensor: new (type: string, data: BigInt64Array | Float32Array, shape: number[]) => Tensor;
  InferenceSession: { create(model: Uint8Array): Promise<{
    run(input: Record<string, Tensor>): Promise<{ output: Tensor }>;
  }> };
};
type CreatePhonemizer = (options: {
  noInitialRun: boolean;
  locateFile(file: string): string;
  getPreloadedPackage(): ArrayBuffer;
  print(line: string): void;
}) => Promise<{ callMain(args: string[]): number }>;
type VoiceConfig = {
  audio: { sample_rate: number };
  espeak: { voice: string };
  inference: { noise_scale: number; noise_w: number };
  phoneme_id_map: Record<string, number[]>;
};

async function asset(file: string) {
  const response = await fetch(assets + file);
  if (!response.ok) throw new Error(`Voice asset ${file}: HTTP ${response.status}`);
  return response;
}

async function loadVoice() {
  const ortModule = assets + "ort.wasm.min.mjs";
  const wasmModule = assets + "ort-wasm-simd-threaded.mjs";
  const phonemizerModule = assets + "piper_phonemize.mjs";
  const runtime = Promise.all([
    import(/* @vite-ignore */ ortModule),
    import(/* @vite-ignore */ wasmModule),
  ]).then(([ort]) => ort);
  const [ort, { default: createPhonemizer }, config, dictionary, wasm, weights]: [
    Runtime, { default: CreatePhonemizer }, VoiceConfig, ArrayBuffer, ArrayBuffer, ArrayBuffer,
  ] = await Promise.all([
    runtime,
    import(/* @vite-ignore */ phonemizerModule),
    asset("cori.json").then((response) => response.json()),
    asset("piper_phonemize.data.gz").then((response) =>
      new Response(response.body!.pipeThrough(new DecompressionStream("gzip"))).arrayBuffer()),
    asset("ort-wasm-simd-threaded.wasm").then((response) => response.arrayBuffer()),
    asset("cori.onnx").then((response) => response.arrayBuffer()),
  ]);
  let phonemeIds: number[] = [];
  const phonemizer = await createPhonemizer({
    noInitialRun: true,
    locateFile: (file) => assets + file,
    getPreloadedPackage: () => dictionary,
    print: (line) => { phonemeIds = JSON.parse(line).phoneme_ids; },
  });
  ort.env.wasm.wasmPaths = assets;
  // Download before initializing ONNX Runtime so a network failure can be retried.
  ort.env.wasm.wasmBinary = new Uint8Array(wasm);
  ort.env.wasm.numThreads = 1;
  const session = await ort.InferenceSession.create(new Uint8Array(weights)).finally(() => {
    ort.env.wasm.wasmBinary = undefined;
  });
  return {
    sampleRate: config.audio.sample_rate,
    sentences(text: string) {
      phonemeIds = [];
      const status = phonemizer.callMain([
        "--espeak_data", "/espeak-ng-data", "--language", config.espeak.voice,
        "--input", JSON.stringify([{ text }]),
      ]);
      if (status !== 0 || !phonemeIds.length) throw new Error("Cori phonemization failed");
      const sentences: number[][] = [];
      const end = config.phoneme_id_map.$[0];
      let start = 0;
      for (let i = 0; i < phonemeIds.length; i++) {
        if (phonemeIds[i] !== end) continue;
        sentences.push(phonemeIds.slice(start, i + 1));
        start = i + 1;
      }
      if (start < phonemeIds.length) sentences.push(phonemeIds.slice(start));
      return sentences;
    },
    async synthesize(ids: number[]) {
      const inputs = {
        input: new ort.Tensor("int64", BigInt64Array.from(ids, BigInt), [1, ids.length]),
        input_lengths: new ort.Tensor("int64", BigInt64Array.of(BigInt(ids.length)), [1]),
        scales: new ort.Tensor("float32", Float32Array.of(config.inference.noise_scale, 0.98, config.inference.noise_w), [3]),
      };
      try {
        const { output } = await session.run(inputs);
        try { return output.data.slice(); } finally { output.dispose(); }
      } finally {
        Object.values(inputs).forEach((tensor) => tensor.dispose());
      }
    },
  };
}

let model: ReturnType<typeof loadVoice> | undefined;

export function playBrowserSpeech(text: string, ready: () => void, ended: () => void, failed: () => void) {
  // Safari authorizes Web Audio during the tap, before the lazy download completes.
  const context = new AudioContext();
  const resumed = context.resume();
  const controller = new AbortController();
  const signal = controller.signal;
  const cancelled = new Promise<void>((resolve) => signal.addEventListener("abort", () => resolve(), { once: true }));

  async function play() {
    model ??= loadVoice().catch((cause: unknown) => {
      model = undefined;
      throw cause;
    });
    const [, voice] = await Promise.all([resumed, model]);
    if (signal.aborted) return;
    const pending: Promise<void>[] = [];
    let nextStart = 0;
    for (const sentence of voice.sentences(text)) {
      if (signal.aborted) return;
      const samples = await voice.synthesize(sentence);
      if (signal.aborted) return;
      const buffer = context.createBuffer(1, samples.length, voice.sampleRate);
      buffer.getChannelData(0).set(samples);
      const node = context.createBufferSource();
      node.buffer = buffer;
      node.connect(context.destination);
      pending.push(new Promise<void>((resolve) => { node.onended = () => resolve(); }));
      node.start(Math.max(nextStart, context.currentTime));
      nextStart = Math.max(nextStart, context.currentTime) + buffer.duration + 0.14;
      ready();
      // Keep one sentence queued ahead without retaining the whole article's audio.
      if (pending.length === 2) await Promise.race([pending.shift()!, cancelled]);
    }
    await Promise.race([Promise.all(pending), cancelled]);
    if (!signal.aborted) ended();
  }

  const check = (operation: Promise<void>) => {
    void operation.catch(() => { if (!signal.aborted) failed(); });
  };
  check(play());
  return {
    pause: () => check(context.suspend()),
    resume: () => check(context.resume()),
    dispose() {
      controller.abort();
      void context.close();
    },
  };
}
