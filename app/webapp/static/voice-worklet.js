/* KIUT Anonymous v24.2 — the voice room microphone: resamples to 16 kHz mono and hands out
 * 20 ms pieces (320 samples) to voice.js, which sends them only while the person speaks. */
class KiutCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.step = sampleRate / 16000; // input samples per output sample
    this.pos = 0;
    this.acc = 0;
    this.accN = 0;
    this.frame = new Float32Array(320);
    this.fill = 0;
  }

  process(inputs) {
    const input = inputs[0] && inputs[0][0];
    if (!input) return true;
    for (let i = 0; i < input.length; i += 1) {
      // average the input samples that fall into one output sample (a simple low-pass)
      this.acc += input[i];
      this.accN += 1;
      this.pos += 1;
      if (this.pos >= this.step) {
        this.pos -= this.step;
        this.frame[this.fill] = this.acc / this.accN;
        this.fill += 1;
        this.acc = 0;
        this.accN = 0;
        if (this.fill === 320) {
          this.port.postMessage(this.frame.slice(0));
          this.fill = 0;
        }
      }
    }
    return true;
  }
}

registerProcessor('kiut-capture', KiutCapture);
