"""Speech engines for the CAPSHOW bench. Audio is fed at real-time pace."""
import gc
import os
import re
import time
import unicodedata

import numpy as np
import torch

# Library notices would be mixed with the live captions on the console.
os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")

SR = 16000
NEMOTRON = "nvidia/nemotron-3.5-asr-streaming-0.6b"
CAMOES = "amalia-llm/CAMOES-whisper-asr"   # European Portuguese
WHISPER_V3 = "openai/whisper-large-v3"     # processor/generation config for CAMOES
TURBO = "openai/whisper-large-v3-turbo"    # English + reference draft
LANG_TAG = re.compile(r"<[a-z]{2,3}-[A-Z]{2}>")


def norm(word):
    """Lowercase and drop punctuation, keeping accents and digits."""
    word = unicodedata.normalize("NFC", word).lower()
    return "".join(c for c in word if c.isalnum())


def device_dtype():
    return ("cuda", torch.float16) if torch.cuda.is_available() else ("cpu", torch.float32)


class Clock:
    """Audio position and wall time share the same zero, as in a live event."""

    def __init__(self):
        self.t0 = time.perf_counter()

    def now(self):
        return time.perf_counter() - self.t0

    def wait_for(self, audio_seconds):
        delay = audio_seconds - self.now()
        if delay > 0:
            time.sleep(delay)


class Collector:
    """Turns text pieces into words, each with the moment it became complete."""

    def __init__(self, clock, show):
        self.clock, self.show, self.words = clock, show, []

    def add(self, piece):
        if not piece:
            return
        now = self.clock.now()
        for part in re.findall(r"\s+|\S+", piece):
            if part.isspace():
                self._new = True
            elif getattr(self, "_new", True) or not self.words:
                self.words.append([part, now])
                self._new = False
            else:
                last = self.words[-1]
                # Trailing punctuation must not count as a later arrival of the word.
                last[1] = now if norm(part) else last[1]
                last[0] += part
        self.show(piece)


class Nemotron:
    name = "Nemotron 3.5"
    # Right context in encoder frames: 6 = 0.56 s, 13 = 1.12 s (the model's maximum).
    MODES = {"rapido": 6, "fiavel": 13}

    def __init__(self, model=None, processor=None):
        from transformers import AutoModelForRNNT, AutoProcessor
        dev, dtype = device_dtype()
        self.processor = processor or AutoProcessor.from_pretrained(NEMOTRON)
        self.model = (model or AutoModelForRNNT.from_pretrained(NEMOTRON, dtype=dtype)).to(dev).eval()
        # RNN-T decoding starts from the blank token; some checkpoints do not say so.
        if self.model.generation_config.decoder_start_token_id is None:
            self.model.generation_config.decoder_start_token_id = self.processor.blank_token_id

    def _prepare(self, chunk, first, lang):
        out = self.processor(chunk, sampling_rate=SR, is_streaming=True, is_first_audio_chunk=first,
                             language=lang, return_tensors="pt")
        return out.to(self.model.device, dtype=self.model.dtype)

    def run(self, audio, lang, mode, show):
        p = self.processor
        p.set_num_lookahead_tokens(self.MODES[mode])
        lang = {"pt": "pt-PT", "en": "en-US"}[lang]
        hop, n_fft = p.feature_extractor.hop_length, p.feature_extractor.n_fft
        # Trailing silence flushes the last words out of the look-ahead.
        audio = np.concatenate([audio, np.zeros(p.num_samples_per_audio_chunk * 2 + SR, np.float32)])
        first = self._prepare(audio[:p.num_samples_first_audio_chunk], True, lang)
        clock = Clock()
        col = Collector(clock, show)

        def chunks():
            clock.wait_for(p.num_samples_first_audio_chunk / SR)
            yield first.input_features[:, :p.num_mel_frames_first_audio_chunk, :]
            frame = p.num_mel_frames_first_audio_chunk
            while True:
                start = frame * hop - n_fft // 2
                end = start + p.num_samples_per_audio_chunk
                if end > len(audio):
                    return
                clock.wait_for(end / SR)
                yield self._prepare(audio[start:end], False, lang).input_features
                frame += p.num_mel_frames_per_audio_chunk

        kwargs = {k: v for k, v in first.items() if k not in ("input_features", "attention_mask")}
        with torch.inference_mode():
            self.model.generate(input_features=chunks(), streamer=TokenStreamer(p, col), **kwargs)
        return col.words


class TokenStreamer:
    """Shows tokens as soon as they exist (the stock streamer holds back the last word)."""
    BYTE = re.compile(r"<0x([0-9A-F]{2})>$")

    def __init__(self, processor, collector):
        self.tok, self.col, self.raw = processor.tokenizer, collector, b""
        self.skip = {processor.blank_token_id, processor.tokenizer.pad_token_id}

    def put(self, value):
        ids = [i for i in value.reshape(-1).tolist() if i not in self.skip]
        text = ""
        for token in self.tok.convert_ids_to_tokens(ids):
            byte = self.BYTE.match(token)
            if byte:  # rare characters arrive as separate UTF-8 bytes
                self.raw += bytes([int(byte.group(1), 16)])
                try:
                    text, self.raw = text + self.raw.decode("utf-8"), b""
                except UnicodeDecodeError:
                    pass
            elif not LANG_TAG.fullmatch(token.strip("\u2581")):
                text += token.replace("\u2581", " ")
        self.col.add(text)

    def end(self):
        pass


class Whisper:
    """Whisper made live: re-transcribes a short window and only shows words that
    two consecutive passes agree on (LocalAgreement)."""
    STEP = {"rapido": 0.5, "fiavel": 1.5}
    MAX_WINDOW = 14.0

    def __init__(self, repo, name, model=None, processor=None, generation_config=None):
        from transformers import GenerationConfig, WhisperForConditionalGeneration, WhisperProcessor
        dev, dtype = device_dtype()
        base = WHISPER_V3 if repo == CAMOES else repo
        self.name = name
        self.processor = processor or WhisperProcessor.from_pretrained(base)
        # Word times come from cross-attention, which needs the "eager" implementation.
        self.model = (model or WhisperForConditionalGeneration.from_pretrained(
            repo, dtype=dtype, attn_implementation="eager")).to(dev).eval()
        # The fine-tuned repo may not ship alignment heads; the base model's are valid for it.
        self.model.generation_config = generation_config or GenerationConfig.from_pretrained(base)

    def words(self, audio, lang, offset=0.0):
        """Transcribe up to 30 s; returns [text, start, end] with absolute times."""
        f = self.processor.feature_extractor(audio, sampling_rate=SR, return_tensors="pt",
                                             return_attention_mask=True)
        seconds = len(audio) / SR
        with torch.inference_mode():
            out = self.model.generate(
                f.input_features.to(self.model.device, self.model.dtype),
                attention_mask=f.attention_mask.to(self.model.device),
                language={"pt": "portuguese", "en": "english"}[lang], task="transcribe",
                return_token_timestamps=True, return_dict_in_generate=True,
                max_new_tokens=min(400, int(30 + seconds * 12)), do_sample=False, num_beams=1)
        seq = out["sequences"][0].tolist()
        times = out["token_timestamps"][0].tolist()
        tok = self.processor.tokenizer
        special = tok.convert_tokens_to_ids("<|endoftext|>")
        result, ids, span = [], [], []

        def flush(end):
            if ids:
                text = tok.decode(ids)
                if text.strip():
                    result.append([text, offset + min(span[0], seconds), offset + min(end, seconds)])

        # Whisper gives the start of each token, so a word ends where the next token starts.
        for i, t in zip(seq, times):
            new_word = i >= special or tok.convert_ids_to_tokens(i).startswith("\u0120")
            if new_word and ids:
                flush(t)
                ids, span = [], []
            if i < special:
                ids.append(i)
                span.append(t)
        flush(seconds)
        return result

    def run(self, audio, lang, mode, show):
        step, total = self.STEP[mode], len(audio) / SR
        clock = Clock()
        col = Collector(clock, show)
        begin, done, prev, last_end = 0.0, 0.0, [], -1.0

        def commit(items):
            nonlocal last_end
            for text, _, end in items:
                col.add(text if text[:1].isspace() else " " + text)
                last_end = max(last_end, end)

        while done < total:
            clock.wait_for(min(done + step, total))
            # If the GPU fell behind, take everything that has arrived meanwhile.
            done = min(total, max(done + step, clock.now()))
            piece = audio[int(begin * SR):int(done * SR)]
            if len(piece) < SR // 2 and done < total:
                continue
            if np.sqrt(np.mean(piece ** 2) + 1e-12) < 0.002:
                begin, prev, last_end = max(begin, done - 0.5), [], max(last_end, done - 0.5)
                continue
            hyp = [w for w in self.words(piece, lang, begin) if w[2] > last_end + 0.05]
            # Drop a repeat of the last shown word caused by timestamp jitter.
            if hyp and col.words and norm(hyp[0][0]) == norm(col.words[-1][0]) and hyp[0][1] < last_end:
                hyp = hyp[1:]
            n = 0
            while n < min(len(hyp), len(prev)) and norm(hyp[n][0]) == norm(prev[n][0]):
                n += 1
            if done >= total:
                n = len(hyp)
            commit(hyp[:n])
            prev = hyp[n:]
            if done - begin > self.MAX_WINDOW:
                # Cut at the last shown word; if nothing was agreed, force progress.
                if last_end <= begin + 1.0:
                    commit(prev)
                    prev = []
                    last_end = max(last_end, done - 0.5)
                begin = last_end
            elif done - begin > 8 and col.words and col.words[-1][0][-1] in ".?!" and not prev:
                begin = last_end
        return col.words

    def offline(self, audio, lang):
        """Whole clip, cut at the quietest point of each 20-28 s stretch."""
        out, pos = [], 0
        while pos < len(audio):
            end = min(len(audio), pos + 28 * SR)
            if end < len(audio):
                zone, w = audio[pos + 20 * SR:end], SR // 5
                energy = [np.mean(zone[i:i + w] ** 2) for i in range(0, len(zone) - w, w // 2)]
                end = pos + 20 * SR + int(np.argmin(energy)) * (w // 2) + w // 2
            out += self.words(audio[pos:end], lang, pos / SR)
            pos = end
        return out


def free(engine):
    engine.model = None
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
