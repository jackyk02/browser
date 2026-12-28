"""Turn a short recording into text on this computer. Local connections only.

Runs with any Python that has torch and transformers; it needs nothing else:

    python extension/speech.py --model /path/to/whisper-large-v3-turbo
"""

import argparse
import io
import json
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

RATE = 16_000
MAX_SECONDS = 60
MAX_BODY = RATE * 2 * (MAX_SECONDS + 1)
QUIET = 0.004  # loudest tenth of a second, as a share of full volume


def read_wav(data: bytes):
    """16 kHz mono 16-bit samples from -1 to 1."""
    import numpy as np

    with wave.open(io.BytesIO(data)) as file:
        if (file.getnchannels(), file.getsampwidth(), file.getframerate()) != (1, 2, RATE):
            raise ValueError("Expected 16 kHz mono 16-bit audio")
        if file.getnframes() > RATE * MAX_SECONDS:
            raise ValueError("That recording is too long")
        return np.frombuffer(file.readframes(file.getnframes()), dtype="<i2").astype("float32") / 32768


def is_quiet(samples) -> bool:
    size = RATE // 10
    return max((float((samples[i:i + size] ** 2).mean()) ** 0.5 for i in range(0, len(samples), size)),
               default=0) < QUIET


def make_transcriber(path: str):
    import torch
    from transformers import AutoProcessor, WhisperForConditionalGeneration

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = torch.float16 if device == "cuda" else torch.float32
    processor = AutoProcessor.from_pretrained(path)
    model = WhisperForConditionalGeneration.from_pretrained(path, dtype=dtype).to(device).eval()
    lock = threading.Lock()

    def transcribe(samples) -> str:
        inputs = processor(samples, sampling_rate=RATE, return_tensors="pt", return_attention_mask=True,
                           truncation=False, padding="longest" if len(samples) > 30 * RATE else "max_length")
        with lock, torch.inference_mode():
            tokens = model.generate(inputs.input_features.to(device, dtype), task="transcribe",
                                    attention_mask=inputs.attention_mask.to(device),
                                    return_timestamps=len(samples) > 30 * RATE)
        return processor.batch_decode(tokens, skip_special_tokens=True)[0].strip()

    return transcribe


def make_handler(transcribe):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, status: int, payload: dict):
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            # Only the extension's own service calls this, never a web page.
            if self.headers.get("Origin") or self.headers.get("Content-Type") != "audio/wav":
                return self.reply(403, {"error": "Not allowed"})
            try:
                length = int(self.headers.get("Content-Length", ""))
                if not 0 < length <= MAX_BODY:
                    raise ValueError("That recording is too long")
                samples = read_wav(self.rfile.read(length))
            except (ValueError, wave.Error, EOFError) as exc:
                return self.reply(400, {"error": str(exc) or "Invalid audio"})
            self.reply(200, {"text": "" if is_quiet(samples) else transcribe(samples)})

        def log_message(self, *_args):  # what people say stays out of logs
            pass

    return Handler


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", required=True)
    parser.add_argument("--port", type=int, default=8092)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(make_transcriber(args.model)))
    print(f"Speech service on http://127.0.0.1:{args.port}", flush=True)
    server.serve_forever()
