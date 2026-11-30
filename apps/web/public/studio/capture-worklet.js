// SPDX-License-Identifier: AGPL-3.0-or-later
// AudioWorklet processor for lossless capture (spec §7.2). No SharedArrayBuffer:
// blocks go to the main thread over the MessagePort as transferable Float32Arrays.
const BATCH = 1024; // samples per message (8 render quanta)

class CaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buf = new Float32Array(BATCH);
    this.fill = 0;
    this.frame = 0;
    this.port.onmessage = (e) => {
      if (e.data && e.data.type === 'flush') {
        this.flush();
        this.port.postMessage({ type: 'flushed' });
      }
    };
  }

  flush() {
    if (this.fill === 0) return;
    const out = this.buf.slice(0, this.fill);
    this.port.postMessage({ type: 'block', samples: out, frame: this.frame }, [out.buffer]);
    this.fill = 0;
  }

  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    let i = 0;
    while (i < ch.length) {
      if (this.fill === 0) this.frame = currentFrame + i;
      const n = Math.min(ch.length - i, BATCH - this.fill);
      this.buf.set(ch.subarray(i, i + n), this.fill);
      this.fill += n;
      i += n;
      if (this.fill === BATCH) this.flush();
    }
    return true;
  }
}

registerProcessor('capture', CaptureProcessor);
