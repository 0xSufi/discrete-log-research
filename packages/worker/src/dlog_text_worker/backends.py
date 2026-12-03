from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx


@dataclass
class GeneratedText:
    body: str
    model: str
    hardware: str
    metrics: dict[str, Any]


class OpenAITextBackend:
    def __init__(self, base_url: str, model: str, api_key: str = "", hardware: str = "Hosted OpenAI-compatible endpoint"):
        self.endpoint = base_url.rstrip("/") + "/chat/completions"
        self.model = model
        self.hardware = hardware
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.client = httpx.Client(timeout=600, headers=headers)

    def close(self) -> None:
        self.client.close()

    def generate(self, prompt: str, max_new_tokens: int, seed: int) -> GeneratedText:
        started = time.perf_counter()
        response = self.client.post(
            self.endpoint,
            json={
                "model": self.model,
                "messages": [
                    {
                        "role": "system",
                        "content": "You are a rigorous algebraic-cryptanalysis researcher. Follow the requested Markdown structure, distinguish predictions from measurements, and never fabricate results.",
                    },
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.4,
                "top_p": 0.9,
                "max_tokens": max_new_tokens,
                "seed": seed,
            },
        )
        response.raise_for_status()
        elapsed = time.perf_counter() - started
        payload = response.json()
        choice = payload["choices"][0]
        content = choice["message"]["content"]
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        if not isinstance(content, str) or not content.strip():
            raise ValueError("model returned no text")
        usage = payload.get("usage", {})
        return GeneratedText(
            content.strip() + "\n",
            self.model,
            self.hardware,
            {
                "backend": "openai",
                "latency_seconds": elapsed,
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
                "finish_reason": choice.get("finish_reason"),
                "seed": seed,
            },
        )


class HuggingFaceTextBackend:
    def __init__(self, model: str, device: str = "cuda", cuda_device: int = 0):
        if device != "cuda":
            raise ValueError("the distributed text experiment requires --device cuda")
        try:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer, set_seed
        except ImportError as error:
            raise RuntimeError("local inference requires torch and transformers") from error
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA is unavailable on this worker")
        self.torch = torch
        self.set_seed = set_seed
        self.device = f"cuda:{cuda_device}"
        torch.cuda.set_device(cuda_device)
        self.hardware = torch.cuda.get_device_name(cuda_device)
        started = time.perf_counter()
        self.tokenizer = AutoTokenizer.from_pretrained(model)
        self.model_instance = AutoModelForCausalLM.from_pretrained(
            model,
            torch_dtype=torch.bfloat16,
        )
        self.model_instance.to(self.device)
        self.model_instance.eval()
        self.model = model
        self.load_seconds = time.perf_counter() - started

    def close(self) -> None:
        if hasattr(self, "model_instance"):
            del self.model_instance
            self.torch.cuda.empty_cache()

    def generate(self, prompt: str, max_new_tokens: int, seed: int) -> GeneratedText:
        torch = self.torch
        self.set_seed(seed)
        messages = [
            {
                "role": "system",
                "content": "You are a rigorous algebraic-cryptanalysis researcher. Follow the requested Markdown structure, distinguish predictions from measurements, and never fabricate results.",
            },
            {"role": "user", "content": prompt},
        ]
        encoded = self.tokenizer.apply_chat_template(
            messages,
            add_generation_prompt=True,
            return_tensors="pt",
            return_dict=True,
        )
        model_inputs = {key: value.to(self.device) for key, value in encoded.items()}
        prompt_tokens = model_inputs["input_ids"].shape[-1]
        torch.cuda.reset_peak_memory_stats()
        started = time.perf_counter()
        with torch.inference_mode():
            output = self.model_instance.generate(
                **model_inputs,
                max_new_tokens=max_new_tokens,
                do_sample=True,
                temperature=0.4,
                top_p=0.9,
                pad_token_id=self.tokenizer.eos_token_id,
            )
        elapsed = time.perf_counter() - started
        generated = output[0, prompt_tokens:]
        text = self.tokenizer.decode(generated, skip_special_tokens=True).strip()
        if not text:
            raise ValueError("model returned no text")
        completion_tokens = len(generated)
        return GeneratedText(
            text + "\n",
            self.model,
            self.hardware,
            {
                "backend": "huggingface",
                "device": self.device,
                "load_seconds": self.load_seconds,
                "latency_seconds": elapsed,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "tokens_per_second": completion_tokens / elapsed if elapsed else None,
                "gpu_peak_mib": torch.cuda.max_memory_allocated() / 1024 / 1024,
                "seed": seed,
            },
        )
